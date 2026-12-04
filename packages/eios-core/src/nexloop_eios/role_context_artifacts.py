"""Authenticated service trigger→durable PG→real Artifact→Role Context v3.

Source body remains statement data. Snapshot/bind reconstruct it from PG,
not an invented Message/Human or a model-approved formal fact.
"""
from datetime import datetime
import hashlib,hmac
from jsonschema import Draft202012Validator
from eios.authz.operations import Operation
from nexloop_eios.authorization import authenticate_service
from nexloop_eios.run_credentials import AUDIENCE
from nexloop_eios.postgres_artifacts import canonical_payload
from nexloop_eios.context_pack import command_binding
from nexloop_eios.role_context_pack import encode_role_pack
from nexloop_eios.context_artifacts import artifact_authority_proof,MEDIA,ContextArtifactUnavailable
from nexloop_eios.runtime_activation import RuntimeActivationPort,_command
from nexloop_eios.role_runs import role_envelope_for_run
from nexloop_eios.service_offerings import _catalog_envelope,read_catalog,_read_envelope
from nexloop_eios.action_definitions import PostgresActionDefinitionReader

ACTION='nexloop.context.bind_role'
# K4c (owner Q1, Q2): the plan reevaluator's deployment switch for context-pack v7. 'plan' turns it on for plan Runs (the only Runs
# this producer serves) under a strategy that declares v7; unset, empty or 'off' keeps v6 - the bytes of today.
CONTEXT_V7_SWITCH='NEXLOOP_CONTEXT_V7'


def context_v7_enabled(environ=None):
    import os
    value=(os.environ if environ is None else environ).get(CONTEXT_V7_SWITCH,'')
    if value not in ('','off','plan'):raise ValueError(CONTEXT_V7_SWITCH+' must be plan or off')
    return value=='plan'


def human_answer_items(raw):
    """The SQL-derived staff answers (authz.nexloop_context_human_answers) as pack items, unchanged: SQL compares each one whole."""
    from nexloop_eios.context_engine.budget import Item
    out=[]
    for row in raw or []:
        item=Item('evidence','human_answers',row['ref'],row['revision'],row['content'],row['evidence_kind'],row['access_decision_ref'],
                  relevance=row['relevance_permille']/1000,at=row['at'],tags=frozenset(row['tags']))
        if item.content_hash!=row['content_hash']:raise ValueError('human answer content hash')
        out.append(item)
    return out

def role_context_binding_schema():
    return {'type':'object','properties':{'run_id':{'type':'string','format':'uuid'},'trigger_event_id':{'type':'string','format':'uuid'},'body':{'type':'string','minLength':1,'maxLength':8192}},'required':['run_id','trigger_event_id','body'],'additionalProperties':False}

class RoleContextArtifactProducer:
    def __init__(self,source):
        self.source=source;self.backend=source._backend
        self.pool,self.session,self.signer=self.backend._pool,source._session,self.backend._signer
        if self.session.run_context is not None or self.session.world!='real':raise ContextArtifactUnavailable()
        self.authority=RuntimeActivationPort(self.pool,self.session,self.signer)

    def _call(self,parameters,run,definition,capability):
        text,sig,payload=self._envelope(parameters,run,definition,capability)
        with self.pool.connection() as db,db.transaction():
            return db.execute('select authz.nexloop_role_context_command(%s,%s,%s,%s,%s)',(self.session.token_digest,'real',text,sig,payload)).fetchone()[0]

    def _envelope(self,parameters,run,definition,capability,*,artifact_proofs=False):
        payload=canonical_payload(parameters)
        claims={'protocol':'nexloop-role-context-v1','key_id':self.signer.key_id,
          **self.authority._proof(self.session,'eios:action:'+ACTION+':1'),
          'parameters_digest':hashlib.sha256(payload.encode()).hexdigest(),
          'definition':definition.model_dump(mode='json'),'capability':capability.model_dump(mode='json'),
          'run_proofs':self.authority._run_proofs(run),
          'role_envelope':role_envelope_for_run(self.pool,self.signer,'real',run.token_digest)}
        claims['catalog_envelope']=dict(zip(('text','signature','payload'),_catalog_envelope(self.source,
          offering_id=parameters['offering_id'],binding_id=parameters['binding_id'],consumer_id=parameters['command']['consumer_ref'].removeprefix('consumer:'),
          request_scope={'offering_id':parameters['offering_id'],'offering_revision':parameters['offering_revision'],'requested_guarantees':[],'requested_discounts':[]})))
        if parameters['verb']!='stage':
            selected=claims['role_envelope']['payload']
            import json
            selected=json.loads(selected)
            refs={'Consumer':(selected['consumer_id'],()),'Goal':(parameters['command']['goal_version_ref'].split(':')[1],()),'PlanStep':(selected['step_id'],()),'EffectControl':(parameters['control_id'],('allow_effect','budget_units','executor_principal','valid_until'))}
            claims['formal_reads']={kind:_read_envelope(self.source,kind,ref,fields) for kind,(ref,fields) in refs.items()}
        if parameters['verb']=='bind' or artifact_proofs:
            claims['artifact_proofs']=[artifact_authority_proof(self.pool,self.session,op) for op in (Operation.CREATE,Operation.READ)]
        text=canonical_payload(claims);sig=hmac.new(self.signer.material,('nexloop-role-context-v1:'+text).encode(),'sha256').hexdigest()
        return text,sig,payload

    def _staged(self,*,run_token,command,body,offering_id,binding_id,control_id):
        """Governed Role Action checks, durable trigger and the SQL-derived v3/v5 snapshot."""
        _command(command)
        request={'run_id':command['run_id'],'trigger_event_id':command['trigger_event_id'],'body':body}
        Draft202012Validator(role_context_binding_schema(),format_checker=Draft202012Validator.FORMAT_CHECKER).validate(request)
        run=authenticate_service(self.pool,run_token,world='real',run_id=command['run_id'],audience=AUDIENCE)
        if run_token in body or run_token in canonical_payload(command):raise ValueError()
        definition,capability=PostgresActionDefinitionReader(self.pool,self.session,self.signer).get(ACTION,1)
        if definition.model_dump(mode='json')['input_schema']!=role_context_binding_schema():raise ValueError()
        catalog=read_catalog(self.source,offering_id=offering_id,binding_id=binding_id,consumer_id=command['consumer_ref'].removeprefix('consumer:'))
        binding_text=canonical_payload(command_binding(command));binding_digest=hashlib.sha256(binding_text.encode()).hexdigest()
        params={'control_id':control_id,'verb':'stage','command':command,'body':body,'offering_id':offering_id,'binding_id':binding_id,'offering_revision':catalog['revision'],
          'command_binding_text':binding_text,'command_binding_digest':binding_digest,
          'artifact_identity_text':canonical_payload([self.session.authentication.tenant_id,'real',self.session.authentication.subject_principal_id,'context:'+command['run_id']])}
        staged=self._call(params,run,definition,capability)
        if staged.get('persisted') is not True:raise ValueError()
        snapshot=self._call({**params,'verb':'snapshot'},run,definition,capability)
        return run,definition,capability,params,binding_digest,snapshot

    def prepare(self,*,run_token,command,body,offering_id,binding_id,control_id):
        try:
            with self.backend._lock:
                self.backend._assert_open()
                run,definition,capability,params,binding_digest,snapshot=self._staged(run_token=run_token,command=command,body=body,offering_id=offering_id,binding_id=binding_id,control_id=control_id)
                encoded=encode_role_pack(snapshot,command)
                retention=datetime.fromisoformat(snapshot['current_constraints']['valid_until'])
                artifact=self.source.put_artifact(request_id='context:'+command['run_id'],payload=encoded.encode(),media_type=MEDIA,retention_until=retention)
                # LocalArtifactService.put already compares store.read(ref) with
                # payload inside the authorized CREATE/finalize transaction.
                # Public unbound Context reads correctly remain unavailable.
                bound=self._call({**params,'verb':'bind','artifact_id':artifact.artifact_id,'pack_text':encoded,'pack_digest':artifact.sha256},run,definition,capability)
                if encode_role_pack(bound,command)!=encoded:raise ValueError()
                return {'artifact_ref':'artifact:'+artifact.artifact_id,'sha256':artifact.sha256,'input':encoded,'command_binding_digest':binding_digest}
        except Exception:raise ContextArtifactUnavailable() from None


class RoleContextV6ArtifactProducer(RoleContextArtifactProducer):
    """Role Run Context v6: the frozen v3/v5 core plus Engine sections, bound by 0093.

    Claim evidence may come from any of the Consumer's conversations the Source can READ.
    Role activation happens once per Run; a changed source on a second attempt is refused
    by SQL as a conflict rather than silently rebound.
    """
    def __init__(self,source,strategy_id,context_v7=None):
        super().__init__(source);self.strategy_id=strategy_id;self.last_diagnostic=None;self.run=None
        self.context_v7=context_v7_enabled() if context_v7 is None else context_v7;self.protocol=None

    def assemble(self,snapshot,command):
        import json
        from nexloop_eios.context_engine.pack import assemble_v6
        from nexloop_eios.context_engine.sources import collect,consumer_conversations
        from nexloop_eios.context_engine.strategy import PROTOCOL,PROTOCOL_V7,StrategyRegistry
        core=json.loads(encode_role_pack(snapshot,command))
        strategy=StrategyRegistry(self.pool,self.session,self.signer,run=self.run).get(self.strategy_id)
        if strategy is None:raise ValueError('context strategy unavailable')
        consumer=core['role_binding']['binding']['consumer_id']
        try:conversations=consumer_conversations(self.pool,self.session,self.signer,consumer)
        except Exception:conversations=None
        found=collect(self.pool,self.session,self.signer,consumer_id=consumer,conversation_ids=conversations or [],strategy=strategy.definition)
        if conversations is None:found.insufficient.append({'code':'required_source_unreadable','section':'evidence','refs':['eios:object:Consumer/'+consumer]})
        goal=next(f for f in core['formal_facts'] if f['type']=='Goal')
        persona=self._role_section('authz.nexloop_context_operator_persona(%s,%s,%s)',consumer)
        outreach=self._role_section('authz.nexloop_context_outreach(%s,%s,%s,%s)',consumer,core['bindings']['run_id'])
        # K4c: v7 only with the switch on and a strategy that declares it; then the staff answers join the evidence (SQL re-derives them).
        protocol=PROTOCOL_V7 if self.context_v7 and strategy.definition['protocol']==PROTOCOL_V7 else PROTOCOL
        items=list(found.items)
        if protocol==PROTOCOL_V7:items+=human_answer_items(self._role_section('authz.nexloop_context_human_answers(%s,%s,%s)',consumer))
        self.protocol=protocol
        from nexloop_eios.context_artifacts import assemble_within_budget
        def build(items,extra):
            return assemble_v6(strategy=strategy.definition,bindings=core['bindings'],role={'role_binding':core['role_binding'],'role_policy':core.get('role_policy')},
                current_event=core['trigger_statement'],user_statement=None,goal={'goal_version_refs':[f"goal:{goal['id']}@{goal['revision']}"],'control_snapshot':found.control},
                formal_facts=core['formal_facts'],current_constraints=core['current_constraints'],supply=core['supply'],items=items,
                extra_insufficient=list(found.insufficient)+list(extra),operator_persona=persona,outreach=outreach,protocol=protocol)
        body,outcome,kept=assemble_within_budget(build,items)  # S88: over the token budget, the open work degrades
        return body,outcome,kept,found.proofs

    def _role_section(self,call,*arguments):
        """Outreach slice 5: the operator persona (0227) and outreach sections for this Role Run, or None; SQL re-derives both at
        bind and refuses a pack that differs or omits one."""
        from nexloop_eios.assembly import verify_application_role
        # The call goes into the statement text: the three role sections only, as v6_call names its bind functions.
        if call not in ('authz.nexloop_context_operator_persona(%s,%s,%s)','authz.nexloop_context_outreach(%s,%s,%s,%s)',
                        'authz.nexloop_context_human_answers(%s,%s,%s)'):raise ValueError('role section call')
        with self.pool.connection() as db,db.transaction():
            verify_application_role(db)
            return db.execute('select '+call,(self.session.token_digest,'real',*arguments)).fetchone()[0]

    def prepare(self,*,run_token,command,body,offering_id,binding_id,control_id):
        from nexloop_eios.context_artifacts import v6_call
        from nexloop_eios.context_engine.pack import wire_item
        try:
            with self.backend._lock:
                self.backend._assert_open()
                run,definition,capability,params,binding_digest,snapshot=self._staged(run_token=run_token,command=command,body=body,offering_id=offering_id,binding_id=binding_id,control_id=control_id)
                self.run=run  # assemble authority issued with this Run (0104)
                pack,outcome,items,proofs=self.assemble(snapshot,command)
                text=canonical_payload(pack)
                if run_token in text:raise ValueError()
                by_ref={(i.section,i.ref):i for i in items}
                omitted=[{'section':o['section'],'reason':o['reason'],'item':wire_item(by_ref[(o['section'],o['ref'])])} for o in outcome.report['omitted']]
                retention=datetime.fromisoformat(snapshot['current_constraints']['valid_until'])
                artifact=self.source.put_artifact(request_id='context:'+command['run_id'],payload=text.encode(),media_type=MEDIA,retention_until=retention)
                core=dict(zip(('text','signature','payload'),self._envelope({**params,'verb':'snapshot'},run,definition,capability,artifact_proofs=True)))
                with self.pool.connection() as db,db.transaction():
                    from nexloop_eios.context_engine.strategy import PROTOCOL_V7
                    entry='authz.nexloop_role_context_v7_command' if pack['schema_version']==PROTOCOL_V7 else 'authz.nexloop_role_context_v6_command'
                    result=v6_call(db,self.authority,self.session,self.signer,entry,
                        {'verb':'bind','core':core,'pack_text':text,'pack_digest':artifact.sha256,'artifact_id':artifact.artifact_id,'omitted_items':omitted},proofs.values(),run=run)
                return {'artifact_ref':'artifact:'+artifact.artifact_id,'sha256':artifact.sha256,'input':text,'command_binding_digest':binding_digest,
                    'context_id':result['context_id'],'strategy_ref':result['strategy_ref'],'insufficient':pack['insufficient']}
        except Exception as error:
            # Operator-only: which SQL check refused (never returned to the Run or Host).
            self.last_diagnostic=(type(error).__name__,getattr(getattr(error,'diag',None),'message_primary',None))
            raise ContextArtifactUnavailable() from None
