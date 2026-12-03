"""ADR-048 batch 2: the synthetic lane queue on real PostgreSQL with the real message bridge (message_runtime_fixture).

The lane is derived in SQL at Run registration from the Run's bound rows (here: the message route's effect context), never from a
caller value; a missing persona falls back to the real lane. Check mode records a disagreement, enforce mode refuses it; a task in
the synthetic queue must run deterministic-test (enqueue, and again at lease); leasing the synthetic queue needs an active claimant
row written only through the configurator's definer functions."""
import copy
import uuid
from contextlib import contextmanager
from pathlib import Path

import psycopg
import pytest
from eios.authz.operations import Operation
from eios.authz.resources import ResourceType
from psycopg.conninfo import make_conninfo

from local_message_assembly_fixture import assembled_message, business_plan, configured  # noqa: F401
from role_run_fixture import role_runtime_plan  # noqa: F401
from runtime_effect_fixture import runtime_effect_plan  # noqa: F401
from test_context_artifacts import context_message  # noqa: F401
from test_context_v6_pg import v6  # noqa: F401
from test_plan_role_launcher_pg import role_planning, role_settings, within_ceiling  # noqa: F401
from nexloop_eios.context_runtime_bridge import ContextConversationRuntimeBridge
from nexloop_eios.message_relay import MessageRelay, MessageRelayUnavailable
from nexloop_eios.role_activation import activate_role_plan
from nexloop_eios.role_policies import issue_role_run
from message_runtime_fixture import message_plan  # noqa: F401
from runtime_effect_fixture import seed_multi_uuid, QUEUE
from nexloop_eios.effect_contexts import EFFECT
from system_catalog_fixture import publish_system_catalog
from nexloop_eios.conversation_runtime_bridge import ConversationRuntimeBridge, ROUTE
from nexloop_eios.lane_queue import lane_queue_hint
from nexloop_eios.contact_restrictions import load_reply_policy

SYNTHETIC = 'NexLoop.queue.synthetic'
CONFIGURATION = Path(__file__).resolve().parents[1] / 'deploy/configuration'


def configurator(f):
    return psycopg.connect(make_conninfo(f['pg'], user='nexloop_configurator'), autocommit=True)


def set_persona(admin, f, persona):
    admin.execute("""insert into control.nexloop_consumer_personas(tenant_id,world,consumer_id,persona,revision,updated_by)
        values(%s,'real',%s,%s,1,'test') on conflict(tenant_id,world,consumer_id) do update set persona=excluded.persona,revision=control.nexloop_consumer_personas.revision+1""",
                  (f['tenant'], f['consumer'], persona))


@pytest.fixture(autouse=True)
def _configurator_login(admin):
    admin.execute('alter role nexloop_configurator login')


def set_mode(f, mode):
    with configurator(f) as db:
        return db.execute('select control.nexloop_lane_queue_mode_set(%s,%s,%s)', (f['tenant'], 'real', mode)).fetchone()[0]


def lane_owner(admin, f):
    """A route service that may also accept on the synthetic queue (the stage message_relay holds both, ADR-048)."""
    publish_system_catalog(admin, f['tenant'], (), (SYNTHETIC,))
    targets = [('eios:action:' + n + ':1', ResourceType.ACTION, Operation.EXECUTE) for n in (QUEUE, SYNTHETIC, ROUTE)]
    token = seed_multi_uuid(admin, f['tenant'], targets, suffix='-lane-owner')
    reissue_run(f)
    return f['api'].authenticate(token, world='real')


def reissue_run(f):
    """Seeding a principal advances the authority epoch; the fixture's Run is re-issued and re-bound after it, as stage would."""
    api = f['api']
    source = api.authenticate(f['source_token'], world='real')
    run = source.issue_run_credential(action_resources=['eios:action:' + EFFECT + ':1'])
    api.authenticate(f['planner_token'], world='real').bind_effect_context(
        step_id=f['step'], step_revision=1, goal_revision=1, consumer_revision=1, control_revision=1, run_id=run.run_id,
        run_token=run.token, executor_token=f['executor_token'])
    command = dict(f['command'], run_id=run.run_id, credential_ref='run_credential:' + run.run_id, not_after=run.expires_at.isoformat())
    f['run'] = run
    f['command'] = command
    f['owner'] = api.authenticate(f['owner_token'], world='real')
    f['bridge'] = ConversationRuntimeBridge(f['owner'])
    f['worker'] = f['worker']._backend.authenticate(f['worker_token'], world='real')


def lane_worker(admin, f, suffix):
    targets = [('eios:action:' + n + ':1', ResourceType.ACTION, Operation.EXECUTE) for n in (QUEUE, SYNTHETIC)]
    token = seed_multi_uuid(admin, f['tenant'], targets, suffix=suffix)
    return token


def enrollment(admin, f):
    return admin.execute("""select queue,lane,mode,mismatch,runtime_profile,persona_revision from runtime.nexloop_lane_enrollments
        where tenant_id=%s""", (f['tenant'],)).fetchall()


def counts(admin, f):
    return tuple(admin.execute(f'select count(*) from {t} where tenant_id=%s', (f['tenant'],)).fetchone()[0]
                 for t in ('runtime.jobs', 'runtime.nexloop_inbox', 'runtime.nexloop_lane_enrollments'))


def refused(text, call, *args):
    """The service maps database errors to a generic error; the SQL refusal it maps is the one this test means."""
    with pytest.raises(Exception) as caught:
        call(*args)
    error, seen = caught.value, []
    while error is not None:
        diag = getattr(error, 'diag', None)
        seen.append(diag.message_primary if diag is not None else str(error))
        error = error.__cause__ or error.__context__
    assert any(text in (m or '') for m in seen), seen


def bind_and_accept(f, owner, queue, command=None):
    command = command or f['command']
    bridge = f['bridge'] if owner is f['owner'] else ConversationRuntimeBridge(owner)
    bridge.bind_message(message_id=f['message']['id'], run_token=f['run'].token, command=command, queue=queue)
    return owner.accept_runtime_event(queue=queue, source_id='webchat', event_id=command['trigger_event_id'], run_token=f['run'].token,
                                      command=command, input=f['message']['body'])


def test_check_mode_without_persona_records_the_real_lane(message_plan, admin):
    f = message_plan
    bind_and_accept(f, f['owner'], 'operations')
    assert enrollment(admin, f) == [('operations', 'operations', 'check', False, 'deterministic-test', None)]


def test_check_mode_records_a_synthetic_consumer_in_operations_as_a_mismatch(message_plan, admin):
    f = message_plan
    set_persona(admin, f, 'simulated_agent')
    bind_and_accept(f, f['owner'], 'operations')
    assert enrollment(admin, f) == [('operations', 'synthetic', 'check', True, 'deterministic-test', 1)]
    # Check mode advises the current behaviour; enforce advises the lane.
    assert lane_queue_hint(f['owner'], f['consumer']) == 'operations'
    set_mode(f, 'enforce')
    assert lane_queue_hint(f['owner'], f['consumer']) == 'synthetic'


def test_enforce_refuses_the_real_queue_for_a_synthetic_consumer_and_writes_nothing(message_plan, admin):
    f = message_plan
    set_persona(admin, f, 'synthetic')
    set_mode(f, 'enforce')
    f['bridge'].bind_message(message_id=f['message']['id'], run_token=f['run'].token, command=f['command'], queue='operations')
    before = counts(admin, f)
    refused('lane queue mismatch', lambda: f['owner'].accept_runtime_event(
        queue='operations', source_id='webchat', event_id=f['command']['trigger_event_id'], run_token=f['run'].token,
        command=f['command'], input=f['message']['body']))
    assert counts(admin, f) == before


def test_enforce_refuses_the_synthetic_queue_for_a_real_consumer(message_plan, admin):
    f = message_plan
    owner = lane_owner(admin, f)
    set_persona(admin, f, 'real')
    set_mode(f, 'enforce')
    before = counts(admin, f)
    refused('lane queue mismatch', bind_and_accept, f, owner, 'synthetic')
    assert counts(admin, f)[1:] == before[1:]


@pytest.mark.parametrize('mode', ['check', 'enforce'])
def test_the_synthetic_queue_refuses_a_run_that_is_not_deterministic_test(message_plan, admin, mode):
    f = message_plan
    owner = lane_owner(admin, f)
    set_persona(admin, f, 'simulated_agent')
    set_mode(f, mode)
    command = copy.deepcopy(f['command'])
    command['runtime_profile'] = 'deepseek-flash'
    before = counts(admin, f)
    refused('synthetic lane requires deterministic-test', bind_and_accept, f, owner, 'synthetic', command)
    assert counts(admin, f)[1:] == before[1:]


def test_the_synthetic_lane_end_to_end_with_its_one_claimant(message_plan, admin):
    f = message_plan
    owner = lane_owner(admin, f)
    set_persona(admin, f, 'simulated_agent')
    set_mode(f, 'enforce')
    accepted = bind_and_accept(f, owner, 'synthetic')
    assert enrollment(admin, f) == [('synthetic', 'synthetic', 'enforce', False, 'deterministic-test', 1)]
    claimant_token = lane_worker(admin, f, '-synthetic-worker')
    other_token = lane_worker(admin, f, '-other-worker')
    backend = f['worker']._backend
    claimant = backend.authenticate(claimant_token, world='real')
    other = backend.authenticate(other_token, world='real')
    # Holding the Action is not enough: no claimant row yet.
    for service in (claimant, other):
        refused('queue claimant denied', lambda service=service: service.claim_task(queue='synthetic', lease_seconds=30))
    principal = claimant._session.authentication.subject_principal_id
    with configurator(f) as db:
        db.execute('select control.nexloop_queue_claimant_register(%s,%s,%s,%s)', (f['tenant'], 'real', 'synthetic', principal))
        assert [r[0] for r in db.execute('select principal_id from control.nexloop_queue_claimants_active(%s,%s,%s)', (f['tenant'], 'real', 'synthetic'))] == [principal]
    refused('queue claimant denied', lambda: other.claim_task(queue='synthetic', lease_seconds=30))
    claimant = backend.authenticate(claimant_token, world='real')
    job = claimant.claim_task(queue='synthetic', lease_seconds=30)
    assert job['task_id'] == accepted['task_id']
    # The operations worker of the fixture holds no synthetic Action and never sees the task.
    assert backend.authenticate(f['worker_token'], world='real').claim_task(queue='operations', lease_seconds=30) is None
    with configurator(f) as db:
        assert db.execute('select control.nexloop_queue_claimant_revoke(%s,%s,%s,%s)', (f['tenant'], 'real', 'synthetic', principal)).fetchone()[0]['revoked']
    refused('queue claimant denied', lambda: backend.authenticate(claimant_token, world='real').claim_task(queue='synthetic', lease_seconds=30))


def test_lease_defense_refuses_a_synthetic_task_without_a_deterministic_test_enrollment(message_plan, admin):
    f = message_plan
    owner = lane_owner(admin, f)
    set_persona(admin, f, 'simulated_agent')
    set_mode(f, 'enforce')
    accepted = bind_and_accept(f, owner, 'synthetic')
    claimant_token = lane_worker(admin, f, '-synthetic-worker')
    backend = f['worker']._backend
    principal = backend.authenticate(claimant_token, world='real')._session.authentication.subject_principal_id
    with configurator(f) as db:
        db.execute('select control.nexloop_queue_claimant_register(%s,%s,%s,%s)', (f['tenant'], 'real', 'synthetic', principal))
    # Simulates an enqueue path that bypassed the guard: the enrollment no longer says deterministic-test.
    admin.execute("update runtime.nexloop_lane_enrollments set runtime_profile='deepseek-flash' where tenant_id=%s and task_id=%s",
                  (f['tenant'], accepted['task_id']))
    refused('synthetic lane requires deterministic-test', lambda: backend.authenticate(claimant_token, world='real').claim_task(queue='synthetic', lease_seconds=30))
    status = admin.execute('select status,attempts from runtime.jobs where tenant_id=%s and job_id=%s', (f['tenant'], accepted['task_id'])).fetchone()
    assert status == ('pending', 0)


def test_the_lane_tables_are_written_only_through_the_configurator_functions(message_plan, admin):
    f = message_plan
    for role in ('nexloop_api', 'nexloop_scheduler', 'nexloop_domain_worker'):
        with psycopg.connect(make_conninfo(f['pg'], user=role), autocommit=True) as db:
            for statement, args in (("insert into control.nexloop_queue_claimants(tenant_id,world,queue,principal_id,registered_by) values(%s,'real','synthetic','x','x')", (f['tenant'],)),
                                    ('select control.nexloop_queue_claimant_register(%s,%s,%s,%s)', (f['tenant'], 'real', 'synthetic', 'x')),
                                    ('select control.nexloop_lane_queue_mode_set(%s,%s,%s)', (f['tenant'], 'real', 'enforce')),
                                    ('select * from authz.nexloop_lane_queue(%s,%s,%s)', (f['tenant'], 'real', f['consumer'])),
                                    ('select * from runtime.nexloop_lane_enrollments', ())):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    db.execute(statement, args)
            assert not db.execute("select has_function_privilege("
                "'authz.nexloop_reply_fallback_command_before_lane_v0457(text,text,text,text,text)', 'execute')").fetchone()[0]
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        admin.execute('select control.nexloop_lane_queue_mode_set(%s,%s,%s)', (f['tenant'], 'real', 'enforce'))
    assert admin.execute('select count(*) from control.nexloop_lane_queue_modes where tenant_id=%s', (f['tenant'],)).fetchone()[0] == 0


def test_the_manifest_claimants_are_validated_and_applied_through_the_definer_functions(message_plan, admin, tmp_path):
    from pathlib import Path
    from nexloop_eios import service_grants as G
    manifest = G.load(Path(__file__).resolve().parents[1] / 'deploy/authorization/service-grants.v1.json')
    assert G.queue_claimant_plan(manifest) == {'synthetic': {'nexloop-service-synthetic-runtime-worker-principal'}}
    worker = next(p for p in manifest['principals'] if p['role'] == 'runtime_worker')
    lane = dict(worker, role='lane_worker_test', subject_id='nexloop-service-lane-test', principal_id='nexloop-service-lane-test-principal',
                credential_id='nexloop-service-lane-test-key', credential_reference='lane_worker_test', application_id='eios:application:nexloop-lane-test')
    claimed = copy.deepcopy(manifest)
    claimed['principals'].append(lane)
    claimed['grants'].append({'principal': 'lane_worker_test', 'resource_type': 'action', 'resource_id': 'eios:action:nexloop.plan.outcome:1',
                              'operations': ['execute'], 'purpose': 'test', 'source_task': 'NX-038'})
    claimed['queue_claimants'] = [{'queue': 'synthetic', 'principal': 'lane_worker_test', 'purpose': 'test'}]
    with pytest.raises(G.ServiceGrantsRejected, match='queue_claimant_without_action'):
        G.validate(claimed)
    claimed['grants'].append({'principal': 'lane_worker_test', 'resource_type': 'action', 'resource_id': 'eios:action:NexLoop.queue.synthetic:1',
                              'operations': ['execute'], 'purpose': 'test', 'source_task': 'NX-038'})
    G.validate(claimed)
    unknown = copy.deepcopy(claimed)
    unknown['queue_claimants'][0]['principal'] = 'nobody'
    with pytest.raises(G.ServiceGrantsRejected, match='queue_claimant_principal'):
        G.validate(unknown)
    dsn = tmp_path / 'configurator-dsn'
    dsn.write_text(make_conninfo(message_plan['pg'], user='nexloop_configurator'))
    dsn.chmod(0o600)
    tenant = message_plan['tenant']
    with configurator(message_plan) as db:  # a stray claimant the manifest does not declare
        db.execute('select control.nexloop_queue_claimant_register(%s,%s,%s,%s)', (tenant, 'real', 'synthetic', 'stray-principal'))
    changes = G.apply_queue_claimants(claimed, tenant, database_url_file=dsn)
    assert changes == [{'queue': 'synthetic', 'principal_id': lane['principal_id'], 'change': 'registered'},
                       {'queue': 'synthetic', 'principal_id': 'stray-principal', 'change': 'revoked'}]
    assert G.apply_queue_claimants(claimed, tenant, database_url_file=dsn) == []
    with configurator(message_plan) as db:
        assert [r[0] for r in db.execute('select principal_id from control.nexloop_queue_claimants_active(%s,%s,%s)', (tenant, 'real', 'synthetic'))] == [lane['principal_id']]


ROLE_BINDING = """select consumer_id from authz.nexloop_role_run_bindings
    where tenant_id=%s and world='real' and run_id=%s"""
MESSAGE_ROUTE = """select c.consumer_id from runtime.nexloop_message_routes r
    join control.nexloop_effect_contexts c using (tenant_id, world, context_id)
    where r.tenant_id=%s and r.world='real' and r.run_id=%s"""


def assignment_binding(table):
    return f"""select o.properties->>'consumer_id' from authz.{table} i
        join ontology.objects o on (o.tenant_id,o.world,o.object_id)=(i.tenant_id,i.world,i.assignment_id)
        where i.tenant_id=%s and i.world='real' and i.run_id=%s and o.type_name='MessageAssignment'"""


def configure_lane(admin, f, persona, *actions, mode='enforce'):
    publish_system_catalog(admin, f['tenant'], (), (SYNTHETIC,))
    targets = [('eios:action:' + name + ':1', ResourceType.ACTION, Operation.EXECUTE)
               for name in (QUEUE, SYNTHETIC, *actions)]
    token = seed_multi_uuid(admin, f['tenant'], targets, suffix='-lane-admission')
    set_persona(admin, f, persona)
    set_mode(f, mode)
    return token


@contextmanager
def check_admission(admin, f, service, persona, bindings, monkeypatch, *, mode='enforce', budget=None):
    """Probe committed prerequisites before calling the real accept + register transaction."""
    expected = 'synthetic' if persona == 'synthetic' else 'operations'
    accept = service.accept_runtime_event
    observed = []

    def checked(**request):
        run_id = request['command']['run_id']
        key = (f['tenant'], run_id)
        for query in bindings:
            assert admin.execute(query, key).fetchall() == [(f['consumer'],)]
        assert admin.execute("select authz.nexloop_run_lane_consumer(%s,'real',%s)", key).fetchone() == (f['consumer'],)
        profile = 'deterministic-test' if expected == 'synthetic' else 'deepseek-flash'
        assert (request['queue'], request['command']['runtime_profile']) == (expected, profile)
        if budget is not None:
            assert request['command']['budget'] == budget

        if expected == 'synthetic' and mode == 'enforce':
            before = counts(admin, f)
            refused('lane queue mismatch', lambda: accept(**{**request, 'queue': 'operations'}))
            assert counts(admin, f) == before
            assert admin.execute('select task_id from authz.nexloop_runtime_run_bindings where run_id=%s',
                                 (run_id,)).fetchall() == []

        result = accept(**request)
        row = admin.execute("""select j.queue,e.lane,e.mode,e.mismatch,e.persona_revision,e.runtime_profile
            from runtime.nexloop_lane_enrollments e join runtime.jobs j
            on j.tenant_id=e.tenant_id and j.world=e.world and j.job_id=e.task_id
            where e.tenant_id=%s and e.run_id=%s and e.task_id=%s""", (*key, result['task_id'])).fetchone()
        assert row == (expected, expected, mode, False, 1, request['command']['runtime_profile'])
        observed.append(run_id)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(service, 'accept_runtime_event', checked)
        yield
    assert len(observed) == 1


@pytest.mark.parametrize('persona', ['synthetic', 'real'])
def test_conversation_bridge_default_lane(message_plan, admin, monkeypatch, persona):
    f = message_plan
    token = configure_lane(admin, f, persona, ROUTE)
    reissue_run(f)
    owner = f['api'].authenticate(token, world='real')
    bridge = ConversationRuntimeBridge(owner)
    command = dict(f['command'], runtime_profile='deepseek-flash')
    bridge.bind_message(message_id=f['message']['id'], run_token=f['run'].token, command=command)
    with check_admission(admin, f, owner, persona, [MESSAGE_ROUTE], monkeypatch):
        assert bridge.deliver_one(run_token=f['run'].token)['run_id'] == f['run'].run_id


@pytest.mark.parametrize('version,persona,mode', [
    (3, 'real', 'check'),
    (4, 'real', 'check'),
    (4, 'real', 'enforce'),
    (4, 'synthetic', 'check'),
    (4, 'synthetic', 'enforce'),
])
def test_reply_fallback_admission_lane(v6, admin, monkeypatch, version, persona, mode):
    from nexloop_eios.reply_fallback import FallbackReplyLauncher
    from test_reply_fallback_pg import make_due

    f = v6
    recipe = dict(f['f']['recipe'], runtime_profile='deepseek-flash')
    lane = dict(tenant=f['original']['tenant'], pg=f['original']['pg'], consumer=recipe['consumer_id'])
    token = configure_lane(admin, lane, persona, ROUTE, 'nexloop.reply.fallback', mode=mode)
    api = f['backend']
    owner = api.authenticate(token, world='real')
    source = api.authenticate(f['source_token'], world='real')
    planner = api.authenticate(f['f']['tokens']['assembly-planner'], world='real')
    policy = load_reply_policy(CONFIGURATION / f'reply-guarantee.v{version}.json')
    launcher = FallbackReplyLauncher(route=owner, source=source, planner=planner, recipe=recipe,
                                     executor_token=f['f']['tokens']['assembly-executor'], policy=policy)
    make_due(admin)
    bindings = [assignment_binding('nexloop_message_fallback_issuances')]
    with check_admission(admin, lane, owner, persona, bindings, monkeypatch, mode=mode, budget=policy['fallback']['run_budget']):
        assert launcher.start(message_id=f['message']['id'], state={'consumer_id': lane['consumer']}) == 'started'


@pytest.mark.parametrize('persona', ['synthetic', 'real'])
@pytest.mark.parametrize('path', ['relay', 'context_bridge'])
def test_message_admission_lane(v6, admin, monkeypatch, persona, path):
    f = v6
    recipe = dict(f['f']['recipe'], runtime_profile='deepseek-flash')
    lane = dict(tenant=f['original']['tenant'], pg=f['original']['pg'], consumer=recipe['consumer_id'])
    token = configure_lane(admin, lane, persona, ROUTE)
    api = f['backend']
    owner = api.authenticate(token, world='real')
    source = api.authenticate(f['source_token'], world='real')
    planner = api.authenticate(f['f']['tokens']['assembly-planner'], world='real')
    services = dict(route=owner, source=source, planner=planner, recipe=recipe,
                    executor_token=f['f']['tokens']['assembly-executor'])
    relay = MessageRelay(**services, vault=f['vault'])
    bindings = [MESSAGE_ROUTE, assignment_binding('nexloop_message_run_issuances')]
    if path == 'relay':
        with check_admission(admin, lane, owner, persona, bindings, monkeypatch):
            assert relay.run_once() == 'queued'
        return

    # Use the relay up to Context preparation, then enter the standalone bridge
    # with the actual signed artifact and no caller-selected queue.
    prepared = {}

    def stop_before_bind(self, *, queue, **parameters):
        prepared.update(parameters)
        raise MessageRelayUnavailable()

    with monkeypatch.context() as patch:
        patch.setattr(ContextConversationRuntimeBridge, 'bind_message', stop_before_bind)
        with pytest.raises(MessageRelayUnavailable):
            relay.run_once()
    bridge = ContextConversationRuntimeBridge(owner)
    bridge.bind_message(**prepared)
    with check_admission(admin, lane, owner, persona, bindings, monkeypatch):
        assert bridge.deliver_one(run_token=prepared['run_token'])['run_id'] == prepared['command']['run_id']


@pytest.mark.parametrize('persona', ['synthetic', 'real'])
@pytest.mark.parametrize('path', ['role_activation', 'plan_reevaluation'])
def test_role_admission_lane(role_planning, admin, monkeypatch, persona, path):
    f = role_planning
    plan = f['plan']
    token = configure_lane(admin, plan, persona)
    api = plan['api']
    owner = api.authenticate(token, world='real')
    if path == 'plan_reevaluation':
        spec = f['establish'](steps=[within_ceiling()])
        worker = f['worker']()
        worker.launcher._queue_service = owner
        with check_admission(admin, plan, owner, persona, [ROLE_BINDING], monkeypatch):
            assert worker.run_once()['launched'] == 1
        assert admin.execute('select version from runtime.nexloop_plan_runs where plan_id=%s',
                             (spec['plan_id'],)).fetchall() == [(1,)]
        return

    source = api.authenticate(plan['source_tokens'][0], world='real')
    selected = plan['role_selection'][f['principal']]
    run = issue_role_run(source, action_resources=['eios:action:' + EFFECT + ':1'], role_parameters=selected,
                         policy_parameters={**selected, **plan['role_policies'][f['principal']]})
    api.authenticate(plan['planner_token'], world='real').bind_effect_context(
        step_id=plan['step'], step_revision=1, goal_revision=1, consumer_revision=1, control_revision=1,
        run_id=run.run_id, run_token=run.token, executor_token=plan['executor_token'])
    command = dict(plan['commands'][0], run_id=run.run_id, request_id='role-' + run.run_id,
                   trigger_event_id=str(uuid.uuid4()), not_after=run.expires_at.isoformat(), runtime_profile='deepseek-flash')
    with check_admission(admin, plan, owner, persona, [ROLE_BINDING], monkeypatch):
        activated = activate_role_plan(source=source, queue_service=owner, run=run, command=command, body='role activation',
                                       **selected, **plan['role_catalogs'][f['principal']])
        assert activated['run_id'] == run.run_id
