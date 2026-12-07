"""Actual publication50 -> initial HUMAN -> governed setup -> local real export.

No allowed callback, no business SQL seed, no synthetic provider receipt. Only
fixture-owned PostgreSQL/TLS/root resources are used; all business rows Actions.
"""
from support.effect_lease import expire_effect_leases
from contextlib import ExitStack,contextmanager
from datetime import UTC,datetime,timedelta
import hashlib,json,secrets,threading,time,uuid
import pytest
from psycopg.conninfo import make_conninfo
from eios.ontology.semantics import schema_contract_digest
from nexloop_eios.backend import open_backend
from nexloop_eios.effect_contexts import BIND,registrar_schema
from nexloop_eios.effect_dispatch import EffectDispatcher
from nexloop_eios.effect_provider import EffectProviderConfiguration,HttpEffectProvider
from nexloop_eios.local_json_delivery import (DeliveryAuthorityPort,DeliveryServerConfiguration,
    JsonExportStore,make_server,BoundedDeliveryRecovery,DeliveryUnavailable)
from nexloop_eios.trusted_configuration import apply_manifest
from test_business_setup_pg import business_plan,declared_service,invoke
from test_trusted_configuration_pg import configured,PrivateConfiguration,private
from test_agent_host import files,free_port
from test_local_json_delivery_files import _snapshot


@pytest.fixture
def delivery_plan(business_plan,admin,tmp_path,request):
    f=business_plan;tenant=f['f']['tenant'];m=f['manifest']
    base=next(a for a in m['actions'] if a['definition']['stable_name']=='Consumer.create')
    schemas={s['type_name']:s for s in m['object_types']}
    actions=list(m['actions'])
    for name,types in {'Goal.create':['Goal'],'PlanStep.create':['PlanStep'],BIND:['Consumer','Goal','PlanStep','EffectControl'],
                       'nexloop.service.query':['Consumer']}.items():
        body=json.loads(json.dumps(base['definition']));body.pop('contract_digest',None);body['stable_name']=name
        refs=[]
        from eios.ontology.models import ObjectTypeDefinition
        for type_name in types:
            ref={**base['definition']['object_types'][0],'stable_name':type_name,
                'schema_digest':schema_contract_digest(ObjectTypeDefinition.model_validate_json(json.dumps(schemas[type_name])))}
            refs.append(ref)
        body['object_types']=refs;body['governance']['change_scope']['object_types']=refs
        capname='ontology.object.create' if name.endswith('.create') else name
        body['capability_binding']['capability_name']=capname
        if name==BIND:body['input_schema']=registrar_schema('bind')
        from eios.ontology.definitions import ActionDefinition
        definition=ActionDefinition.model_validate_json(json.dumps(body))
        actions.append({'definition':definition.model_dump(mode='json'),'capability':{**base['capability'],'capability_name':capname,'has_side_effects':True}})
    executor,expiry,executor_facts=declared_service(tenant,['nexloop.service.request','nexloop.service.query'],'-delivery-executor')
    planner,pexp,pfacts=declared_service(tenant,['Goal.create','PlanStep.create',BIND],'-local-planner')
    source,sexp,sfacts=declared_service(tenant,['nexloop.service.request'],'-local-source')
    planner_token=secrets.token_urlsafe(48);source_token=secrets.token_urlsafe(48);delivery_token=secrets.token_urlsafe(48)
    facts={(r['kind'],tuple(r['key'])):r for r in m['authority_facts']+executor_facts+pfacts+sfacts}
    credentials=list(m['service_credentials'])
    credentials += [{'reference':ref,'binding':binding.model_dump(mode='json'),'worlds':['real'],'expires_at':end.isoformat(),'status':'active'}
        for ref,binding,end in [('local-planner',planner,pexp),('local-source',source,sexp),('delivery-executor',executor,expiry)]]
    manifest={**m,'manifest_id':str(uuid.uuid4()),'expected_revision':admin.execute('select authority_revision from control.nexloop_tenants where tenant_id=%s',(tenant,)).fetchone()[0],
        'actions':actions,'authority_facts':list(facts.values()),'service_credentials':credentials}
    p=f['f']['paths'];p['secrets'].write_text(json.dumps({'source':f['f']['token'],'business-owner':f['owner_token'],
        'business-executor':f['executor_token'],'local-planner':planner_token,'local-source':source_token,'delivery-executor':delivery_token}))
    apply_manifest(manifest,database_url_file=p['dsn'],signing_key_file=p['signing'],signing_key_id='explicit-configuration',service_secrets_file=p['secrets'])
    f['paths']['executor-credential-file'].write_text(delivery_token)
    paired = getattr(request,'param',None) == 'paired-task'
    if paired:
        f['recipe']['control']['budget_units'] = 2
        f['paths']['recipe-file'].write_text(json.dumps(f['recipe']))
    result=invoke(f);assert result.returncode==0, 'actual governed business setup failed'
    setup=json.loads(result.stdout)
    with ExitStack() as stack:
        opts=dict(signing_key_file=p['backend_signing'],signing_key_id='explicit-configuration')
        api=stack.enter_context(open_backend(database_url=make_conninfo(f['f']['pg'],user='nexloop_api'),artifact_root=tmp_path/'local-api',**opts))
        worker=stack.enter_context(open_backend(database_url=make_conninfo(f['f']['pg'],user='nexloop_action_worker'),artifact_root=tmp_path/'local-worker',**opts))
        provider_backend=stack.enter_context(open_backend(database_url=make_conninfo(f['f']['pg'],user='nexloop_action_worker'),artifact_root=tmp_path/'local-provider',**opts))
        from message_offering_fixture import install_message_catalog
        catalog=install_message_catalog(admin,api,tenant,setup['consumer_id'],source_token,
            suffix='-local-source',manifest=manifest,paths=p)
        manifest=catalog['manifest'];source_token=catalog['source_token']
        planner_service=api.authenticate(planner_token,world='real');source_service=catalog['source']
        effect_version=1
        if getattr(request,'param',None) in ('consumer-v2','consumer-v2-undeclared','consumer-v2-wide-run','consumer-v2-wide-unbound'):  # option B M2.1: Consumer v2, effect Action :2 admitted
            from task_b_fixture import bump_consumer_v2
            bump_consumer_v2(admin,tenant,categories=request.param!='consumer-v2-undeclared');effect_version=2
            planner_service=api.authenticate(planner_token,world='real');source_service=api.authenticate(source_token,world='real')
        expires=(datetime.now(UTC)+timedelta(seconds=180)).isoformat()
        goal=planner_service.create_object(action_name='Goal.create',action_version=1,intent_id='local-goal',type_name='Goal',
            properties={'consumer_id':setup['consumer_id'],'state':'active','valid_until':expires})['object_id']
        step=planner_service.create_object(action_name='PlanStep.create',action_version=1,intent_id='local-step',type_name='PlanStep',properties={
            'consumer_id':setup['consumer_id'],'goal_id':goal,'control_id':setup['control_id'],'submitter_principals':[source.subject_principal_id],
            'action_name':'nexloop.service.request','state':'ready'})['object_id']
        run=source_service.issue_run_credential(action_resources=[f'eios:action:nexloop.service.request:{effect_version}']
            +(['eios:action:nexloop.service.request:1'] if getattr(request,'param',None) in ('consumer-v2-wide-run','consumer-v2-wide-unbound') else []))
        def bind():
            return planner_service.bind_effect_context(step_id=step,step_revision=1,goal_revision=1,consumer_revision=1,control_revision=1,
                run_id=run.run_id,run_token=run.token,executor_token=delivery_token)
        if getattr(request,'param',None)!='consumer-v2-wide-unbound':bind()  # unbound: the test binds (option B M2-a)
        submitter=api.authenticate_run(run.token,world='real',run_id=run.run_id)
        other = None
        if paired:
            second_step = planner_service.create_object(action_name='PlanStep.create',action_version=1,
                intent_id='second-step',type_name='PlanStep',properties={'consumer_id':setup['consumer_id'],
                'goal_id':goal,'control_id':setup['control_id'],'submitter_principals':[source.subject_principal_id],
                'action_name':'nexloop.service.request','state':'ready'})['object_id']
            second_run = source_service.issue_run_credential(action_resources=['eios:action:nexloop.service.request:1'])
            planner_service.bind_effect_context(step_id=second_step,step_revision=1,goal_revision=1,consumer_revision=1,
                control_revision=1,run_id=second_run.run_id,run_token=second_run.token,executor_token=delivery_token)
            other = api.authenticate_run(second_run.token,world='real',run_id=second_run.run_id)
        executor_service=worker.authenticate(delivery_token,world='real')
        credential=private(tmp_path,'local-executor-token',delivery_token)
        tls=tmp_path/'local-tls';tls.mkdir(mode=0o700);unused,key=files(tls)
        origin='https://127.0.0.1:'+str(free_port())
        provider=HttpEffectProvider(EffectProviderConfiguration(origin,credential_file=str(key),ca_file=str(tls/'host-cert.pem'),timeout=2))
        config=DeliveryServerConfiguration(origin,tls/'host-cert.pem',tls/'host-key.pem',key)
        root=tmp_path/'real-delivery';root.mkdir(mode=0o700)
        authority=DeliveryAuthorityPort(provider_backend,credential,provider.profile_digest)
        store=JsonExportStore(root)
        yield PrivateConfiguration(other=other,api=api,worker=worker,provider_backend=provider_backend,executor=executor_service,submitter=submitter,
            authority=authority,store=store,root=root,provider=provider,server_config=config,control=setup['control_id'],run=run,
            manifest=manifest,publication_paths=p,manifest_pg=f['f']['pg'],credential_file=credential,effect_version=effect_version,owner_token=f['owner_token'],bind=bind,source_principal=source.subject_principal_id,executor_principal=executor.subject_principal_id)
        store.close()


@contextmanager
def live_delivery(f):
    server=make_server(f['server_config'],f['authority'],f['store'])
    thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05});thread.start()
    try:yield server
    finally:server.shutdown();server.server_close();thread.join(5);assert not thread.is_alive()


def submit(f):return f['submitter'].submit_effect_intent(parameters={'message':'Actual governed private JSON delivery.\n真实本地产物'})


def test_actual_https_governed_post_fsync_readonly_get_and_original_claim_receipt(delivery_plan,admin):
    f=delivery_plan;accepted=submit(f);intent=accepted['intent_id']
    with live_delivery(f):
        result=EffectDispatcher(f['executor'],f['provider'],lease_seconds=30).run_once()
        assert result['status']=='fulfilled' and result['business_action_success'] is True
        assert result['governed_claim_finalized'] is True
        product=f['root']/(intent+'.export.json')
        assert json.loads(product.read_bytes())['document']['body'].startswith('Actual governed')
        digest=admin.execute('select provider_payload_digest from runtime.nexloop_effect_intents where intent_id=%s',(intent,)).fetchone()[0]
        before=_snapshot(f['root'])
        actual=f['provider'].query(intent_id=intent,payload_digest=digest)
        assert actual.state=='fulfilled' and _snapshot(f['root'])==before
        receipt=f['executor'].read_effect_receipt(intent_id=intent)
        assert receipt['business_action_success'] is True and receipt['governed_claim_finalized'] is True
    assert admin.execute('select budget_units,reserved_units from control.nexloop_effect_control_ledger where control_id=%s',(f['control'],)).fetchone()==(1,1)
    assert admin.execute('select count(*) from runtime.nexloop_effect_control_reservations where intent_id=%s',(intent,)).fetchone()==(1,)
    claim=admin.execute('select claim from runtime.nexloop_action_claims where intent_id=%s',(intent,)).fetchone()[0]
    assert claim['terminal_outcome']['status']=='succeeded' and claim['terminal_outcome']['outcome_id']==receipt['receipt_id']


def _fault_delivery_process(options,config,root,credential,profile,suffix,pipe):
    # Test-owned instrumentation pauses ONLY after actual fsync publication;
    # current production EIOS guard runs before this real file operation.
    with open_backend(**options) as backend:
        store=JsonExportStore(root)
        authority=DeliveryAuthorityPort(backend,credential,profile)
        original=store._immutable
        def publish(name,body):
            original(name,body)
            if name.endswith(suffix):
                pipe.send({'event':'product_window','suffix':suffix});pipe.recv()
        store._immutable=publish
        server=make_server(config,authority,store)
        pipe.send({'event':'listening'})
        try:server.serve_forever(poll_interval=.05)
        finally:server.server_close();store.close()


@contextmanager
def fault_delivery(f,tmp_path,suffix):
    import multiprocessing
    options=dict(database_url=make_conninfo(f['manifest_pg'],user='nexloop_action_worker'),artifact_root=tmp_path/'fault-artifacts',
        signing_key_file=f['publication_paths']['backend_signing'],signing_key_id='explicit-configuration')
    context=multiprocessing.get_context('spawn');parent,child=context.Pipe()
    process=context.Process(target=_fault_delivery_process,args=(options,f['server_config'],f['root'],f['credential_file'],f['provider'].profile_digest,suffix,child))
    process.start();child.close()
    try:
        assert parent.poll(10) and parent.recv()=={'event':'listening'}
        yield process,parent
    finally:
        if process.is_alive():process.kill()
        process.join(10);parent.close();assert not process.is_alive()


@contextmanager
def recovery_cli(f,tmp_path,mode="combined",*,store_identity=None,tasks=None):
    import subprocess,sys
    dsn=private(tmp_path,'delivery-cli-dsn',make_conninfo(f['manifest_pg'],user='nexloop_action_worker'))
    c=f['server_config']
    argv=[sys.executable,'-m','nexloop_eios.local_json_delivery','--origin',c.origin,'--mode',mode,
        '--database-url-file',str(dsn),'--signing-key-file',str(f['publication_paths']['backend_signing']),
        '--signing-key-id','explicit-configuration','--service-credential-file',str(f['credential_file']),
        '--artifact-root',str(tmp_path/'delivery-cli-artifacts'),'--delivery-root',str(f['root']),
        '--provider-ca-file',str(c.certificate_file),'--provider-credential-file',str(c.credential_file)]
    if tasks is not None:
        argv.extend(["--task-root",str(tasks.root),"--task-root-identity",tasks.root_identity,"--task-generation",tasks.scope.generation,"--task-tenant",tasks.scope.tenant,"--task-executor",tasks.scope.executor])
    if mode != "combined":
        info = f["root"].stat()
        argv.extend(["--store-identity",store_identity or f"{info.st_dev}:{info.st_ino}"])
    if mode != "keeper":
        argv.extend(["--certificate-file",str(c.certificate_file),"--tls-key-file",str(c.key_file)])
    process=subprocess.Popen(argv,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:yield process
    finally:
        process.terminate()
        stdout,stderr=process.communicate(timeout=20)
        if store_identity is None:
            assert process.returncode==0 and stdout==stderr==''
        else:
            assert process.returncode==1 and json.loads(stdout)["error"]=="local_delivery_unavailable" and not stderr


def test_keeper_refuses_other_private_store_before_recovery(delivery_plan,tmp_path):
    other = tmp_path / 'other-store'
    other.mkdir(mode=0o700)
    info = other.stat()
    with recovery_cli(delivery_plan,tmp_path,'keeper',store_identity=f'{info.st_dev}:{info.st_ino}') as process:
        assert process.wait(timeout=10) == 1
    assert not (delivery_plan['root'] / '.service-owner.lock').exists()


@pytest.mark.parametrize('mode',['combined','keeper'])
@pytest.mark.parametrize('suffix',['.manifest.json','.export.json'])
def test_actual_sigkill_reopen_recovers_original_intent_without_second_post_or_quota(delivery_plan,admin,tmp_path,suffix,mode):
    import signal
    from nexloop_eios.effect_provider import EffectProviderQueryUnavailable
    from concurrent.futures import ThreadPoolExecutor
    f=delivery_plan;intent=submit(f)['intent_id']
    cfg=f['provider'].configuration
    provider=HttpEffectProvider(EffectProviderConfiguration(cfg.origin,credential_file=cfg.credential_file,ca_file=cfg.ca_file,timeout=10))
    calls=[];real_dispatch=provider.dispatch
    def dispatch(**arguments):calls.append(arguments['intent_id']);return real_dispatch(**arguments)
    provider.dispatch=dispatch
    with fault_delivery(f,tmp_path,suffix) as (process,pipe),ThreadPoolExecutor(1) as pool:
        pending=pool.submit(EffectDispatcher(f['executor'],provider).run_once)
        assert pipe.poll(10) and pipe.recv()=={'event':'product_window','suffix':suffix}
        process.kill();process.join(5);assert process.exitcode==-signal.SIGKILL
        result=pending.result(timeout=10)
        assert result['business_action_success'] is False
    manifest=f['root']/(intent+'.manifest.json');product=f['root']/(intent+'.export.json')
    assert manifest.exists()
    old_revision=admin.execute('select action_claim_revision from runtime.nexloop_effect_attempts where intent_id=%s',(intent,)).fetchone()[0]
    expire_effect_leases(admin, intent)
    with recovery_cli(f,tmp_path,mode) as process:
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            assert process.poll() is None
            finalized=admin.execute('select governed_claim_finalized from runtime.nexloop_effect_intents where intent_id=%s',(intent,)).fetchone()[0]
            if finalized:break
            if suffix=='.export.json' and mode=='combined':
                # Existing real product: original Worker query-only reconciliation.
                EffectDispatcher(f['executor'],provider).run_once()
            time.sleep(.15)
        assert product.exists() and finalized is True
        receipt=f['executor'].read_effect_receipt(intent_id=intent)
        assert receipt['business_action_success'] is True and receipt['governed_claim_finalized'] is True
        digest=admin.execute('select provider_payload_digest from runtime.nexloop_effect_intents where intent_id=%s',(intent,)).fetchone()[0]
        before=_snapshot(f['root'])
        if mode=='combined':
            assert provider.query(intent_id=intent,payload_digest=digest).state=='fulfilled'
        else:
            contender = BoundedDeliveryRecovery(f['authority'], f['store'])
            with pytest.raises(DeliveryUnavailable):
                contender.start()
            assert contender.owner_fd is None
            # A receiver can listen while the independent keeper owns recovery.
            receiver_root = tmp_path / 'receiver'
            receiver_root.mkdir()
            with recovery_cli(f,receiver_root,'receiver') as receiver:
                deadline = time.monotonic() + 8
                while True:
                    assert receiver.poll() is None
                    try:
                        observed = provider.query(intent_id=intent,payload_digest=digest)
                        if observed.state == 'fulfilled': break
                    except EffectProviderQueryUnavailable:
                        pass
                    if time.monotonic() >= deadline: pytest.fail('receiver did not become ready')
                    time.sleep(.1)
        assert _snapshot(f['root'])==before
    assert calls==[intent]
    assert admin.execute('select count(*) from runtime.nexloop_effect_control_reservations where intent_id=%s',(intent,)).fetchone()==(1,)
    assert admin.execute('select budget_units,reserved_units from control.nexloop_effect_control_ledger where control_id=%s',(f['control'],)).fetchone()==(1,1)
    if suffix=='.manifest.json':
        revision=admin.execute('select action_claim_revision from runtime.nexloop_effect_attempts where intent_id=%s',(intent,)).fetchone()[0]
        assert revision>old_revision
        assert admin.execute('select count(*) from runtime.nexloop_local_delivery_recoveries where intent_id=%s',(intent,)).fetchone()==(1,)


# The window is written only when the whole server path (TLS, the guard's delivery proof, the store) answers inside one provider
# timeout: once the client gives up, the Dispatcher stops waiting and the authority refuses the late delivery, so no manifest
# exists (CI seq 193: no recovery candidate). So the dispatch uses the fixture's timeout, kept within the Dispatcher's rule (it refuses
# a provider whose timeout exceeds lease/3; it never lowers one), with a lease long enough for it.
WINDOW_LEASE_SECONDS=9


def manifest_window(f,monkeypatch,*,lease_seconds=WINDOW_LEASE_SECONDS):
    cfg=f['provider'].configuration
    f['provider']=HttpEffectProvider(EffectProviderConfiguration(cfg.origin,credential_file=cfg.credential_file,ca_file=cfg.ca_file,timeout=min(cfg.timeout,lease_seconds/3)))
    intent=submit(f)['intent_id'];original=f['store']._immutable
    def fault(name,body):
        original(name,body)
        if name.endswith('.manifest.json'):raise DeliveryUnavailable()
    monkeypatch.setattr(f['store'],'_immutable',fault)
    with live_delivery(f):
        result=EffectDispatcher(f['executor'],f['provider'],lease_seconds=lease_seconds).run_once()
    monkeypatch.setattr(f['store'],'_immutable',original)
    assert result['business_action_success'] is False
    candidates=f['store'].recovery_candidates(f['provider'].profile_digest)
    assert len(candidates)==1 and candidates[0]['intent_id']==intent
    return intent,candidates[0]


def await_original_action_expiry(admin,intent):
    # Until PG itself says the original Action lease expired: bounded by that lease's own remaining time plus a margin, not a fixed wait.
    remaining=admin.execute("select extract(epoch from (claim->>'lease_expires_at')::timestamptz-clock_timestamp()) from runtime.nexloop_action_claims where intent_id=%s",(intent,)).fetchone()[0]
    deadline=time.monotonic()+max(0,float(remaining))+10
    while time.monotonic()<deadline:
        expired=admin.execute("select (claim->>'lease_expires_at')::timestamptz<=clock_timestamp() from runtime.nexloop_action_claims where intent_id=%s",(intent,)).fetchone()[0]
        if expired:return
        time.sleep(.1)
    assert False,'fixture original Action lease did not expire'


def revoke_grant(f,admin,principal,target):
    from eios.authz import facts as F
    manifest=f['manifest'];facts=[];changed=False
    for row in manifest['authority_facts']:
        if row['kind']=='grants' and row['key']==[principal,target]:
            body={**row['payload'],'grants':[]};body.pop('snapshot_digest',None)
            row={**row,'payload':F.GrantFacts.model_validate_json(json.dumps(body)).model_dump(mode='json')};changed=True
        facts.append(row)
    assert changed
    body={**manifest,'manifest_id':str(uuid.uuid4()),'expected_revision':admin.execute('select authority_revision from control.nexloop_tenants where tenant_id=%s',(manifest['tenant_id'],)).fetchone()[0],
        'authority_facts':facts}
    p=f['publication_paths']
    apply_manifest(body,database_url_file=p['dsn'],signing_key_file=p['signing'],signing_key_id='explicit-configuration',service_secrets_file=p['secrets'])


def test_actual_active_original_claim_recovery_does_not_occupy_new_effect_lease(delivery_plan,admin,monkeypatch):
    f=delivery_plan;intent,manifest=manifest_window(f,monkeypatch,lease_seconds=30)
    before=admin.execute('select fence,lease_until,lease_credential,state from runtime.nexloop_effect_outbox where intent_id=%s',(intent,)).fetchone()
    claim=admin.execute("select (claim->>'lease_expires_at')::timestamptz>clock_timestamp() from runtime.nexloop_action_claims where intent_id=%s",(intent,)).fetchone()[0]
    assert claim is True
    assert BoundedDeliveryRecovery(f['authority'], f['store'], include_products=True).run_once() == 0
    assert admin.execute('select fence,lease_until,lease_credential,state from runtime.nexloop_effect_outbox where intent_id=%s',(intent,)).fetchone()==before
    assert admin.execute('select count(*) from runtime.nexloop_local_delivery_recoveries where intent_id=%s',(intent,)).fetchone()==(0,)
    assert not (f['root']/(intent+'.export.json')).exists()


@pytest.mark.parametrize('revocation',['source_send','executor_send','source_run_expired','intent_mismatch'])
def test_actual_recovery_current_authority_revocation_denies_real_new_claim_and_file(delivery_plan,admin,monkeypatch,revocation):
    f=delivery_plan
    # timeout / lease rule is enforced by Dispatcher, not relaxed in tests (manifest_window).
    intent,manifest=manifest_window(f,monkeypatch)
    await_original_action_expiry(admin,intent)
    before=admin.execute('select claim from runtime.nexloop_action_claims where intent_id=%s',(intent,)).fetchone()[0]
    if revocation=='source_run_expired':
        # Disposable technical authentication fault, never a business object write.
        admin.execute("update authz.nexloop_run_credentials set expires_at=clock_timestamp()-interval '1 second' where run_id=%s",(f['run'].run_id,))
    elif revocation=='intent_mismatch':
        path = f['root'] / (intent + '.manifest.json')
        path.rename(f['root'] / (str(uuid.uuid4()) + '.manifest.json'))
    else:
        principal=f['source_principal'] if revocation=='source_send' else f['executor_principal']
        revoke_grant(f,admin,principal,'eios:action:nexloop.service.request:1')
    assert BoundedDeliveryRecovery(f['authority'], f['store'], include_products=True).run_once() == 0
    assert not (f['root']/(intent+'.export.json')).exists()
    assert admin.execute('select claim from runtime.nexloop_action_claims where intent_id=%s',(intent,)).fetchone()[0]==before
    assert admin.execute('select count(*) from runtime.nexloop_local_delivery_recoveries where intent_id=%s',(intent,)).fetchone()==(0,)
    assert admin.execute('select governed_claim_finalized from runtime.nexloop_effect_intents where intent_id=%s',(intent,)).fetchone()==(False,)
    assert admin.execute('select budget_units,reserved_units from control.nexloop_effect_control_ledger where control_id=%s',(f['control'],)).fetchone()==(1,1)


def test_actual_expired_effect_lease_post_does_not_materialize_any_manifest(delivery_plan,admin):
    from nexloop_eios.effect_provider import EffectProviderUnknown
    f=delivery_plan;intent=submit(f)['intent_id'];job=f['executor'].claim_effect()
    admitted=f['executor'].prepare_effect_dispatch(intent_id=intent,fence=job['fence'],provider_profile_digest=f['provider'].profile_digest)
    await_original_action_expiry(admin,intent)
    with live_delivery(f),pytest.raises(EffectProviderUnknown):
        f['provider'].dispatch(intent_id=intent,payload_digest=admitted['provider_payload_digest'],parameters=admitted['parameters'])
    assert not (f['root']/(intent+'.manifest.json')).exists()
    assert not (f['root']/(intent+'.export.json')).exists()
    assert admin.execute('select governed_claim_finalized from runtime.nexloop_effect_intents where intent_id=%s',(intent,)).fetchone()==(False,)


def test_actual_same_signed_guard_tail_expiry_does_not_claim_business_success(delivery_plan,admin,monkeypatch):
    from nexloop_eios.local_json_delivery import PROTOCOL
    from nexloop_eios.postgres_artifacts import canonical_payload
    import hmac
    f=delivery_plan;intent=submit(f)['intent_id'];authority=f['authority']
    original_envelope=authority._envelope
    def short_proof(port,verb,target,intent_id,**args):
        text,signature,payload=original_envelope(port,verb,target,intent_id,**args)
        if verb=='deliver':
            proof=json.loads(text);proof['expires_at']=(datetime.now(UTC)+timedelta(seconds=.5)).isoformat()
            text=canonical_payload(proof);signature=hmac.new(port.signer.material,(PROTOCOL+':'+text).encode(),'sha256').hexdigest()
        return text,signature,payload
    monkeypatch.setattr(authority,'_envelope',short_proof)
    original_immutable=f['store']._immutable
    def delayed(name,body):
        original_immutable(name,body)
        if name.endswith('.export.json'):time.sleep(.65)
    monkeypatch.setattr(f['store'],'_immutable',delayed)
    with live_delivery(f):
        result=EffectDispatcher(f['executor'],f['provider'],lease_seconds=30).run_once()
    assert result['business_action_success'] is False
    assert (f['root']/(intent+'.export.json')).exists()  # Real effect, not erased to pretend no send.
    assert admin.execute('select governed_claim_finalized from runtime.nexloop_effect_intents where intent_id=%s',(intent,)).fetchone()==(False,)
    assert admin.execute('select claim from runtime.nexloop_action_claims where intent_id=%s',(intent,)).fetchone()[0]['state']=='active'


def test_actual_recovery_reserve_tail_expiry_rolls_back_claim_attempt_and_marker(delivery_plan,admin,monkeypatch):
    from nexloop_eios.local_json_delivery import PROTOCOL
    from nexloop_eios.postgres_artifacts import canonical_payload
    import hmac
    f=delivery_plan
    intent,manifest=manifest_window(f,monkeypatch)
    await_original_action_expiry(admin,intent)
    claim_before=admin.execute('select claim from runtime.nexloop_action_claims where intent_id=%s',(intent,)).fetchone()[0]
    attempt_before=admin.execute('select attempt_revision,effect_fence,action_claim_revision,action_fencing_token from runtime.nexloop_effect_attempts where intent_id=%s',(intent,)).fetchone()
    original=f['authority']._envelope
    def short(port,verb,target,intent_id,**parameters):
        text,sig,payload=original(port,verb,target,intent_id,**parameters)
        if verb=='recover_reserve':
            c=json.loads(text);c['expires_at']=(datetime.now(UTC)+timedelta(seconds=.5)).isoformat()
            text=canonical_payload(c);sig=hmac.new(port.signer.material,(PROTOCOL+':'+text).encode(),'sha256').hexdigest()
        return text,sig,payload
    monkeypatch.setattr(f['authority'],'_envelope',short)
    # Owned disposable technical fault only; delays AFTER genuine reserve and
    # attempt update, before 0051's final currentproof/expiry check.
    admin.execute("create function public.delivery_reserve_delay() returns trigger language plpgsql as $$begin perform pg_sleep(.65);return new;end$$")
    admin.execute('create trigger delivery_reserve_delay after insert on runtime.nexloop_local_delivery_recoveries for each row execute function public.delivery_reserve_delay()')
    try:assert f['authority'].recover_one(f['store'],manifest) is False
    finally:
        admin.execute('drop trigger delivery_reserve_delay on runtime.nexloop_local_delivery_recoveries')
        admin.execute('drop function public.delivery_reserve_delay()')
    assert admin.execute('select claim from runtime.nexloop_action_claims where intent_id=%s',(intent,)).fetchone()[0]==claim_before
    assert admin.execute('select attempt_revision,effect_fence,action_claim_revision,action_fencing_token from runtime.nexloop_effect_attempts where intent_id=%s',(intent,)).fetchone()==attempt_before
    assert admin.execute('select count(*) from runtime.nexloop_local_delivery_recoveries where intent_id=%s',(intent,)).fetchone()==(0,)
    assert not (f['root']/(intent+'.export.json')).exists()


def _recovery_after_reserve_process(options,root,credential,profile,pipe):
    with open_backend(**options) as backend:
        store=JsonExportStore(root);authority=DeliveryAuthorityPort(backend,credential,profile)
        actual=store.deliver
        def pause(*arguments,**keywords):
            # recover_reserve committed, recover_deliver real guard admitted,
            # but no new filesystem effect yet. No false authorization callback.
            pipe.send({'event':'reserve_committed_before_product'});pipe.recv()
            return actual(*arguments,**keywords)
        store.deliver=pause
        loop=BoundedDeliveryRecovery(authority,store);loop.start()
        try:
            while True:time.sleep(.1)
        finally:loop.close();store.close()


def test_actual_sigkill_after_recovery_reserve_commit_same_intent_recovers_no_new_quota(delivery_plan,admin,tmp_path,monkeypatch):
    import multiprocessing,signal
    f=delivery_plan
    intent,manifest=manifest_window(f,monkeypatch)
    await_original_action_expiry(admin,intent)
    before=admin.execute('select action_claim_revision from runtime.nexloop_effect_attempts where intent_id=%s',(intent,)).fetchone()[0]
    options=dict(database_url=make_conninfo(f['manifest_pg'],user='nexloop_action_worker'),artifact_root=tmp_path/'reserve-kill-artifacts',
        signing_key_file=f['publication_paths']['backend_signing'],signing_key_id='explicit-configuration')
    context=multiprocessing.get_context('spawn');parent,child=context.Pipe()
    process=context.Process(target=_recovery_after_reserve_process,args=(options,f['root'],f['credential_file'],f['provider'].profile_digest,child))
    process.start();child.close()
    try:
        assert parent.poll(10) and parent.recv()=={'event':'reserve_committed_before_product'}
        committed=admin.execute('select action_claim_revision from runtime.nexloop_effect_attempts where intent_id=%s',(intent,)).fetchone()[0]
        assert committed>before
        assert admin.execute('select count(*) from runtime.nexloop_local_delivery_recoveries where intent_id=%s',(intent,)).fetchone()==(1,)
        assert not (f['root']/(intent+'.export.json')).exists()
        process.kill();process.join(5);assert process.exitcode==-signal.SIGKILL
    finally:
        if process.is_alive():process.kill();process.join(5)
        parent.close()
    # Respect the original committed 30-second Action lease; no test mutates it
    # or borrows an expired permit to speed up this recovery evidence.
    with recovery_cli(f,tmp_path) as reopened:
        deadline=time.monotonic()+38
        finalized=False
        while time.monotonic()<deadline:
            assert reopened.poll() is None
            finalized=admin.execute('select governed_claim_finalized from runtime.nexloop_effect_intents where intent_id=%s',(intent,)).fetchone()[0]
            if finalized:break
            time.sleep(.2)
        assert finalized is True and (f['root']/(intent+'.export.json')).exists()
        assert f['executor'].read_effect_receipt(intent_id=intent)['business_action_success'] is True
    assert admin.execute('select action_claim_revision from runtime.nexloop_effect_attempts where intent_id=%s',(intent,)).fetchone()[0]>committed
    assert admin.execute('select count(*) from runtime.nexloop_effect_control_reservations where intent_id=%s',(intent,)).fetchone()==(1,)
    assert admin.execute('select count(*) from runtime.nexloop_effect_attempts where intent_id=%s',(intent,)).fetchone()==(1,)
    assert admin.execute('select budget_units,reserved_units from control.nexloop_effect_control_ledger where control_id=%s',(f['control'],)).fetchone()==(1,1)


@pytest.mark.parametrize('delivery_plan',['paired-task'],indirect=True)
def test_task_keeper_lost_reply_query_original_only(delivery_plan,admin,tmp_path):
    import fcntl
    import os
    from http.client import HTTPSConnection
    import ssl
    from urllib.parse import urlsplit
    from nexloop_eios.delivery_tasks import DeliveryTasks
    from nexloop_eios.postgres_artifacts import canonical_payload
    f = delivery_plan
    intent = submit(f)['intent_id']
    other = f['other'].submit_effect_intent(parameters={'message':'second'})['intent_id']
    assert other != intent
    root = tmp_path / 'delegations'
    root.mkdir(mode=0o700)
    cfg = f['server_config']
    tasks = DeliveryTasks(root, tenant=f['manifest']['tenant_id'], executor=f['executor_principal'],
                          generation='test-generation',profile=f['provider'].profile_digest,
                          root_identity=f'{root.stat().st_dev}:{root.stat().st_ino}')
    params = {'message':'Actual governed private JSON delivery.\n真实本地产物'}
    digest = hashlib.sha256(canonical_payload(params).encode()).hexdigest()
    job = f['executor'].claim_effect(lease_seconds=9)
    assert job['intent_id']==intent
    token, admitted = tasks.issue(f['executor'],job,expires=int(time.time())+90)
    assert admitted['parameters'] == params and admitted['provider_payload_digest'] == digest
    second_job = f['executor'].claim_effect(lease_seconds=9)
    assert second_job['intent_id'] == other
    tasks.issue(f['executor'],second_job,expires=int(time.time())+90)
    port = urlsplit(cfg.origin).port
    tls = ssl.create_default_context(cafile=str(cfg.certificate_file))
    def request(method,path,target=None,*,drop=False):
        connection = HTTPSConnection('127.0.0.1',port,context=tls,timeout=3)
        try:
            headers = {'Authorization':'Bearer '+token}
            body = None
            if target:
                headers.update({'Content-Type':'application/json','Idempotency-Key':target})
                body = canonical_payload({'intent_id':target,'payload_digest':digest,'parameters':params}).encode()
            connection.request(method,path,body=body,headers=headers)
            if not drop:
                response = connection.getresponse()
                return response.status,json.loads(response.read())
        finally:
            connection.close()
    with recovery_cli(f,tmp_path,'task-keeper',tasks=tasks) as process:
        deadline = time.monotonic()+10
        while True:
            try:
                assert request('GET','/v1/health')[0] == 503
                break
            except ConnectionRefusedError:
                assert process.poll() is None and time.monotonic()<deadline
                time.sleep(.05)
        assert request('POST','/v1/effects',other)[0]==503
        assert request('GET','/v1/effects/'+other)[0]==503
        request('POST','/v1/effects',intent,drop=True)
        deadline = time.monotonic()+20
        while not (f['root']/(intent+'.export.json')).is_file():
            assert time.monotonic()<deadline
            time.sleep(.05)
        # Product rename precedes POST authorization release. Observe that release
        # before issuing the single GET; this fixture owns the delegation directory.
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        try:
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    assert time.monotonic() < deadline, 'POST authorization still active'
                    time.sleep(.01)
        finally:
            os.close(fd)
        status, receipt = request('GET','/v1/effects/'+intent)
        if status != 200:
            category = 'unavailable' if receipt.get('error') == 'local_delivery_unavailable' else 'unknown'
            pytest.fail(f'original query after product: HTTP {status}, category={category}')
        assert receipt['state']=='fulfilled'
        while not admin.execute('select governed_claim_finalized from runtime.nexloop_effect_intents where intent_id=%s',(intent,)).fetchone()[0]:
            assert time.monotonic()<deadline
            time.sleep(.2)
        assert f['executor'].read_effect_receipt(intent_id=intent)['business_action_success'] is True
        assert list(f['root'].glob('*.export.json'))==[f['root']/(intent+'.export.json')]
        assert admin.execute('select count(*) from runtime.nexloop_effect_control_reservations where intent_id=%s',(intent,)).fetchone()==(1,)


@pytest.mark.parametrize('cut',['normal','lost_response','before_manifest','handoff_closed'])
def test_dedicated_consumer_processes(delivery_plan,admin,tmp_path,monkeypatch,cut):
    from pathlib import Path
    import socket
    import subprocess
    import sys
    from nexloop_eios.delivery_tasks import DeliveryTasks

    f = delivery_plan
    cfg = f['server_config']
    intent = submit(f)['intent_id']
    root = tmp_path/'issued'
    root.mkdir(mode=0o700)
    profile = f['provider'].profile_digest
    tasks = DeliveryTasks(root,tenant=f['manifest']['tenant_id'],executor=f['executor_principal'],
                          profile=profile,generation='dedicated',root_identity=f'{root.stat().st_dev}:{root.stat().st_ino}')
    authority = DeliveryAuthorityPort(f['provider_backend'],f['credential_file'],profile,
                                      task_identity=(tasks.scope.tenant,tasks.scope.executor))
    server = make_server(cfg,authority,f['store'],tasks=tasks)
    requests = []
    handler = server.RequestHandlerClass
    respond = handler._respond
    def observe(self,status,value):
        requests.append((self.command,self.path))
        if self.command=='POST' and cut=='lost_response' and status==200:
            self.close_connection = True
            return
        respond(self,status,value)
    monkeypatch.setattr(handler,'_respond',observe)
    if cut=='before_manifest':
        def interrupted(*args):
            raise DeliveryUnavailable()
        monkeypatch.setattr(f['store'],'deliver',interrupted)
    thread = threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05})
    thread.start()
    dsn = private(tmp_path,'issuer-dsn',make_conninfo(f['manifest_pg'],user='nexloop_action_worker'))
    args = [sys.executable,'-m','nexloop_eios.task_consumer']
    issuer = ['issue','--profile',profile,'--task-root',str(root),'--task-root-identity',tasks.root_identity,
              '--executor',tasks.scope.executor,'--tenant',tasks.scope.tenant,'--generation',tasks.scope.generation,
              '--database-url-file',str(dsn),'--signing-key-id','explicit-configuration',
              '--signing-key-file',str(f['publication_paths']['backend_signing']),'--service-credential-file',str(f['credential_file']),
              '--artifact-root',str(tmp_path/'issuer-artifacts')]
    source_root = Path(__file__).resolve().parents[1] / 'packages' / 'eios-core' / 'src'
    env = {'PYTHONPATH':str(source_root),'PYTHONDONTWRITEBYTECODE':'1'}
    def start(mode,channel):
        return subprocess.Popen(args+mode+['--channel-fd',str(channel.fileno())],env=env,
                                pass_fds=(channel.fileno(),),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    try:
        sender, recipient = socket.socketpair()
        with sender, recipient:
            if cut=='handoff_closed':
                # Keep the peer connected through admission, but prevent handoff.
                sender.setblocking(False)
                with pytest.raises(BlockingIOError):
                    while True:
                        sender.send(b'x' * 8192)
                sender.setblocking(True)
            else:
                consumer = start(['receive','--profile',profile,'--origin',cfg.origin,'--ca-file',str(cfg.certificate_file)],recipient)
                recipient.close()
            broker = start(issuer,sender)
            sender.close()
            out,err = broker.communicate(timeout=20)
            assert not err and out.strip()==('pending' if cut=='handoff_closed' else 'queued_for_receiver')
            if cut!='handoff_closed':
                out,err = consumer.communicate(timeout=20)
                assert not err and out.strip()==('observed_fulfilled' if cut in ('normal','lost_response') else 'pending')
        expected = [] if cut=='handoff_closed' else [('POST','/v1/effects')]
        if cut in ('before_manifest','lost_response'):
            expected.append(('GET','/v1/effects/'+intent))
        assert requests == expected
        assert bool(list(root.glob('*.sent'))) == (cut!='handoff_closed')
        assert len(list(root.glob('*.task')))==1
        registered = (root/(intent+'.task')).stat()
        await_original_action_expiry(admin,intent)
        # The outbox lease starts later in the claim transaction. Recovery needs both leases free.
        deadline = time.monotonic() + 10
        while admin.execute('select lease_until > clock_timestamp() from runtime.nexloop_effect_outbox where intent_id=%s',
                            (intent,)).fetchone()[0]:
            assert time.monotonic() < deadline, 'fixture original outbox lease did not expire'
            time.sleep(.05)
        recovery = BoundedDeliveryRecovery(authority,f['store'],include_products=True)
        assert recovery.run_once()==int(cut in ('normal','lost_response'))
        finalized, = admin.execute('select governed_claim_finalized from runtime.nexloop_effect_intents where intent_id=%s',(intent,)).fetchone()
        assert finalized == (cut in ('normal','lost_response'))
        assert (f['root']/(intent+'.manifest.json')).exists()==finalized
        if not finalized:
            sender,recipient = socket.socketpair()
            with sender,recipient:
                broker = start(issuer,sender)
                sender.close()
                out,err = broker.communicate(timeout=20)
                assert not err and out.strip() in ('idle','pending')
                assert recipient.recv(1)==b''
            assert (root/(intent+'.task')).stat().st_mtime_ns == registered.st_mtime_ns
            assert not list(f['root'].glob('*.export.json'))
            assert requests == expected
            assert admin.execute('select governed_claim_finalized from runtime.nexloop_effect_intents where intent_id=%s',(intent,)).fetchone()==(False,)
        assert admin.execute('select count(*) from runtime.nexloop_effect_control_reservations where intent_id=%s',(intent,)).fetchone()==(1,)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def test_whole_launcher_restart_before_manifest(delivery_plan,admin,tmp_path,monkeypatch,record_property):
    import subprocess
    import sys
    from pathlib import Path
    from nexloop_eios.delivery_tasks import DeliveryTasks

    f = delivery_plan
    intent = submit(f)['intent_id']
    root = tmp_path/'registration'
    root.mkdir(mode=0o700)
    def identity(directory):
        info = directory.stat()
        return f'{info.st_dev}:{info.st_ino}'
    tasks = DeliveryTasks(root,tenant=f['manifest']['tenant_id'],executor=f['executor_principal'],
                          profile=f['provider'].profile_digest,generation='restart',root_identity=identity(root))
    authority = DeliveryAuthorityPort(f['provider_backend'],f['credential_file'],tasks.scope.profile,
                                      task_identity=(tasks.scope.tenant,tasks.scope.executor))
    cfg = f['server_config']
    server = make_server(cfg,authority,f['store'],tasks=tasks)
    requests = []
    handler = server.RequestHandlerClass
    respond = handler._respond
    def counted(self,status,value):
        requests.append((self.command,self.path))
        respond(self,status,value)
    def interrupt(*args):
        raise DeliveryUnavailable()
    monkeypatch.setattr(handler,'_respond',counted)
    monkeypatch.setattr(f['store'],'deliver',interrupt)
    thread = threading.Thread(target=server.serve_forever,kwargs={'poll_interval':.05})
    thread.start()
    try:
        dsn = private(tmp_path,'issuer-dsn',make_conninfo(f['manifest_pg'],user='nexloop_action_worker'))
        config = private(tmp_path,'config',json.dumps({
            'tenant':tasks.scope.tenant,'executor':tasks.scope.executor,'profile':tasks.scope.profile,
            'generation':tasks.scope.generation,'task-root':str(root),'task-root-identity':identity(root),
            'database-url-file':str(dsn),'artifact-root':str(tmp_path/'artifacts'),
            'signing-key-id':'explicit-configuration','signing-key-file':str(f['publication_paths']['backend_signing']),
            'service-credential-file':str(f['credential_file']),'origin':cfg.origin,'ca-file':str(cfg.certificate_file)}))
        tests = Path(__file__).resolve().parent
        pids = set()
        for turn in (1,2):
            if turn == 2:
                await_original_action_expiry(admin,intent)
                # The second launcher must be eligible to claim the original outbox row.
                deadline = time.monotonic() + 10
                while admin.execute('select lease_until > clock_timestamp() from runtime.nexloop_effect_outbox where intent_id=%s',
                                    (intent,)).fetchone()[0]:
                    assert time.monotonic() < deadline, 'original outbox lease did not expire'
                    time.sleep(.05)
                assert BoundedDeliveryRecovery(authority,f['store'],include_products=True).run_once()==0
            log = tmp_path/f'round-{turn}'
            before = len(requests)
            launch = subprocess.run([sys.executable,str(tests/'support/task_restart_observer.py'),str(log),
                                     '--run-once','--config',str(config)],capture_output=True,text=True,timeout=75,
                                    env={'PYTHONPATH':str(tests.parent/'packages/eios-core/src'),'PYTHONDONTWRITEBYTECODE':'1'})
            assert (launch.returncode,launch.stdout,launch.stderr)==(1,'pending\n','')
            rows = [json.loads(line) for line in log.read_text().splitlines()]
            exits = [r for r in rows if r['event']=='child_exit']
            assert [r['mode'] for r in exits]==['receive','issue']
            assert all(type(r['code']) is int for r in exits)
            parent, = [r for r in rows if r['event']=='launcher_exit']
            current = {parent['pid'],*(r['child_pid'] for r in exits)}
            assert len(current)==3 and pids.isdisjoint(current)
            pids.update(current)
            claim, = [r for r in rows if r['event']=='claim']
            assert (claim['intent'],claim['stage'])==(intent,'fresh' if turn==1 else 'reconcile')
            issues = [r['intent'] for r in rows if r['event']=='issued']
            assert issues == ([intent] if turn==1 else [])
            reads = [r['length'] for r in rows if r['event']=='recv']
            assert reads and reads[-1]==0 and (sum(reads)>0)==(turn==1)
            delta = requests[before:]
            assert delta == ([('POST','/v1/effects'),('GET','/v1/effects/'+intent)] if turn==1 else [])
            assert (root/(intent+'.sent')).is_file() and (root/(intent+'.task')).is_file()
            assert not (f['root']/(intent+'.manifest.json')).exists() and not list(f['root'].glob('*.export.json'))
            assert admin.execute('select governed_claim_finalized from runtime.nexloop_effect_intents where intent_id=%s',(intent,)).fetchone()==(False,)
            assert admin.execute('select count(*) from runtime.nexloop_effect_control_reservations where intent_id=%s',(intent,)).fetchone()==(1,)
            assert admin.execute('select reserved_units from control.nexloop_effect_control_ledger where control_id=%s',(f['control'],)).fetchone()==(1,)
            record_property(f'round_{turn}',json.dumps(dict(launcher=parent,children=exits,claim=claim['stage'],
                            issued=len(issues),bytes=sum(reads),post=sum(m=='POST' for m,_ in delta),
                            get=sum(m=='GET' for m,_ in delta),reserved_units=1,finalized=False,products=0)))
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
