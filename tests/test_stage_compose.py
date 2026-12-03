"""NX-032 (L5 review 2026-10-11): the APP_HOST stage Compose example orchestrates every process of the connection budget, each with
its own secret files, the common hardening and a command its real argument parser accepts; the API's browser identity pool is a
budget entry; doctor --deploy-gate compares Compose and budget both ways. No container is started."""
import copy
import json
import os
import re
import shutil
import sys
import subprocess

import pytest
import yaml

from nexloop_eios.local_json_delivery import arguments as local_json_delivery_arguments
from nexloop_eios import background_services, connection_budget, deploy_checks, effect_worker, message_relay_cli, outbound_messages, runtime_worker
from nexloop_eios.browser_identity import open_browser_identity
from test_deploy_render import ROOT, STAGE, interpolate

sys.path.insert(0, str(ROOT / "scripts/deploy"))

BUDGET = json.loads((STAGE / 'connection-budget.v1.json').read_text())
SHARED = {'signing_key', 'pg_ca', 'host_ca', 'host_control_key', 'embedding_tariff'}  # + the owner's embedding tariff (2026-10-18)
FORBIDDEN_ENV = re.compile(r'^(MODEL_API_KEY|EMBEDDING_API_KEY|NEXLOOP_DATABASE_URL|MODEL_PROVIDER|NEXLOOP_TEST_.*|.*PASSWORD.*|.*_DSN|DATABASE_URL)$')


@pytest.fixture(scope='module')
def compose():
    return yaml.safe_load(interpolate((STAGE / 'compose.app.example.yaml').read_text(), STAGE / 'compose.app.env.example'))


def test_budget_registers_the_identity_pool_and_stays_within_60():
    result = connection_budget.evaluate(BUDGET)
    assert result['passed'] and result['details']['application_pool_total'] == 60  # NX-037: + webchat-delivery 2; outreach slice 5: + outreach-sender 1
    assert result['details']['services']['api-browser-identity'] == 4 and 'scheduler' not in result['details']['services']
    missing = copy.deepcopy(BUDGET)
    missing['services'] = [s for s in missing['services'] if s['name'] != 'api-browser-identity']
    assert connection_budget.evaluate(missing)['details']['missing_services'] == ['api-browser-identity']
    for bad in (0, 9):
        with pytest.raises(ValueError):
            with open_browser_identity('postgresql://unused', pool_max=bad):
                pass


def test_compose_and_budget_match_both_ways(compose):
    assert deploy_checks.compose_budget(BUDGET, compose) == {'checks': {'compose_matches_budget': True}, 'details': {'compose_budget': []}}
    cases = {
        'budget_entry_without_service:runtime-worker-synthetic': lambda c: c['services'].pop('runtime-worker-synthetic'),
        'synthetic_runtime_pools_differ:runtime-worker-synthetic': lambda c: c['services']['runtime-worker-synthetic']['environment'].update(NEX_EIOS_DB_POOL_MAX='3'),
        'budget_entry_without_service:incentive-issuer': lambda c: c['services'].pop('incentive-issuer'),
        'process_count_differs:api': lambda c: c['services'].pop('api-2'),
        'unlabelled_service:extra': lambda c: c['services'].update(extra={'image': 'x'}),
        'service_not_in_budget:mystery': lambda c: c['services'].update(mystery={'labels': {'nexloop.budget-service': 'mystery'}}),
    }
    for code, change in cases.items():
        bad = copy.deepcopy(compose)
        change(bad)
        assert code in deploy_checks.compose_budget(BUDGET, bad)['details']['compose_budget'], code
    empty_lane = {**BUDGET, 'synthetic': {'services': []}}
    assert 'service_not_in_budget:runtime-worker-synthetic' in deploy_checks.compose_budget(empty_lane, compose)['details']['compose_budget']
    without_lane = copy.deepcopy(compose)
    for name in ('runtime-worker-synthetic', 'agent-host-synthetic'):
        without_lane['services'].pop(name)
    assert deploy_checks.compose_budget(empty_lane, without_lane)['checks']['compose_matches_budget']


def test_every_service_is_hardened_and_holds_only_its_own_secrets(compose):
    services = compose['services']
    owners = {}
    for name, spec in services.items():
        if name not in ('runtime-worker-synthetic', 'agent-host-synthetic', 'app-net', 'agent-host', 'agent-link-relay', 'action-worker', 'webchat-delivery', 'claim-extraction-worker',
                        'claim-matcher', 'recall-indexer', 'world-glossary-translator'):
            assert spec['network_mode'] == 'service:app-net', name
        if name in ('claim-extraction-worker', 'claim-matcher', 'recall-indexer', 'world-glossary-translator'):
            # G-CLAIM-EGRESS: their own egress network (PG and the model allowlist only), never the application namespace; the
            # recall indexer joins them when it calls the embedding provider (owner 2026-10-18, option B).
            assert 'network_mode' not in spec and list(spec['networks']) == ['claim_egress'], name
        if name != 'app-net':
            assert spec['read_only'] is True and spec['cap_drop'] == ['ALL'], name
            assert spec['security_opt'] == ['no-new-privileges:true'] and not spec.get('ports'), name
        for key in (spec.get('environment') or {}):
            assert not FORBIDDEN_ENV.match(key), (name, key)
        for secret in spec.get('secrets', []):
            owners.setdefault(secret, set()).add(name)
    shared = {s for s, o in owners.items() if len(o) > 1}
    # The two API processes share their files, and so do the two relays (dispatcher 2026-10-13: same configuration, own vaults).
    # The extraction model file is also the world-glossary translator's (the owner shares the key, 2026-10-29); it stays in its directory.
    purge_secrets = {'synth_host_control_key', 'synth_host_ca'}
    assert all(owners[s] == {'retention-keeper', 'runtime-worker-synthetic'} for s in purge_secrets)
    assert shared <= SHARED | purge_secrets | {'pg_ca', 'claim_extraction_worker_model'} | {s for s in owners if s.startswith('api_') and owners[s] == {'api-1', 'api-2'}} \
        | {s for s in owners if s.startswith('message_relay_') and owners[s] == {'message-relay', 'message-relay-2'}}, shared
    assert set(services['agent-host']['secrets']) == {'host_cert', 'host_key', 'host_transport_key', 'guard_ca', 'host_guard_key', 'host_runtime_config', 'host_model_configuration', 'host_model_tariff', 'host_model_key'}
    # Model credentials only where a model is called; channel provider configuration only in the action worker.
    # The world-glossary translator uses the extraction worker's model file (the owner shares the key, 2026-10-29), never its DSN.
    assert owners['claim_extraction_worker_model'] == {'claim-extraction-worker', 'world-glossary-translator'} and owners['claim_matcher_model'] == {'claim-matcher'}
    assert set(services['world-glossary-translator']['secrets']) == {'world_glossary_translator_dsn', 'world_glossary_translator_pg_client_cert',
        'world_glossary_translator_pg_client_key', 'world_glossary_translator_credential', 'signing_key', 'pg_ca', 'claim_extraction_worker_model',
        'world_glossary_translator_tariff'}
    # The Host's tariff copy is readable by the Host's user only; the translator (10001) mounts its own copy, never the Host's file.
    assert owners['host_model_tariff'] == {'agent-host'}
    assert compose['secrets']['world_glossary_translator_tariff']['file'].endswith('/secrets/world-glossary-translator/model-tariff.cny.json')
    assert services['world-glossary-translator']['profiles'] == ['world-glossary'] and '--once' in services['world-glossary-translator']['command']
    # The embedding key only where embeddings are made; the tariff (no secret value) shared by those two.
    assert owners['recall_indexer_embedding'] == {'recall-indexer'} and owners['claim_matcher_embedding'] == {'claim-matcher'}
    assert owners['embedding_tariff'] == {'recall-indexer', 'claim-matcher'}
    # NX-037: every provider route's configuration, credential and CA only in the action worker (the enterprise credential
    # exists nowhere else); the delivery service holds its own files.
    assert {s for s, o in owners.items() if s.startswith('action_worker_') and 'provider' in s and o == {'action-worker'}} == {
        'action_worker_provider_routes', 'action_worker_webchat_provider', 'action_worker_webchat_provider_credential', 'action_worker_webchat_provider_ca',
        'action_worker_enterprise_provider', 'action_worker_enterprise_provider_credential', 'action_worker_enterprise_provider_ca'}
    assert not any('enterprise' in s for s in services['webchat-delivery']['secrets'])
    # Each secret file lives in its own service's directory (shared/ for the four shared ones).
    for secret, spec in compose['secrets'].items():
        directory = spec['file'].split('/secrets/')[1].split('/')[0]
        assert directory == 'shared' if secret in SHARED else directory != 'shared', secret
    env = (STAGE / 'compose.app.env.example').read_text()
    assert not [l for l in env.splitlines() if l and not l.startswith('#') and FORBIDDEN_ENV.match(l.split('=', 1)[0])]


PARSERS = {name: (lambda svc: lambda argv: background_services._parser(svc).parse_args(argv))(name) for name in background_services.SERVICES}
PARSERS.update({'retention-keeper': lambda argv: background_services._arguments('retention-keeper', argv),
                'message-relay': message_relay_cli.arguments, 'message-relay-2': message_relay_cli.arguments, 'outbound-recorder': outbound_messages._arguments, 'action-worker': effect_worker._arguments,
                'webchat-delivery': local_json_delivery_arguments,
                'runtime-worker-synthetic': runtime_worker._arguments, 'runtime-worker': runtime_worker._arguments})


def test_every_command_is_accepted_by_its_real_parser_and_names_only_its_own_secret_files(compose):
    services = compose['services']
    assert set(PARSERS) | {'api-1', 'api-2', 'agent-host-synthetic', 'domain-worker', 'gateway', 'agent-host', 'app-net', 'app-link-relay', 'agent-link-relay'} == set(services)
    for name, parse in PARSERS.items():
        command = services[name]['command']
        parse(command)  # raises SystemExit when a required argument is missing
        for value in command:
            if value.startswith('/run/secrets/'):
                assert value.split('/run/secrets/')[1] in services[name]['secrets'], (name, value)
    api = services['api-1']['command']
    assert api[api.index('--identity-pool-max') + 1] == '2' and api[api.index('--mode') + 1] == 'stage'
    assert 'python -m nexloop_eios.domain_worker' in services['domain-worker']['command'][0]


def test_operations_host_and_worker_keep_their_original_startup(compose):
    services = compose['services']
    for name in ('agent-host', 'runtime-worker'):
        for field in ('entrypoint', 'command'):
            assert 'loopback_relay' not in ' '.join(services[name].get(field, [])), (name, field)


def test_agent_host_has_its_own_namespace_and_only_two_relayed_links(compose):
    """NX-037 D4: the Agent Host is not in the application namespace; the agent link is internal; exactly two relay rules per side."""
    services = compose['services']
    host = services['agent-host']
    assert 'network_mode' not in host and set(host['networks']) == {'agent_egress', 'agent_link'}
    assert set(services['app-net']['networks']) == {'app', 'agent_link'} and compose['networks']['agent_link']['internal'] is True
    assert services['agent-link-relay']['network_mode'] == 'service:agent-host'
    from nexloop_eios.loopback_relay import parse_rule
    for name in ('app-link-relay', 'agent-link-relay'):
        command = services[name]['command']
        rules = [parse_rule(command[i + 1]) for i, a in enumerate(command) if a == '--rule']
        assert len(rules) == 2, name
    app_rules = [parse_rule(r) for r in services['app-link-relay']['command'][1::2]]
    assert {r[0][1] for r in app_rules} == {8100, 8200}  # Host control out, guard in; nothing else crosses


def test_the_relay_carries_end_to_end_tls_with_the_loopback_certificate(tmp_path):
    """Two relays in a chain (as across the two namespaces); the client still verifies the server's 127.0.0.1 certificate."""
    import asyncio, socket, ssl, threading, sys
    sys.path.insert(0, str(ROOT / 'scripts/deploy'))
    import issue_certs
    from nexloop_eios import loopback_relay
    issue_certs.root(tmp_path / 'root')
    issue_certs.intermediate(tmp_path / 'root', tmp_path / 'ca')
    issue_certs.leaf('server', tmp_path / 'ca', tmp_path / 'srv', 'host-loopback', sans=['IP:127.0.0.1'])
    server_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    server_ctx.load_cert_chain(tmp_path / 'srv/host-loopback.chain.crt', tmp_path / 'srv/host-loopback.key')
    def free():
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            return s.getsockname()[1]
    target, middle, front = free(), free(), free()
    listener = socket.socket(); listener.bind(('127.0.0.1', target)); listener.listen()
    def serve():
        conn, _ = listener.accept()
        with server_ctx.wrap_socket(conn, server_side=True) as tls:
            tls.sendall(tls.recv(64)[::-1])
    threading.Thread(target=serve, daemon=True).start()
    ready = threading.Event()
    rules = [loopback_relay.parse_rule(f'127.0.0.1:{front}=127.0.0.1:{middle}'), loopback_relay.parse_rule(f'127.0.0.1:{middle}=127.0.0.1:{target}')]
    threading.Thread(target=lambda: asyncio.run(loopback_relay.serve(rules, ready)), daemon=True).start()
    assert ready.wait(5)
    client_ctx = ssl.create_default_context(cafile=str(tmp_path / 'root/ca.crt'))
    with socket.create_connection(('127.0.0.1', front), timeout=5) as raw, client_ctx.wrap_socket(raw, server_hostname='127.0.0.1') as tls:
        tls.sendall(b'abc')
        assert tls.recv(64) == b'cba'
    listener.close()
    for bad in ('127.0.0.1:1', 'host:1=127.0.0.1:2', '127.0.0.1:0=127.0.0.1:2'):
        with pytest.raises(ValueError):
            loopback_relay.parse_rule(bad)


def test_every_context_produced_for_the_host_has_the_host_protocol(compose):
    """A message Run Context is built by the relay (v6 with --context-strategy, else v2) and by the reply guarantor's fallback
    (v6, its policy's strategy); the Host refuses any other protocol than its configured context_input_protocol."""
    host = json.loads((STAGE / 'agent-host.runtime-config.example.json').read_text())['context_input_protocol']
    strategies = {s['strategy_id']: s['protocol'] for s in json.loads((ROOT / 'deploy/configuration/context-strategies.v1.json').read_text())['strategies']}

    def option(command, name):
        return command[command.index(name) + 1] if name in command else None
    relay = compose['services']['message-relay']['command']
    strategy = option(relay, '--context-strategy')
    assert (strategies[strategy] if strategy else 'nexloop.context-pack.v2') == host
    policies = sorted((ROOT / 'deploy/configuration').glob('reply-guarantee.v*.json'), key=lambda p: int(p.stem.rsplit('.v', 1)[1]))
    fallback = json.loads(policies[-1].read_text())['fallback']['context_strategy']
    assert option(compose['services']['reply-guarantor']['command'], '--policy-file') and strategies[fallback] == host



def test_only_the_gateway_gets_one_capability_back(compose):
    """2026-10-15 first start: the caddy binary's file capability needs NET_BIND_SERVICE in the bounding set to exec at all."""
    added = {name: spec.get('cap_add') for name, spec in compose['services'].items() if spec.get('cap_add')}
    assert added == {'gateway': ['NET_BIND_SERVICE']}


def test_the_gateway_keeps_no_state_and_its_root_stays_read_only(compose):
    """S59: Caddy's storage is a small tmpfs at /data (locks only: auto_https off, certificates from secrets), /config is never
    written (persist_config off); the root stays read-only and the gateway has no persistent volume beyond the read-only Caddyfile."""
    gateway = compose['services']['gateway']
    assert gateway['read_only'] is True and gateway['tmpfs'] == ['/tmp', '/data:size=4m,mode=0700']
    assert [v for v in gateway['volumes'] if not str(v).endswith(':ro')] == []
    caddyfile = (STAGE / 'config/Caddyfile.template').read_text()
    globals_block = caddyfile[caddyfile.index('\n{\n') + 3:caddyfile.index('\n}\n')]
    assert {line.strip() for line in globals_block.splitlines()} == {'auto_https off', 'admin off', 'persist_config off'}


def test_the_real_dispatch_switch_is_one_compose_variable_closed_by_default_and_only_true_or_false():
    """Calibration gap 1 (2026-10-17): the deployment layer REAL_DISPATCH_ENABLED comes from the private compose env, default false;
    the x-service anchor and the Agent Host take the same variable and nothing else sets it; app-net extends real-dispatch.<value>.yaml,
    so a value other than true or false fails `docker compose config`."""
    text = (STAGE / 'compose.app.example.yaml').read_text()
    raw = yaml.safe_load(text)
    reference = '${REAL_DISPATCH_ENABLED:-false}'
    setters = sorted(name for name, s in raw['services'].items() if 'REAL_DISPATCH_ENABLED' in (s.get('environment') or {}))
    assert raw['x-service']['environment'] == {'REAL_DISPATCH_ENABLED': reference}
    assert raw['services']['agent-host']['environment'] == {'REAL_DISPATCH_ENABLED': reference}
    # Every other service carries it only through the anchor (YAML merge gives the same mapping).
    assert all(raw['services'][n]['environment']['REAL_DISPATCH_ENABLED'] == reference for n in setters)
    assert len(re.findall(r'^\s+REAL_DISPATCH_ENABLED:\s', text, re.M)) == 2 and text.count(reference) == 3
    assert raw['services']['app-net']['extends'] == {'file': 'real-dispatch.${REAL_DISPATCH_ENABLED:-false}.yaml', 'service': 'real-dispatch'}
    assert sorted(p.name for p in STAGE.glob('real-dispatch.*.yaml')) == ['real-dispatch.false.yaml', 'real-dispatch.true.yaml']
    env = STAGE / 'compose.app.env.example'
    assert 'REAL_DISPATCH_ENABLED=false' in env.read_text().splitlines()
    for overrides, want in (({}, 'false'), ({'REAL_DISPATCH_ENABLED': ''}, 'false'), ({'REAL_DISPATCH_ENABLED': 'true'}, 'true')):
        rendered = yaml.safe_load(interpolate(text, env, overrides))
        values = {s['environment']['REAL_DISPATCH_ENABLED'] for s in rendered['services'].values() if 'REAL_DISPATCH_ENABLED' in s.get('environment', {})}
        assert values == {want} and rendered['services']['app-net']['extends']['file'] == f'real-dispatch.{want}.yaml'
    docker = shutil.which('docker')
    if docker:
        def config(value):
            return subprocess.run([docker, 'compose', '-f', 'compose.app.example.yaml', '--env-file', 'compose.app.env.example', 'config', '--format', 'json'],
                                  cwd=STAGE, capture_output=True, text=True, timeout=60, env={**os.environ, 'REAL_DISPATCH_ENABLED': value})
        for value in ('false', 'true'):
            run = config(value)
            assert run.returncode == 0, run.stderr[-2000:]
            services = json.loads(run.stdout)['services']
            assert {n for n, s in services.items() if (s.get('environment') or {}).get('REAL_DISPATCH_ENABLED') == value} == set(services) - {'app-net', 'agent-host-synthetic', 'runtime-worker-synthetic'}
        for value in ('yes', '1', 'open'):
            assert config(value).returncode != 0, value


def test_the_remediation_switch_is_one_compose_variable_of_the_plan_reevaluator_closed_by_default():
    """NX-057 G2 (run-nx057-remediation-stage §4.2): the deployment layer REMEDIATION_ENABLED comes from the private compose env, default
    false, and only the plan reevaluator (the planner's process) gets it, beside the real dispatch switch it keeps from the anchor."""
    text = (STAGE / 'compose.app.example.yaml').read_text()
    raw = yaml.safe_load(text)
    reference = '${REMEDIATION_ENABLED:-false}'
    assert sorted(n for n, s in raw['services'].items() if 'REMEDIATION_ENABLED' in (s.get('environment') or {})) == ['plan-reevaluator']
    assert raw['services']['plan-reevaluator']['environment'] == {'REAL_DISPATCH_ENABLED': '${REAL_DISPATCH_ENABLED:-false}', 'REMEDIATION_ENABLED': reference,
                                                                  'NEXLOOP_CONTEXT_V7': '${NEXLOOP_CONTEXT_V7:-off}'}  # K4c, default off
    assert 'REMEDIATION_ENABLED' not in raw['x-service']['environment'] and text.count(reference) == 1
    env = STAGE / 'compose.app.env.example'
    assert 'REMEDIATION_ENABLED=false' in env.read_text().splitlines()
    for overrides, want in (({}, 'false'), ({'REMEDIATION_ENABLED': ''}, 'false'), ({'REMEDIATION_ENABLED': 'true'}, 'true')):
        rendered = yaml.safe_load(interpolate(text, env, overrides))
        assert rendered['services']['plan-reevaluator']['environment'] == {'REAL_DISPATCH_ENABLED': 'false', 'REMEDIATION_ENABLED': want, 'NEXLOOP_CONTEXT_V7': 'off'}
        assert all('REMEDIATION_ENABLED' not in (s.get('environment') or {}) for n, s in rendered['services'].items() if n != 'plan-reevaluator')
    docker = shutil.which('docker')
    if docker:
        run = subprocess.run([docker, 'compose', '-f', 'compose.app.example.yaml', '--env-file', 'compose.app.env.example', 'config', '--format', 'json'],
                             cwd=STAGE, capture_output=True, text=True, timeout=60, env={**os.environ, 'REMEDIATION_ENABLED': 'true'})
        assert run.returncode == 0, run.stderr[-2000:]
        services = json.loads(run.stdout)['services']
        assert {n for n, s in services.items() if (s.get('environment') or {}).get('REMEDIATION_ENABLED') == 'true'} == {'plan-reevaluator'}
        assert services['plan-reevaluator']['environment']['REAL_DISPATCH_ENABLED'] == 'false'


def test_the_calibration_run_entry_form_gets_what_it_reads_from_the_action_worker():
    """Calibration gap 2 (run-calibration-20261017 §2.1): the run entry runs in a one-off container with --network container:<action
    worker>, --volumes-from <action worker>:ro and --user 10001. That form holds only if the rendered Compose gives the action worker
    every file the run entry reads by container path (both provider files and the credential and CA files they name, as file
    secrets, i.e. bind mounts that --volumes-from carries), the action worker's files belong to 10001, the WebChat delivery whose
    health the guard GETs on 127.0.0.1 shares the action worker's namespace, and the switch variable is in its environment."""
    import provider_routes as P
    rendered = yaml.safe_load(interpolate((STAGE / 'compose.app.example.yaml').read_text(), STAGE / 'compose.app.env.example'))
    worker = rendered['services']['action-worker']
    mounted = set(worker['secrets'])
    for config_secret, credential, ca in P.CREDENTIALS.values():
        assert {config_secret, credential, ca} <= mounted
        assert all('file' in rendered['secrets'][name] for name in (config_secret, credential, ca))  # file secrets: bind mounts
    assert set(P.FILES) <= mounted
    assert rendered['services']['webchat-delivery']['network_mode'] == 'service:action-worker'
    assert worker['environment']['REAL_DISPATCH_ENABLED'] == 'false'
    spec = json.loads((STAGE / 'deploy-gate.app.example.json').read_text())
    assert spec['secret_uids']['action-worker'] == 10001 and 'user' not in worker  # the backend image's service user, 10001
    # The run entry's --webchat-provider-file and --enterprise-provider-file are these container paths.
    assert {f'/run/secrets/{name}' for name in ('action_worker_webchat_provider', 'action_worker_enterprise_provider')} <= {f'/run/secrets/{n}' for n in mounted}


def test_the_stage_compose_gives_the_sender_no_channel_credential():
    """L6: compose distributes no channel credential to the sender and runs it on the loopback provider only."""
    import yaml
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    service = yaml.safe_load((root / 'deploy/stage/compose.app.example.yaml').read_text())['services']['outreach-sender']
    assert sorted(service['secrets']) == sorted(['outreach_sender_dsn', 'outreach_sender_pg_client_cert', 'outreach_sender_pg_client_key',
                                                 'outreach_sender_credential', 'signing_key', 'pg_ca'])
    assert '--provider' not in service['command'] and '--real-channel-enabled' not in service['command']
    assert all(not str(v).startswith('${NEXLOOP_ROOT:?root}/secrets') for v in service['volumes'])
    community = yaml.safe_load((root / 'deploy/community/compose.test.yaml').read_text())['services']['outreach-sender']
    assert community['command'] == ['outreach-sender'] and not community.get('secrets')


def test_the_relay_context_strategy_is_one_compose_variable_of_both_relays_recent_plus_required_by_default():
    """run-s6-stage-prep §7 (A1): both message relays name their Context strategy through RELAY_CONTEXT_STRATEGY from the private compose
    env, default recent_plus_required; nothing else reads it, and an override reaches both relays and only them."""
    text = (STAGE / 'compose.app.example.yaml').read_text()
    reference = '${RELAY_CONTEXT_STRATEGY:-recent_plus_required}'
    relays = {'message-relay', 'message-relay-2'}
    assert text.count(reference) == 2 and text.count('RELAY_CONTEXT_STRATEGY') == 2
    env = STAGE / 'compose.app.env.example'
    assert 'RELAY_CONTEXT_STRATEGY=recent_plus_required' in env.read_text().splitlines()

    def strategies(rendered):
        found = {}
        for name, service in rendered['services'].items():
            command = [str(c) for c in (service.get('command') or [])]
            if '--context-strategy' in command:
                found[name] = command[command.index('--context-strategy') + 1]
        return found
    for overrides, want in (({}, 'recent_plus_required'), ({'RELAY_CONTEXT_STRATEGY': ''}, 'recent_plus_required'),
                            ({'RELAY_CONTEXT_STRATEGY': 'ontology_hybrid'}, 'ontology_hybrid')):
        assert strategies(yaml.safe_load(interpolate(text, env, overrides))) == dict.fromkeys(relays, want)
    raw = yaml.safe_load(text)
    without = {k: v for k, v in raw['services'].items() if k not in relays}
    assert 'RELAY_CONTEXT_STRATEGY' not in json.dumps(without)
    docker = shutil.which('docker')
    if docker:
        run = subprocess.run([docker, 'compose', '-f', 'compose.app.example.yaml', '--env-file', 'compose.app.env.example', 'config', '--format', 'json'],
                             cwd=STAGE, capture_output=True, text=True, timeout=60, env={**os.environ, 'RELAY_CONTEXT_STRATEGY': 'ontology_hybrid'})
        assert run.returncode == 0, run.stderr[-2000:]
        assert strategies(json.loads(run.stdout)) == dict.fromkeys(relays, 'ontology_hybrid')


def test_synthetic_lane_has_only_its_two_peers_and_its_own_secrets(compose):
    from nexloop_eios.loopback_relay import parse_rule
    import shlex

    lane = {'runtime-worker-synthetic', 'agent-host-synthetic'}
    services = compose['services']
    assert {name for name, s in services.items() if 'synth_lane' in s.get('networks', {})} == lane
    listeners, destinations = {}, {}
    for name in lane:
        s = services[name]
        assert set(s['networks']) == {'synth_lane'} and 'network_mode' not in s
        assert s['dns'] == ['127.0.0.1'] and not s.get('ports')
        assert s['image'] == services[name.removesuffix('-synthetic')]['image']
        for secret in s['secrets']:
            assert f'/secrets/{name}/' in compose['secrets'][secret]['file']
        assert s['healthcheck']['test'][-1] == ('8200' if name == 'runtime-worker-synthetic' else '8100')
        script = s['entrypoint'][2]
        line = next(line for line in script.splitlines() if '--rule' in line)
        args = shlex.split(line)
        rules = [parse_rule(args[i + 1]) for i, arg in enumerate(args) if arg == '--rule']
        assert len(rules) == 2
        listen, target = zip(*rules)
        listeners[name], destinations[name] = set(listen), set(target)
    worker, host = services['runtime-worker-synthetic'], services['agent-host-synthetic']
    assert worker['volumes'] == ['/srv/nexloop/data/artifacts-synthetic:/var/lib/nexloop/artifacts']
    assert host['volumes'][0] == '/srv/nexloop/data/runtime-synthetic:/private/runtime'
    keeper = services['retention-keeper']
    assert '/srv/nexloop/data/artifacts-synthetic:/var/lib/nexloop/artifacts-synthetic' in keeper['volumes']
    keeper_args = PARSERS['retention-keeper'](keeper['command'])
    assert list(map(str, keeper_args.additional_artifact_root)) == ['/var/lib/nexloop/artifacts-synthetic']
    assert str(keeper_args.synthetic_host_socket) == '/synthetic-purge/purge.sock'
    assert host['command'][-2:] == ['--purge-socket', str(keeper_args.synthetic_host_socket)]
    assert host['volumes'][1] == {'type': 'bind', 'source': '/srv/nexloop/data/synthetic-purge-socket', 'target': '/synthetic-purge',
                                  'bind': {'create_host_path': False}}
    assert keeper['volumes'][-1] == {**host['volumes'][1], 'read_only': True}
    assert {'synth_host_control_key', 'synth_host_ca'} <= set(keeper['secrets'])
    assert keeper['network_mode'] == 'service:app-net' and not keeper.get('networks')
    assert {name for name, service in services.items() if 'synthetic-purge-socket' in str(service.get('volumes', []))} == {'agent-host-synthetic', 'retention-keeper'}
    with pytest.raises(SystemExit) as partial:
        PARSERS['retention-keeper'](keeper['command'][:-2])
    assert partial.value.code == 2
    worker_guard = (worker['networks']['synth_lane']['ipv4_address'], 8200)
    host_control = (host['networks']['synth_lane']['ipv4_address'], 8100)
    assert listeners['runtime-worker-synthetic'] == {('127.0.0.1', 8100), worker_guard}
    assert destinations['runtime-worker-synthetic'] == {host_control, ('127.0.0.1', 8200)}
    assert listeners['agent-host-synthetic'] == {('127.0.0.1', 8200), host_control}
    assert destinations['agent-host-synthetic'] == {worker_guard, ('127.0.0.1', 8100)}
    assert set(host['secrets']) == {'synth_host_cert', 'synth_host_key', 'synth_host_transport_key',
                                   'synth_guard_ca', 'synth_host_guard_key', 'synth_host_runtime_config'}
    args = runtime_worker._arguments(worker['command'])
    assert args.queue == 'synthetic' and args.guard_workers == args.dispatch_loops == 1
    pool_max = int(worker['environment']['NEX_EIOS_DB_POOL_MAX'])
    assert pool_max == 2 == connection_budget.evaluate(BUDGET)['details']['synthetic_services']['runtime-worker-synthetic']
    text = (STAGE / 'compose.app.example.yaml').read_text()
    for setting, wanted in [('', 'check'), ('enforce', 'enforce')]:
        rendered = yaml.safe_load(interpolate(text, STAGE / 'compose.app.env.example', {'NEXLOOP_LANE_QUEUE_ENFORCE': setting}))
        assert rendered['services']['runtime-worker-synthetic']['environment']['NEXLOOP_LANE_QUEUE_ENFORCE'] == wanted


def test_synthetic_host_configuration_only_names_mounted_guard_files(compose):
    cfg = json.loads((STAGE / 'agent-host-synthetic.runtime-config.example.json').read_text())
    assert cfg['runtime_profile'] == 'deterministic-test'
    assert set(cfg) == {'runtime_profile', 'guard_url', 'guard_key_file', 'guard_ca_file', 'cost_currency',
                        'effect_tools', 'deterministic_protocols', 'plan_outcome_tool', 'maximum_active_runs', 'run_admission_wait_ms'}
    assert cfg['guard_url'] == 'https://127.0.0.1:8200/internal/v1/runtime/authorize'
    mounts = compose['services']['agent-host-synthetic']['secrets']
    assert all(cfg[k].removeprefix('/run/secrets/') in mounts for k in ('guard_key_file', 'guard_ca_file'))
