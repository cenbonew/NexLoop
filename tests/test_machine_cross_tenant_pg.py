"""Cross-tenant isolation of the machine channel on real PostgreSQL, with real machine keys of two tenants.

The ten tables below carry tenant_id and a row policy of `true` for nexloop_owner only: no application role holds a table privilege,
so isolation rests on the filters written inside the SECURITY DEFINER functions. Here two tenants each hold an active client, a real
key (HMAC digest under the fixture's pepper), grants, objects and intents. Tenant A then calls, as nexloop_api, every machine function
that role may execute, aiming at tenant B's identifiers; A's owner does the same through the workbench's governed Actions. Nothing of
B may be returned or changed, and B's own calls keep working afterwards. Keys are generated at run time."""
import json
import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from commercial_fixture import commercial_env, publish_registry_actions  # noqa: F401
from nexloop_eios import machine_keys as K
from nexloop_eios import machine_writes as W
from support.tenants import TENANT_A, TENANT_OTHER
from test_machine_authority_pg import PROBE, machine, register_probe  # noqa: F401
from test_machine_lifecycle_pg import desk, owner  # noqa: F401
from test_machine_reads_pg import commitment, hexid, publish_types, put
from test_machine_writes_pg import writes  # noqa: F401
from test_workbench_actions_http import act
from test_workbench_read_pg import browser_business, conversations, identity, published_action, uow, workbench  # noqa: F401

TENANT_B = TENANT_OTHER
READS = ('commitment.list', 'object.get', 'object.list', 'object.neighbors')
TABLES = ('authz.nexloop_browser_token_realms', 'authz.nexloop_machine_client_grants', 'authz.nexloop_machine_clients', 'authz.nexloop_machine_keys',
          'control.nexloop_commercial_connectors', 'control.nexloop_restore_channels', 'control.nexloop_restore_scopes',
          'runtime.nexloop_machine_call_counts', 'runtime.nexloop_machine_intents', 'runtime.nexloop_machine_read_counts')
MACHINE_TABLES = tuple(t for t in TABLES if 'machine' in t)
API_FUNCTIONS = {'nexloop_machine_admit', 'nexloop_machine_authority_fact_snapshot', 'nexloop_machine_capability_list', 'nexloop_machine_commit',
                 'nexloop_machine_identity_snapshot', 'nexloop_machine_intent', 'nexloop_machine_key_pepper_version', 'nexloop_machine_prepare',
                 'nexloop_machine_read', 'nexloop_machine_write_action'}


def seed(w, tenant, client, grants):
    """A client, a real key and its grants, written as the owner's functions write them (the grant rows past the read-verb guard, as
    test_machine_authority_pg.grant_row does)."""
    admin = w['admin']
    admin.execute("insert into control.nexloop_tenants(tenant_id,status) values(%s,'active') on conflict do nothing", (tenant,))
    publish_types(admin, tenant)
    admin.execute('select authz.nexloop_machine_client_register(%s,%s,%s,%s,%s)', (tenant, client, client, 'cross-tenant', 'seed'))
    key = K.generate()
    digest = K.digest(key, w['peppers'], 1).hex()
    key_id = str(uuid.uuid4())
    admin.execute('select authz.nexloop_machine_key_issue(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                  (tenant, client, key_id, key.prefix_id, digest, 1, 'real', list(grants), datetime.now(UTC) + timedelta(days=30), 'seed', 'req-' + key.prefix_id))
    admin.execute("set session_replication_role=replica")
    try:
        for capability, types in grants.items():
            admin.execute("""insert into authz.nexloop_machine_client_grants(tenant_id,client_id,capability,revision,state,object_types,issued_by_principal,issue_request)
                values(%s,%s,%s,1,'active',%s,'seed','seed')""", (tenant, client, capability, list(types)))
    finally:
        admin.execute("set session_replication_role=origin")
    consumer = hexid()
    objects = [put(admin, 'Commitment', commitment(consumer), tenant=tenant) for _ in range(3)]
    return {'tenant': tenant, 'client': client, 'prefix': key.prefix_id, 'digest': digest, 'key_id': key_id, 'principal': 'nexloop-machine:' + client,
            'subject': 'nexloop-machine-subject:' + client, 'objects': objects, 'consumer': consumer}


@pytest.fixture
def two(writes):
    w = writes
    publish_registry_actions(w['admin'], ('nexloop.machine_client.grant', 'nexloop.machine_client.revoke_grant'), tenant=TENANT_A)
    a = seed(w, TENANT_A, 'alpha-agent', {**{v: ('Commitment',) for v in READS}, PROBE: ('Commitment',)})
    b = seed(w, TENANT_B, 'rival-agent', {**{v: ('Commitment',) for v in READS}, PROBE: ('Commitment',)})
    return {**w, 'a': a, 'b': b}


def api(w, sql, args):
    """One call as nexloop_api, in its own transaction."""
    with w['pool'].connection() as c, c.transaction():
        return c.execute(sql, args).fetchone()[0]


def refused(w, sql, args, sqlstate):
    with pytest.raises(psycopg.Error) as e:
        api(w, sql, args)
    assert e.value.sqlstate == sqlstate, (e.value.sqlstate, str(e.value))
    return e.value


def read(w, who, verb, **params):
    return api(w, 'select authz.nexloop_machine_read(%s,%s,%s,%s::jsonb)', (who['prefix'], who['digest'], verb, json.dumps(params)))


def state(admin, tenant):
    """Everything the machine tables hold for one tenant."""
    out = {}
    for table in MACHINE_TABLES:
        out[table] = admin.execute(f'select coalesce(jsonb_agg(to_jsonb(t) order by to_jsonb(t)::text),\'[]\') from {table} t where tenant_id=%s', (tenant,)).fetchone()[0]
    return out


def test_the_ten_tables_and_the_functions_the_api_may_call(two):
    admin = two['admin']
    rows = admin.execute("""select c.relnamespace::regnamespace||'.'||c.relname from pg_policy p join pg_class c on c.oid=p.polrelid
        where pg_get_expr(p.polqual,p.polrelid)='true' and exists(select 1 from pg_attribute a where a.attrelid=c.oid and a.attname='tenant_id' and not a.attisdropped)""").fetchall()
    assert sorted(r for (r,) in rows) == sorted(TABLES)
    roles = [r for (r,) in admin.execute("select rolname from pg_roles where rolname like 'nexloop%' and rolname not in ('nexloop_owner','nexloop_bootstrap')").fetchall()]
    for table in TABLES:
        for role in roles:
            for privilege in ('select', 'insert', 'update', 'delete', 'truncate'):
                assert not admin.execute('select has_table_privilege(%s,%s,%s)', (role, table, privilege)).fetchone()[0], (role, table, privilege)
    # The machine functions an application role may execute: exactly these ten, and only nexloop_api.
    held = admin.execute("""select p.proname,r.rolname from pg_proc p join pg_roles r on has_function_privilege(r.oid,p.oid,'execute')
        where p.proname like 'nexloop_machine%%' and p.pronamespace::regnamespace::text in ('authz','runtime','control')
         and r.rolname like 'nexloop%%' and r.rolname not in ('nexloop_owner','nexloop_bootstrap','nexloop_configurator')""").fetchall()
    assert {f for f, _ in held} == API_FUNCTIONS and {r for _, r in held} == {'nexloop_api'}


def test_a_key_authenticates_only_into_its_own_tenant(two):
    w, a, b = two, two['a'], two['b']
    for who in (a, b):
        ident = api(w, 'select authz.nexloop_machine_identity_snapshot(%s,%s)', (who['prefix'], who['digest']))
        assert ident['binding']['tenant_id'] == who['tenant'] == ident['binding']['credential_tenant_id'] and ident['client_id'] == who['client']
        assert api(w, 'select authz.nexloop_machine_admit(%s,%s)', (who['prefix'], who['digest']))['identity']['binding']['tenant_id'] == who['tenant']
    # One tenant's prefix with the other's digest: denied both ways, by every function.
    for prefix, digest in ((a['prefix'], b['digest']), (b['prefix'], a['digest'])):
        refused(w, 'select authz.nexloop_machine_identity_snapshot(%s,%s)', (prefix, digest), '42501')
        assert api(w, 'select authz.nexloop_machine_admit(%s,%s)', (prefix, digest)) == {'status': 'denied'}
        refused(w, 'select authz.nexloop_machine_capability_list(%s,%s)', (prefix, digest), '42501')
        refused(w, 'select authz.nexloop_machine_read(%s,%s,%s,%s::jsonb)', (prefix, digest, 'object.list', '{"type_name":"Commitment"}'), '42501')
        refused(w, 'select authz.nexloop_machine_intent(%s,%s,%s)', (prefix, digest, 'intent-0001'), '42501')
        refused(w, 'select authz.nexloop_machine_write_action(%s,%s,%s)', (prefix, digest, PROBE), '42501')
        refused(w, 'select authz.nexloop_machine_prepare(%s,%s,%s,%s,%s::jsonb)', (prefix, digest, PROBE, 'intent-0001', '{}'), '42501')
        refused(w, 'select authz.nexloop_machine_authority_fact_snapshot(%s,%s,%s,%s)', (prefix, digest, 'policies', [PROBE]), '42501')
    # The admit buckets and counters of A's calls are A's.
    buckets = dict(w['admin'].execute("select bucket_key,count(*) from runtime.nexloop_machine_rate_buckets group by 1").fetchall())
    assert set(buckets) == {a['key_id'], a['tenant'], b['key_id'], b['tenant']}
    admitted = dict(w['admin'].execute("select tenant_id,sum(calls)::int from runtime.nexloop_machine_call_counts where outcome='admitted' group by 1").fetchall())
    assert admitted == {a['tenant']: 1, b['tenant']: 1}



def test_denied_24h_counts_only_the_tenants_own_keys(two):
    """Review 2026-12-04 on 0437 (fixed by 0464): a refused key counts for the tenant of the presented prefix, and machine_access.denied_24h
    of a tenant's metrics block sums only that tenant's denials. An unknown prefix counts for no tenant and appears only in the deployment-wide field."""
    w, a, b = two, two['a'], two['b']

    def counts(tenant):
        block = w['admin'].execute("select runtime.nexloop_metrics_snapshot(%s,'real')->'machine_access'",
                                   (tenant,)).fetchone()[0]
        return block['denied_24h'], block['unknown_prefix_denied_24h']

    def refuse(prefix, digest):
        assert api(w, 'select authz.nexloop_machine_admit(%s,%s)', (prefix, digest)) == {'status': 'denied'}

    assert counts(a['tenant']) == counts(b['tenant']) == (0, 0)
    for _ in range(3):
        refuse(a['prefix'], b['digest'])
    refuse(b['prefix'], '0' * 64)
    assert counts(a['tenant']) == (3, 0) and counts(b['tenant']) == (1, 0)
    unknown = K.generate()
    for prefix in (unknown.prefix_id, unknown.prefix_id, 'not-a-prefix'):
        refuse(prefix, a['digest'])
    assert counts(a['tenant']) == (3, 3) and counts(b['tenant']) == (1, 3)
    denied = dict(w['admin'].execute("select tenant_id,sum(calls)::int from runtime.nexloop_machine_call_counts where outcome='denied' group by 1").fetchall())
    assert denied == {a['tenant']: 3, b['tenant']: 1, None: 3}
    # Every other outcome still needs a tenant.
    with pytest.raises(psycopg.errors.CheckViolation):
        w['admin'].execute("insert into runtime.nexloop_machine_call_counts(day,tenant_id,outcome,calls) values(current_date,null,'admitted',1)")

def test_reads_never_cross_the_tenant(two):
    w, a, b = two, two['a'], two['b']
    admin = w['admin']
    before = state(admin, TENANT_B)
    # The same object id in both tenants, with different content: each key reads its own.
    shared = hexid()
    put(admin, 'Commitment', {**commitment(a['consumer']), 'due_precision': 'day'}, tenant=TENANT_A, object_id=shared)
    put(admin, 'Commitment', {**commitment(b['consumer']), 'due_precision': 'hour'}, tenant=TENANT_B, object_id=shared)
    assert read(w, a, 'object.get', type_name='Commitment', object_id=shared)['properties']['due_precision']['value'] == 'day'
    assert read(w, b, 'object.get', type_name='Commitment', object_id=shared)['properties']['due_precision']['value'] == 'hour'
    # B's objects by id: not found, the same answer as an absent object.
    absent = refused(w, 'select authz.nexloop_machine_read(%s,%s,%s,%s::jsonb)',
                     (a['prefix'], a['digest'], 'object.get', json.dumps({'type_name': 'Commitment', 'object_id': hexid()})), 'P0002')
    for foreign in b['objects']:
        for verb in ('object.get', 'object.neighbors'):
            e = refused(w, 'select authz.nexloop_machine_read(%s,%s,%s,%s::jsonb)',
                        (a['prefix'], a['digest'], verb, json.dumps({'type_name': 'Commitment', 'object_id': foreign})), 'P0002')
            assert str(e).splitlines()[0] == str(absent).splitlines()[0]
    # Lists: only the caller's ids, whatever cursor is given.
    mine = set(a['objects']) | {shared, w['object']}  # w['object'] is the writes fixture's own Commitment of tenant A
    theirs = set(b['objects'])
    for after in (None, min(theirs), '0' * 64):
        params = {'after': after} if after else {}
        listed = {i['object_id'] for i in read(w, a, 'object.list', type_name='Commitment', **params)['items']}
        commitments = {i['commitment_id'] for i in read(w, a, 'commitment.list', status_group='all', **params)['commitments']}
        assert listed <= mine and commitments <= mine and not (listed | commitments) & theirs
    assert {i['object_id'] for i in read(w, a, 'object.list', type_name='Commitment')['items']} == mine
    # Neighbours: an A object that names a B object (a registered reference property, and a relation row) shows no B neighbour.
    pointing = put(admin, 'Commitment', {**commitment(a['consumer']), 'supersedes': b['objects'][0]}, tenant=TENANT_A)
    admin.execute("set session_replication_role=replica")
    try:
        admin.execute("""insert into ontology.relations(relation_id,tenant_id,world,relation_name,schema_version,source_type,source_object_id,target_type,target_object_id,created_at)
            values(%s,%s,'real','commitment_record',1,'Commitment',%s,'Commitment',%s,now())""", (hexid()[:32], TENANT_A, pointing, b['objects'][1]))
        # And a relation row of tenant B that names A's object as its target.
        admin.execute("""insert into ontology.relations(relation_id,tenant_id,world,relation_name,schema_version,source_type,source_object_id,target_type,target_object_id,created_at)
            values(%s,%s,'real','commitment_record',1,'Commitment',%s,'Commitment',%s,now())""", (hexid()[:32], TENANT_B, b['objects'][2], pointing))
    finally:
        admin.execute("set session_replication_role=origin")
    groups = read(w, a, 'object.neighbors', type_name='Commitment', object_id=pointing)['groups']
    assert not {i['object_id'] for g in groups for i in g['items']} & theirs, groups
    # The property value itself is A's own data (a 64-hex string A wrote); no B property is attached to it.
    assert json.dumps(read(w, a, 'object.get', type_name='Commitment', object_id=pointing)).count('hour') == 0
    # A's reads were counted for A only, and changed nothing of B.
    assert {t for (t,) in admin.execute('select distinct tenant_id from runtime.nexloop_machine_read_counts where key_prefix=%s', (a['prefix'],)).fetchall()} == {TENANT_A}
    after_state = state(admin, TENANT_B)
    after_state['runtime.nexloop_machine_read_counts'] = [r for r in after_state['runtime.nexloop_machine_read_counts'] if r['key_prefix'] != b['prefix']]
    before['runtime.nexloop_machine_read_counts'] = [r for r in before['runtime.nexloop_machine_read_counts'] if r['key_prefix'] != b['prefix']]
    assert after_state == before


def test_grants_and_authority_facts_are_the_callers_own(two):
    w, a, b = two, two['a'], two['b']
    admin = w['admin']
    # A second client of tenant B holds a wider object.get grant (CommercialRecord too).
    c = seed(w, TENANT_B, 'rival-second', {'object.get': ('Commitment', 'CommercialRecord')})
    # A's grant for object.get covers Commitment only: B's wider grant (another client, another tenant) changes nothing for A.
    refused(w, 'select authz.nexloop_machine_read(%s,%s,%s,%s::jsonb)',
            (a['prefix'], a['digest'], 'object.list', json.dumps({'type_name': 'CommercialRecord'})), 'P0002')
    # Revoking A's grant leaves B's; revoking B's leaves A's.
    admin.execute("set session_replication_role=replica")
    try:
        admin.execute("""insert into authz.nexloop_machine_client_grants(tenant_id,client_id,capability,revision,state,object_types,issued_by_principal,issue_request)
            values(%s,%s,'object.list',2,'revoked','{}','seed','seed')""", (TENANT_B, b['client']))
    finally:
        admin.execute("set session_replication_role=origin")
    refused(w, 'select authz.nexloop_machine_read(%s,%s,%s,%s::jsonb)', (b['prefix'], b['digest'], 'object.list', '{"type_name":"Commitment"}'), '42501')
    assert read(w, a, 'object.list', type_name='Commitment')['items']
    assert 'object.list' in {x['capability'] for x in api(w, 'select authz.nexloop_machine_capability_list(%s,%s)', (a['prefix'], a['digest']))}
    assert 'object.list' not in {x['capability'] for x in api(w, 'select authz.nexloop_machine_capability_list(%s,%s)', (b['prefix'], b['digest']))}
    # Authority facts: A's key may only name itself; every B key, principal or subject is a binding refusal.
    fact = 'select authz.nexloop_machine_authority_fact_snapshot(%s,%s,%s,%s)'
    for kind, key in (('subject', [b['subject']]), ('actor', [b['principal']]), ('machine_authentication', [b['key_id']]),
                      ('grants', [b['principal'], 'object.get']), ('scope', [b['key_id'], 'object.get']),
                      ('grants', [c['principal'], 'object.get']), ('scope', [c['key_id'], 'object.get'])):
        e = refused(w, fact, (a['prefix'], a['digest'], kind, key), '42501')
        assert 'machine authority fact binding denied' in str(e)
    for kind, key in (('subject', [a['subject']]), ('actor', [a['principal']]), ('machine_authentication', [a['key_id']]),
                      ('grants', [a['principal'], 'object.get']), ('scope', [a['key_id'], 'object.get'])):
        payload = api(w, fact, (a['prefix'], a['digest'], kind, key))['payload']
        assert payload['tenant_id'] == TENANT_A and b['client'] not in json.dumps(payload) and b['prefix'] not in json.dumps(payload)


def test_writes_and_intents_never_cross_the_tenant(two):
    w, a, b = two, two['a'], two['b']
    admin = w['admin']
    ids = lambda who: {'prefix': who['prefix'], 'digest': who['digest']}  # noqa: E731
    params = lambda who, value='v': {'type_name': 'Commitment', 'object_id': who['objects'][0], 'value': value}  # noqa: E731
    # A cannot prepare a write on B's object: not found, as for an absent one.
    with pytest.raises(psycopg.Error) as e:
        W.prepare(w['pool'], **ids(a), capability=PROBE, intent_id='intent-cross-01', params=params(b))
    assert e.value.sqlstate == 'P0002'
    assert admin.execute("select count(*) from runtime.nexloop_machine_intents where intent_id='intent-cross-01'").fetchone()[0] == 0
    # The same intent id in both tenants: two independent intents.
    pa = W.prepare(w['pool'], **ids(a), capability=PROBE, intent_id='intent-same-01', params=params(a))
    pb = W.prepare(w['pool'], **ids(b), capability=PROBE, intent_id='intent-same-01', params=params(b))
    assert pa['prepare_digest'] != pb['prepare_digest'] and pa['replayed'] is False and pb['replayed'] is False
    # An intent only B holds: unknown to A, for the query, a second prepare and a commit.
    only_b = W.prepare(w['pool'], **ids(b), capability=PROBE, intent_id='intent-only-b', params=params(b))
    with pytest.raises(psycopg.Error) as e:
        W.intent(w['pool'], **ids(a), intent_id='intent-only-b')
    assert e.value.sqlstate == 'P0002'
    with pytest.raises(psycopg.Error) as e:
        W.commit(w['pool'], w['signer'], **ids(a), capability=PROBE, intent_id='intent-only-b', params=params(b), prepare_digest=only_b['prepare_digest'])
    assert e.value.sqlstate == 'P0002'
    b_before = state(admin, TENANT_B)
    # A commits its own intent with B's prepare digest: a mismatch; B's intent is untouched.
    with pytest.raises(psycopg.Error) as e:
        W.commit(w['pool'], w['signer'], **ids(a), capability=PROBE, intent_id='intent-same-01', params=params(a), prepare_digest=pb['prepare_digest'])
    assert e.value.sqlstate == 'NX409'
    # A commits its own intent with B's parameters (B's object): refused, and the probe handler never runs.
    calls = lambda: admin.execute('select count(*) from runtime.nexloop_test_probe_calls').fetchone()[0]  # noqa: E731
    with pytest.raises(psycopg.Error):
        W.commit(w['pool'], w['signer'], **ids(a), capability=PROBE, intent_id='intent-same-01', params=params(b), prepare_digest=pa['prepare_digest'])
    assert calls() == 0
    # A's own commit goes through and lands in A only.
    done = W.commit(w['pool'], w['signer'], **ids(a), capability=PROBE, intent_id='intent-same-01', params=params(a), prepare_digest=pa['prepare_digest'])
    assert done['phase'] == 'committed' and calls() == 1
    assert {t for (t,) in admin.execute('select tenant_id from runtime.nexloop_action_claims where action_name=%s', (PROBE,)).fetchall()} == {TENANT_A}
    assert state(admin, TENANT_B) == b_before
    assert W.intent(w['pool'], **ids(b), intent_id='intent-same-01')['phase'] == 'prepare'
    assert W.intent(w['pool'], **ids(a), intent_id='intent-same-01')['phase'] == 'committed'
    # A command signed for A's key, replayed with B's key: refused, B's intent stays in prepare.
    with w['pool'].connection() as c, c.transaction():
        text, signature = W.signed_command(c, w['signer'], **ids(a), capability=PROBE, intent_id='intent-same-01', prepare_digest=pb['prepare_digest'])
    with pytest.raises(psycopg.Error) as e:
        api(w, 'select authz.nexloop_machine_commit(%s,%s,%s,%s,%s::jsonb,%s,%s,%s)',
            (b['prefix'], b['digest'], PROBE, 'intent-same-01', json.dumps(params(b)), pb['prepare_digest'], text, signature))
    assert e.value.sqlstate == '42501', (e.value.sqlstate, str(e.value))
    assert calls() == 1
    assert admin.execute("select phase from runtime.nexloop_machine_intents where tenant_id=%s and intent_id='intent-same-01'", (TENANT_B,)).fetchone()[0] in ('prepare', 'refused')
    # The Action resource of a capability is looked up in the key's tenant: B has no probe Action published.
    assert api(w, 'select authz.nexloop_machine_write_action(%s,%s,%s)', (a['prefix'], a['digest'], PROBE))
    refused(w, 'select authz.nexloop_machine_write_action(%s,%s,%s)', (b['prefix'], b['digest'], PROBE), '42501')


def test_the_owner_of_one_tenant_cannot_manage_the_other_tenants_clients_and_keys(two):
    w, a, b = two, two['a'], two['b']
    admin = w['admin']
    before = state(admin, TENANT_B)
    with w['client']() as client:
        csrf = owner(client, w)
        for operation, body, reason in (
                ('revoke_machine_key', {'key_id': b['key_id'], 'reason': 'x'}, 'key_not_found'),
                ('rotate_machine_key', {'previous_key_id': b['key_id'], 'overlap_days': 0, 'scope': ['object.get'], 'expires_in_days': 10}, 'key_not_found'),
                ('issue_machine_key', {'client_id': b['client'], 'world': 'real', 'scope': ['object.get'], 'expires_in_days': 10}, 'client_not_found'),
                ('deactivate_machine_client', {'client_id': b['client'], 'reason': 'x'}, 'client_not_found'),
                ('activate_machine_client', {'client_id': b['client'], 'reason': 'x'}, 'client_not_found'),
                ('grant_machine_capability', {'client_id': b['client'], 'capability': 'object.get', 'object_types': ['Commitment', 'CommercialRecord']}, 'client_not_found'),
                ('revoke_machine_grant', {'client_id': b['client'], 'capability': 'object.get', 'reason': 'x'}, 'client_not_found')):
            r = act(client, csrf, operation, body)
            assert r.status_code == 409 and r.json()['details'] == {'reason': reason}, (operation, r.status_code, r.text)
            assert b['prefix'] not in r.text
        # Client ids (and so machine principals) are one namespace for the deployment: a name taken in another tenant answers
        # client_exists. Recorded here as the current behaviour (it tells an owner that the name exists somewhere).
        r = act(client, csrf, 'register_machine_client', {'client_id': b['client'], 'display_name': 'x', 'purpose': 'y'})
        assert r.status_code == 409 and r.json()['details'] == {'reason': 'client_exists'}
        # The same Actions on A's own client work, so the refusals above are about the tenant.
        assert act(client, csrf, 'revoke_machine_key', {'key_id': a['key_id'], 'reason': 'x'}).json()['changed'] is True
    assert state(admin, TENANT_B) == before
    assert api(w, 'select authz.nexloop_machine_identity_snapshot(%s,%s)', (b['prefix'], b['digest']))['binding']['tenant_id'] == TENANT_B
    # The owner-only functions underneath filter by their tenant argument too (called here as the bootstrap role).
    for sql, args in (('select authz.nexloop_machine_key_revoke(%s,%s)', (TENANT_A, b['key_id'])),
                      ("select authz.nexloop_machine_key_rotate(%s,%s,interval '0',%s,%s,%s,1,%s,now()+interval '1 day','seed','r')",
                       (TENANT_A, b['key_id'], str(uuid.uuid4()), 'abcdefghijkl', hexid(), ['object.get'])),
                      ("select authz.nexloop_machine_client_set_status(%s,%s,'inactive')", (TENANT_A, b['client']))):
        with pytest.raises(psycopg.Error) as e, admin.transaction():
            admin.execute(sql, args)
        assert e.value.sqlstate == '42501', (sql, str(e.value))
    with pytest.raises(psycopg.errors.InsufficientPrivilege), admin.transaction():  # the key guard: no such client in this tenant
        admin.execute("select authz.nexloop_machine_key_issue(%s,%s,%s,%s,%s,1,'real',%s,now()+interval '1 day','seed','r')",
                      (TENANT_A, b['client'], str(uuid.uuid4()), 'abcdefghijkl', hexid(), ['object.get']))
    assert state(admin, TENANT_B) == before
    # Deactivating a client revokes that tenant's keys only.
    admin.execute("select authz.nexloop_machine_client_set_status(%s,%s,'inactive')", (TENANT_A, 'acme-agent'))
    assert state(admin, TENANT_B) == before


def test_commercial_connectors_stay_in_their_tenant(commercial_env):
    """control.nexloop_commercial_connectors: a connector id is deployment-wide and bound to one tenant for good. A signature of
    tenant A's connector key is worth nothing on tenant B's connector; events land in the connector's tenant; A's read port sees
    only A's records and receipts; a customer of B's connector cannot be linked to a Consumer of A."""
    from nexloop_eios import commercial
    c = commercial_env
    admin = c['admin']
    admin.execute("insert into control.nexloop_tenants(tenant_id,status) values(%s,'active') on conflict do nothing", (TENANT_B,))
    c.connector()  # tenant A: synthetic-shop
    key_b = c.key_file('rival-shop-k1')
    commercial.configure_connector(c['configurator_dsn'], tenant=TENANT_B, world='real', connector_id='rival-shop', data_mode='real',
                                   event_types=['payment.succeeded'], currencies=('CNY',), key_id='k1', key_file=key_b,
                                   owner_confirmation='synthetic owner confirmation', rotation_seconds=0)
    c['keys']['rival-shop'] = bytes.fromhex(key_b.read_text())
    rows = lambda table, tenant: admin.execute(f'select count(*) from {table} where tenant_id=%s', (tenant,)).fetchone()[0]  # noqa: E731
    # A's key on B's connector, and B's key on A's: rejected, no event anywhere.
    body = c.event('payment.succeeded', 'pay-x', amount=100)
    stamp = str(int(__import__('time').time()))
    text = json.dumps(body)
    for connector, other in (('rival-shop', 'synthetic-shop'), ('synthetic-shop', 'rival-shop')):
        r = c.post(body, connector_id=connector, timestamp=stamp, signature=commercial.sign(c['keys'][other], stamp, text))
        assert (r['status'], r['outcome']) == (401, 'rejected_signature'), r
    assert rows('runtime.nexloop_commercial_events', TENANT_A) == 0 == rows('runtime.nexloop_commercial_events', TENANT_B)
    # The same event, each connector with its own key: one event per tenant, each in the connector's tenant.
    assert c.post(body)['status'] == 202 and c.post(body, connector_id='rival-shop')['status'] == 202
    assert dict(admin.execute('select connector_id,tenant_id from runtime.nexloop_commercial_events').fetchall()) == {'synthetic-shop': TENANT_A, 'rival-shop': TENANT_B}
    assert dict(admin.execute('select connector_id,tenant_id from runtime.nexloop_commercial_records').fetchall()) == {'synthetic-shop': TENANT_A, 'rival-shop': TENANT_B}
    # The binding of a connector to its tenant cannot be changed by configuring it again under another tenant.
    for tenant, connector in ((TENANT_B, 'synthetic-shop'), (TENANT_A, 'rival-shop')):
        with pytest.raises(psycopg.Error) as e:
            commercial.configure_connector(c['configurator_dsn'], tenant=tenant, world='real', connector_id=connector, data_mode='real',
                                           event_types=['payment.succeeded'], currencies=('CNY',), key_id='k2', key_file=c.key_file('takeover-' + connector),
                                           owner_confirmation='x', rotation_seconds=0)
        assert e.value.sqlstate == '42501' and 'immutable' in str(e.value)
    assert dict(admin.execute('select connector_id,tenant_id||key_id from control.nexloop_commercial_connectors').fetchall()) == {
        'synthetic-shop': TENANT_A + 'k1', 'rival-shop': TENANT_B + 'k1'}
    # A Consumer of tenant A cannot be linked to a customer of B's connector.
    consumer_a = c.consumer()
    with pytest.raises(psycopg.Error) as e:
        c.link('cust-1', consumer_a, connector_id='rival-shop')
    assert e.value.sqlstate == '22023'
    assert admin.execute('select count(*) from control.nexloop_commercial_customer_links').fetchone()[0] == 0
    # A's recorder and read port (a real service credential of tenant A) work on A's record only.
    c.tick()
    record_a = c.record('payment', 'pay-x')
    assert record_a is not None
    assert admin.execute("select count(*) from ontology.objects where tenant_id=%s and type_name='CommercialRecord'", (TENANT_B,)).fetchone()[0] == 0
    reader = c.reader()
    assert reader.receipts() == {'verified': 1, 'rejected_signature': 1}
    key_of_b = admin.execute('select record_key from runtime.nexloop_commercial_records where tenant_id=%s', (TENANT_B,)).fetchone()[0]
    object_of_b = admin.execute('select object_id from runtime.nexloop_commercial_records where tenant_id=%s', (TENANT_B,)).fetchone()[0]
    for foreign in (key_of_b, object_of_b):
        try:
            assert reader.record(foreign) is None
        except Exception as error:  # a refusal or a not-found error is as good as None; B's data must not come back
            assert 'rival-shop' not in str(error)
