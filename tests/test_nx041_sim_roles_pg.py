"""NX-041 S6c (design D3; L6 nx041-s6-review 1.2; plan option b): the simulation process group's own database roles.

- nexloop_sim_worker, nexloop_sim_guard and nexloop_sim_api are login roles with no privilege and no membership: none inherits a
  real grant. Each executes exactly the security definer functions of its list (the whitelist below); a new grant fails this test
  until the list is changed on purpose (to be corrected by a track_functions trace once D10 is decided).
- In the functions that check the caller's role by name, a simulation role counts as its real counterpart for a sim:/shadow: world
  only; for real, test or any other world every check refuses. Real roles behave exactly as before.
- The runtime worker and its guard connect as their own simulation roles in the simulation group (the guard in child processes
  with its own DSN); the real group is unchanged.
"""
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from nexloop_eios import runtime_guard_worker, runtime_worker
from nexloop_eios.assembly import APPLICATION_ROLES, RUNTIME_GUARD_ROLES, RUNTIME_WORKER_ROLES
from nexloop_eios.bootstrap import bootstrap

ROOT = Path(__file__).resolve().parents[1]
COMMON = {'authz.nexloop_service_identity_snapshot(text,text)', 'authz.nexloop_load_authority_facts(text,text,jsonb)',
          'authz.nexloop_load_authority_fact_snapshot(text,text,text,text[])', 'authz.nexloop_verify_backend_signer(text,text,text)',
          'authz.nexloop_record_process_sample(text,text,text,timestamp with time zone,integer,jsonb)',
          'runtime.nexloop_erasure_permits(text,text,text,jsonb,jsonb)'}  # granted to public (0129): true only for the owner's own transaction
WHITELIST = {
    'nexloop_sim_worker': COMMON | {'authz.nexloop_shadow_decision_record(text,text,jsonb)',  # NX-043 X3: shadow decisions, recorded only
                                    'authz.nexloop_role_run_hint(text,text)', 'authz.nexloop_read_action_bundle(text,text,text,text)', 'authz.nexloop_queue_command(text,text,text,text,text)', 'authz.nexloop_runtime_activation_command(text,text,text,text,text)',
                                    'authz.nexloop_runtime_activation_hint(text,text,text)', 'authz.nexloop_run_tool_timing(text,text,uuid)',
                                    # 0310 (AT-046 stage 2026-10-22): the owner-control re-check of its dispatch (ControlPlane.prepare_run_dispatch).
                                    'authz.nexloop_assert_task_dispatch_controls(text,text,text)', 'authz.nexloop_bind_run_goal(text,text,uuid,text,integer)',
                                    'authz.nexloop_budget_status(text,text,text)', 'authz.nexloop_reserve_budget(text,text,text,text,text,text,text)'},
    'nexloop_sim_guard': COMMON | {'authz.nexloop_role_run_hint(text,text)', 'authz.nexloop_read_action_bundle(text,text,text,text)', 'authz.nexloop_runtime_activation_command(text,text,text,text,text)', 'authz.nexloop_runtime_activation_hint(text,text,text)',
                                   'authz.nexloop_record_run_tool_timing(text,text,uuid,numeric)', 'authz.nexloop_sim_effect_submit(text,text,jsonb)',
                                   'authz.nexloop_sim_effect_query(text,text,uuid)'},
    # review 1.3: the shared entries only, plus the Host's simulation context (its migration grants it after S6c).
    # sim context by reference (0270): register only; the assembler is no longer granted directly (least privilege).
    'nexloop_sim_api': COMMON | {'authz.nexloop_twin_sample(text,text,text,integer,text,integer)',  # NX-042 T2 (0279)
                                 'authz.nexloop_sim_context_register(text,text,uuid,text,integer)',
                                 # D10 wiring (0273): the simulation intake issues, accepts and registers its world's Runs.
                                 'authz.nexloop_issue_run_credential(text,text,text,text)', 'authz.nexloop_queue_command(text,text,text,text,text)',
                                 'authz.nexloop_read_action_bundle(text,text,text,text)', 'authz.nexloop_role_run_hint(text,text)',
                                 'authz.nexloop_reply_fallback_command(text,text,text,text,text)',  # ADR-048 (0457)
                                 'authz.nexloop_runtime_activation_command(text,text,text,text,text)'},
}
SIM = 'sim:' + str(uuid.uuid4())
SAMPLE = ('host', 'agent-host', 'sim-1', {'active_runs': 0})


@pytest.fixture
def db(admin, pg):
    bootstrap(admin)
    return admin, pg


def connect(pg, role):
    return psycopg.connect(make_conninfo(pg, user=role), autocommit=True)


def test_the_simulation_roles_hold_no_privilege_membership_or_real_grant_and_exactly_their_whitelist(db):
    admin, _ = db
    for role, expected in WHITELIST.items():
        attrs = admin.execute("""select rolcanlogin,rolsuper,rolcreaterole,rolcreatedb,rolreplication,rolbypassrls,rolinherit,
            (select count(*) from pg_auth_members m where m.member=r.oid) from pg_roles r where rolname=%s""", (role,)).fetchone()
        assert attrs == (True, False, False, False, False, False, False, 0), role
        executable = {r[0] for r in admin.execute("""select p.oid::regprocedure::text from pg_proc p join pg_namespace n on n.oid=p.pronamespace
            where n.nspname in ('authz','control','runtime','ontology','extensions','eios','public') and p.prosecdef and has_function_privilege(%s,p.oid,'execute')""",
                                                  (role,)).fetchall()}
        assert executable == expected, (role, sorted(executable ^ expected))
        # No table, sequence or view of the application schemas is directly readable or writable - except the migration revision list
        # (versions and checksums), which every backend reads when it opens (D10 wiring, 0273; as the real roles, 0002).
        assert admin.execute("""select count(*) from pg_class c join pg_namespace n on n.oid=c.relnamespace where n.nspname in ('authz','control','runtime','ontology')
            and c.relkind in ('r','p','v','m','S') and (has_table_privilege(%s,c.oid,'select') or has_table_privilege(%s,c.oid,'insert'))
            and c.oid<>'control.schema_migrations'::regclass""",
                             (role, role)).fetchone()[0] == 0
    assert {'nexloop_sim_worker', 'nexloop_sim_guard', 'nexloop_sim_api'} <= APPLICATION_ROLES
    # The real roles' grants are untouched by these roles: nothing the real worker executes is new to it here.
    assert admin.execute("select has_function_privilege('nexloop_domain_worker','authz.nexloop_app_role(text)','execute')").fetchone()[0] is False


def test_sim_api_can_execute_only_the_public_reply_fallback_entry(db):
    _, pg = db
    with connect(pg, 'nexloop_sim_api') as c:
        args = ('0' * 64, SIM, '{}', '', '{}')
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match='plan port unavailable'):
            c.execute('select authz.nexloop_reply_fallback_command(%s,%s,%s,%s,%s)', args)
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match='permission denied for function'):
            c.execute('select authz.nexloop_reply_fallback_command_before_lane_v0457(%s,%s,%s,%s,%s)', args)


def test_a_simulation_role_counts_as_its_real_counterpart_for_a_simulation_world_only(db):
    _, pg = db
    with connect(pg, 'nexloop_sim_worker') as c:
        # Real or test world: the role check itself refuses (before any credential lookup).
        for world in ('real', 'test', 'simulation'):
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match='tool timing unavailable'):
                c.execute('select authz.nexloop_run_tool_timing(%s,%s,%s)', ('0' * 64, world, uuid.uuid4()))
        # A simulation world: the role check passes and the credential check refuses the bogus digest.
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match='authentication denied'):
            c.execute('select authz.nexloop_run_tool_timing(%s,%s,%s)', ('0' * 64, SIM, uuid.uuid4()))
        c.execute('select authz.nexloop_record_process_sample(%s,%s,%s,now(),60,%s)', (*SAMPLE[:3], psycopg.types.json.Jsonb(SAMPLE[3])))
        for name in ('authz.nexloop_record_run_tool_timing(%s,%s,%s,1)', 'authz.nexloop_sim_effect_submit(%s,%s,%s)'):  # not on its list
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match='permission denied'):
                c.execute('select ' + name, ('0' * 64, SIM, uuid.uuid4() if 'timing' in name else psycopg.types.json.Jsonb({})))
    with connect(pg, 'nexloop_sim_guard') as c:
        for world in ('real', 'test'):
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match='tool timing unavailable'):
                c.execute('select authz.nexloop_record_run_tool_timing(%s,%s,%s,1)', ('0' * 64, world, uuid.uuid4()))
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match='stand-in: unavailable'):
                c.execute('select authz.nexloop_sim_effect_query(%s,%s,%s)', ('0' * 64, world, uuid.uuid4()))
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match='authentication denied'):
            c.execute('select authz.nexloop_record_run_tool_timing(%s,%s,%s,1)', ('0' * 64, SIM, uuid.uuid4()))
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match='permission denied'):
            c.execute("select authz.nexloop_queue_command('x','x','x','x','x')")  # the guard never touches the queue
    for role in ('nexloop_sim_worker', 'nexloop_sim_guard', 'nexloop_sim_api'):
        with connect(pg, role) as c:
            for fn in ("authz.nexloop_real_dispatch_summary()", "authz.nexloop_service_readiness()", "authz.nexloop_restore_readiness()"):
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    c.execute('select ' + fn)


def test_the_real_roles_are_unchanged(db):
    _, pg = db
    with connect(pg, 'nexloop_domain_worker') as c:
        # The role check passes in every world as before; the credential check refuses the bogus digest.
        for world in ('real', 'test', SIM):
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match='authentication denied'):
                c.execute('select authz.nexloop_run_tool_timing(%s,%s,%s)', ('0' * 64, world, uuid.uuid4()))
        c.execute('select authz.nexloop_record_process_sample(%s,%s,%s,now(),60,%s)', (*SAMPLE[:3], psycopg.types.json.Jsonb(SAMPLE[3])))
    with connect(pg, 'nexloop_api') as c, pytest.raises(psycopg.errors.InsufficientPrivilege, match='tool timing unavailable|permission denied'):
        c.execute('select authz.nexloop_run_tool_timing(%s,%s,%s)', ('0' * 64, 'real', uuid.uuid4()))


WORKER = ['--database-url-file', '/nonexistent/dsn', '--signing-key-file', '/nonexistent/k', '--service-credential-file', '/nonexistent/c',
          '--artifact-root', '/nonexistent/a', '--host-control-key-file', '/nonexistent/h', '--host-ca-file', '/nonexistent/ca',
          '--guard-key-file', '/nonexistent/g', '--guard-certificate-file', '/nonexistent/gc', '--guard-tls-key-file', '/nonexistent/gt',
          '--queue', 'operations', '--host-origin', 'https://127.0.0.1:20000', '--guard-port', '20001']


def test_the_simulation_runtime_worker_needs_its_guard_dsn_and_guard_children_the_real_one_never_takes_them():
    sim = ['--world', SIM, '--world-group', 'simulation']
    args = runtime_worker._arguments(WORKER + sim + ['--guard-database-url-file', '/nonexistent/guard', '--guard-workers', '2'])
    assert (str(args.guard_database_url_file), args.guard_workers) == ('/nonexistent/guard', 2)
    assert runtime_worker._arguments(WORKER + ['--world', 'real']).guard_database_url_file is None
    for bad in (sim, sim + ['--guard-database-url-file', '/x'], sim + ['--guard-workers', '2'],
                ['--world', 'real', '--guard-database-url-file', '/x', '--guard-workers', '2']):
        with pytest.raises(SystemExit) as refused:
            runtime_worker._arguments(WORKER + bad)
        assert refused.value.code == 2, bad
    assert RUNTIME_WORKER_ROLES == {'real': {'nexloop_domain_worker', 'nexloop_scheduler'}, 'simulation': {'nexloop_sim_worker'}}
    assert RUNTIME_GUARD_ROLES == {'real': {'nexloop_domain_worker', 'nexloop_scheduler'}, 'simulation': {'nexloop_sim_guard'}}
    assert runtime_guard_worker.GuardFiles.__dataclass_fields__['world_group'].default == 'real'


def test_the_simulation_compose_project_uses_only_simulation_roles():
    import yaml
    project = yaml.safe_load((ROOT / 'deploy/stage/compose.simulation.example.yaml').read_text())
    worker = project['services']['sim-runtime-worker']
    command = worker['command']
    assert command[command.index('--database-url-file') + 1] == '/run/secrets/sim_worker_dsn'
    assert command[command.index('--guard-database-url-file') + 1] == '/run/secrets/sim_guard_dsn'
    assert int(command[command.index('--guard-workers') + 1]) >= 2
    dsns = {name for service in project['services'].values() for name in service.get('secrets', []) if name.endswith('_dsn')}
    assert dsns == {'sim_worker_dsn', 'sim_guard_dsn', 'sim_stand_in_worker_dsn', 'sim_files_dsn'}


ROLE_CHECKED = ('authz.nexloop_queue_command_before_refusals_v0150', 'authz.nexloop_runtime_activation_command_v0037', 'authz.nexloop_runtime_activation_hint',
                'authz.nexloop_run_tool_timing', 'authz.nexloop_record_run_tool_timing', 'authz.nexloop_record_process_sample',
                'authz.nexloop_sim_effect_submit', 'authz.nexloop_sim_effect_query')


def test_the_role_checked_functions_differ_from_their_latest_earlier_definition_only_in_the_role_check():
    """Integration guard (as S5's): each of the eight bodies, authz.nexloop_app_role(...) read back as session_user, equals the latest
    earlier definition at the integration head (a function created by a rename: the renamed function's last body). A branch that
    changes one of them earlier (as L6's 0262 review fixes did for the stand-in submit) makes this fail until the body is re-copied;
    later migrations that redefine one keep the role check."""
    import re
    from pathlib import Path
    migrations = sorted((Path(__file__).resolve().parents[1] / 'packages/eios-core/src/eios/migrations').glob('0*.sql'))
    own = next(m for m in migrations if m.name.endswith('_nx041_sim_roles.sql'))
    defines = lambda name: re.compile(r'create\s+(?:or\s+replace\s+)?function\s+' + re.escape(name) + r'\s*\(', re.I)  # noqa: E731

    def body(source, start):
        m = re.compile(r'\bas\s+(\$[A-Za-z_]*\$)', re.I).search(source, start)
        return source[m.end():source.index(m.group(1), m.end())]

    def latest(name, before, position=None):
        """The last body of name before migration `before` (and before `position` inside it, if given), following a rename back to the
        function it was renamed from."""
        short = name.split('.')[1]
        for m in reversed([m for m in migrations if m.name < before or (position is not None and m.name == before)]):
            text = m.read_text()
            limit = position if m.name == before else len(text)
            events = [(e.start(), 'define', e) for e in defines(name).finditer(text) if e.start() < limit]
            events += [(e.start(), 'rename', e) for e in re.finditer(r'alter\s+function\s+(authz\.[a-z0-9_]+)\s*\([^)]*\)\s*rename\s+to\s+' + short + r'\b', text, re.I)
                       if e.start() < limit]
            if events:
                _, kind, e = max(events, key=lambda x: x[0])
                return body(text, e.end()) if kind == 'define' else latest(e.group(1).lower(), m.name, e.start())
        raise AssertionError(f'{name}: no earlier definition')

    text = own.read_text()
    # L6's 0262 review fixes stay in the stand-in submit as S6c redefines it: N4 (one open intent per business digest) and the frozen
    # outcome seed (decision A).
    submit = body(text, defines('authz.nexloop_sim_effect_submit').search(text).end())
    assert "'stand-in: business_intent_open'" in submit and 'outcome_seed' in submit and 'v_seed' in submit
    for name in ROLE_CHECKED:
        converted = re.sub(r'authz\.nexloop_app_role\((?:p_world|null)\)|authz\.nexloop_app_role_unscoped\(\)', 'session_user',
                           body(text, defines(name).search(text).end()))
        if name == 'authz.nexloop_record_process_sample':
            # S6c review 1.5, the one other allowed change: a simulation role's samples go to their own table.
            converted, n = re.subn(r"\n -- Review 1\.5: a simulation role's samples.*?\n end if;", '', converted, flags=re.S)
            assert n == 1, name
        assert 'nexloop_app_role' in body(text, defines(name).search(text).end()), name  # app_role(p_world) or app_role_unscoped()
        assert converted == latest(name, own.name), f'{name}: differs from its latest earlier definition beyond the role check'
        for m in (m for m in migrations if m.name > own.name):
            for again in defines(name).finditer(m.read_text()):
                assert 'nexloop_app_role' in body(m.read_text(), again.end()), (name, m.name)
    # The Host's simulation context (after S6c): S7b's entry with the same single change, from S7b's latest body.
    host = next(m for m in migrations if m.name.endswith('_nx041_host_sim_context.sql'))
    name = 'authz.nexloop_sim_context_command'
    redefined = body(host.read_text(), defines(name).search(host.read_text()).end())
    assert 'nexloop_app_role' in redefined
    assert re.sub(r'authz\.nexloop_app_role\(p_world\)', 'session_user', redefined) == latest(name, host.name), name


@pytest.mark.pg_empty  # starts from an empty cluster (tests/conftest.py)
def test_roles_made_before_the_migration_are_brought_to_their_shape(admin):
    """Review 1.2 (as S4 N2): same-named roles with other attributes, a membership and table privileges end with exactly the declared
    shape and only their whitelist."""
    for role in WHITELIST:
        admin.execute(f'drop role if exists {role}')
        admin.execute(f'create role {role} nologin inherit createdb bypassrls')
        admin.execute(f'grant pg_read_all_data to {role}')
    bootstrap(admin)
    for role, expected in WHITELIST.items():
        attrs = admin.execute("""select rolcanlogin,rolinherit,rolcreatedb,rolcreaterole,rolsuper,rolreplication,rolbypassrls,
            (select count(*) from pg_auth_members m where m.member=r.oid) from pg_roles r where rolname=%s""", (role,)).fetchone()
        assert attrs == (True, False, False, False, False, False, False, 0), (role, attrs)
        executable = {r[0] for r in admin.execute("""select p.oid::regprocedure::text from pg_proc p join pg_namespace n on n.oid=p.pronamespace
            where n.nspname in ('authz','control','runtime','ontology','extensions','eios','public') and p.prosecdef and has_function_privilege(%s,p.oid,'execute')""",
                                                  (role,)).fetchall()}
        assert executable == expected, (role, sorted(executable ^ expected))
        assert not admin.execute("select has_table_privilege(%s,'runtime.nexloop_process_samples','select')", (role,)).fetchone()[0]


def test_a_null_world_is_never_a_simulation_world_and_simulation_samples_stay_apart(db):
    """Review 2.3: with p_world NULL a simulation role is refused by every world-scoped role check. Review 1.5: a simulation role's
    process samples land in runtime.nexloop_sim_process_samples only; real roles' samples in the real table as before."""
    admin, pg = db
    with connect(pg, 'nexloop_sim_worker') as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match='tool timing unavailable'):
            c.execute('select authz.nexloop_run_tool_timing(%s,%s,%s)', ('0' * 64, None, uuid.uuid4()))
        c.execute('select authz.nexloop_record_process_sample(%s,%s,%s,now(),60,%s)', ('host', 'agent-host', 'shared-instance', psycopg.types.json.Jsonb({'active_runs': 7})))
    with connect(pg, 'nexloop_sim_guard') as c:
        with pytest.raises(psycopg.errors.InsufficientPrivilege, match='tool timing unavailable'):
            c.execute('select authz.nexloop_record_run_tool_timing(%s,%s,%s,1)', ('0' * 64, None, uuid.uuid4()))
    with connect(pg, 'nexloop_domain_worker') as c:
        c.execute('select authz.nexloop_record_process_sample(%s,%s,%s,now(),60,%s)', ('host', 'agent-host', 'shared-instance', psycopg.types.json.Jsonb({'active_runs': 1})))
    real = admin.execute("select sample->>'active_runs' from runtime.nexloop_process_samples where instance='shared-instance'").fetchall()
    sim = admin.execute("select role,world_group,sample->>'active_runs' from runtime.nexloop_sim_process_samples where instance='shared-instance'").fetchall()
    assert real == [('1',)] and sim == [('nexloop_sim_worker', 'simulation', '7')]  # the sim value never masks or joins the real one
    assert admin.execute("select prosrc not like '%app_role(null)%' and prosrc like '%app_role_unscoped()%' from pg_proc where oid="
                         "'authz.nexloop_record_process_sample(text,text,text,timestamptz,integer,jsonb)'::regprocedure").fetchone()[0]


def _role_block():
    migration = next((ROOT / 'packages/eios-core/src/eios/migrations').glob('*_nx041_sim_roles.sql')).read_text()
    start = migration.index('do $$declare r text;m text;s text;cur pg_roles;begin')
    return migration[start:migration.index('end $$;', start) + len('end $$;')]


def test_a_createrole_only_migration_role_runs_the_role_block_and_fails_closed_on_what_it_cannot_clear(db):
    """Re-verify F1: the stage migrates as the image's superuser, but the role block changes an attribute only when it is wrong, so
    a non-superuser migration role (CREATEROLE, acting as the objects' owner) passes when the roles are in shape; a wrong elevated
    attribute it cannot clear stops the migration instead of being left in place."""
    admin, pg = db
    admin.execute('drop role if exists synthetic_createrole_migrator')
    admin.execute('create role synthetic_createrole_migrator login createrole nosuperuser')
    for role in WHITELIST:
        admin.execute(f'grant {role} to synthetic_createrole_migrator with admin option')  # PG 16+: CREATEROLE manages roles it administers
        admin.execute(f'revoke {role} from synthetic_createrole_migrator')
        admin.execute(f'grant {role} to synthetic_createrole_migrator with admin option, inherit false, set false')
    # A migration role that is not a superuser still acts as the objects' owner (it creates and alters them as nexloop_owner), so
    # it may revoke what was granted on them; what it lacks is the superuser's power over elevated role attributes.
    admin.execute('grant nexloop_owner to synthetic_createrole_migrator with inherit true')
    block = _role_block()
    with connect(pg, 'synthetic_createrole_migrator') as c:
        assert c.execute('select rolsuper from pg_roles where rolname=current_user').fetchone()[0] is False
        c.execute(block)  # the roles are in shape: no alter needs a superuser, nothing fails
    for role in WHITELIST:
        assert admin.execute('select rolcanlogin,rolinherit,rolsuper,rolbypassrls from pg_roles where rolname=%s', (role,)).fetchone() == (True, False, False, False)
    admin.execute('alter role nexloop_sim_worker bypassrls')
    with connect(pg, 'synthetic_createrole_migrator') as c, pytest.raises(psycopg.errors.InsufficientPrivilege):
        c.execute(block)
    admin.execute('alter role nexloop_sim_worker nobypassrls')


def test_a_simulation_role_with_a_real_credential_digest_reads_nothing_of_real(db):
    """D10 grants review P1 (L2): read_action_bundle and role_run_hint refuse a simulation role for a real or test world even with a
    real credential's digest in hand (S6c's second defence, 0275); the real role with the same call passes that check (it fails only
    later, on the unsigned request) - the refusal is the role's, not the request's."""
    import hashlib
    from authority_fixture import seed_authority
    from support.tenants import TENANT_A
    admin, pg = db
    token, _ = seed_authority(admin, TENANT_A, 'eios:artifact:' + 'r' * 32, world='real', identity_suffix='-p1-real')
    digest = hashlib.sha256(token.encode()).hexdigest()
    calls = (('select authz.nexloop_read_action_bundle(%s,%s,%s,%s)', (digest, '{}', '')), ('select authz.nexloop_role_run_hint(%s,%s)', (digest,)))
    for sql, args in calls:
        for role in ('nexloop_sim_api', 'nexloop_sim_worker', 'nexloop_sim_guard'):
            for world in ('real', 'test'):
                params = (args[0], world, *args[1:])
                with connect(pg, role) as c, pytest.raises(psycopg.errors.InsufficientPrivilege, match='simulation role outside its world'):
                    c.execute(sql, params)
        with connect(pg, 'nexloop_api') as c, pytest.raises(psycopg.Error) as later:  # positive control: the real role passes the check
            c.execute(sql, (args[0], 'real', *args[1:]))
        assert 'simulation role outside its world' not in str(later.value)


def test_no_invoker_function_is_reachable_by_a_simulation_role(db):
    """D10 grants review P3 (L2): the whitelist compares security definer functions; this compares the rest. In every application
    schema a simulation role can use (usage granted: authz, control since D10), no invoker (non-definer) function is executable by it
    - a function created by the bootstrap role and left executable by PUBLIC (0003's default revoke covers only nexloop_owner's own
    creations) would show up here. Runtime and ontology are checked too, should a usage grant ever be added."""
    admin, _ = db
    for role in WHITELIST:
        reachable = admin.execute("""select p.oid::regprocedure::text from pg_proc p join pg_namespace n on n.oid=p.pronamespace
            where n.nspname in ('authz','control','runtime','ontology') and not p.prosecdef and has_function_privilege(%s,p.oid,'execute')
            and has_schema_privilege(%s,n.oid,'usage') order by 1""", (role, role)).fetchall()
        assert reachable == [], (role, reachable)
    # Positive control: the probe sees an invoker function left executable by PUBLIC (made so for the check, then dropped).
    # (Measured: a function the bootstrap role creates today is not PUBLIC-executable by default - the default privileges revoke it.)
    admin.execute("create function control.zz_p3_probe() returns int language sql as 'select 1'")
    admin.execute('grant execute on function control.zz_p3_probe() to public')  # a forgotten revoke, simulated
    try:
        assert admin.execute("""select count(*) from pg_proc p where p.oid='control.zz_p3_probe()'::regprocedure
            and has_function_privilege('nexloop_sim_api',p.oid,'execute') and has_schema_privilege('nexloop_sim_api','control','usage')""").fetchone()[0] == 1
    finally:
        admin.execute('drop function control.zz_p3_probe()')


DISPATCH_CONTROLS = (('authz.nexloop_assert_task_dispatch_controls(%s,%s,%s)', ('task-1',)),
                     ('authz.nexloop_bind_run_goal(%s,%s,%s,%s,%s)', ('00000000-0000-4000-8000-000000000001', 'goal-1', 1)),
                     ('authz.nexloop_budget_status(%s,%s,%s)', ('model',)),
                     ('authz.nexloop_reserve_budget(%s,%s,%s,%s,%s,%s,%s)', ('model', 'run:x', '1', 'CNY', 'run:x')))


@pytest.mark.parametrize('world', ['real', 'test'])
def test_the_dispatch_control_entries_refuse_the_simulation_worker_outside_its_world(db, world):
    """L6 batch-12 review 2.1 (0310): the four entries the simulation worker may execute for its dispatch refuse it for a real or test
    world before reading any credential - whatever digest it holds (a real credential's included) - while a real worker calling the
    same entries for its own world never meets that refusal (its app_role is its session_user)."""
    _, pg = db
    digest = 'a' * 64
    for sql, args in DISPATCH_CONTROLS:
        with connect(pg, 'nexloop_sim_worker') as c:
            with pytest.raises(psycopg.errors.InsufficientPrivilege, match='simulation role outside its world'):
                c.execute('select ' + sql, (digest, world, *args))
        with connect(pg, 'nexloop_domain_worker') as c:
            with pytest.raises(psycopg.Error) as other:
                c.execute('select ' + sql, (digest, world, *args))
            assert 'simulation role outside its world' not in str(other.value), sql  # refused later, for its unknown digest
