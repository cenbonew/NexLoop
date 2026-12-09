"""NX-032 slice 0: the whitelist renderer and the stage templates (Compose for DATA_HOST and APP_HOST, pg_hba, PostgreSQL, Valkey,
firewall). Synthetic test values only; nothing connects anywhere."""
import json
import ipaddress
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / 'deploy/stage'
from nexloop_eios import stage_render as render  # noqa: E402

TEMPLATES = sorted([*(STAGE / 'config').glob('*.template'), *(STAGE / 'firewall').glob('*.template')])


@pytest.fixture
def env(tmp_path):
    path = tmp_path / 'stage.env'
    path.write_text((STAGE / 'stage.env.example').read_text())
    path.chmod(0o600)
    return path


def test_every_placeholder_is_whitelisted_and_every_template_renders_completely(env, tmp_path):
    assert {p.name for p in TEMPLATES} == {'pg_hba.conf.template', 'postgresql.conf.template', 'valkey.conf.template', 'Caddyfile.template',
                                           'data-host.nft.template', 'app-host.nft.template'}
    values = render.load_env(env)
    for template in TEMPLATES:
        used = set(render.PLACEHOLDER.findall(template.read_text()))
        assert used <= set(render.PARAMETERS) | render.DERIVED_PARAMETERS, template.name
        out = tmp_path / template.name.removesuffix('.template')
        assert render.main(['--env', str(env), '--template', str(template), '--out', str(out)]) == 0
        assert not re.search(r'__[A-Z0-9_]+__', out.read_text()), template.name
    hba = (tmp_path / 'pg_hba.conf').read_text()
    assert f"hostssl nexloop_stage {values['APP_PG_ROLES']} {values['APP_HOST_ADDR']}/32 scram-sha-256 clientcert=verify-full" in hba
    lines = [l for l in hba.splitlines() if l and not l.startswith('#')]
    assert lines[-4:] == [l for l in lines if 'reject' in l] and all('reject' in l for l in lines[-4:]) and lines[-4].startswith('hostnossl')
    assert not any(re.search(r'\b(trust|password|md5)\b', l) for l in lines)
    valkey = (tmp_path / 'valkey.conf').read_text()
    assert 'port 0' in valkey and 'tls-auth-clients yes' in valkey and 'maxmemory 512mb' in valkey
    pg = (tmp_path / 'postgresql.conf').read_text()
    assert "ssl = on" in pg and "ssl_min_protocol_version = 'TLSv1.3'" in pg and "ssl_ca_file = '/run/tls/ca.crt'" in pg
    data_fw = (tmp_path / 'data-host.nft').read_text()
    assert 'table inet nexloop_stage' in data_fw and f"ip saddr {values['APP_HOST_ADDR']} accept" in data_fw
    assert '#ct original' in data_fw  # the management window stays commented by default


def test_the_renderer_refuses_unknown_missing_and_malformed_values(env, tmp_path, capsys):
    good = env.read_text()
    bad_values = {'APP_HOST_ADDR': '0.0.0.0/0', 'TRUSTED_LAN_CIDR': '192.0.2.1/24', 'PG_PORT': '5432; drop', 'NEXLOOP_ROOT': '/srv/../etc',
                  'APP_PG_ROLES': 'all', 'VALKEY_MAXMEMORY': '1 gb', 'MODEL_PROVIDER_ALLOWLIST': '203.0.113.5,example.invalid',
                  'DATA_HOST_NAME': 'host name', 'MIGRATION_PG_ROLE': 'postgres'}
    for key, value in bad_values.items():
        env.write_text(re.sub(rf'^{key}=.*$', f'{key}={value}', good, flags=re.M))
        with pytest.raises(render.Refused, match=key):
            render.load_env(env)
    env.write_text(good + 'EXTRA_PARAMETER=1\n')
    with pytest.raises(render.Refused, match='EXTRA_PARAMETER'):
        render.load_env(env)
    env.write_text(good)
    env.chmod(0o644)
    with pytest.raises(render.Refused, match='0600'):
        render.load_env(env)
    env.chmod(0o600)
    values = render.load_env(env)
    with pytest.raises(render.Refused, match='UNKNOWN_THING'):
        render.render('listen __UNKNOWN_THING__\n', values)
    with pytest.raises(render.Refused, match='GUARD_PORT'):
        render.render('port __GUARD_PORT__\n', {k: v for k, v in values.items() if k != 'GUARD_PORT'})
    template = tmp_path / 'x.template'
    template.write_text('port __PG_PORT__\n')
    out = tmp_path / 'x'
    out.write_text('existing')
    assert render.main(['--env', str(env), '--template', str(template), '--out', str(out)]) == 2
    printed = capsys.readouterr().out
    assert 'output exists' in printed and values['APP_HOST_ADDR'] not in printed  # parameter names only, never values


def compose(name):
    return yaml.safe_load((STAGE / name).read_text())


def test_compose_examples_publish_only_the_planned_ports_and_keep_secrets_per_service():
    data, app = compose('compose.data.example.yaml'), compose('compose.app.example.yaml')
    assert data['name'] == 'nexloop-data' and app['name'] == 'nexloop-app'
    assert data['services']['postgres']['ports'] == ['${DATA_HOST_ADDR:?DATA_HOST address}:${PG_PORT:?PostgreSQL port}:5432']
    assert data['services']['valkey']['ports'] == ['${DATA_HOST_ADDR:?DATA_HOST address}:${VALKEY_PORT:?Valkey TLS port}:6379']
    published = {name: s.get('ports') for name, s in app['services'].items() if s.get('ports')}
    assert list(published) == ['app-net'] and all(p.startswith('${APP_HOST_ADDR') for p in published['app-net'])
    for name, s in app['services'].items():
        own = ('runtime-worker-synthetic', 'agent-host-synthetic', 'app-net', 'agent-host', 'agent-link-relay', 'action-worker', 'webchat-delivery', 'claim-extraction-worker', 'claim-matcher', 'recall-indexer', 'world-glossary-translator')
        if name not in own:  # NX-037 / G-CLAIM-EGRESS: own namespaces
            assert s['network_mode'] == 'service:app-net' and s.get('read_only') is True and s['environment']['REAL_DISPATCH_ENABLED'] == '${REAL_DISPATCH_ENABLED:-false}', name
        if name in ('action-worker', 'webchat-delivery', 'claim-extraction-worker', 'claim-matcher', 'recall-indexer', 'world-glossary-translator'):
            assert s.get('read_only') is True and s['environment']['REAL_DISPATCH_ENABLED'] == '${REAL_DISPATCH_ENABLED:-false}', name
        if name in ('claim-extraction-worker', 'claim-matcher', 'recall-indexer', 'world-glossary-translator'):
            assert s['networks'] == ['claim_egress'] and 'network_mode' not in s and s.get('cap_drop') == ['ALL'], name
        image = s['image']
        assert image.startswith('${') and 'by digest' in image, name
    # The Agent Host holds only its own TLS, transport key and guard CA: no DSN, credential, signing key or Artifact directory.
    host = app['services']['agent-host']
    assert set(host['secrets']) == {'host_cert', 'host_key', 'host_transport_key', 'guard_ca', 'host_guard_key', 'host_runtime_config', 'host_model_configuration', 'host_model_tariff', 'host_model_key'}
    assert not any('artifact' in v for v in host.get('volumes', []))
    for name, s in app['services'].items():
        for secret in s.get('secrets', []):
            assert app['secrets'][secret]['file'].startswith('${NEXLOOP_ROOT:?root}/secrets/'), secret
    # Runtime Worker as deployed: ADR-024 guard 4, NX-031 dispatch loops 4.
    cmd = app['services']['runtime-worker']['command']
    assert cmd[cmd.index('--guard-workers') + 1] == '4' and cmd[cmd.index('--dispatch-loops') + 1] == '4'


def interpolate(text, env_file, overrides=None):
    """The Compose rules this file uses: ${VAR:?message} must be set, ${VAR:-default} falls back when unset or empty, ${VAR}
    substituted, $$ is a literal $."""
    values = dict(l.split('=', 1) for l in env_file.read_text().splitlines() if l and not l.startswith('#'))
    values.update(overrides or {})
    def sub(m):
        name, mode, arg = m.group(1), m.group(2), m.group(3)
        if mode == ':?' and not values.get(name):
            raise AssertionError('required variable unset: ' + name)
        if mode == ':-' and not values.get(name):
            return arg
        return values.get(name, '')
    return re.sub(r'\$\{([A-Z0-9_]+)(?:(:\?|:-)([^}]*))?\}', sub, text.replace('$$', '\0')).replace('\0', '$')


def test_compose_examples_render_with_their_env_files_and_docker_compose_config():
    """With docker installed, `docker compose config` (no daemon needed) must accept both files. Without docker (the rootless CI
    user has none) the same interpolation is checked by this test itself: every required variable set, every image by digest."""
    for name in ('data', 'app'):
        rendered = yaml.safe_load(interpolate((STAGE / f'compose.{name}.example.yaml').read_text(), STAGE / f'compose.{name}.env.example'))
        assert all(re.fullmatch(r'[a-z0-9./-]+@sha256:[0-9a-f]{64}', s['image']) for s in rendered['services'].values()), name
        docker = shutil.which('docker')
        if docker:
            run = subprocess.run([docker, 'compose', '-f', f'compose.{name}.example.yaml', '--env-file', f'compose.{name}.env.example', 'config', '--format', 'json'],
                                 cwd=STAGE, capture_output=True, text=True, timeout=60)
            assert run.returncode == 0, run.stderr[-2000:]
            assert {k: v['image'] for k, v in json.loads(run.stdout)['services'].items()} == {k: v['image'] for k, v in rendered['services'].items() if not v.get('profiles')}  # profile services: only with --profile
            if name == 'app':
                services = json.loads(run.stdout)['services']
                for replica in ('api-1', 'api-2'):
                    mounts = [v for v in services[replica]['volumes'] if v['target'] == '/run/api-oidc']
                    assert len(mounts) == 1
                    mount = mounts[0]
                    assert mount['type'] == 'bind' and mount['source'] == '/srv/nexloop/secrets/api-oidc' and mount['read_only'] is True
                    assert mount.get('bind', {}).get('create_host_path', False) is False
    # A missing required variable is refused by the same rule docker applies.
    def without(key):
        lines = [l for l in (STAGE / 'compose.data.env.example').read_text().splitlines() if not l.startswith(key + '=')]
        return lines
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        env = Path(tmp) / 'env'
        env.write_text('\n'.join(without('DATA_HOST_ADDR')) + '\n')
        with pytest.raises(AssertionError, match='DATA_HOST_ADDR'):
            interpolate((STAGE / 'compose.data.example.yaml').read_text(), env)


def test_the_effect_worker_reaches_only_postgresql_and_the_enterprise_endpoint(env, tmp_path):
    """NX-037 provider routing: the three new parameters are whitelisted and checked (a remote port such as 443 is allowed, the
    local service ports keep their 1024+ rule), and the rendered APP_HOST rules give the effect worker namespace exactly
    PostgreSQL on DATA_HOST and the one enterprise endpoint, after dropping model addresses and before its own default drop."""
    good = env.read_text()
    values = render.load_env(env)
    assert values['ENTERPRISE_ENDPOINT_PORT'] == '443' and {'EFFECT_EGRESS_CIDR', 'ENTERPRISE_ENDPOINT_ADDR'} <= set(values)
    for key, value in {'EFFECT_EGRESS_CIDR': '203.0.113.65/27', 'ENTERPRISE_ENDPOINT_ADDR': 'enterprise.invalid',
                       'ENTERPRISE_ENDPOINT_PORT': '0', 'PG_PORT': '443'}.items():
        env.write_text(re.sub(rf'^{key}=.*$', f'{key}={value}', good, flags=re.M))
        with pytest.raises(render.Refused, match=key):
            render.load_env(env)
    env.write_text(good)
    rules, _ = render.render((STAGE / 'firewall' / 'app-host.nft.template').read_text(), render.load_env(env))
    effect = [l.strip() for l in rules.splitlines() if l.strip().startswith('ip saddr ' + values['EFFECT_EGRESS_CIDR'])]
    assert effect == [
        f"ip saddr {values['EFFECT_EGRESS_CIDR']} ip daddr {{ {render.derived(values)['MODEL_PROVIDER_ALLOWLIST_ALL']} }} drop",
        f"ip saddr {values['EFFECT_EGRESS_CIDR']} ip daddr {values['DATA_HOST_ADDR']} tcp dport {values['PG_PORT']} accept",
        f"ip saddr {values['EFFECT_EGRESS_CIDR']} ip daddr {values['ENTERPRISE_ENDPOINT_ADDR']} tcp dport {values['ENTERPRISE_ENDPOINT_PORT']} accept",
        f"ip saddr {values['EFFECT_EGRESS_CIDR']} ct state new drop"]
    # The application namespace still never reaches the enterprise endpoint: its default drop is unchanged.
    app = [l.strip() for l in rules.splitlines() if l.strip().startswith('ip saddr ' + values['APP_CONTAINER_CIDR'])]
    assert not any(values['ENTERPRISE_ENDPOINT_ADDR'] in l for l in app) and app[-1].endswith('ct state new drop')
    # The Compose example's effect network is the same parameter (one value in both private files).
    compose_env = (STAGE / 'compose.app.env.example').read_text()
    assert f"EFFECT_EGRESS_CIDR={values['EFFECT_EGRESS_CIDR']}" in compose_env


def test_the_pgbackrest_tls_port_is_open_to_data_host_only(env, tmp_path):
    """NX-035 M8: APP_HOST's pgBackRest TLS server (repo1) accepts DATA_HOST and nothing else; the port is a whitelisted parameter."""
    values = render.load_env(env)
    assert values['PGBACKREST_TLS_PORT'] == '58432'
    out = tmp_path / 'app-host.nft'
    assert render.main(['--env', str(env), '--template', str(STAGE / 'firewall/app-host.nft.template'), '--out', str(out)]) == 0
    text = out.read_text()
    port, data = values['PGBACKREST_TLS_PORT'], values['DATA_HOST_ADDR']
    lines = [l.strip() for l in text.splitlines()]
    accept, drop = f'ip saddr {data} tcp dport {port} accept', f'tcp dport {port} drop'
    assert accept in lines and drop in lines and lines.index(accept) < lines.index(drop)
    for bad in ('80', 'x', '70000'):
        broken = tmp_path / f'bad-{bad}.env'
        broken.write_text(env.read_text().replace(f'PGBACKREST_TLS_PORT={port}', f'PGBACKREST_TLS_PORT={bad}'))
        broken.chmod(0o600)
        with pytest.raises(render.Refused, match='PGBACKREST_TLS_PORT'):
            render.load_env(broken)


def _reference_verdict(rules, *, saddr, daddr, dport, reply=False):
    """First-match verdict of the rendered APP_HOST forward chain for a new connection to a DNAT'ed port (or its reply), over the
    rules that can match it: the reply rule and the rules keyed on the reference endpoint's original destination."""
    import ipaddress
    chain = rules[rules.index('chain forward'):rules.index('chain output')]
    for line in (l.strip() for l in chain.splitlines()):
        if line == 'ct direction reply accept':
            if reply:
                return 'accept'
            continue
        m = re.fullmatch(r'ct original ip daddr (\S+) ct original proto-dst (\d+)(?: ip saddr (\{ [^}]+ \}|\S+))? (accept|drop)', line)
        if m and not reply and m.group(1) == daddr and int(m.group(2)) == dport:
            sources = None if m.group(3) is None else [c.strip() for c in m.group(3).strip('{} ').split(',')]
            if sources is None or any(ipaddress.ip_address(saddr) in ipaddress.ip_network(c) for c in sources):
                return m.group(4)
    return 'accept'  # policy accept: no rule of this table matched


def test_the_reference_endpoint_admits_the_effect_worker_network_only(env, tmp_path):
    """Owner ruling 2026-10-15 (run sheet 4.2): the reference endpoint published on APP_HOST (REFERENCE_ENDPOINT_PORT, a whitelisted
    1024+ port) accepts new connections from EFFECT_EGRESS_CIDR only and drops every other source; replies still pass first."""
    import ipaddress
    values = render.load_env(env)
    assert values['REFERENCE_ENDPOINT_PORT'] == '9643'
    out = tmp_path / 'app-host.nft'
    assert render.main(['--env', str(env), '--template', str(STAGE / 'firewall/app-host.nft.template'), '--out', str(out)]) == 0
    rules = out.read_text()
    port, app, effect = int(values['REFERENCE_ENDPOINT_PORT']), values['APP_HOST_ADDR'], values['EFFECT_EGRESS_CIDR']
    lines = [l.strip() for l in rules.splitlines()]
    accept = f'ct original ip daddr {app} ct original proto-dst {port} ip saddr {effect} accept'
    drop = f'ct original ip daddr {app} ct original proto-dst {port} drop'
    assert lines.index('ct direction reply accept') < lines.index(accept) < lines.index(drop)
    effect_host = str(next(ipaddress.ip_network(effect).hosts()))
    lan_host = str(next(ipaddress.ip_network(values['TRUSTED_LAN_CIDR']).hosts()))
    app_host = str(next(ipaddress.ip_network(values['APP_CONTAINER_CIDR']).hosts()))
    agent_host = str(next(ipaddress.ip_network(values['AGENT_EGRESS_CIDR']).hosts()))
    # Positive: the effect worker network reaches the endpoint, and every reply passes.
    assert _reference_verdict(rules, saddr=effect_host, daddr=app, dport=port) == 'accept'
    assert _reference_verdict(rules, saddr=lan_host, daddr=app, dport=port, reply=True) == 'accept'
    # Negative: the management LAN, the application namespace, the Agent Host namespace and DATA_HOST are dropped.
    for source in (lan_host, app_host, agent_host, values['DATA_HOST_ADDR']):
        assert _reference_verdict(rules, saddr=source, daddr=app, dport=port) == 'drop', source
    # The port is a whitelisted parameter: a privileged or malformed value is refused.
    for bad in ('443', 'x', '70000'):
        broken = tmp_path / f'bad-ref-{bad}.env'
        broken.write_text(env.read_text().replace(f'REFERENCE_ENDPOINT_PORT={port}', f'REFERENCE_ENDPOINT_PORT={bad}'))
        broken.chmod(0o600)
        with pytest.raises(render.Refused, match='REFERENCE_ENDPOINT_PORT'):
            render.load_env(broken)


def test_replies_of_admitted_connections_pass_the_forward_chains(tmp_path):
    """2026-10-14 first start: the drop rules keyed on the original destination also matched the reply direction of a DNAT'ed
    connection (the reply carries the container's source address), so APP_HOST never received PostgreSQL's SYN-ACK."""
    for name in ('data-host.nft', 'app-host.nft'):
        text = (ROOT / 'deploy/stage/firewall' / (name + '.template')).read_text()
        chain = text[text.index('chain forward'):]
        rules = [l.strip() for l in chain.splitlines()[1:] if l.strip() and not l.strip().startswith('#')]
        assert rules[0].startswith('type filter hook forward') and rules[1] == 'ct direction reply accept', (name, rules[:2])


def test_the_gateway_passes_the_public_host_to_the_api():
    """2026-10-15 first start: for an HTTPS upstream Caddy rewrites Host to the upstream address and the API's browser session
    route refused every request (403); the public host:port is passed on explicitly."""
    text = (ROOT / 'deploy/stage/config/Caddyfile.template').read_text()
    proxy = text[text.index('reverse_proxy'):text.index('header {')]
    assert 'header_up Host {http.request.hostport}' in proxy


def test_c9_the_gateway_logs_no_uri_and_the_machine_realm_gets_no_identity_header():
    """NX-062 M3 (L6 C9): Caddy would record the whole URI of a request before the API sees it; the gateway has no access log at all
    (no log directive, so no URI and no query is ever written), and /machine/* is proxied without any client-supplied identity or
    forwarding header (the key travels only in Authorization; the API answers 400 to any query string there)."""
    text = (ROOT / 'deploy/stage/config/Caddyfile.template').read_text()
    code = [line.split('#', 1)[0] for line in text.splitlines()]
    assert not [line for line in code if re.match(r'\s*(log|log_skip|skip_log|log_append|log_name)\b', line)]
    assert 'output' not in ''.join(code) and 'access' not in ''.join(code)
    start = text.index('handle /machine/* {')
    assert start < text.index('    handle {')  # matched before the catch-all
    block = text[start:text.index('\n    }\n', start)]
    for header in ('X-Forwarded-For', 'X-Forwarded-User', 'X-Real-IP', 'X-NexLoop-Client-IP', 'X-NexLoop-Principal', 'X-NexLoop-Tenant',
                   'X-NexLoop-World', 'X-NexLoop-Actor', 'Cookie'):
        assert f'header_up -{header}' in block, header
    assert 'header_up X-NexLoop-Client-IP' not in block and 'header_up Host {http.request.hostport}' in block


# G-APP-SUBNET (run sheet 4.2 external probe, 2026-10-15): the nft rules match container networks by source CIDR; a Compose network
# without a fixed subnet gets whatever Docker picks and every rule for it silently misses. Host-side sources are not container networks.
HOST_SOURCE_CIDRS = {'TRUSTED_LAN_CIDR', 'MGMT_SOURCE_CIDR'}


def nft_container_cidrs(template):
    return set(re.findall(r'ip saddr __([A-Z0-9_]+_CIDR)__', template.read_text())) - HOST_SOURCE_CIDRS


def compose_subnet_variables(compose_doc):
    """{network: variable} for networks whose ipam subnet is exactly ${VARIABLE:?...}."""
    out = {}
    for name, spec in (compose_doc.get('networks') or {}).items():
        for config in ((spec or {}).get('ipam') or {}).get('config') or []:
            m = re.fullmatch(r'\$\{([A-Z0-9_]+):\?[^}]*\}', str(config.get('subnet', '')))
            if m:
                out[name] = m.group(1)
    return out


def subnet_guard_problems(template, compose_doc, compose_env_text, stage_env_text):
    """Every container CIDR of the nft template is the fixed ipam subnet of a Compose network, the Compose env file sets it, and to the
    same value as stage.env (the renderer's input)."""
    fixed = set(compose_subnet_variables(compose_doc).values())
    compose_env = dict(l.split('=', 1) for l in compose_env_text.splitlines() if l and not l.startswith('#') and '=' in l)
    stage_env = dict(l.split('=', 1) for l in stage_env_text.splitlines() if l and not l.startswith('#') and '=' in l)
    problems = []
    for var in sorted(nft_container_cidrs(template)):
        if var not in fixed:
            problems.append('no Compose network with a fixed subnet: ' + var)
        elif var not in compose_env:
            problems.append('Compose env does not set: ' + var)
        elif compose_env[var] != stage_env.get(var):
            problems.append('Compose env and stage.env differ: ' + var)
    return problems


def test_every_container_cidr_of_the_app_firewall_is_a_fixed_compose_subnet():
    template = STAGE / 'firewall/app-host.nft.template'
    assert nft_container_cidrs(template) == {'APP_CONTAINER_CIDR', 'EFFECT_EGRESS_CIDR', 'AGENT_EGRESS_CIDR', 'CLAIM_EGRESS_CIDR', 'SYNTH_LANE_CIDR'}
    # The deploy gate checks the same networks on the rendered and the running Compose (deploy_checks.FIREWALL_NETWORKS).
    from nexloop_eios.deploy_checks import FIREWALL_NETWORKS
    assert set(FIREWALL_NETWORKS.values()) == nft_container_cidrs(template)
    assert subnet_guard_problems(template, compose('compose.app.example.yaml'), (STAGE / 'compose.app.env.example').read_text(),
                                 (STAGE / 'stage.env.example').read_text()) == []
    assert compose_subnet_variables(compose('compose.app.example.yaml'))['app'] == 'APP_CONTAINER_CIDR'


def test_synth_lane_compose_bridge(env):
    source = (STAGE / 'compose.app.example.yaml').read_text()
    network = yaml.safe_load(interpolate(source, STAGE / 'compose.app.env.example'))['networks']['synth_lane']
    assert compose_subnet_variables(yaml.safe_load(source))['synth_lane'] == 'SYNTH_LANE_CIDR'
    assert network['enable_ipv6'] is False
    assert network['driver_opts']['com.docker.network.bridge.name'] == render.load_env(env)['SYNTH_LANE_BRIDGE'] == 'nx-synth'
    assert 'com.docker.network.bridge.enable_ip_masquerade' not in network['driver_opts']


def test_synth_lane_firewall(env):
    values = render.load_env(env)
    rules, _ = render.render((STAGE / 'firewall/app-host.nft.template').read_text(), values)

    def chain(name):
        body = rules.split(f'chain {name} {{', 1)[1].split('\n  }', 1)[0]
        return [line.strip() for line in body.splitlines() if line.strip() and not line.lstrip().startswith('#')]

    cidr = values['SYNTH_LANE_CIDR']
    bridge = values['SYNTH_LANE_BRIDGE']
    jump = f'ip saddr {cidr} jump synth_lane'
    ipv6_drop = f'meta nfproto ipv6 iifname "{bridge}" drop'
    assert chain('forward')[1:4] == ['ct direction reply accept', jump, ipv6_drop]
    assert chain('input')[1:5] == [
        ipv6_drop, f'ip saddr {cidr} udp dport 53 drop', f'ip saddr {cidr} tcp dport 53 drop', jump,
    ]
    assert chain('synth_lane') == [
        f"ip daddr {values['DATA_HOST_ADDR']} tcp dport {values['PG_PORT']} accept",
        f'ip saddr {cidr} ip daddr {cidr} oifname "{bridge}" accept',
        'counter drop',
    ]


def test_the_subnet_guard_catches_the_unfixed_application_network():
    """Reverse check: the Compose file of 1fcc2d6 (app: {}) and its env file without APP_CONTAINER_CIDR are refused."""
    doc = compose('compose.app.example.yaml')
    doc['networks']['app'] = {}
    env = '\n'.join(l for l in (STAGE / 'compose.app.env.example').read_text().splitlines() if not l.startswith('APP_CONTAINER_CIDR='))
    template, stage_env = STAGE / 'firewall/app-host.nft.template', (STAGE / 'stage.env.example').read_text()
    assert subnet_guard_problems(template, doc, env, stage_env) == ['no Compose network with a fixed subnet: APP_CONTAINER_CIDR']
    fixed = compose('compose.app.example.yaml')
    assert subnet_guard_problems(template, fixed, env, stage_env) == ['Compose env does not set: APP_CONTAINER_CIDR']
    other = (STAGE / 'compose.app.env.example').read_text().replace('APP_CONTAINER_CIDR=', 'APP_CONTAINER_CIDR=203.0.113.0/28\n#')
    assert subnet_guard_problems(template, fixed, other, stage_env) == ['Compose env and stage.env differ: APP_CONTAINER_CIDR']


def test_the_metrics_role_authenticates_by_certificate_from_app_host_and_by_scram_on_the_data_host_socket(env, tmp_path):
    """G-METRICS-DSN: the rendered pg_hba admits nexloop_metrics from APP_HOST with its client certificate alone (`cert`), before the
    application line that would ask it for a password (pg_hba is first match), and over the DATA_HOST socket with SCRAM; it never
    admits it from anywhere else (the final rejects)."""
    values = render.load_env(env)
    rules, _ = render.render((STAGE / 'config' / 'pg_hba.conf.template').read_text(), values)
    lines = [' '.join(l.split()) for l in rules.splitlines() if l.strip() and not l.lstrip().startswith('#')]
    cert = f"hostssl {values['NEXLOOP_DB']} nexloop_metrics {values['APP_HOST_ADDR']}/32 cert"
    app = next(l for l in lines if l.startswith(f"hostssl {values['NEXLOOP_DB']} {values['APP_PG_ROLES']}"))
    assert cert in lines and lines.index(cert) < lines.index(app) and 'nexloop_metrics' in values['APP_PG_ROLES'].split(',')
    assert 'local all nexloop_metrics scram-sha-256' in lines
    assert [l for l in lines if 'nexloop_metrics' in l and l not in (cert, app, 'local all nexloop_metrics scram-sha-256')] == []
    assert lines[-4:] == ['hostnossl all all 0.0.0.0/0 reject', 'hostnossl all all ::/0 reject', 'host all all 0.0.0.0/0 reject', 'host all all ::/0 reject']


def test_the_evolution_roles_reach_the_stage_catalog_over_the_local_socket_only(env, tmp_path):
    """Evolution stage enrollment: the three evolution login roles have one rule - the container-local socket, the stage catalog
    alone, SCRAM - and no network rule; every address stays refused by the final rejects (the application roles never include them)."""
    values = render.load_env(env)
    rules, _ = render.render((STAGE / 'config' / 'pg_hba.conf.template').read_text(), values)
    lines = [' '.join(l.split()) for l in rules.splitlines() if l.strip() and not l.lstrip().startswith('#')]
    evolution = [l for l in lines if 'nexloop_evo_' in l]
    assert evolution == [f"local {values['NEXLOOP_DB']} nexloop_evo_reader,nexloop_evo_writer,nexloop_evo_evaluator scram-sha-256"]
    assert values['NEXLOOP_DB'] != 'all' and not any(r.startswith('nexloop_evo_') for r in values['APP_PG_ROLES'].split(','))
    assert lines.index(evolution[0]) < len(lines) - 4 and all('reject' in l for l in lines[-4:])


def test_the_claim_workers_reach_postgresql_and_the_model_allowlist_only(env, tmp_path):
    """G-CLAIM-EGRESS: the claim workers' namespace (CLAIM_EGRESS_CIDR, a whitelisted CIDR) reaches DATA_HOST's PostgreSQL and the
    model provider allowlist on 443 only, then its own default drop; the application namespace still never reaches a model address."""
    good = env.read_text()
    values = render.load_env(env)
    env.write_text(re.sub(r'^CLAIM_EGRESS_CIDR=.*$', 'CLAIM_EGRESS_CIDR=claim.invalid', good, flags=re.M))
    with pytest.raises(render.Refused, match='CLAIM_EGRESS_CIDR'):
        render.load_env(env)
    env.write_text(good)
    rules, _ = render.render((STAGE / 'firewall' / 'app-host.nft.template').read_text(), values)
    claim = [l.strip() for l in rules.splitlines() if l.strip().startswith('ip saddr ' + values['CLAIM_EGRESS_CIDR'])]
    assert claim == [
        f"ip saddr {values['CLAIM_EGRESS_CIDR']} ip daddr {values['DATA_HOST_ADDR']} tcp dport {values['PG_PORT']} accept",
        f"ip saddr {values['CLAIM_EGRESS_CIDR']} ip daddr {{ {values['CLAIM_MODEL_PROVIDER_ALLOWLIST']} }} tcp dport 443 accept",
        f"ip saddr {values['CLAIM_EGRESS_CIDR']} ct state new drop"]
    app = [l.strip() for l in rules.splitlines() if l.strip().startswith('ip saddr ' + values['APP_CONTAINER_CIDR'])]
    assert app[0] == f"ip saddr {values['APP_CONTAINER_CIDR']} ip daddr {{ {render.derived(values)['MODEL_PROVIDER_ALLOWLIST_ALL']} }} drop"
    assert f"CLAIM_EGRESS_CIDR={values['CLAIM_EGRESS_CIDR']}" in (STAGE / 'compose.app.env.example').read_text()


def test_the_staff_page_admits_only_the_configured_staff_networks(env, tmp_path):
    """Calibration 2026-10-17: STAFF_ALLOW_CIDRS (optional) admits trusted staff networks to the reference endpoint's port (its staff
    page) before the drop. Empty or absent, the rule is not rendered at all and nothing but the effect worker network gets in."""
    import ipaddress
    values = render.load_env(env)
    assert values['STAFF_ALLOW_CIDRS'] == ''
    template = STAGE / 'firewall/app-host.nft.template'
    port, app = int(values['REFERENCE_ENDPOINT_PORT']), values['APP_HOST_ADDR']
    lan = ipaddress.ip_network(values['TRUSTED_LAN_CIDR'])
    staff_host, other_lan_host = str(lan[10]), str(lan[11])

    def rendered(name, staff):
        e = tmp_path / f'{name}.env'
        e.write_text(env.read_text().replace('STAFF_ALLOW_CIDRS=', f'STAFF_ALLOW_CIDRS={staff}'))
        e.chmod(0o600)
        out = tmp_path / f'{name}.nft'
        assert render.main(['--env', str(e), '--template', str(template), '--out', str(out)]) == 0
        return out.read_text()
    closed = rendered('closed', '')
    assert not [l for l in closed.splitlines() if 'proto-dst' in l and '{' in l and str(port) in l]
    assert _reference_verdict(closed, saddr=staff_host, daddr=app, dport=port) == 'drop'
    one = rendered('one', f'{staff_host}/32')
    lines = [l.strip() for l in one.splitlines()]
    staff = f'ct original ip daddr {app} ct original proto-dst {port} ip saddr {{ {staff_host}/32 }} accept'
    drop = f'ct original ip daddr {app} ct original proto-dst {port} drop'
    assert lines.index(staff) < lines.index(drop)
    assert _reference_verdict(one, saddr=staff_host, daddr=app, dport=port) == 'accept'
    assert _reference_verdict(one, saddr=other_lan_host, daddr=app, dport=port) == 'drop'
    effect_host = str(next(ipaddress.ip_network(values['EFFECT_EGRESS_CIDR']).hosts()))
    assert _reference_verdict(one, saddr=effect_host, daddr=app, dport=port) == 'accept'
    two = rendered('two', f'{staff_host}/32,{other_lan_host}/32')
    assert _reference_verdict(two, saddr=other_lan_host, daddr=app, dport=port) == 'accept'
    for bad in ('x', f'{staff_host}/33', f'{staff_host}/32,{staff_host}/32', f'{lan}; drop', f'{staff_host}/24'):
        broken = tmp_path / 'bad-staff.env'
        broken.write_text(env.read_text().replace('STAFF_ALLOW_CIDRS=', f'STAFF_ALLOW_CIDRS={bad}'))
        broken.chmod(0o600)
        with pytest.raises(render.Refused, match='STAFF_ALLOW_CIDRS'):
            render.load_env(broken)


def test_each_egress_namespace_gets_its_own_model_allowlist_and_the_default_renders_as_before(env, tmp_path):
    """2026-10-19 (provider drift on stage: the Ark embedding address had to be added by hand to the claim rule only). The claim
    egress rule uses CLAIM_MODEL_PROVIDER_ALLOWLIST, the agent rule MODEL_PROVIDER_ALLOWLIST; the application and effect drops use
    both. Without the new variable, the rules render exactly as the single-allowlist template did."""
    template = (STAGE / 'firewall' / 'app-host.nft.template').read_text()
    values = render.load_env(env)
    deepseek, ark = values['MODEL_PROVIDER_ALLOWLIST'], values['CLAIM_MODEL_PROVIDER_ALLOWLIST'].split(',')[-1]
    assert ark not in deepseek.split(',')  # the example's claim list adds one address (the embedding endpoint)
    rules, _ = render.render(template, values)
    line = lambda cidr, end: next(l.strip() for l in rules.splitlines() if l.strip().startswith(f'ip saddr {values[cidr]} ip daddr {{') and l.strip().endswith(end))
    assert line('AGENT_EGRESS_CIDR', 'tcp dport 443 accept') == f"ip saddr {values['AGENT_EGRESS_CIDR']} ip daddr {{ {deepseek} }} tcp dport 443 accept"
    assert ark not in line('AGENT_EGRESS_CIDR', 'tcp dport 443 accept')  # the Agent Host never reaches the embedding endpoint
    assert ark in line('CLAIM_EGRESS_CIDR', 'tcp dport 443 accept')
    assert line('APP_CONTAINER_CIDR', 'drop') == f"ip saddr {values['APP_CONTAINER_CIDR']} ip daddr {{ {deepseek},{ark} }} drop"
    assert line('EFFECT_EGRESS_CIDR', 'drop').endswith(f'{{ {deepseek},{ark} }} drop')
    # Absent (or empty) CLAIM_MODEL_PROVIDER_ALLOWLIST: every rule line equals the single-allowlist rendering.
    single = re.sub(r'__(CLAIM_MODEL_PROVIDER_ALLOWLIST|MODEL_PROVIDER_ALLOWLIST_ALL)__', '__MODEL_PROVIDER_ALLOWLIST__', template)
    rules_only = lambda text: [l for l in text.splitlines() if l.strip() and not l.lstrip().startswith('#')]
    for without in ({k: v for k, v in values.items() if k != 'CLAIM_MODEL_PROVIDER_ALLOWLIST'}, {**values, 'CLAIM_MODEL_PROVIDER_ALLOWLIST': ''}):
        new, _ = render.render(template, without)
        old, _ = render.render(single, without)
        assert rules_only(new) == rules_only(old)
    good = env.read_text()
    env.write_text(re.sub(r'^CLAIM_MODEL_PROVIDER_ALLOWLIST=.*$', 'CLAIM_MODEL_PROVIDER_ALLOWLIST=ark.invalid', good, flags=re.M))
    with pytest.raises(render.Refused, match='CLAIM_MODEL_PROVIDER_ALLOWLIST'):
        render.load_env(env)
    env.write_text(good)


def test_the_ci_account_and_its_subordinate_uids_reach_no_internal_network(env, tmp_path):
    """NX-033 §3.2 (cut-over 2026-10-20; PR #16 review). Every CI rule matches the CI account's UID and its whole subordinate UID
    range (rootless containers and user namespaces entered through newuidmap open sockets as those UIDs): DATA_HOST, the business
    loopback ports, the pgBackRest TLS port and every internal network (trusted LAN and management network as one set)."""
    template = (STAGE / 'firewall' / 'app-host.nft.template').read_text()
    values = render.load_env(env)
    rules, used = render.render(template, values)
    assert {'CI_UID', 'CI_SUBUID_RANGE', 'CI_DENY_CIDRS', 'TRUSTED_LAN_CIDR', 'MGMT_SOURCE_CIDR'} <= set(used) | {'TRUSTED_LAN_CIDR', 'MGMT_SOURCE_CIDR'}
    who = f"meta skuid {{ {values['CI_UID']}, {values['CI_SUBUID_RANGE']} }}"
    output = rules[rules.index('chain output'):]
    ci = [l.strip() for l in output.splitlines() if l.strip().startswith('meta skuid')]
    assert len(ci) == 8 and all(l.startswith(who + ' ') for l in ci)
    deny = f"{{ {values['TRUSTED_LAN_CIDR']}, {values['MGMT_SOURCE_CIDR']} }}"
    assert values['TRUSTED_LAN_CIDR'] != values['MGMT_SOURCE_CIDR']
    # PR #16 2nd round: Docker's nat OUTPUT runs first, so every destination rule matches the original (before DNAT) and the current one.
    assert all(l.endswith(' counter drop') for l in ci)  # every CI rule counts its drops (which rule refused a probe)
    assert ci[0] == f"{who} ct original ip daddr {values['DATA_HOST_ADDR']} counter drop" and ci[1] == f"{who} ip daddr {values['DATA_HOST_ADDR']} counter drop"
    assert 'oifname "lo" tcp dport' in ci[2] and ci[3].startswith(f"{who} ct original ip daddr 127.0.0.0/8 ct original proto-dst {{ {values['API_INTERNAL_PORT']}, ")
    assert ci[4] == f"{who} ct original proto-dst {values['PGBACKREST_TLS_PORT']} counter drop" and ci[5] == f"{who} tcp dport {values['PGBACKREST_TLS_PORT']} counter drop"
    assert ci[6] == f"{who} ct original ip daddr {deny} counter drop" and ci[7] == f"{who} ip daddr {deny} counter drop"
    assert ipaddress.ip_address(values['APP_HOST_ADDR']) in ipaddress.ip_network(values['TRUSTED_LAN_CIDR'])  # the published Gateway address is denied before DNAT
    # Equal or nested networks are one element (an nft interval set refuses overlapping elements).
    same = render.derived({**values, 'MGMT_SOURCE_CIDR': values['TRUSTED_LAN_CIDR']})['CI_DENY_CIDRS']
    assert same == values['TRUSTED_LAN_CIDR']
    nested = render.derived({**values, 'TRUSTED_LAN_CIDR': '10.20.0.0/16', 'MGMT_SOURCE_CIDR': '10.20.30.0/24'})['CI_DENY_CIDRS']
    assert nested == '10.20.0.0/16'
    # The range: missing, malformed, containing 0, overlapping a service UID.
    good = env.read_text()
    env.write_text(re.sub(r'^CI_SUBUID_RANGE=.*\n', '', good, flags=re.M))
    with pytest.raises(render.Refused, match='CI_SUBUID_RANGE'):
        render.render(template, render.load_env(env))
    for bad in ('165536', '165536-', '231071-165536', '0-65535', '00-10', 'a-b', '165536-4294967295', '165536 - 231071'):
        env.write_text(re.sub(r'^CI_SUBUID_RANGE=.*$', f'CI_SUBUID_RANGE={bad}', good, flags=re.M))
        with pytest.raises(render.Refused, match='CI_SUBUID_RANGE'):
            render.load_env(env)
    for uid in ('AGENT_HOST_UID', 'CI_UID'):
        env.write_text(re.sub(r'^CI_SUBUID_RANGE=.*$', f"CI_SUBUID_RANGE={int(values[uid]) - 5}-{int(values[uid]) + 5}", good, flags=re.M))
        with pytest.raises(render.Refused, match='CI_SUBUID_RANGE'):
            render.load_env(env)
    env.write_text(good)


def test_oidc_rule_is_the_only_change_to_baseline(env):
    import hashlib

    values = render.load_env(env)
    assert values.pop('OIDC_PROVIDER_ALLOWLIST') == ''
    template = (STAGE / 'firewall/app-host.nft.template').read_text()
    baseline, _ = render.render(template, values)
    # SHA-256 of the example render at 45bcadd3, including comments and final newline.
    assert hashlib.sha256(baseline.encode()).hexdigest() == '8b57fe11a67e7199a94ae6f8c90991599dded7526d1420cad580779da87b9e0d'
    assert render.render(template, {**values, 'OIDC_PROVIDER_ALLOWLIST': ''})[0] == baseline
    addresses = ','.join(str(ipaddress.IPv4Address(bytes((192, 0, 3, last)))) for last in (110, 111))
    env.write_text(env.read_text().replace('OIDC_PROVIDER_ALLOWLIST=\n', f'OIDC_PROVIDER_ALLOWLIST={addresses}\n'))
    values = render.load_env(env)
    assert values['OIDC_PROVIDER_ALLOWLIST'] == addresses
    prefix = f"    ip saddr {values['APP_CONTAINER_CIDR']} "
    deny = prefix + 'ct state new drop'
    rule = prefix + f'ip daddr {{ {addresses} }} tcp dport 443 counter accept'
    assert render.render(template, {**values, 'OIDC_PROVIDER_ALLOWLIST': addresses})[0] == baseline.replace(deny, rule + '\n' + deny)


def test_oidc_refuses_malformed_or_reserved_addresses(env):
    original = env.read_text()
    values = render.load_env(env)
    reserved = [values['APP_HOST_ADDR'], values['DATA_HOST_ADDR'], *values['CLAIM_MODEL_PROVIDER_ALLOWLIST'].split(',')]
    for address in ['::1', 'provider.invalid', '192.0.2.1/32', '192.0.2.110,', *reserved]:
        env.write_text(original.replace('OIDC_PROVIDER_ALLOWLIST=\n', f'OIDC_PROVIDER_ALLOWLIST={address}\n'))
        with pytest.raises(render.Refused, match='OIDC_PROVIDER_ALLOWLIST'):
            render.render((STAGE / 'firewall/app-host.nft.template').read_text(), render.load_env(env))


@pytest.mark.parametrize('octets', [
    pytest.param((10, 0, 0, 1), id='private'),
    pytest.param((127, 0, 0, 1), id='loopback'),
    pytest.param((169, 254, 1, 1), id='link-local'),
    pytest.param((224, 0, 0, 1), id='multicast'),
    pytest.param((0, 0, 0, 0), id='unspecified'),
    pytest.param((240, 0, 0, 1), id='reserved'),
    pytest.param((100, 64, 0, 1), id='shared'),
    pytest.param((192, 0, 2, 1), id='test-net-1'),
    pytest.param((198, 51, 100, 1), id='test-net-2'),
    pytest.param((203, 0, 113, 1), id='test-net-3'),
])
def test_oidc_refuses_non_global_destinations(env, octets):
    valid = str(ipaddress.IPv4Address(bytes((192, 0, 3, 110))))
    addresses = f'{valid},{ipaddress.IPv4Address(bytes(octets))}'
    values = render.load_env(env)
    env.write_text(env.read_text().replace('OIDC_PROVIDER_ALLOWLIST=\n', f'OIDC_PROVIDER_ALLOWLIST={addresses}\n'))
    with pytest.raises(render.Refused, match='OIDC_PROVIDER_ALLOWLIST'):
        render.load_env(env)
    with pytest.raises(render.Refused, match='OIDC_PROVIDER_ALLOWLIST'):
        render.render('__OIDC_PROVIDER_ALLOWLIST__', {**values, 'OIDC_PROVIDER_ALLOWLIST': addresses})


@pytest.mark.parametrize('key', ['APP_HOST_ADDR', 'DATA_HOST_ADDR', 'MODEL_PROVIDER_ALLOWLIST', 'CLAIM_MODEL_PROVIDER_ALLOWLIST'])
def test_oidc_refuses_overlapping_global_address(env, key):
    address = str(ipaddress.IPv4Address(bytes((192, 0, 3, 110))))
    values = {**render.load_env(env), key: address, 'OIDC_PROVIDER_ALLOWLIST': address}
    with pytest.raises(render.Refused, match='OIDC_PROVIDER_ALLOWLIST overlaps'):
        render.render('__OIDC_PROVIDER_ALLOWLIST__', values)


@pytest.mark.parametrize('setting', [None, '', '/run/api-oidc/oidc-providers.json'])
def test_workbench_oidc_switch_on_both_replicas(setting, tmp_path):
    from nexloop_eios import http_api

    template = (STAGE / 'compose.app.example.yaml').read_text()
    env = tmp_path / 'compose.app.env'
    key = 'WORKBENCH_OIDC_PROVIDERS_FILE'
    example = (STAGE / 'compose.app.env.example').read_text()
    assert f'{key}=\n' in example
    env.write_text(example.replace(f'{key}=\n', '' if setting is None else f'{key}={setting}\n'))
    compose = yaml.safe_load(interpolate(template, env))
    mount = {'type': 'bind', 'source': '/srv/nexloop/secrets/api-oidc', 'target': '/run/api-oidc', 'read_only': True, 'bind': {'create_host_path': False}}
    assert {name for name, service in compose['services'].items() if mount in service.get('volumes', [])} == {'api-1', 'api-2'}
    assert all('/secrets/api-oidc/' not in secret['file'] for secret in compose['secrets'].values())
    # Stand in for Compose's existing file secrets. Leave the optional OIDC files absent.
    for secret in compose['services']['api-1']['secrets']:
        path = tmp_path / secret
        path.write_bytes(b'x' * 32)
        path.chmod(0o600)
    for name in ('api-1', 'api-2'):
        command = compose['services'][name]['command']
        flags = [arg for arg in command if arg.startswith('--workbench-oidc-providers-file')]
        assert flags == ['--workbench-oidc-providers-file=' + (setting or '')]
        argv = [arg.replace('/run/secrets/', str(tmp_path) + '/') for arg in command]
        config, _, _ = http_api.parse(argv, environ={})
        assert config.workbench.oidc_providers_file == (Path(setting) if setting else None)


def test_effect_profile_switch_reaches_only_the_real_guard(tmp_path):
    key = 'NEXLOOP_EFFECT_PROFILE'
    template = (STAGE / 'compose.app.example.yaml').read_text()
    example = (STAGE / 'compose.app.env.example').read_text()
    line = f'{key}=0\n'
    assert line in example
    env = tmp_path / 'compose.app.env'
    env.write_text(example.replace(line, ''))
    default = yaml.safe_load(interpolate(template, env))['services']
    assert {name: s['environment'][key] for name, s in default.items()
            if key in s.get('environment', {})} == {'runtime-worker': '0'}

    env.write_text(example.replace(line, f'{key}=1\n'))
    enabled = yaml.safe_load(interpolate(template, env))['services']
    default['runtime-worker']['environment'][key] = '1'
    assert enabled == default
