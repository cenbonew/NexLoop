"""ADR-047 §2.3 through the owner workbench and the trusted configurator preview."""
from copy import deepcopy
import logging
from uuid import uuid4

import psycopg
import pytest
from psycopg.types.json import Jsonb

from commercial_fixture import publish_registry_actions
from nexloop_eios import workbench_roles as W
from nexloop_eios.backend import open_backend
from nexloop_eios.browser_authorization import authenticate_browser_business
from nexloop_eios.context_strategy_setup import owner_session
from nexloop_eios.goal_controls import GoalGovernedActions
from nexloop_eios.schema_publication import successors
from nexloop_eios.trusted_configuration import configurator_connection
from nexloop_eios.workbench_actions_http import WorkbenchActions
from system_catalog_fixture import insert_active_actions, publish_catalog_actions_like
from task_b_fixture import EFFECT, admit, bump_consumer_v2
from test_effect_scope_successor_proof_pg import follow_facts
from test_workbench_actions_http import act
from test_workbench_read_pg import (
    ORIGIN, ROLES, TENANT, WORKBENCH_APP, browser_business, conversations, identity,  # noqa: F401
    members_file, provision, published_action, uow, workbench, workbench_login,  # noqa: F401
)

RETIRE = 'retire_action_definition'
REACTIVATE = 'reactivate_action_definition'
LIFECYCLE = ('nexloop.action_definition.retire', 'nexloop.action_definition.reactivate')
TARGET = 'nexloop.machine_client.register'
OLD, NEXT, LATEST = (f'eios:action:{TARGET}:{v}' for v in (1, 2, 3))
EFFECT_OLD = f'eios:action:{EFFECT}:1'
CHECKS = ('authorization_followed', 'effect_ready', 'drained', 'unpinned')


@pytest.fixture
def lifecycle(workbench, monkeypatch, caplog):
    logger = logging.getLogger(__name__)
    caplog.set_level(logging.DEBUG, logger=logger.name)
    run = WorkbenchActions.run

    def capture_server_exception(self, operation, request_id, fields):
        try:
            return run(self, operation, request_id, fields)
        except Exception:
            logger.debug('Workbench Action raised on the server', exc_info=True)
            raise

    monkeypatch.setattr(WorkbenchActions, 'run', capture_server_exception)
    w = workbench
    publish_registry_actions(w['admin'], LIFECYCLE + (TARGET,), tenant=TENANT)
    publish_catalog_actions_like(w['admin'], TENANT, (EFFECT,), OLD)
    provision(w)
    w['publication'] = bump_consumer_v2(w['admin'], TENANT, admitted=False)
    record_pins(w, [])
    with w['client']() as client:
        sign_in = workbench_login(client, w['owner'])
        assert sign_in.status_code == 200, sign_in.text
        yield {**w, 'http': client, 'csrf': sign_in.json()['csrf_token'], 'caplog': caplog}


def record_pins(w, resources, release='synthetic-release-1'):
    with configurator_connection(w['configurator']) as db:
        db.execute('select control.nexloop_record_action_pins(%s,%s,%s)', (TENANT, release, resources))


def preview(w):
    with configurator_connection(w['configurator']) as db:
        db.execute('set transaction read only')
        return {r['resource_id']: r for r in db.execute(
            'select control.nexloop_preview_action_retirements(%s)', (TENANT,)).fetchone()[0]}


def transition(w, operation, resource, *, expected_status=200):
    caplog = w['caplog']
    start = len(caplog.records)
    response = act(w['http'], w['csrf'], operation, {'resource_id': resource})
    if response.status_code != expected_status:
        captured = '\n'.join(caplog.handler.format(record) for record in caplog.records[start:] if record.exc_info)
        pytest.fail(f'Workbench returned HTTP {response.status_code}, expected {expected_status}\n'
                    f'{captured or "No server exception was captured"}')
    return response


def state(w):
    db = w['admin']
    return db.execute("""select
       (select jsonb_agg(to_jsonb(d) order by resource_id) from control.nexloop_action_definitions d),
       (select jsonb_agg(to_jsonb(t) order by tenant_id) from control.nexloop_tenants t),
       (select jsonb_agg(to_jsonb(a) order by event_id) from runtime.audit_events a where trace_id='action_definition_lifecycle'),
       (select jsonb_agg(to_jsonb(r) order by tenant_id,world,resource_id,revision) from control.nexloop_action_definition_revisions r),
       (select jsonb_agg(to_jsonb(c) order by tenant_id,world,action_name,intent_id) from runtime.nexloop_action_claims c),
       (select jsonb_agg(to_jsonb(f) order by tenant_id,fact_kind,entity_key) from authz.nexloop_authority_facts f),
       (select jsonb_agg(to_jsonb(i) order by tenant_id) from control.nexloop_action_pin_inventory i)""").fetchone()


def assert_refused(w, resource, reason, *, failed_check=None):
    before = state(w)
    if failed_check:
        judgment = preview(w)[resource]
        assert judgment['reason'] == reason and judgment['retirable'] is False
        assert {name for name in CHECKS if judgment[name] is not True} == {failed_check}
    response = transition(w, RETIRE, resource, expected_status=409)
    assert response.status_code == 409 and response.json()['details'] == {'reason': reason}, response.text
    assert state(w) == before


def publish_third(w):
    db = w['admin']
    definition, capability = db.execute('select definition,capability from control.nexloop_action_definitions where resource_id=%s', (NEXT,)).fetchone()
    schema = db.execute("select definition from ontology.object_type_versions where tenant_id=%s and type_name='Consumer' and version=2",
                        (TENANT,)).fetchone()[0]
    schema = {**schema, 'version': 3}
    db.execute("insert into ontology.object_type_versions(tenant_id,type_name,version,definition) values(%s,'Consumer',3,%s)",
               (TENANT, Jsonb(schema)))
    insert_active_actions(db, TENANT, successors({'actions': [{'definition': definition, 'capability': capability}]}, schema))
    with db.transaction():
        db.execute('set local session_replication_role=replica')
        db.execute("""insert into ontology.nexloop_schema_publications(tenant_id,world,publication_id,proposal_id,kind,type_name,
           version_before,version_after,successor_actions,permission_digest_before,permission_digest_after,compatibility_report_digest,
           published_by,rationale) values(%s,'real',%s,%s,'publish','Consumer',2,3,%s,%s,%s,%s,'human:synthetic-reviewer','synthetic publication')""",
                   (TENANT, uuid4(), uuid4(), [LATEST], 'a'*64, 'a'*64, 'b'*64))


def test_following_only_to_the_intermediate_version_refuses_without_writes(lifecycle):
    publish_third(lifecycle)
    assert_refused(lifecycle, OLD, 'authorization_not_followed', failed_check='authorization_followed')


def test_the_role_ceiling_must_include_the_latest_successor(lifecycle):
    db = lifecycle['admin']
    with db.transaction():
        db.execute('set local session_replication_role=replica')
        for kind, oid, props in (
            ('RoleExecutionCeiling', 'synthetic-ceiling', {'action_resources': [OLD]}),
            ('RoleDefinition', 'synthetic-role', {'ceiling_ref': 'synthetic-ceiling'}),
        ):
            db.execute("""
                insert into ontology.objects(tenant_id,world,type_name,object_id,schema_version,properties,created_at,updated_at)
                values(%s,'real',%s,%s,1,%s,now(),now())""", (TENANT, kind, oid, Jsonb(props)))
    assert_refused(lifecycle, OLD, 'authorization_not_followed', failed_check='authorization_followed')


def test_effect_successor_must_be_admitted(lifecycle):
    assert_refused(lifecycle, EFFECT_OLD, 'effect_successor_not_ready', failed_check='effect_ready')
    assert admit(lifecycle['admin'], TENANT, lifecycle['publication'])['admitted'] is True
    assert preview(lifecycle)[EFFECT_OLD]['retirable'] is True


def add_run(w, resource):
    db = w['admin']
    return db.execute("""insert into authz.nexloop_run_credentials
        (token_digest,run_id,source_digest,source_directory_hash,world,audience,allowed_resources,status,issued_at,expires_at)
        select encode(sha256(convert_to(gen_random_uuid()::text,'UTF8')),'hex'),gen_random_uuid(),token_digest,%s,
        'real','nexloop-agent-host',array[%s],'active',now(),now()+interval '3 minutes'
        from authz.nexloop_service_credentials where tenant_id=%s order by token_digest limit 1 returning run_id""",
        ('a'*64, resource, TENANT)).fetchone()[0]


def test_only_a_live_run_naming_the_exact_version_blocks_retirement(lifecycle):
    add_run(lifecycle, NEXT)
    assert preview(lifecycle)[OLD]['retirable'] is True
    run_id = add_run(lifecycle, OLD)
    assert_refused(lifecycle, OLD, 'in_flight', failed_check='drained')
    lifecycle['admin'].execute("update authz.nexloop_run_credentials set status='revoked' where run_id=%s", (run_id,))
    assert transition(lifecycle, RETIRE, OLD).status_code == 200
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match='Run cannot name a retired Action'):
        add_run(lifecycle, OLD)


def test_only_an_unexpired_exact_effect_context_or_inflight_intent_blocks(lifecycle):
    w = lifecycle
    db = w['admin']
    assert admit(db, TENANT, w['publication'])['admitted'] is True
    for version in (2, 1):
        with db.transaction():
            db.execute('set local session_replication_role=replica')
            db.execute("""insert into control.nexloop_effect_contexts
              (context_id,tenant_id,world,consumer_id,goal_identity,goal_version_ref,plan_step_identity,slot_identity,consumer_revision,
               control_revision,allow_effect,valid_until,budget_units,expected_versions,executor_principal,action_resource)
              values(gen_random_uuid(),%s,'real','synthetic-consumer','synthetic-goal','synthetic-goal:1',%s,
               'service.request:primary',1,1,true,now()+interval '5 minutes',1,'[1]','synthetic-executor',%s)""",
                       (TENANT, f'synthetic-step-{version}', f'eios:action:{EFFECT}:{version}'))
        if version == 2:
            assert preview(w)[EFFECT_OLD]['retirable'] is True
    assert_refused(w, EFFECT_OLD, 'in_flight', failed_check='drained')
    db.execute("update control.nexloop_effect_contexts set valid_until=now()-interval '1 second' where action_resource=%s", (EFFECT_OLD,))
    assert preview(w)[EFFECT_OLD]['retirable'] is True

    for version in (2, 1):
        with db.transaction():
            db.execute('set local session_replication_role=replica')
            db.execute("""insert into runtime.nexloop_effect_intents
              (intent_id,receipt_id,context_id,tenant_id,world,consumer_id,goal_identity,plan_step_identity,slot_identity,action_name,
               action_version,business_digest,provider_payload_digest,frozen_request,action_definition,capability,executor_principal,
               control_revision,created_at,state)
              values(gen_random_uuid(),gen_random_uuid(),gen_random_uuid(),%s,'real','synthetic-consumer','synthetic-goal',%s,
               'service.request:primary',%s,%s,%s,%s,'{}','{}','{}','synthetic-executor',1,now(),'unknown')""",
                       (TENANT, f'synthetic-step-{version}', EFFECT, version, 'a'*64, 'b'*64))
        if version == 2:
            assert preview(w)[EFFECT_OLD]['retirable'] is True
    assert_refused(w, EFFECT_OLD, 'in_flight', failed_check='drained')


def test_missing_configuration_inventory_fails_closed(lifecycle):
    lifecycle['admin'].execute('delete from control.nexloop_action_pin_inventory where tenant_id=%s', (TENANT,))
    assert_refused(lifecycle, OLD, 'configuration_inventory_missing', failed_check='unpinned')


def test_operator_has_no_lifecycle_grant(lifecycle):
    with lifecycle['client']() as client:
        signed = workbench_login(client, lifecycle['operator'])
        assert signed.status_code == 200, signed.text
        before = state(lifecycle)
        operator = {**lifecycle, 'http': client, 'csrf': signed.json()['csrf_token']}
        for operation in (RETIRE, REACTIVATE):
            response = transition(operator, operation, OLD, expected_status=403)
            assert response.status_code == 403, response.text
        assert state(lifecycle) == before


def test_a_configuration_pin_refuses_without_writes(lifecycle):
    record_pins(lifecycle, [OLD], release='synthetic-release-2')
    assert_refused(lifecycle, OLD, 'configuration_pinned', failed_check='unpinned')


def test_latest_and_order_with_read_only_preview(lifecycle):
    publish_third(lifecycle)
    follow_facts(lifecycle['admin'], TENANT, NEXT, LATEST)
    before = state(lifecycle)
    result = preview(lifecycle)
    assert result[OLD]['retirable'] and result[OLD]['successor'] == LATEST
    assert result[NEXT]['reason'] == 'older_active' and LATEST not in result
    assert state(lifecycle) == before
    assert_refused(lifecycle, LATEST, 'latest_active')
    assert_refused(lifecycle, NEXT, 'older_active')
    for resource in (OLD, NEXT):
        response = transition(lifecycle, RETIRE, resource)
        assert response.status_code == 200, response.text


def test_reactivate_restores_exact_execution_and_keeps_published_bytes(lifecycle):
    w = lifecycle
    db = w['admin']
    def authority_revision():
        return db.execute('select authority_revision from control.nexloop_tenants where tenant_id=%s', (TENANT,)).fetchone()[0]

    def definition_row():
        return db.execute("""select to_jsonb(d)-'active', active from control.nexloop_action_definitions d
            where tenant_id=%s and world='real' and resource_id=%s""", (TENANT, OLD)).fetchone()

    original = definition_row()
    assert original[1] is True
    initial_revision = authority_revision()
    before = transition(w, RETIRE, OLD)
    assert before.status_code == 200 and before.json()['active'] is False, before.text
    assert definition_row() == (original[0], False)
    assert before.json()['judgment']['schema_publication_id'] == w['publication']
    assert authority_revision() == initial_revision + 1

    recipe = {'tenant_id': TENANT, 'workbench_application_id': WORKBENCH_APP}
    with open_backend(database_url=w['config'].database_url_file.read_text().strip(), artifact_root=w['config'].artifact_root,
                      signing_key_file=w['config'].signing_key_file, signing_key_id=w['config'].signing_key_id) as backend, \
            owner_session((w['config'].workbench.identity_database_url_file).read_text().strip(),
                          bytes.fromhex(w['config'].workbench.rate_key_file.read_text()), recipe,
                          w['owner']['username'], w['owner']['password'], ORIGIN) as browser:
        def register_exact():
            human = authenticate_browser_business(backend._pool, browser, world='real')
            return GoalGovernedActions(backend._pool, human, backend._signer).register_machine_client(
                action_name=TARGET, action_version=1, request_id='synthetic-exact-execution',
                client_id='synthetic-client', display_name='Synthetic', purpose='Synthetic acceptance')

        with pytest.raises(psycopg.errors.InsufficientPrivilege, match='published action unavailable'):
            register_exact()
        after = transition(w, REACTIVATE, OLD)
        assert after.status_code == 200 and after.json()['active'] is True, after.text
        assert definition_row() == original
        assert after.json()['judgment']['restores_retirement'] == before.json()['revision_id']
        assert authority_revision() == initial_revision + 2
        assert register_exact()['client_id'] == 'synthetic-client'

    assert db.execute("""select actor_id,action,payload->'judgment'->>'release_ref' from runtime.audit_events
       where trace_id='action_definition_lifecycle' order by created_at""").fetchall() == [
        (w['owner']['principal_id'], name, 'synthetic-release-1') for name in LIFECYCLE]


def test_audit_retention_leaves_retirement_state_and_restoration_available(lifecycle):
    w = lifecycle
    admin = w['admin']
    retired = transition(w, RETIRE, OLD).json()
    event_id = retired['revision_id']
    assert admin.execute("""update runtime.audit_events
        set created_at=clock_timestamp()-make_interval(days=>runtime.nexloop_retention_days('governance_audit')+1)
        where event_id=%s""", (event_id,)).rowcount == 1
    sweep = admin.execute("""select runtime.nexloop_retention_sweep(
        %s,'real','governance_audit',200,'synthetic-lifecycle-retention','synthetic-keeper')""", (TENANT,)).fetchone()[0]
    assert sweep['counts']['audit_events'] == 1
    assert admin.execute('select 1 from runtime.audit_events where event_id=%s', (event_id,)).fetchone() is None

    row = next(r for r in W.action_lineage(w['configurator'], TENANT) if r['resource_id'] == OLD)
    assert row['retired'] is True and row['active'] is False
    with pytest.raises(psycopg.errors.InsufficientPrivilege, match='Run cannot name a retired Action'):
        add_run(w, OLD)
    for statement in (
        'update control.nexloop_action_definition_revisions set reason=reason',
        'delete from control.nexloop_action_definition_revisions',
        'truncate control.nexloop_action_definition_revisions',
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match='revisions are append-only'), admin.transaction():
            admin.execute(statement)

    restored = transition(w, REACTIVATE, OLD).json()
    assert restored['active'] is True and restored['judgment']['restores_retirement'] == event_id
    assert add_run(w, OLD)
    assert admin.execute("""select revision,state,principal_id,reason from control.nexloop_action_definition_revisions
        where tenant_id=%s and world='real' and resource_id=%s order by revision""", (TENANT, OLD)).fetchall() == [
        (1, 'retired', w['owner']['principal_id'], 'retirement_preconditions_met'),
        (2, 'active', w['owner']['principal_id'], 'owner_restoration'),
    ]


def test_workbench_apply_requires_raised_manifest_and_revokes_a_retired_successor(lifecycle, monkeypatch, tmp_path):
    w = lifecycle
    publish_third(w)
    follow_facts(w['admin'], TENANT, NEXT, LATEST)
    roles = deepcopy(ROLES)
    roles[W.FOLLOW] = sorted([*roles[W.FOLLOW], OLD])
    monkeypatch.setattr(W, 'WORKBENCH_FOLLOWABLE', W.WORKBENCH_FOLLOWABLE | {OLD})
    members = members_file((w['owner'], 'owner'), (w['operator'], 'operator'))
    dsn = w['configurator']
    W.apply_members(W.followed(roles, dsn, TENANT), members, database_url_file=dsn)
    # The configurator's directly published grants have no template instance to revoke.
    assert w['admin'].execute("""select count(*) from control.nexloop_workbench_grant_instances
        where tenant_id=%s and principal_id=%s""", (TENANT, w['owner']['principal_id'])).fetchone()[0] == 0
    for resource in (OLD, NEXT):
        r = transition(w, RETIRE, resource)
        assert r.status_code == 200, r.text

    def granted(resource):
        return w['admin'].execute("""select jsonb_array_length(payload->'grants')>0 from authz.nexloop_authority_facts
           where tenant_id=%s and fact_kind='grants' and entity_key=%s""", (TENANT, [w['owner']['principal_id'], resource])).fetchone()[0]

    assert granted(OLD) and granted(NEXT) and granted(LATEST)
    before = state(w)
    signer = w['f']['reader'].signer
    key_file = tmp_path / 'workbench-apply-signing-key'
    key_file.write_text(signer.material.hex())
    key_file.chmod(0o600)
    settings = {'database_url_file': dsn, 'signing_key_file': key_file, 'signing_key_id': signer.key_id}
    with pytest.raises(W.WorkbenchRolesRejected, match='raise manifest_version'):
        W.apply(roles, members, **settings)
    assert state(w) == before and granted(NEXT)
    raised = {**roles, 'manifest_version': roles['manifest_version'] + 1}
    assert W.apply(raised, members, **settings)['configured']
    assert not granted(OLD) and not granted(NEXT) and granted(LATEST)
