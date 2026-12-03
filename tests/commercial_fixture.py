"""NX-027 commercial events fixture on clean catalog PostgreSQL (synthetic data only).

On top of the published Consumer fixture (bootstrap, Consumer type and Action, signer, nexloop_api pool):

* the CommercialRecord type v1 from deploy/ontology/business-object-types.v1.json and CommercialRecord.create / .edit
  compiled from deploy/configuration/business-actions.v1.json for the real and the test world (published by admin as
  configuration fixtures, the way the goal and commitment fixtures publish theirs);
* one commercial_recorder service per world on the domain-worker role with the manifest's grants (seeded) and the
  commercial_state property_access_rule (fact fixture);
* connectors and customer links configured through the actual nexloop_configurator functions (key from a private file);
* events signed with the connector key and passed to the actual intake function as the API role does.
Every record write after that goes through the recorder, the governed Actions and the SQL guard.
"""
from contextlib import ExitStack,contextmanager
from datetime import UTC,datetime,timedelta
import hashlib,json,secrets,time,uuid
from pathlib import Path

import pytest
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from eios.authz.operations import Operation
from eios.authz.resources import ResourceType
from nexloop_eios import business_actions,business_object_types,commercial
from nexloop_eios.assembly import open_core
from nexloop_eios.authorization import authenticate_service
from nexloop_eios.property_access import PropertyAccessRule,PropertyGroupRestriction
from multi_authority_fixture import seed_multi_authority
from test_action_definitions import published_action  # noqa: F401
from test_postgres_action_claims import governance_inputs  # noqa: F401 (other fixtures import it from here)
from system_catalog_fixture import business_capabilities
from support.tenants import TENANT_A

ROOT=Path(__file__).resolve().parents[1]
TENANT=TENANT_A
SETTINGS=ROOT/'deploy/configuration/commercial.v1.json'
TYPES=['order.created','order.paid','order.cancelled','payment.pending','payment.succeeded','payment.failed','subscription.renewed','refund.succeeded']
RECORDER_TARGETS=[(r,ResourceType.ACTION,Operation.EXECUTE) for r in ('eios:action:NexLoop.feed.commercial-record:1','eios:action:nexloop.commercial.record:1',
    'eios:action:nexloop.commercial.read:1','eios:action:nexloop.cost.read:1','eios:action:CommercialRecord.create:1','eios:action:CommercialRecord.edit:1')]+[
    ('eios:object_type:CommercialRecord',ResourceType.OBJECT_TYPE,Operation.READ)]


def ts(value):return value.astimezone(UTC).isoformat()


def publish_commercial_type(admin,worlds=('real','test'),tenant=TENANT):
    rows=[r for r in business_object_types.trusted_object_types(ROOT/'deploy/ontology/business-object-types.v1.json') if r['type_name']=='CommercialRecord']
    for row in rows:
        admin.execute('insert into ontology.object_type_versions(tenant_id,type_name,version,definition) values(%s,%s,%s,%s) on conflict do nothing',
            (tenant,row['type_name'],row['version'],Jsonb(row)))
    # NX-032 A1 T4: the business Actions bind the capabilities.v1.json snapshots (1.0.0), as stage publication does.
    caps=business_capabilities(('ontology.object.create','ontology.object.edit','commercial.observe'))
    compiled=business_actions.compile_actions(business_actions.load(ROOT/'deploy/configuration/business-actions.v1.json'),tenant=tenant,
        created_by='synthetic-configuration',created_at=datetime.now(UTC),object_types=rows,capabilities=caps,
        select=('CommercialRecord.create','CommercialRecord.edit','CommercialRecord.observe'))
    for world in worlds:
        for row in compiled:
            d=row['definition']
            admin.execute('insert into control.nexloop_action_definitions(tenant_id,world,resource_id,definition,capability) values(%s,%s,%s,%s,%s)',
                (tenant,world,f"eios:action:{d['stable_name']}:{d['version']}",Jsonb(d),Jsonb(row['capability'])))
    return rows


REGISTRY_ACTIONS={'nexloop.commitment.bind_commercial':('Commitment','commitment.bind_commercial'),'nexloop.cost.record':('Consumer','cost.record'),
    # NX-029 slice 2 (0142), typed on Consumer v1.
    'nexloop.consumer.erase':('Consumer','consumer.erase'),'nexloop.consumer.erase_on_request':('Consumer','consumer.erase_on_request'),'nexloop.message.erase':('Consumer','message.erase'),
    'nexloop.retention.hold':('Consumer','retention.hold'),'nexloop.retention.release_hold':('Consumer','retention.release_hold'),
    'nexloop.consumer.export':('Consumer','consumer.export'),
    # AT-043 (0145), typed on Consumer v1.
    'nexloop.incentive.issue':('Consumer','incentive.issue'),
    'nexloop.restore.open_scope':('Consumer','restore.open_scope'),  # NX-035 (0147)
    'nexloop.real_dispatch.set':('Consumer','real_dispatch.set'),  # 0153
    'nexloop.contact_key.revoke':('Consumer','contact_key.revoke'),  # NX-053 (0154)
    'nexloop.effect.confirm_not_delivered':('Consumer','service.confirm_not_delivered'),  # 0210
    'nexloop.consumer.set_persona':('Consumer','consumer.set_persona'),'nexloop.consumer.erase_synthetic':('Consumer','consumer.erase_synthetic'),  # 0220
    'nexloop.operator_persona.publish':('Consumer','operator_persona.publish'),'nexloop.operator_persona.assign':('Consumer','operator_persona.assign'),
    'nexloop.operator_persona.rules_publish':('Consumer','operator_persona.rules_publish'),'nexloop.ai_disclosure.set':('Consumer','ai_disclosure.set'),  # 0227
    'nexloop.contact_preference.dismiss':('Consumer','contact_preference.dismiss'),
    'nexloop.outreach_controls.set':('Consumer','outreach_controls.set'),'nexloop.outreach_purposes.set':('Consumer','outreach_purposes.set'),
    'nexloop.outreach.send':('Consumer','outreach.send'),'nexloop.outreach.approve':('Consumer','outreach.approve'),'nexloop.approvals.decide':('Consumer','approvals.decide'),'nexloop.approvals.cancel':('Consumer','approvals.cancel'),'nexloop.approvals.solo_mode.set':('Consumer','approvals.solo_mode.set'),'nexloop.marketing_consent.record':('Consumer','marketing_consent.record'),'nexloop.object_set.publish':('Consumer','object_set.publish'),
    'nexloop.semantic_release.publish':('Consumer','semantic_release.publish'),'nexloop.semantic_release.rollback':('Consumer','semantic_release.rollback'),'nexloop.semantic_release.stop':('Consumer','semantic_release.stop'),'nexloop.object_view.publish':('Consumer','object_view.publish'),
    'nexloop.sim_world.create':('Consumer','sim_world.create'),'nexloop.sim_world.delete':('Consumer','sim_world.delete'),
    'nexloop.sim_world.generate':('Consumer','sim_world.generate'),  # 0228
    'nexloop.sim_clock.control':('Consumer','sim_clock.control'),
    'nexloop.consumer_twin.publish':('Consumer','consumer_twin.publish'),'nexloop.consumer_twin.retire':('Consumer','consumer_twin.retire'),
    'nexloop.consumer_twin.erase_text':('Consumer','consumer_twin.erase_text'),
    'nexloop.consumer_twin.calibrate':('Consumer','consumer_twin.calibrate'),
    'nexloop.strategy.publish':('Consumer','strategy.publish'),'nexloop.strategy.retire':('Consumer','strategy.retire'),
    'nexloop.experiment.register':('Consumer','experiment.register'),'nexloop.experiment.start':('Consumer','experiment.start'),
    'nexloop.experiment.stop':('Consumer','experiment.stop'),'nexloop.shadow_copy.set':('Consumer','shadow_copy.set'),
    'nexloop.sim_world.publish_catalog':('Consumer','sim_world.publish_catalog'),
    'nexloop.experiment.report':('Consumer','experiment.report'),
    'nexloop.workbench_member.issue_reset':('Consumer','workbench_member.issue_reset'),
    'nexloop.workbench_member.invite':('Consumer','workbench_member.invite'),
    'nexloop.workbench_member.revoke_invitation':('Consumer','workbench_member.revoke_invitation'),  # 0228
    'nexloop.workbench_member.change_role':('Consumer','workbench_member.change_role'),'nexloop.workbench_member.suspend':('Consumer','workbench_member.suspend'),
    'nexloop.workbench_member.resume':('Consumer','workbench_member.resume'),'nexloop.workbench_member.revoke':('Consumer','workbench_member.revoke'),  # NX-058 slice C
    'nexloop.remediation.resolve':('Consumer','remediation.resolve'),'nexloop.remediation.switch':('Consumer','remediation.switch'),  # NX-057 R1
    'nexloop.remediation.rule_release':('Consumer','remediation.rule_release'),  # NX-057 R2
    'nexloop.workbench_member.promote_owner':('Consumer','workbench_member.promote_owner'),'nexloop.workbench_member.demote_owner':('Consumer','workbench_member.demote_owner'),'nexloop.workbench_member.suspend_owner':('Consumer','workbench_member.suspend_owner'),'nexloop.workbench_member.resume_owner':('Consumer','workbench_member.resume_owner'),'nexloop.workbench_member.revoke_owner':('Consumer','workbench_member.revoke_owner'),
    'nexloop.workbench_member.issue_owner_reset':('Consumer','workbench_member.issue_owner_reset'),'nexloop.workbench_member.invite_owner':('Consumer','workbench_member.invite_owner'),'nexloop.workbench_member.erase_member':('Consumer','workbench_member.erase_member'),
    'nexloop.workbench_member.link_external':('Consumer','workbench_member.link_external'),'nexloop.workbench_member.unlink_external':('Consumer','workbench_member.unlink_external'),'nexloop.workbench_member.set_sso_group_mapping':('Consumer','workbench_member.set_sso_group_mapping'),
    'nexloop.claim_extraction.dead_letter_resolve':('Consumer','claim_extraction.dead_letter_resolve'),
    'nexloop.budget.loosen':('Consumer','goals.budget.loosen'),
    'nexloop.world_glossary.set':('Consumer','world_glossary.set'),
    'nexloop.relay.backlog_settle':('Consumer','relay.backlog_settle'),
    'nexloop.action_claim.settle':('Consumer','action_claim.settle'),
    'nexloop.human_question.answer':('Consumer','human_question.answer'),
    # NX-062 M2b: the machine access lifecycle
    'nexloop.machine_client.register':('Consumer','machine_client.register'),
    'nexloop.machine_client.deactivate':('Consumer','machine_client.deactivate'),
    'nexloop.machine_client.activate':('Consumer','machine_client.activate'),
    'nexloop.action_definition.retire':('Consumer','action_definition.retire'),
    'nexloop.action_definition.reactivate':('Consumer','action_definition.reactivate'),
    'nexloop.machine_key.issue':('Consumer','machine_key.issue'),
    'nexloop.machine_key.rotate':('Consumer','machine_key.rotate'),
    'nexloop.machine_key.revoke':('Consumer','machine_key.revoke'),
    'nexloop.machine_client.grant':('Consumer','machine_client.grant'),
    'nexloop.machine_client.revoke_grant':('Consumer','machine_client.revoke_grant'),'nexloop.object.add_note':('Consumer','object.add_note')}  # K4b  # stale action claims; NX-058 slices D2, D3, E, F; extraction dead letters; NX-056 budget approval; world-model glossary; S42


def publish_registry_actions(admin,names=tuple(REGISTRY_ACTIONS),tenant=TENANT):
    """NX-027 human Actions on the governed entry registry (0140), compiled from the business manifest and typed on the
    tenant's published Commitment v1 / Consumer v1 (configuration fixture, as the commitment fixture publishes NX-028's)."""
    types=[admin.execute("select definition from ontology.object_type_versions where tenant_id=%s and type_name=%s and version=1",(tenant,t)).fetchone()[0]
        for t in sorted({REGISTRY_ACTIONS[n][0] for n in names})]
    caps=business_capabilities({REGISTRY_ACTIONS[n][1] for n in names})
    for row in business_actions.compile_actions(business_actions.load(ROOT/'deploy/configuration/business-actions.v1.json'),tenant=tenant,
            created_by='synthetic-configuration',created_at=datetime.now(UTC),object_types=types,capabilities=caps,select=tuple(names)):
        d=row['definition']
        admin.execute('insert into control.nexloop_action_definitions(tenant_id,world,resource_id,definition,capability) values(%s,%s,%s,%s,%s)',
            (tenant,'real',f"eios:action:{d['stable_name']}:{d['version']}",Jsonb(d),Jsonb(row['capability'])))


def state_rule(admin,principal,tenant=TENANT):
    value=dict(tenant_id=tenant,principal_id=principal,type_name='CommercialRecord',operations=('edit','read'),property_groups=('commercial_state',),
        include_review_published=False,basis_schema_version=1,active=True,valid_until=datetime.now(UTC)+timedelta(days=1))
    admin.execute('''insert into authz.nexloop_authority_facts values(%s,%s,%s,%s)
        on conflict(tenant_id,fact_kind,entity_key) do update set payload=excluded.payload''',
        (tenant,'property_access_rule',[principal,'CommercialRecord'],Jsonb(PropertyAccessRule(**value).model_dump(mode='json'))))
    # Derivation needs the owner's restriction decision for the type (0084); a synthetic owner decision restricts no group.
    admin.execute('''insert into authz.nexloop_authority_facts values(%s,%s,%s,%s)
        on conflict(tenant_id,fact_kind,entity_key) do update set payload=excluded.payload''',
        (tenant,'property_group_restriction',['CommercialRecord'],Jsonb(PropertyGroupRestriction(tenant_id=tenant,type_name='CommercialRecord',
            restricted_groups=(),decision='synthetic owner decision').model_dump(mode='json'))))


class Commercial(dict):
    def __repr__(self):return '<synthetic NX-027 commercial configuration>'
    __str__=__repr__

    # -- configuration (actual nexloop_configurator functions) ----------------------------------------------------
    def key_file(self,name):
        path=self['tmp_path']/f'connector-key-{name}';path.write_text(secrets.token_hex(32));path.chmod(0o600)
        return path

    def connector(self,connector_id='synthetic-shop',*,world='real',data_mode='real',types=TYPES,currencies=('CNY','USD','JPY'),key_id='k1',
                  confirmation='synthetic owner confirmation',rotation_seconds=86400):
        key=self.key_file(f'{connector_id}-{key_id}')
        result=commercial.configure_connector(self['configurator_dsn'],tenant=self["tenant"],world=world,connector_id=connector_id,data_mode=data_mode,
            event_types=types,currencies=currencies,key_id=key_id,key_file=key,owner_confirmation=confirmation,rotation_seconds=rotation_seconds)
        self.setdefault('keys',{})[connector_id]=bytes.fromhex(key.read_text())
        return result

    def link(self,customer_ref,consumer_id,connector_id='synthetic-shop'):
        return commercial.link_customer(self['configurator_dsn'],connector_id,customer_ref,consumer_id)

    def unlink(self,customer_ref,connector_id='synthetic-shop'):
        return commercial.unlink_customer(self['configurator_dsn'],connector_id,customer_ref)

    def consumer(self,world='real'):
        """A Consumer object (admin seed of the governed Consumer.create write, as other fixtures do)."""
        object_id=hashlib.sha256(secrets.token_bytes(16)).hexdigest()
        self['admin'].execute('''insert into ontology.objects(tenant_id,world,type_name,object_id,schema_version,properties,source_system,source_ref,created_at,updated_at)
            values(%s,%s,'Consumer',%s,1,'{}','nexloop-action',%s,clock_timestamp(),clock_timestamp())''',(self["tenant"],world,object_id,'synthetic-consumer-'+object_id[:12]))
        return object_id

    # -- events (actual intake function, as the API calls it) -----------------------------------------------------
    def event(self,type_,external_id,*,amount=10000,currency='CNY',customer='cust-1',occurred_at=None,event_id=None,sequence=None,related=None):
        body={'event_id':event_id or 'evt-'+uuid.uuid4().hex,'type':type_,'external_id':external_id,'occurred_at':ts(occurred_at or datetime.now(UTC)),
            'amount_minor':amount,'currency':currency,'customer_ref':customer}
        if sequence is not None:body['provider_sequence']=sequence
        if related is not None:body['related_kind'],body['related_external_id']=related
        return body

    def post(self,body,*,connector_id='synthetic-shop',timestamp=None,signature=None,raw=None):
        text=raw if raw is not None else json.dumps(body)
        timestamp=str(int(time.time())) if timestamp is None else timestamp
        if signature is None:signature=commercial.sign(self['keys'][connector_id],timestamp,text)
        return commercial.ingest(self['api_pool'],connector_id,timestamp,signature,text)

    # -- services -------------------------------------------------------------------------------------------------
    def session(self,world='real'):return authenticate_service(self['worker'],self['tokens'][world],world=world)
    def recorder(self,world='real'):return commercial.CommercialRecorder(self['worker'],self.session(world),self['signer'],settings=self['settings'])
    def reader(self,world='real'):return commercial.CommercialReadPort(self['worker'],self.session(world),self['signer'])

    def tick(self,world='real',times=4):
        out=[]
        for _ in range(times):
            out.append(self.recorder(world).run_once())
            if not any(out[-1].values()):break
        return out

    # -- metrics (admin seeds the approved definition and the KR as configuration; the source via the configurator) --
    def metric(self,metric_id,*,aggregation='sum',currency='CNY',refund_rule='net_of_refunds',maturity=0,world='real',
               source_kind='commercial_record',value='amount',kinds=('order','payment','renewal'),statuses=('paid','succeeded','refunded_partial','refunded'),
               cost_kinds=(),cohort_kinds=None,declare=True):
        self['admin'].execute("""insert into control.nexloop_metric_definitions(tenant_id,world,metric_id,version,name,aggregation,unit,currency,maturity_seconds,
            refund_rule,cohort_rule,status,approved_by,intent_id) values(%s,%s,%s,1,%s,%s,%s,%s,%s,%s,%s,'approved','synthetic-owner',%s)""",
            (self["tenant"],world,metric_id,metric_id,aggregation,'minor' if value=='amount' else 'count',currency,maturity,refund_rule,
             'synthetic cohort rule' ,'metric-'+metric_id))
        if declare:
            return commercial.declare_metric_source(self['configurator_dsn'],tenant=self["tenant"],world=world,metric_id=metric_id,metric_version=1,
                source_kind=source_kind,value=value,record_kinds=kinds if source_kind=='commercial_record' else (),
                statuses=statuses if source_kind=='commercial_record' else (),cost_kinds=cost_kinds,cohort_kinds=cohort_kinds)

    def kr(self,goal_id,metric_id,window,*,target='0',world='real'):
        a=self['admin']
        with a.transaction():
            a.execute("select set_config('eios.tenant_id',%s,true)",(self["tenant"],))
            a.execute("insert into control.nexloop_goals(tenant_id,world,goal_id,goal_kind,owner_principal_id,current_version) values(%s,%s,%s,'long_term','synthetic-owner',1)",
                (self["tenant"],world,goal_id))
            a.execute("""insert into control.nexloop_goal_versions(tenant_id,world,goal_id,version,objective,period_start,period_end,priority,budget,constraints,
                status,publisher_principal_id,publisher_kind,change_summary,impact,control_revision,intent_id)
                values(%s,%s,%s,1,'synthetic objective',%s,%s,2,'{}','[]','published','synthetic-owner','human','synthetic','{}',1,%s)""",
                (self["tenant"],world,goal_id,window[0]-timedelta(days=1),window[1]+timedelta(days=1),'goal-'+goal_id))
            a.execute("""insert into control.nexloop_key_results(tenant_id,world,goal_id,goal_version,kr_key,metric_id,metric_version,target,direction,window_start,window_end)
                values(%s,%s,%s,1,'kr',%s,1,%s,'at_least',%s,%s)""",(self["tenant"],world,goal_id,metric_id,target,window[0],window[1]))

    def compute(self,goal_id,world='real',as_of=None):
        from nexloop_eios.goal_controls import ControlPlane
        return ControlPlane(self['worker'],self.session(world)).compute_key_result(goal_id=goal_id,goal_version=1,kr_key='kr',as_of=as_of)

    # -- probes ---------------------------------------------------------------------------------------------------
    def record_key(self,kind,external_id,connector_id='synthetic-shop',world='real'):
        return self['admin'].execute('select runtime.nexloop_commercial_key(%s,%s,%s,%s,%s)',(self["tenant"],world,connector_id,kind,external_id)).fetchone()[0]

    def record(self,kind,external_id,connector_id='synthetic-shop',world='real'):
        key=self.record_key(kind,external_id,connector_id,world)
        row=self['admin'].execute('''select o.properties,o.nexloop_revision,o.object_id from runtime.nexloop_commercial_records r
            join ontology.objects o on o.tenant_id=r.tenant_id and o.world=r.world and o.type_name='CommercialRecord' and o.object_id=r.object_id
            where r.tenant_id=%s and r.world=%s and r.record_key=%s''',(self["tenant"],world,key)).fetchone()
        return None if row is None else {'properties':row[0],'revision':row[1],'object_id':row[2]}

    def exceptions(self,world='real'):
        return self['admin'].execute('select subject_ref,reason,detail from runtime.nexloop_commercial_exceptions where tenant_id=%s and world=%s order by raised_at,reason',
            (self["tenant"],world)).fetchall()


@pytest.fixture
def commercial_env(published_action,admin,pg,tmp_path):
    reader,_,_=published_action
    with commercial_setup(admin,pg,tmp_path,api_pool=reader.pool,signer=reader.signer) as env:
        yield env


@contextmanager
def commercial_setup(admin,pg,tmp_path,*,api_pool,signer,tenant=TENANT):
    """The commercial configuration on an already bootstrapped catalog (also used on top of the NX-026 commitment fixture)."""
    publish_commercial_type(admin,tenant=tenant)
    admin.execute('alter role nexloop_configurator login')
    dsn=tmp_path/'configurator-dsn';dsn.write_text(make_conninfo(pg,user='nexloop_configurator'));dsn.chmod(0o600)
    with ExitStack() as stack:
        worker=stack.enter_context(open_core(make_conninfo(pg,user='nexloop_domain_worker')))
        tokens={}
        for world in ('real','test'):
            _,tokens[world]=seed_multi_authority(admin,worker,RECORDER_TARGETS,identity_suffix='-commercial-recorder-'+world,world=world,tenant=tenant)
        for principal, in admin.execute("select distinct entity_key[1] from authz.nexloop_authority_facts where tenant_id=%s and fact_kind='grants' and entity_key[2]='eios:action:nexloop.commercial.record:1'",(tenant,)).fetchall():
            state_rule(admin,principal,tenant)
        yield Commercial(admin=admin,pg=pg,tmp_path=tmp_path,worker=worker,api_pool=api_pool,signer=signer,tokens=tokens,
            configurator_dsn=dsn,settings=commercial.load_settings(SETTINGS),tenant=tenant)
