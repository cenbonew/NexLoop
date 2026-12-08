"""NX-032 slice 2: the remaining deploy-gate checks of the doctor — guard = 4 and every running PG process registered, port
bindings, roles, secret distribution, before/after inventory — and `nexloop-doctor --deploy-gate` over a full synthetic spec.
Synthetic inventories and temporary directories; roles on a disposable PostgreSQL 18; no server is contacted."""
import copy
import json
import os
import sys
from pathlib import Path

import pytest
import yaml

from nexloop_eios import deploy_checks
from nexloop_eios.bootstrap import bootstrap
from nexloop_eios.stage_render import load_env

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/deploy'))
import inventory  # noqa: E402
from test_deploy_render import interpolate  # noqa: E402
from test_deploy_tls import pki  # noqa: E402,F401

BUDGET = json.loads((ROOT / 'deploy/stage/connection-budget.v1.json').read_text())


@pytest.fixture
def stage(tmp_path):
    path = tmp_path / 'stage.env'
    path.write_text((ROOT / 'deploy/stage/stage.env.example').read_text())
    path.chmod(0o600)
    return path


def running(**changes):
    services = {s['name']: {'processes': s['processes'], 'pg': True} for s in [*BUDGET['services'], *BUDGET['synthetic']['services']]}
    services['runtime-worker']['guard_children'] = 4
    services['caddy'] = {'processes': 1, 'pg': False}
    for name, value in changes.items():
        services[name] = value
    # G-APP-SUBNET: the running firewall networks with the subnets of stage.env.example.
    stage = dict(l.split('=', 1) for l in (ROOT / 'deploy/stage/stage.env.example').read_text().splitlines() if l and not l.startswith('#'))
    networks = {n: [stage[v]] for n, v in deploy_checks.FIREWALL_NETWORKS.items()}
    return {'services': services, 'networks': networks}


def test_guard_is_exactly_four_and_every_running_pg_process_is_registered():
    ok = deploy_checks.guard_and_registration(BUDGET, running())
    assert all(ok['checks'].values()) and ok['details']['process_shape']['guard_workers'] == {'runtime-worker': 4}
    two = copy.deepcopy(BUDGET)
    next(s for s in two['services'] if s['name'] == 'runtime-worker')['guard_workers'] = 2
    assert deploy_checks.guard_and_registration(two, running())['checks']['guard_workers_exact'] is False
    stray = deploy_checks.guard_and_registration(BUDGET, running(**{'mystery-service': {'processes': 1, 'pg': True}}))
    assert stray['checks']['running_processes_registered'] is False and stray['details']['process_shape']['unregistered'] == ['mystery-service']
    assert deploy_checks.guard_and_registration(BUDGET, running(api={'processes': 3, 'pg': True}))['details']['process_shape']['over_declared'] == ['api']
    assert deploy_checks.guard_and_registration(BUDGET, running(**{'runtime-worker': {'processes': 1, 'pg': True, 'guard_children': 3}}))['checks'][
        'running_guard_children_exact'] is False
    missing = copy.deepcopy(BUDGET)
    missing['services'] = [s for s in missing['services'] if s['name'] != 'incentive-issuer']
    assert deploy_checks.guard_and_registration(missing, running())['checks']['budget_all_required_declared'] is False
    assert deploy_checks.guard_and_registration(BUDGET, None)['checks']['running_processes_registered'] is False  # not provided = not passed


def listen(address, port, owner='nexloop'):
    return {'address': address, 'port': port, 'owner': owner}


def test_port_bindings_follow_the_plan_on_both_hosts(stage):
    s = load_env(stage)
    app_ok = [listen(s['APP_HOST_ADDR'], 8443), listen(s['APP_HOST_ADDR'], 8080), listen('127.0.0.1', 8100), listen('127.0.0.1', 8200),
              listen('0.0.0.0', 22, 'other')]
    assert deploy_checks.port_bindings(app_ok, s, 'app')['checks']['port_bindings'] is True
    cases = {
        'internal_port_not_loopback:HOST_INTERNAL_PORT': app_ok[:2] + [listen(s['APP_HOST_ADDR'], 8100)],
        'public_port_wrong_address:GATEWAY_HTTPS_PORT': [listen('192.0.2.99', 8443), app_ok[1]],
        'nexloop_wildcard_bind': app_ok + [listen('0.0.0.0', 9999)],
        'public_port_not_listening:GATEWAY_REDIRECT_PORT': [app_ok[0]],
    }
    for code, listening in cases.items():
        assert code in deploy_checks.port_bindings(listening, s, 'app')['details']['port_bindings'], code
    data_ok = [listen(s['DATA_HOST_ADDR'], 55432), listen(s['DATA_HOST_ADDR'], 56379)]
    assert deploy_checks.port_bindings(data_ok, s, 'data')['checks']['port_bindings'] is True
    assert 'public_port_wrong_address:PG_PORT' in deploy_checks.port_bindings([listen('0.0.0.0', 55432)], s, 'data')['details']['port_bindings']
    # Before deployment: a planned port held by an existing service is a conflict (D7: change the private env, not that service).
    before = [listen('0.0.0.0', 55432, 'other')]
    assert deploy_checks.port_bindings(before, s, 'data', before_deploy=True)['details']['port_bindings'] == ['port_conflict:PG_PORT']
    assert deploy_checks.port_bindings([], s, 'data', before_deploy=True)['checks']['port_bindings'] is True


def test_roles_have_no_superpowers_and_bootstrap_identities_are_disabled(admin):
    bootstrap(admin)
    with admin.transaction():
        out = deploy_checks.roles(admin, disabled=('nexloop_owner',))
    assert out['checks'] == {'application_roles_unprivileged': True, 'bootstrap_identities_disabled': True}
    # The disposable cluster's own superuser login is the bootstrap identity here: enabled login is reported.
    assert deploy_checks.roles(admin, disabled=('nexloop_bootstrap',))['details']['roles']['bootstrap_login_enabled'] == ['nexloop_bootstrap']
    admin.execute('create role nexloop_rogue login createrole')
    out = deploy_checks.roles(admin, disabled=('nexloop_owner',))
    assert out['checks']['application_roles_unprivileged'] is False and out['details']['roles']['privileged'] == ['nexloop_rogue']


def secret_tree(root):
    for service, files in {'api-oidc': [], 'api': ['dsn', 'pg-client.key', 'pg-client.crt'], 'runtime-worker': ['dsn', 'guard.key'],
                           'agent-host': ['server.crt', 'server.key', 'transport.key', 'guard-ca.crt'], 'shared': ['signing.key']}.items():
        d = root / service
        d.mkdir(mode=0o700, parents=True)
        for f in files:
            (d / f).write_text('synthetic')
            (d / f).chmod(0o600)
    return root


def delivery_profile_files(compose, root):
    """Synthetic host files behind the delivery profile check (deploy_checks.delivery_provider_profile): the routes file, the webchat
    provider config and one CA copy for each side, owned by the test user (the uids default to the file owner)."""
    ca = '-----BEGIN CERTIFICATE-----\nsynthetic\n-----END CERTIFICATE-----\n'
    origin = next(c for c in map(str, compose['services']['webchat-delivery']['command']) if c.startswith('https://'))
    files = {'action_worker_provider_routes': json.dumps({'schema': 'nexloop-effect-provider-routes/1',
                                                          'routes': {'nexloop.service.request': '/run/secrets/action_worker_webchat_provider'}}),
             'action_worker_webchat_provider': json.dumps({'origin': origin, 'credential_file': '/run/secrets/action_worker_webchat_provider_credential',
                                                           'ca_file': '/run/secrets/action_worker_webchat_provider_ca', 'timeout': 2}),
             'action_worker_webchat_provider_ca': ca, 'webchat_delivery_provider_ca': ca}
    for name, text in files.items():
        path = root / name.split('_')[0] / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o600)
        compose['secrets'][name] = {'file': str(path)}
    return compose


def app_compose():
    return yaml.safe_load(interpolate((ROOT / 'deploy/stage/compose.app.example.yaml').read_text(), ROOT / 'deploy/stage/compose.app.env.example'))


@pytest.mark.parametrize(
    ('state', 'problem'),
    [
        ('empty', None),
        ('installed', None),
        ('0755', 'directory_permissions:api-oidc'),
        ('nested', 'not_regular_file:api-oidc'),
        ('0644', 'file_permissions:api-oidc'),
        ('missing', 'directory_missing:api-oidc'),
        ('wrong_owner', 'directory_owner:api-oidc'),
    ],
)
def test_api_oidc_secret_directory(tmp_path, state, problem):
    root = secret_tree(tmp_path / 'secrets')
    directory = root / 'api-oidc'
    uid = (root / 'api').stat().st_uid
    if state in ('installed', '0644'):
        for name in ('oidc-providers.json', 'oidc-client-secret'):
            file = directory / name
            file.touch(mode=0o600)
            assert file.stat().st_uid == uid
        if state == '0644':
            file.chmod(0o644)
    elif state == '0755':
        directory.chmod(0o755)
    elif state == 'nested':
        (directory / 'nested').mkdir()
    elif state == 'missing':
        directory.rmdir()
    result = deploy_checks.secret_distribution(root, compose=app_compose(), uids={'api': uid, 'api-oidc': uid + (state == 'wrong_owner')})
    assert result['checks']['secret_distribution'] is (problem is None)
    assert result['details']['secrets']['problems'] == ([problem] if problem else [])


def test_secret_distribution_and_the_rendered_compose(tmp_path):
    root = secret_tree(tmp_path / 'secrets')
    compose = app_compose()
    ok = deploy_checks.secret_distribution(root, compose=compose)
    assert ok['checks'] == {'secret_distribution': True, 'real_dispatch_closed': True}, ok
    problems = {
        'agent_host_holds_service_secret': lambda: (root / 'agent-host' / 'dsn').write_text('x') or (root / 'agent-host' / 'dsn').chmod(0o600),
        'file_permissions:api': lambda: (root / 'api' / 'dsn').chmod(0o644),
        'directory_permissions:shared': lambda: (root / 'shared').chmod(0o755),
    }
    for code, inject in problems.items():
        root = secret_tree(tmp_path / ('s-' + code.split(':')[0]))
        inject()
        assert code in deploy_checks.secret_distribution(root)['details']['secrets']['problems'], code
    root = secret_tree(tmp_path / 's-link')
    (root / 'api' / 'link').symlink_to(root / 'api' / 'dsn')
    assert 'not_regular_file:api' in deploy_checks.secret_distribution(root)['details']['secrets']['problems']
    root = secret_tree(tmp_path / 's-hard')
    os.link(root / 'api' / 'dsn', root / 'api' / 'dsn-copy')
    assert 'hard_linked:api' in deploy_checks.secret_distribution(root)['details']['secrets']['problems']
    root = secret_tree(tmp_path / 's-compose')
    bad = copy.deepcopy(compose)
    # The YAML anchor shares one environment mapping between services: each change gets its own copy.
    bad['services']['api-1']['environment'] = {**bad['services']['api-1']['environment'], 'DATABASE_URL': 'postgresql://synthetic'}
    bad['services']['agent-host']['secrets'] = [*bad['services']['agent-host']['secrets'], 'api_dsn']
    bad['services']['action-worker']['environment'] = {**bad['services']['action-worker']['environment'], 'REAL_DISPATCH_ENABLED': 'true'}
    out = deploy_checks.secret_distribution(root, compose=bad)
    assert {'secret_in_environment:api-1', 'agent_host_mounts_service_secret'} <= set(out['details']['secrets']['problems'])
    assert out['checks']['real_dispatch_closed'] is False and out['details']['secrets']['dispatch_open'] == ['action-worker']
    assert 'postgresql://synthetic' not in json.dumps(out)


SS = """LISTEN 0 4096 0.0.0.0:22 0.0.0.0:*
LISTEN 0 4096 [::]:22 [::]:*
LISTEN 0 511 127.0.0.1:631 0.0.0.0:*
LISTEN 0 4096 192.0.2.20:55432 0.0.0.0:*
"""
RULESET = "table inet filter {\n chain input { type filter hook input priority 0; }\n}\n"
NEXLOOP_TABLE = "table inet nexloop_stage {\n chain forward { drop }\n}\n"


def inv(phase, *, extra_containers=None, ruleset=RULESET, ss=SS, units='ssh.service loaded active running\n'):
    containers = {'existing-db': {'image': 'example/db@sha256:' + 'a' * 64}, **(extra_containers or {})}
    return {'phase': phase, 'listening': inventory.parse_ss(ss, planned={55432, 56379}, phase=phase), 'containers': containers,
            'compose_projects': {'existing': {}}, 'units': inventory.parse_lines(units), 'data_directories': {'existing-data': {}},
            'firewall_without_nexloop_sha256': inventory.firewall_hash(ruleset)}


def test_inventory_allows_only_nexloop_additions():
    before = inv('before', ss=SS.replace('192.0.2.20:55432', '192.0.2.20:15432'))
    assert before['listening']['192.0.2.20:15432']['owner'] == 'other' and before['listening'][':::22']['address'] == '::'
    after = inv('after', extra_containers={'nexloop-data-postgres-1': {'image': 'n@sha256:' + 'b' * 64}}, ruleset=RULESET + NEXLOOP_TABLE,
                ss=SS.replace('192.0.2.20:55432', '192.0.2.20:15432') + 'LISTEN 0 4096 192.0.2.20:55432 0.0.0.0:*\n')
    after['compose_projects']['nexloop-data'] = {}
    after['data_directories']['nexloop:/srv/nexloop'] = {}
    ok = deploy_checks.inventory_compare(before, after)
    assert ok['checks']['existing_services_unchanged'] is True and ok['details']['inventory']['added']['containers'] == 1
    changed = copy.deepcopy(after)
    changed['containers']['existing-db']['image'] = 'example/db@sha256:' + 'c' * 64
    assert deploy_checks.inventory_compare(before, changed)['details']['inventory']['problems'] == ['changed:containers']
    removed = copy.deepcopy(after)
    removed['units'] = {}
    assert deploy_checks.inventory_compare(before, removed)['details']['inventory']['problems'] == ['removed:units']
    foreign = copy.deepcopy(after)
    foreign['containers']['someone-else'] = {'image': 'x'}
    assert deploy_checks.inventory_compare(before, foreign)['details']['inventory']['problems'] == ['non_nexloop_addition:containers']
    firewall = copy.deepcopy(after)
    firewall['firewall_without_nexloop_sha256'] = inventory.firewall_hash(RULESET.replace('priority 0', 'priority 1') + NEXLOOP_TABLE)
    assert deploy_checks.inventory_compare(before, firewall)['details']['inventory']['problems'] == ['changed:firewall']
    assert '192.0.2.20' not in json.dumps(deploy_checks.inventory_compare(before, foreign))


def test_doctor_deploy_gate_runs_every_check_and_fails_on_a_missing_input(pki, stage, tmp_path, admin, pg, capsys):
    bootstrap(admin)
    private = lambda name, value: (p := tmp_path / name, p.write_text(value if isinstance(value, str) else json.dumps(value)), p.chmod(0o600), str(p))[-1]
    s = load_env(stage)
    before = inv('before', ss='LISTEN 0 4096 0.0.0.0:22 0.0.0.0:*\n')
    after = copy.deepcopy(before)
    after['listening'].update({f"{s['APP_HOST_ADDR']}:8443": listen(s['APP_HOST_ADDR'], 8443), f"{s['APP_HOST_ADDR']}:8080": listen(s['APP_HOST_ADDR'], 8080),
                               '127.0.0.1:8100': listen('127.0.0.1', 8100), '127.0.0.1:8200': listen('127.0.0.1', 8200)})
    after['containers']['nexloop-app-api-1'] = {'image': 'n@sha256:' + 'b' * 64}
    dsn_text = ('host=data.stage.invalid port=55432 dbname=nexloop_stage user=nexloop_api sslmode=verify-full sslrootcert=/run/secrets/pg_ca '
                'sslcert=/run/secrets/c sslkey=/run/secrets/k')
    tls_spec = {'ca': str(pki / 'root/ca.crt'), 'valkey_conf': str(ROOT / 'deploy/stage/config/valkey.conf.template'),
                'certificates': [{'name': 'pg-server', 'chain': str(pki / 'pg/pg-server.chain.crt'), 'key': str(pki / 'pg/pg-server.key'), 'purpose': 'server',
                                  'names': ['127.0.0.1']}],
                'dsn_files': [{'name': 'api', 'path': private('api.dsn', dsn_text)}]}
    gate_compose = delivery_profile_files(app_compose(), tmp_path / 'delivery')
    secrets_root = secret_tree(tmp_path / 'secrets')
    tariff = (ROOT / 'deploy/configuration/model-tariffs/deepseek-flash.cny.v1.json').read_bytes()
    for service in ('agent-host', 'world-glossary-translator'):  # the original and the translator's copy, the same bytes
        (secrets_root / service).mkdir(mode=0o700, exist_ok=True)
        (secrets_root / service / 'model-tariff.cny.json').write_bytes(tariff)
        (secrets_root / service / 'model-tariff.cny.json').chmod(0o600)
    gate_compose['secrets']['world_glossary_translator_tariff']['file'] = str(secrets_root / 'world-glossary-translator/model-tariff.cny.json')
    gate_compose['secrets']['synth_host_control_key']['file'] = private('synthetic-client.key', 'a'*64)
    gate_compose['secrets']['synth_host_transport_key']['file'] = private('synthetic-server.key', 'a'*64)
    gate_compose['secrets']['synth_host_ca']['file'] = str(pki / 'root/ca.crt')
    Path(gate_compose['secrets']['synth_host_ca']['file']).chmod(0o600)
    host_config = private('agent-host.json', json.dumps(json.loads((ROOT / 'deploy/stage/agent-host.runtime-config.example.json').read_text())))
    spec = {'host_role': 'app', 'stage_env': str(stage), 'connection_budget': str(ROOT / 'deploy/stage/connection-budget.v1.json'),
            'running': private('running.json', running()), 'inventory_before': private('before.json', before), 'inventory_after': private('after.json', after),
            'secret_root': str(secrets_root), 'compose_json': private('compose.json', gate_compose), 'tls_spec': private('tls.json', tls_spec),
            'roles_database_url_file': private('roles.dsn', pg), 'disabled_roles': ['nexloop_owner'], 'agent_host_config': host_config}
    from nexloop_eios.doctor import main
    sys.argv = ['nexloop-doctor', '--deploy-gate', private('gate.json', spec)]
    code = main()
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and all(out['checks'].values()), {k: v for k, v in out['checks'].items() if not v}
    assert {'guard_workers_exact', 'running_processes_registered', 'port_bindings', 'planned_ports_free_before', 'application_roles_unprivileged',
            'secret_distribution', 'real_dispatch_closed', 'existing_services_unchanged', 'tls_certificates', 'tls_dsn_verify_full',
            'agent_host_concurrency', 'glossary_tariff_copy_matches', 'synthetic_purge_configuration'} <= set(out['checks'])
    assert out['details']['glossary_tariff_copy'] == 'sha256_equal'
    text = json.dumps(out)
    assert s['APP_HOST_ADDR'] not in text and str(pki) not in text and 'data.stage.invalid' not in text
    spec.pop('running')
    sys.argv = ['nexloop-doctor', '--deploy-gate', private('gate2.json', spec)]
    assert main() == 1
    out = json.loads(capsys.readouterr().out)
    assert out['checks']['input_provided:running'] is False and out['checks']['running_processes_registered'] is False


def test_the_firewall_networks_have_the_stage_env_subnets_declared_and_running(stage):
    """G-APP-SUBNET: every Compose network the APP_HOST nft rules match by source CIDR (app, effect_egress, agent_egress) has exactly
    the stage.env subnet in the rendered Compose and in the running project; anything else, or no running input, fails. Details name
    networks only, never addresses."""
    from nexloop_eios import stage_render
    values = stage_render.load_env(stage)
    ok = deploy_checks.firewall_networks(values, app_compose(), running())
    assert ok['checks'] == {'compose_networks_match_firewall': True, 'running_networks_match_firewall': True}, ok
    unfixed = app_compose()
    unfixed['networks']['app'] = {}  # the 1fcc2d6 Compose: Docker picks the subnet
    bad = deploy_checks.firewall_networks(values, unfixed, running())
    assert bad['checks']['compose_networks_match_firewall'] is False and bad['details']['firewall_networks']['compose_networks'] == ['subnet_differs:app']
    picked = running()
    picked['networks']['app'] = ['192.0.2.0/24']  # a network created before the fix, never recreated
    live = deploy_checks.firewall_networks(values, app_compose(), picked)
    assert live['checks'] == {'compose_networks_match_firewall': True, 'running_networks_match_firewall': False}
    assert live['details']['firewall_networks']['running_networks'] == ['subnet_differs:app'] and '192.0.2.0' not in json.dumps(live)
    old = deploy_checks.firewall_networks(values, app_compose(), {'services': {}})
    assert old['checks']['running_networks_match_firewall'] is False and old['details']['firewall_networks']['running_networks'] == ['not_provided']


def test_synthetic_purge_gate_requires_the_socket_and_matching_secrets(tmp_path):
    compose = app_compose()
    secrets = {'synth_host_control_key': 'a'*64, 'synth_host_transport_key': 'a'*64, 'synth_host_ca': 'test CA'}
    for name, value in secrets.items():
        path = tmp_path / name
        path.write_text(value)
        path.chmod(0o600)
        compose['secrets'][name]['file'] = str(path)
    check = lambda: deploy_checks.synthetic_purge_configuration(compose)
    assert check()['checks'] == {'synthetic_purge_configuration': True}
    for name in ('agent-host-synthetic', 'retention-keeper'):
        compose['services'][name]['volumes'][-1]['bind'] = {}  # normalized Compose JSON
    assert check()['checks'] == {'synthetic_purge_configuration': True}
    (tmp_path/'synth_host_transport_key').write_text('b'*64)
    assert check()['details']['synthetic_purge_configuration'] == ['synthetic_purge_key_mismatch']
    keeper = compose['services']['retention-keeper']
    keeper['command'] = keeper['command'][:-2]
    keeper['volumes'][-1]['read_only'] = False
    assert check()['details']['synthetic_purge_configuration'] == [
        'synthetic_purge_arguments', 'synthetic_purge_socket_mounts', 'synthetic_purge_key_mismatch']


def test_the_glossary_tariff_copy_must_match_the_agent_hosts_tariff(tmp_path):
    """L6 S13 (release 54): the translator's copy of the tariff and the Agent Host's original have the same sha256; either missing,
    unreadable by its owner uid or different fails. No translator (no service, no directory) passes, named as such."""
    root = secret_tree(tmp_path / 'secrets')
    tariff = (ROOT / 'deploy/configuration/model-tariffs/deepseek-flash.cny.v1.json').read_bytes()
    uid = os.geteuid()
    check = lambda compose=None, uids=None: deploy_checks.glossary_tariff_copy(root, compose, uids)
    result = lambda r: (r['checks']['glossary_tariff_copy_matches'], r['details']['glossary_tariff_copy'])
    assert result(check()) == (True, 'translator_not_configured')
    # The service in the Compose with its own copy mounted: both files are required.
    compose = app_compose()
    compose['secrets']['glossary_tariff'] = {'file': str(root / 'world-glossary-translator/model-tariff.cny.json')}
    command = compose['services'][deploy_checks.TRANSLATOR]['command']
    command[command.index('--tariff-file') + 1] = '/run/secrets/glossary_tariff'
    assert result(check(compose)) == (False, 'original_missing')
    (root / 'agent-host' / 'model-tariff.cny.json').write_bytes(tariff)
    (root / 'agent-host' / 'model-tariff.cny.json').chmod(0o600)
    assert result(check(compose)) == (False, 'copy_missing')
    copy_path = root / deploy_checks.TRANSLATOR / 'model-tariff.cny.json'
    copy_path.parent.mkdir(mode=0o700)
    copy_path.write_bytes(tariff)
    copy_path.chmod(0o640)
    assert result(check(compose)) == (False, 'copy_permissions')
    copy_path.chmod(0o600)
    assert result(check(compose, {'agent-host': uid, deploy_checks.TRANSLATOR: uid})) == (True, 'sha256_equal')
    assert result(check(compose, {'agent-host': uid + 1, deploy_checks.TRANSLATOR: uid})) == (False, 'original_owner_differs')
    copy_path.write_bytes(tariff.replace(b'"version"', b'"version" ', 1))
    assert result(check(compose)) == (False, 'sha256_differs')
    # Without the service in the Compose (a profile left out of the rendering), the directory alone makes it configured.
    del compose['services'][deploy_checks.TRANSLATOR]
    assert result(check(compose)) == (False, 'sha256_differs')
    copy_path.write_bytes(tariff)
    assert result(check(compose)) == (True, 'sha256_equal')
    # The example Compose mounts the translator's own copy (world_glossary_translator_tariff), compared by its full path (S15).
    example = app_compose()
    assert result(check(example)) == (False, 'translator_tariff_elsewhere')  # the example's root is not this secret_root
    example['secrets']['world_glossary_translator_tariff']['file'] = '/elsewhere/world-glossary-translator/model-tariff.cny.json'  # same last parts
    assert result(check(example)) == (False, 'translator_tariff_elsewhere')
    example['secrets']['world_glossary_translator_tariff']['file'] = str(copy_path)
    assert result(check(example)) == (True, 'sha256_equal')
    # Mounting the original itself leaves no copy to drift.
    command = example['services'][deploy_checks.TRANSLATOR]['command']
    command[command.index('--tariff-file') + 1] = '/run/secrets/host_model_tariff'
    example['secrets']['host_model_tariff']['file'] = str(root / 'agent-host/model-tariff.cny.json')
    assert result(check(example)) == (True, 'translator_reads_original')
    command[command.index('--tariff-file') + 1] = '/run/secrets/embedding_tariff'
    assert result(check(example)) == (False, 'translator_tariff_elsewhere')
    del command[command.index('--tariff-file'):command.index('--tariff-file') + 2]
    assert result(check(example)) == (False, 'translator_tariff_not_mounted')


@pytest.mark.parametrize('reserved, fits', [(3, True), (4, False), (None, False)])
def test_both_doctor_paths_use_live_server_capacity(tmp_path, monkeypatch, reserved, fits):
    from unittest.mock import MagicMock
    import psycopg
    from nexloop_eios import doctor

    dsn = tmp_path / 'roles.dsn'
    dsn.write_text('dbname=unused')
    dsn.chmod(0o600)
    settings = {'show max_connections': '80', 'show superuser_reserved_connections': str(reserved)}
    connection = MagicMock()

    def execute(sql):
        if sql == 'show superuser_reserved_connections' and reserved is None:
            raise psycopg.OperationalError('setting unavailable')
        cursor = MagicMock()
        cursor.fetchone.return_value = (settings.get(sql),)
        return cursor

    connection.execute.side_effect = execute
    connection.__enter__.return_value = connection
    monkeypatch.setattr(psycopg, 'connect', lambda *args, **kwargs: connection)
    monkeypatch.setattr(deploy_checks, 'roles', lambda *args, **kwargs: {'checks': {}, 'details': {}})
    path = ROOT / 'deploy/stage/connection-budget.v1.json'
    cli = doctor.connection_budget(budget_file=path, database_url=dsn.read_text())
    gate = deploy_checks.deploy_gate({'host_role': 'app', 'connection_budget': str(path), 'roles_database_url_file': str(dsn)})
    for report in (cli, gate):
        checks = report['checks']
        assert checks['connection_budget_total'] and checks['simulation_connection_budget_total']
        assert checks['synthetic_connection_budget_total'] and checks['server_capacity'] is fits
    assert cli['details']['connection_budget'] == gate['details']['connection_budget']
