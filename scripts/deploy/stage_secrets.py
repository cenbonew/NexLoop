#!/usr/bin/env python3
"""NX-032 run sheet 1.6: the stage secret files, generated on the owner's management machine (docs/implementation/NX-032-stage-secrets.md).

    stage_secrets.py catalog  [--compose-app F] [--compose-data F]                  the inventory (paths, kinds, phases, owners)
    stage_secrets.py generate --out NEW_DIR --ca-dir CA_DIR --params PRIVATE_JSON    phase A files into a new private tree
    stage_secrets.py signing-key --out DIR --tenant UUID --signing-key-id ID --bootstrap-dsn-file F   one more Authority signing key
    stage_secrets.py setup-credentials --out DIR                                   setup/ credentials of business/catalog setup
    stage_secrets.py check    --out DIR [--uids]                                       secret_distribution and manifest digests
    stage_secrets.py metrics  --out DIR --ca-dir CA_DIR --params PRIVATE_JSON         G-METRICS-DSN: add the metrics client to an older tree
    stage_secrets.py reissue-role --out DIR --ca-dir CA_DIR --params PRIVATE_JSON --service S   one service's DSN and certificate for its role
    stage_secrets.py add-service --out DIR --ca-dir CA_DIR --params PRIVATE_JSON --service S    a service new in the Compose file: its DSN,
                                                                                                 client certificate and service credential
    stage_secrets.py add-synthetic-lane --out DIR --ca-dir CA_DIR --params PRIVATE_JSON         ADR-048 files in an existing tree

The catalog is read from the APP_HOST Compose file's `secrets:` section (so it cannot drift from what the services mount) plus
the fixed DATA_HOST files. `generate` writes, below a directory that must not exist:
  app/secrets/<service>/<file>, data/secrets/<service>/<file>   (directories 0700, files 0600, never overwritten)
  management/                                                    signing.key.hex (the configurator's encoding of the shared
                                                                 signing key), role-passwords.sql (SCRAM-SHA-256 verifiers only,
                                                                 run once by the owner in the bootstrap window), service-secrets.json
                                                                 (credential file -> token, for the trusted configuration of phase B)
  manifest.json                                                  path, kind, phase, intended owner and sha256 of every file; no value
Certificates come from issue_certs (the existing intermediate CA, --ca-dir); random material from the secrets module. Files of
phase C and the manual configuration files are listed, not fabricated. No value is ever printed. The files are written as the
current user; the intended owner (manifest `owner`) is applied when the owner installs them (`install -o <uid> -m 0600`).

The private params JSON: {"data_host_addr", "data_host_name", "pg_port", "db_name", "nexloop_root", "signing_key_id", "guard_port",
"sans": {"gateway": [...], "agent-host": [...], "guard": [...], "data": [...], "loopback": [...]}} (SANs as DNS:<name> or IP:<addr>).
Prints one JSON object (counts and codes only). Exit 0 ok, 1 problems found, 2 refused.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import stat
import string
import sys
import tempfile
from contextlib import ExitStack, nullcontext
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts/deploy'))
sys.path.insert(0, str(ROOT / 'packages/eios-core/src'))
import issue_certs  # noqa: E402
from configurator_window import CONFIGURATOR, scram_verifier, write_private  # noqa: E402,F401
from configurator_window import configurator_window as _configurator_window  # noqa: E402

COMPOSE_APP = ROOT / 'deploy/stage/compose.app.example.yaml'
GRANTS = ROOT / 'deploy/authorization/service-grants.v1.json'
PRINCIPALS = ROOT / 'deploy/authorization/stage-principals.v1.json'
COMPOSE_DATA = ROOT / 'deploy/stage/compose.data.example.yaml'
# Owners (dispatcher 2026-10-14): backend services 10001, Agent Host 10020, gateway root (caddy runs as root with cap_drop ALL),
# DATA_HOST postgres/valkey/pgbackrest 999 (the image users), backup the nexloop-backup user (its uid is the host's).
OWNERS = {'agent-host-synthetic': '10020', 'agent-host': '10020', 'agent-host-model': '10020', 'gateway': '0', 'postgres': '999', 'valkey': '999', 'pgbackrest': '999', 'backup': 'nexloop-backup',
          'pgbackrest-server': 'nexloop-pgbackrest'}
BACKEND_OWNER = '10001'
SYNTHETIC_SERVICES = ('runtime-worker-synthetic', 'agent-host-synthetic')
SYNTHETIC_SIGNING = 'management/synthetic-signing.key.hex'
# The PG role of each service DSN (the client certificate's CN must be the role: pg_hba clientcert=verify-full).
# runtime-worker: nexloop_domain_worker (2026-10-16: as nexloop_scheduler the activation path was refused - read_action_bundle,
# role_run_hint and most runtime functions are domain_worker's, 0063 revokes them from the scheduler - and every runtime test runs
# the worker as nexloop_domain_worker; tests/test_stage_secrets.py pins the mapping to the roles each entry point accepts).
PRIMARY_ROLE = {'api': 'nexloop_api', 'domain-worker': 'nexloop_domain_worker', 'action-worker': 'nexloop_action_worker',
                'webchat-delivery': 'nexloop_action_worker', 'runtime-worker': 'nexloop_domain_worker', 'message-relay': 'nexloop_api',
                'outbound-recorder': 'nexloop_api', 'claim-extraction-scheduler': 'nexloop_api'}
DSN_ROLE = {'identity-dsn': 'nexloop_identity', 'api-dsn': 'nexloop_api'}
# provider-ca.crt (webchat-delivery): the same bundle as action-worker/webchat-provider-ca.crt, so both sides of the WebChat delivery
# compute the same provider profile (delivery CA, 2026-10-16).
CA_FILES = {'api-loopback-ca.crt', 'guard-ca.crt', 'db-ca.crt', 'host-ca.crt', 'ca.crt', 'webchat-provider-ca.crt', 'enterprise-provider-ca.crt',
            'provider-ca.crt'}
SERVER_CERTS = {('agent-host-synthetic', 'server'): 'loopback', ('runtime-worker-synthetic', 'guard'): 'loopback',
                ('gateway', 'server'): 'gateway', ('agent-host', 'server'): 'agent-host', ('webchat-delivery', 'server'): 'loopback',
                ('api', 'loopback'): 'loopback', ('runtime-worker', 'guard'): 'guard', ('postgres', 'server'): 'data', ('valkey', 'server'): 'data',
                # M8: the pgBackRest TLS server on APP_HOST answers on APP_HOST's name and address (the gateway SANs).
                ('pgbackrest-server', 'server'): 'gateway'}
# M8: client certificates that are not a DSN's (CN = what pgbackrest-server.conf tls-server-auth admits).
CLIENT_CERTS = {('pgbackrest', 'client'): 'pgbackrest-data-client'}
# Values that must be identical in several files (one secret, several readers).
SHARED_VALUES = {'host-control': ['app:shared/host-control.key', 'app:agent-host/transport.key', 'app:retention-keeper/host-control.key'],
                 # F2: the guard bearer key the runtime worker's guard checks and the Agent Host presents.
                 'guard-transport': ['app:runtime-worker/guard-transport.key', 'app:agent-host/guard-transport.key'],
                 'synth-control': ['app:runtime-worker-synthetic/host-control.key', 'app:agent-host-synthetic/transport.key'],
                 'synth-guard': ['app:runtime-worker-synthetic/guard-transport.key', 'app:agent-host-synthetic/guard-transport.key'],
                 'webchat-provider': ['app:action-worker/webchat-provider-credential', 'app:webchat-delivery/provider-credential']}
MANUAL = {'provider-routes': ('manual', 'NX-037 provider routing (effect_dispatch routes by Action)'),
          'webchat-provider-config': ('manual', 'the action worker\'s HttpEffectProvider configuration of webchat-delivery'),
          'enterprise-provider-config': ('C', 'the reference enterprise endpoint (run sheet 4.3)'),
          'enterprise-provider-credential': ('C', 'the reference endpoint service_token (run sheet 4.3)'),
          'model.env': ('C', 'model API key (owner, run sheet R6 pattern)'),
          # F2: the Agent Host's model provider key, outside secrets/agent-host (which holds no credential), owner 10020; the model
          # configuration's MODEL_CREDENTIALS_FILE names it (/run/secrets/host_model_key).
          'model.key': ('C', 'the Agent Host model provider key (owner, agent-host-model/, owner 10020)'),
          'pgbackrest.conf': ('manual', 'NX-035 runbook 2.3: rendered by the owner with the repository passphrases and object-store keys')}
DATA_FILES = ['postgres/bootstrap_password', 'postgres/server.crt', 'postgres/server.key', 'postgres/ca.crt',
              'valkey/valkey.acl', 'valkey/server.crt', 'valkey/server.key', 'valkey/ca.crt',
              'pgbackrest/pgbackrest.conf', 'pgbackrest/pgpass', 'pgbackrest/client.crt', 'pgbackrest/client.key', 'pgbackrest/ca.crt',
              'backup/recorder.dsn',
              # G-METRICS-DSN: the read-only metrics role for `nexloop-doctor --backup` on DATA_HOST (owner nexloop-backup).
              'backup/metrics.dsn']
# M8: APP_HOST host files outside Compose, read by the systemd unit nexloop-pgbackrest-server (owner nexloop-pgbackrest).
APP_HOST_FILES = ['pgbackrest-server/server.crt', 'pgbackrest-server/server.key', 'pgbackrest-server/ca.crt']


# DATA_HOST socket DSN files (host-local socket directory, SCRAM): file name -> role.
SOCKET_DSN_ROLES = {'recorder.dsn': 'nexloop_backup_recorder', 'metrics.dsn': 'nexloop_metrics'}
# G-METRICS-DSN: the APP_HOST copy of the read-only metrics client (deploy-gate roles check, real_tenant_init verify). Not a service
# secret: written to management/metrics/ and installed by the owner under NEXLOOP_ROOT/ops/metrics (0700 root, files 0600 root).
METRICS_ROLE = 'nexloop_metrics'
METRICS_DIR = 'ops/metrics'
METRICS_FILES = ['metrics.dsn', 'metrics-pg-client.crt', 'metrics-pg-client.key', 'pg-ca.crt']


class Refused(ValueError):
    pass


HOST_FILES = {'runtime-config.json': 'host_runtime_config', 'model-configuration.json': 'host_model_configuration',
              'model-tariff.cny.json': 'host_model_tariff'}
TARIFF = ROOT / 'deploy/configuration/model-tariffs/deepseek-flash.cny.v1.json'
RUNTIME_EXAMPLE = ROOT / 'deploy/stage/agent-host.runtime-config.example.json'


def _client_dsn(name):
    """The DSN file a client certificate belongs to: pg-client.* -> dsn, <x>-pg-client.* -> <x>-dsn."""
    stem = name.rsplit('.', 1)[0]
    return 'dsn' if stem == 'pg-client' else stem.removesuffix('-pg-client') + '-dsn'


def _owner(service):
    return OWNERS.get(service, BACKEND_OWNER)


def _role(service, name):
    if name in DSN_ROLE:
        return DSN_ROLE[name]
    return PRIMARY_ROLE.get(service, 'nexloop_domain_worker')


def classify(host, service, name):
    """(kind, phase, note) of one secret file; kind decides how phase A generates it."""
    stem = name.rsplit('.', 1)[0]
    if stem in MANUAL or name in MANUAL:
        phase, note = MANUAL.get(stem) or MANUAL[name]
        return 'config', phase, note
    if name == 'machine-key-peppers':
        # NX-062 M3: '<version> <64 hex>' per line, the highest version is current; machine-key-peppers --rotate appends the next.
        return 'machine_key_peppers', 'A', 'machine key HMAC peppers, version 1 at generation; private backup with the audit seal key'
    if name in ('embedding.env', 'embedding-tariff.json'):
        # Owner 2026-10-18 (option B): empty = embedding disabled (FTS + n-gram); scripts/deploy/install_embedding_key.sh writes the
        # profile with the key from a pipe and the owner's tariff (phase C).
        return 'empty_placeholder', 'C', 'empty until install_embedding_key.sh (embedding disabled while empty)'
    if name in CA_FILES:
        return 'ca_bundle', 'A', 'the intermediate CA bundle (intermediate + root)'
    if name.endswith(('.crt', '.key')) and (service, stem) in CLIENT_CERTS:
        return ('client_cert' if name.endswith('.crt') else 'client_key'), 'A', f'CN={CLIENT_CERTS[(service, stem)]}'
    if name.endswith(('pg-client.crt', 'pg-client.key')):
        # F1: a DSN's client certificate carries its role as CN (pg_hba clientcert=verify-full): pg-client.* for `dsn`,
        # identity-pg-client.* for `identity-dsn`, api-pg-client.* for `api-dsn`.
        return ('client_cert' if name.endswith('.crt') else 'client_key'), 'A', f'CN={_role(service, _client_dsn(name))}'
    if name in HOST_FILES:
        return HOST_FILES[name], 'A', 'the Agent Host runtime files (F2), no secret value'
    if name.endswith(('.crt', '.key')) and (service, stem) in SERVER_CERTS:
        return ('server_cert' if name.endswith('.crt') else 'server_key'), 'A', f'SANs: {SERVER_CERTS[(service, stem)]}'
    if name in ('dsn', 'identity-dsn', 'api-dsn'):
        return 'dsn', 'A/B', f'role {_role(service, name)}; its password takes effect when role-passwords.sql runs (bootstrap window)'
    if name in SOCKET_DSN_ROLES:
        return 'socket_dsn', 'A/B', f'role {SOCKET_DSN_ROLES[name]} over the DATA_HOST socket; password from role-passwords.sql'
    if name == 'pgpass':
        return 'pgpass', 'A/B', 'nexloop_bootstrap (run sheet 2.4) and nexloop_backup (2.5b) lines'
    if name == 'service-credential' or name.endswith('-credential'):
        if name == 'provider-credential' or name == 'webchat-provider-credential':
            return 'token', 'A', 'shared between the action worker and webchat-delivery'
        return 'token', 'A/B', 'random token; registered by the trusted configuration after bootstrap (see the document §3)'
    if name == 'signing.key':
        return 'signing_key', 'A/B', '32 bytes of random URL-safe ASCII (about 192 bits); the hex copy is registered by the trusted configuration'
    if name.endswith('.key'):
        return 'hex_key', 'A', '32 bytes as 64 lower-case hex' + (' (one value: host-control)' if stem in ('host-control', 'transport') else '')
    if name == 'bootstrap_password':
        return 'password', 'A', 'POSTGRES_PASSWORD_FILE of the first start'
    if name == 'valkey.acl':
        return 'valkey_acl', 'A', 'no application user yet: `user default off`'
    raise Refused(f'unclassified secret file {host}:{service}/{name}')


def catalog(compose_app=COMPOSE_APP, compose_data=COMPOSE_DATA):
    import yaml  # not in the backend image; register (the one-off container, document §3b) does not need it
    app = yaml.safe_load(Path(compose_app).read_text())
    entries = []
    for secret, spec in sorted((app.get('secrets') or {}).items()):
        path = re.sub(r'^\$\{NEXLOOP_ROOT:\?[^}]*\}/secrets/', '', spec['file'])
        service, name = path.split('/', 1)
        entries.append({'host': 'app', 'path': path, 'secret': secret, 'service': service, 'owner': _owner(service)})
    for path in APP_HOST_FILES:
        service = path.split('/', 1)[0]
        entries.append({'host': 'app', 'path': path, 'secret': None, 'service': service, 'owner': _owner(service)})
    data_text = Path(compose_data).read_text()
    for path in DATA_FILES:
        service, name = path.split('/', 1)
        if service != 'backup' and f'/secrets/{path}' not in data_text:
            raise Refused(f'data compose no longer mounts {path}')
        entries.append({'host': 'data', 'path': path, 'secret': None, 'service': service, 'owner': _owner(service)})
    for e in entries:
        e['kind'], e['phase'], e['note'] = classify(e['host'], e['service'], e['path'].split('/', 1)[1])
    return entries


# ---- generation --------------------------------------------------------------------------------------------------------------
# scram_verifier and the private file writer live with the configurator window (configurator_window.py).
_write = write_private


def _params(path):
    p = json.loads(Path(path).read_text())
    need = {'data_host_addr', 'data_host_name', 'pg_port', 'db_name', 'nexloop_root', 'signing_key_id', 'sans', 'guard_port'}
    if type(p) is not dict or not need <= set(p) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', str(p['signing_key_id'])):
        raise Refused('params: ' + ', '.join(sorted(need)) + ' (signing_key_id as the services accept it)')
    if type(p['guard_port']) is not int or not 1024 <= p['guard_port'] <= 65535:
        raise Refused('params.guard_port: the Compose GUARD_PORT (the Agent Host runtime configuration\'s guard_url port)')
    if not {'gateway', 'agent-host', 'guard', 'data', 'loopback'} <= set(p['sans']):
        raise Refused('params.sans: gateway, agent-host, guard, data and loopback SAN lists')
    return p


def _require_ca(ca_dir):
    if not (ca_dir / 'ca.key').is_file() or not (ca_dir / 'bundle.crt').is_file():
        raise Refused('--ca-dir: the intermediate CA directory of issue_certs (ca.key, ca.crt, bundle.crt)')


def generate(out, ca_dir, params_file, *, compose_app=COMPOSE_APP, compose_data=COMPOSE_DATA):
    out, ca_dir = Path(out), Path(ca_dir)
    if out.exists():
        raise Refused('output directory exists (secrets are never overwritten)')
    _require_ca(ca_dir)
    p = _params(params_file)
    entries = catalog(compose_app, compose_data)
    out.mkdir(mode=0o700, parents=True)
    work = out / '.issue'
    shared = {name: secrets.token_hex(32) for name in SHARED_VALUES}
    shared['webchat-provider'] = secrets.token_urlsafe(48)
    roles = sorted({_role(e['service'], e['path'].split('/', 1)[1]) for e in entries if e['kind'] == 'dsn'} | {'nexloop_backup'}
                   | set(SOCKET_DSN_ROLES.values()))
    passwords = {role: secrets.token_hex(24) for role in roles}
    # 32 bytes for AuthoritySigner (exactly 32), and valid UTF-8 for the stage preflight of the API and the workers, which reads
    # every private file as text (2026-10-15 first start: random binary bytes were refused). URL-safe ASCII keeps ~192 bits.
    signing = ''.join(secrets.choice(string.ascii_letters + string.digits + '-_') for _ in range(32)).encode()
    bundle = (ca_dir / 'bundle.crt').read_bytes()
    tokens = _generate_entries(out, ca_dir, work, p, entries, bundle, shared, passwords, signing, {})
    add_api_oidc_dir(out)
    management = out / 'management'
    _metrics_client(management / 'metrics', ca_dir, work, bundle, p)
    shutil.rmtree(work, ignore_errors=True)
    _write(management / 'signing.key.hex', signing.hex())
    _write(management / 'role-passwords.sql', '-- Run once by the owner as nexloop_bootstrap in the bootstrap window (run sheet 2.5b): SCRAM verifiers only.\n'
           + ''.join(f'ALTER ROLE {role} PASSWORD \'{scram_verifier(pw)}\';\n' for role, pw in passwords.items()))
    _write(management / 'service-secrets.json', json.dumps(tokens, indent=1, sort_keys=True))
    manifest = {'schema': 'nexloop-stage-secrets/1', 'signing_key_id': p['signing_key_id'], 'roles': roles,
                'shared_values': SHARED_VALUES, 'files': entries,
                'management': ['signing.key.hex', 'synthetic-signing.key.hex', 'role-passwords.sql', 'service-secrets.json', *(f'metrics/{n}' for n in METRICS_FILES)]}
    _write(out / 'manifest.json', json.dumps(manifest, indent=1, sort_keys=True))
    return summary(manifest)


def _generate_entries(out, ca_dir, work, p, entries, bundle, shared, passwords, signing, role_tokens):
    issued, tokens = {}, {}
    for e in entries:
        target = out / e['host'] / 'secrets' / e['path']
        service, name = e['path'].split('/', 1)
        kind = e['kind']
        if kind == 'config':
            e['generated'] = False
            continue
        if kind in ('server_cert', 'server_key', 'client_cert', 'client_key'):
            server = kind.startswith('server')
            stem = name.rsplit('.', 1)[0]
            cert_name = f'{service}-{stem}'
            if cert_name not in issued:
                if server:
                    issue_certs.leaf('server', ca_dir, work, cert_name, sans=p['sans'][SERVER_CERTS[(service, stem)]])
                else:
                    issue_certs.leaf('client', ca_dir, work, cert_name, cn=CLIENT_CERTS.get((service, stem)) or _role(service, _client_dsn(name)))
                issued[cert_name] = True
            source = work / (f'{cert_name}.chain.crt' if name.endswith('.crt') else f'{cert_name}.key')
            data = source.read_bytes()
        elif kind == 'ca_bundle':
            data = bundle
        elif kind == 'dsn':
            role = _role(service, name)
            # F1: each DSN uses the client certificate whose CN is its own role: <secret without _dsn>_pg_client_cert.
            prefix = (e['secret'] or '').removesuffix('_dsn')
            if f'{prefix}_pg_client_cert' not in {x['secret'] for x in entries}:
                raise Refused(f'no client certificate secret for {e["path"]}')
            cert_entry = next(x for x in entries if x['secret'] == f'{prefix}_pg_client_cert')
            if _role(cert_entry['service'], _client_dsn(cert_entry['path'].split('/', 1)[1])) != role:
                raise Refused(f'client certificate CN differs from the role of {e["path"]}')
            ca = 'synth_pg_ca' if service == 'runtime-worker-synthetic' else 'pg_ca'
            data = (f"host={p['data_host_name']} hostaddr={p['data_host_addr']} port={p['pg_port']} dbname={p['db_name']} user={role} "
                    f"password={passwords[role]} sslmode=verify-full sslrootcert=/run/secrets/{ca} "
                    f"sslcert=/run/secrets/{prefix}_pg_client_cert sslkey=/run/secrets/{prefix}_pg_client_key\n")
        elif kind == 'socket_dsn':
            role = SOCKET_DSN_ROLES[name]
            data = (f"host={p['nexloop_root']}/run/postgresql dbname={p['db_name']} user={role} "
                    f"password={passwords[role]}\n")
        elif kind == 'pgpass':
            # libpq looks up a connection over its default socket directory (/var/run/postgresql in the image) as host
            # `localhost`, never as the directory path (2026-10-14 first start: "no password supplied").
            data = 'localhost:5432:*:nexloop_backup:' + passwords['nexloop_backup'] + '\n'
            e['note'] = 'nexloop_backup line; for run sheet 2.4 the owner adds the nexloop_bootstrap line temporarily'
        elif kind == 'token':
            if name in ('provider-credential', 'webchat-provider-credential'):
                data = shared['webchat-provider']
            else:
                # One token per principal (stage-principals.v1.json credential_files): several files of one principal are copies.
                role = credential_role(e['path'])
                if role is None:
                    raise Refused(f"credential file without a principal in {PRINCIPALS.name}: {e['path']}")
                data = role_tokens.setdefault(role, secrets.token_urlsafe(48))
                tokens[f"{e['host']}:{e['path']}"] = data
        elif kind == 'signing_key':
            data = signing
            if service == 'runtime-worker-synthetic':
                data = secrets.token_urlsafe(24).encode('ascii')
                _write(out / SYNTHETIC_SIGNING, data.hex())
        elif kind == 'machine_key_peppers':
            data = f'1 {secrets.token_hex(32)}\n'
        elif kind == 'hex_key':
            group = next((key for key, paths in SHARED_VALUES.items() if f"{e['host']}:{e['path']}" in paths), None)
            data = shared[group] if group else secrets.token_hex(32)
        elif kind == 'host_runtime_config':
            # The shipped example with this stage's guard port (params guard_port = the Compose GUARD_PORT).
            example = RUNTIME_EXAMPLE.with_name('agent-host-synthetic.runtime-config.example.json') if service == 'agent-host-synthetic' else RUNTIME_EXAMPLE
            config = json.loads(example.read_text())
            config['guard_url'] = f"https://127.0.0.1:{p['guard_port']}/internal/v1/runtime/authorize"
            data = json.dumps(config, indent=1) + '\n'
        elif kind == 'host_model_configuration':
            data = json.dumps({'MODEL_PROVIDER': 'deepseek', 'MODEL_ID': 'deepseek-flash', 'MODEL_BASE_URL': 'https://api.deepseek.com',
                               'MODEL_CREDENTIALS_FILE': '/run/secrets/host_model_key', 'stage': True}, indent=1) + '\n'
        elif kind == 'host_model_tariff':
            data = TARIFF.read_bytes()
        elif kind == 'empty_placeholder':
            data = ''
        elif kind == 'password':
            data = secrets.token_urlsafe(32)
        elif kind == 'valkey_acl':
            data = 'user default off\n'
        else:
            raise Refused('kind ' + kind)
        _write(target, data)
        e['generated'] = True
        e['sha256'] = hashlib.sha256(target.read_bytes()).hexdigest()
    return tokens


def _metrics_client(target, ca_dir, work, bundle, p):
    """G-METRICS-DSN: the APP_HOST read-only metrics client. The certificate's CN is nexloop_metrics; pg_hba admits it from APP_HOST
    with certificate authentication (no password, `hostssl ... nexloop_metrics ... cert`). The DSN names the installed location
    NEXLOOP_ROOT/ops/metrics; nothing of it is mounted into a service."""
    issue_certs.leaf('client', ca_dir, work, 'metrics-pg-client', cn=METRICS_ROLE)
    installed = f"{p['nexloop_root']}/{METRICS_DIR}"
    _write(target / 'metrics-pg-client.crt', (work / 'metrics-pg-client.chain.crt').read_bytes())
    _write(target / 'metrics-pg-client.key', (work / 'metrics-pg-client.key').read_bytes())
    _write(target / 'pg-ca.crt', bundle)
    _write(target / 'metrics.dsn', f"host={p['data_host_name']} hostaddr={p['data_host_addr']} port={p['pg_port']} dbname={p['db_name']} "
           f"user={METRICS_ROLE} sslmode=verify-full sslrootcert={installed}/pg-ca.crt sslcert={installed}/metrics-pg-client.crt "
           f"sslkey={installed}/metrics-pg-client.key\n")


def add_api_oidc_dir(out):
    """Prepare the optional private files' directory in a fresh or previously generated APP tree."""
    root = Path(out) / 'app' / 'secrets'
    api = (root / 'api').lstat()
    if not stat.S_ISDIR(api.st_mode):
        raise Refused('expected an api service directory')
    directory = root / 'api-oidc'
    try:
        directory.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        if directory.stat().st_uid != api.st_uid:
            os.chown(directory, api.st_uid, api.st_gid)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700 or info.st_uid != api.st_uid:
        raise Refused('api-oidc must be a 0700 directory owned by the api service')
    return {'directory': 'app/secrets/api-oidc', 'owner': _owner('api')}


def add_identity_token_key(out, *, rotate=False):
    """NX-058: app/secrets/api/identity-token.key (32 random bytes as 64 hex) for a tree generated before it existed (generate writes it
    for new trees, from the Compose secret). Nothing existing is overwritten unless --rotate (review S-5): then the file gets a new
    value and the manifest its new digest - every unused reset code and invitation stops working, and both api processes must restart
    together with it (docs/implementation/NX-058-slice-B.md). The manifest records the file; no value is printed."""
    out = Path(out)
    manifest_path = out / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    target = out / 'app' / 'secrets' / 'api' / 'identity-token.key'
    present = target.exists() or any(f['path'] == 'api/identity-token.key' for f in manifest['files'])
    if present and not rotate:
        raise Refused('the tree already holds the identity token key (--rotate replaces it)')
    if rotate and not present:
        raise Refused('nothing to rotate: the tree holds no identity token key')
    if rotate:
        target.unlink(missing_ok=True)
        manifest['files'] = [f for f in manifest['files'] if f['path'] != 'api/identity-token.key']
    _write(target, secrets.token_hex(32))
    entry = {'host': 'app', 'path': 'api/identity-token.key', 'secret': 'api_identity_token_key', 'service': 'api', 'owner': _owner('api')}
    entry['kind'], entry['phase'], entry['note'] = classify('app', 'api', 'identity-token.key')
    entry.update(generated=True, sha256=hashlib.sha256(target.read_bytes()).hexdigest())
    manifest['files'].append(entry)
    manifest_path.chmod(0o600)
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))
    return {'rotated' if rotate else 'added': ['app:api/identity-token.key']}


def _replace_private_durable(target, text):
    """L6 H2: replace a private file atomically - a new 0600 file beside it, written and fsynced, then renamed over the target and the
    directory fsynced. Until the rename the target keeps its old content; a crash leaves the old file (and at most a stray .tmp file,
    removed by the next run), never no file."""
    target = Path(target)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = target.with_name('.' + target.name + '.tmp')
    temporary.unlink(missing_ok=True)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(text.encode())
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, target)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    directory = os.open(target.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def add_machine_key_peppers(out, *, rotate=False):
    """NX-062 M3: app/secrets/api/machine-key-peppers for a tree generated before it existed (version 1), or --rotate: append the next
    version (the previous versions stay, so every issued key keeps verifying; new keys use the new version after both api processes
    restart). A version is retired only by hand once no active key uses it (docs/release/run-nx062-machine-access.md). No value is printed."""
    out = Path(out)
    manifest_path = out / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    target = out / 'app' / 'secrets' / 'api' / 'machine-key-peppers'
    present = target.exists() or any(f['path'] == 'api/machine-key-peppers' for f in manifest['files'])
    if present and not rotate:
        raise Refused('the tree already holds the machine key peppers (--rotate appends the next version)')
    if rotate and not target.exists():
        raise Refused('nothing to rotate: the tree holds no machine key peppers')
    lines = target.read_text().splitlines() if rotate else []
    versions = [int(line.split(' ', 1)[0]) for line in lines if line.strip()]
    lines.append(f'{(max(versions) if versions else 0) + 1} {secrets.token_hex(32)}')
    _replace_private_durable(target, '\n'.join(lines) + '\n')
    manifest['files'] = [f for f in manifest['files'] if f['path'] != 'api/machine-key-peppers']
    entry = {'host': 'app', 'path': 'api/machine-key-peppers', 'secret': 'api_machine_key_peppers', 'service': 'api', 'owner': _owner('api')}
    entry['kind'], entry['phase'], entry['note'] = classify('app', 'api', 'machine-key-peppers')
    entry.update(generated=True, sha256=hashlib.sha256(target.read_bytes()).hexdigest())
    manifest['files'].append(entry)
    manifest_path.chmod(0o600)
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))
    return {'rotated' if rotate else 'added': ['app:api/machine-key-peppers'], 'versions': len(lines)}


def add_entry_ticket_key(out, *, rotate=False):
    """S81 / ADR-043: app/secrets/api/entry-ticket.key (32 random bytes as 64 hex) for a tree generated before it existed (generate writes
    it for new trees, from the Compose secret), and the same value in management/endpoint/entry_ticket_key for the reference endpoint's
    private secrets dir (installed by hand, owner 10002, 0600; always mounted by compose.example.yaml, read only with ENDPOINT_ENTRY_TICKET_KEY_FILE set). --rotate replaces both: every
    unused staff ticket stops working; restart api-1, api-2 and the endpoint together. No value is printed."""
    out = Path(out)
    manifest_path = out / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    target = out / 'app' / 'secrets' / 'api' / 'entry-ticket.key'
    copy = out / 'management' / 'endpoint' / 'entry_ticket_key'
    present = target.exists() or any(f['path'] == 'api/entry-ticket.key' for f in manifest['files'])
    if present and not rotate and copy.exists():
        raise Refused('the tree already holds the entry ticket key (--rotate replaces it)')
    if rotate and not present:
        raise Refused('nothing to rotate: the tree holds no entry ticket key')
    if present and not rotate:
        # generate wrote the api file (Compose secret); only the endpoint copy is missing.
        value = target.read_text().strip()
    else:
        target.unlink(missing_ok=True)
        manifest['files'] = [f for f in manifest['files'] if f['path'] != 'api/entry-ticket.key']
        value = secrets.token_hex(32)
        _write(target, value)
        entry = {'host': 'app', 'path': 'api/entry-ticket.key', 'secret': 'api_entry_ticket_key', 'service': 'api', 'owner': _owner('api')}
        entry['kind'], entry['phase'], entry['note'] = classify('app', 'api', 'entry-ticket.key')
        entry.update(generated=True, sha256=hashlib.sha256(target.read_bytes()).hexdigest())
        manifest['files'].append(entry)
        manifest_path.chmod(0o600)
        manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))
    copy.parent.mkdir(mode=0o700, exist_ok=True)
    os.chmod(copy.parent, 0o700)
    copy.unlink(missing_ok=True)
    _write(copy, value)
    return {'rotated' if rotate else 'added': ['app:api/entry-ticket.key', 'management/endpoint/entry_ticket_key']}


def add_metrics(out, ca_dir, params_file):
    """G-METRICS-DSN for a tree generated before the metrics client existed (generate writes it for new trees): management/metrics
    (APP_HOST, certificate only), data/secrets/backup/metrics.dsn (DATA_HOST socket, SCRAM) and management/metrics-role-password.sql,
    the one ALTER ROLE nexloop_metrics the owner runs in the bootstrap window. Nothing existing is overwritten; the manifest records
    the new files. No value is printed."""
    out, ca_dir = Path(out), Path(ca_dir)
    manifest_path = out / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    if (out / 'management' / 'metrics').exists() or any(f['path'] == 'backup/metrics.dsn' for f in manifest['files']):
        raise Refused('the tree already holds the metrics client')
    p = _params(params_file)
    work = out / '.issue-metrics'
    try:
        _metrics_client(out / 'management' / 'metrics', ca_dir, work, (ca_dir / 'bundle.crt').read_bytes(), p)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    password = secrets.token_hex(24)
    target = out / 'data' / 'secrets' / 'backup' / 'metrics.dsn'
    _write(target, f"host={p['nexloop_root']}/run/postgresql dbname={p['db_name']} user={METRICS_ROLE} password={password}\n")
    _write(out / 'management' / 'metrics-role-password.sql', '-- Run once by the owner as nexloop_bootstrap in the bootstrap window: SCRAM verifier only.\n'
           f"ALTER ROLE {METRICS_ROLE} PASSWORD '{scram_verifier(password)}';\n")
    entry = {'host': 'data', 'path': 'backup/metrics.dsn', 'secret': None, 'service': 'backup', 'owner': _owner('backup')}
    entry['kind'], entry['phase'], entry['note'] = classify('data', 'backup', 'metrics.dsn')
    entry.update(generated=True, sha256=hashlib.sha256(target.read_bytes()).hexdigest())
    manifest['files'].append(entry)
    manifest['roles'] = sorted(set(manifest['roles']) | {METRICS_ROLE})
    manifest['management'] = [*manifest['management'], *(f'metrics/{n}' for n in METRICS_FILES), 'metrics-role-password.sql']
    manifest_path.chmod(0o600)
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))
    return {'added': ['management/metrics', 'data:backup/metrics.dsn', 'management/metrics-role-password.sql']}


def reissue_role(out, ca_dir, params_file, service):
    """Re-issue one service's DSN and client certificate for the role PRIMARY_ROLE now names (for example runtime-worker after its role
    changed): `dsn` names the role with that role's password (read from another DSN of the same role in this tree; one password
    per role), `pg-client.crt/.key` are a new certificate with CN = the role from the intermediate CA. Nothing else changes; the
    manifest records the new digests. Refused when the service's DSN already names the role (run once per role change). No value is
    printed."""
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    out, ca_dir = Path(out), Path(ca_dir)
    manifest_path = out / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    role = _role(service, 'dsn')
    entries = {f['path']: f for f in manifest['files'] if f['host'] == 'app' and f['service'] == service}
    paths = [f'{service}/dsn', f'{service}/pg-client.crt', f'{service}/pg-client.key']
    if any(p not in entries for p in paths):
        raise Refused(f'{service} has no dsn and pg-client certificate in this tree')
    secrets_root = out / 'app' / 'secrets'
    current = conninfo_to_dict((secrets_root / f'{service}/dsn').read_text().strip())
    if current.get('user') == role:
        raise Refused(f'{service}/dsn already names {role}')
    donors = [f for f in manifest['files'] if f['host'] == 'app' and f['kind'] == 'dsn' and f['service'] != service
              and _role(f['service'], f['path'].split('/', 1)[1]) == role and (secrets_root / f['path']).is_file()]
    if not donors:
        raise Refused(f'no other DSN of {role} in this tree to take its password from')
    password = conninfo_to_dict((secrets_root / donors[0]['path']).read_text().strip()).get('password')
    if not password:
        raise Refused(f'the DSN of {role} carries no password')
    _params(params_file)  # the tree's private params must still be valid (same host, port and database as the DSN below)
    work = out / f'.reissue-{service}'
    try:
        issue_certs.leaf('client', ca_dir, work, f'{service}-pg-client', cn=role)
        new = {f'{service}/pg-client.crt': (work / f'{service}-pg-client.chain.crt').read_bytes(),
               f'{service}/pg-client.key': (work / f'{service}-pg-client.key').read_bytes(),
               f'{service}/dsn': (make_conninfo(**{**current, 'user': role, 'password': password}) + '\n').encode()}
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for path, data in new.items():
        target = secrets_root / path
        staged = target.with_name(target.name + '.reissue')
        _write(staged, data)
        os.replace(staged, target)  # the management tree, not a running bind mount; on the host the files are installed anew
        entries[path]['sha256'] = hashlib.sha256(data).hexdigest()
        if path.endswith(('.crt', '.key')):
            entries[path]['note'] = f'CN={role}'
    manifest_path.chmod(0o600)
    manifest_path.write_text(json.dumps(manifest, indent=1, sort_keys=True))
    return {'service': service, 'role': role, 'reissued': paths}


ADD_KINDS = {'dsn', 'client_cert', 'client_key', 'token', 'ca_bundle', 'signing_key', 'host_model_tariff'}


def add_service(out, ca_dir, params_file, service, *, compose_app=COMPOSE_APP, compose_data=COMPOSE_DATA):
    """A backend service that is new in the APP_HOST Compose file (release 53: outreach-sender) gets its own files in an existing tree:
    the DSN (its role's password, read from another DSN of that role in this tree - one password per role - so no role password
    changes), a client certificate with CN = the role from the intermediate CA, and the service credential (the principal's token
    from service-secrets.json when the principal already has one, else a new one, added to service-secrets.json). Shared files it
    mounts (pg_ca, signing_key) already exist and are not touched. A model tariff in its own directory (release 54: the glossary
    translator, uid 10001, cannot read the Agent Host's 0600 copy) is the shipped TARIFF, the same source as the Host's. Only these kinds are added: a service that mounts anything else
    (a channel credential, a provider file, a key) is refused, so nothing of that kind is minted here. Refused when the tree already
    has any file of the service. No value is printed."""
    from psycopg.conninfo import conninfo_to_dict, make_conninfo
    out, ca_dir = Path(out), Path(ca_dir)
    manifest_path = out / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    wanted = [e for e in catalog(compose_app, compose_data) if e['host'] == 'app' and e['service'] == service]
    if not wanted:
        raise Refused(f'{service} mounts no secret file in the Compose file')
    if any(f['host'] == 'app' and f['service'] == service for f in manifest['files']):
        raise Refused(f'{service} already has files in this tree (reissue-role re-issues a DSN)')
    def mintable(e):  # the tariff copy only for the glossary translator; any other service mounting it is refused
        return e['kind'] in ADD_KINDS and (e['kind'] != 'host_model_tariff' or service == 'world-glossary-translator')
    if any(not mintable(e) or e['path'].split('/', 1)[1] in ('provider-credential', 'webchat-provider-credential') for e in wanted):
        raise Refused(f'{service} mounts a file of a kind add-service does not mint: ' + ', '.join(sorted(e['path'] for e in wanted if not mintable(e))))
    _params(params_file)  # the tree's private params must still be valid
    secrets_root = out / 'app' / 'secrets'
    store = out / 'management' / 'service-secrets.json'
    tokens = json.loads(store.read_text())
    stage = _stage_principals()
    new, added_tokens, work = {}, {}, out / f'.add-{service}'
    try:
        for e in wanted:
            name = e['path'].split('/', 1)[1]
            kind = e['kind']
            if kind in ('ca_bundle', 'signing_key'):
                continue  # shared files: the service mounts the existing ones (pg_ca, signing_key), nothing below its own directory
            if kind == 'dsn':
                role = _role(service, name)
                donors = [f for f in manifest['files'] if f['host'] == 'app' and f['kind'] == 'dsn' and _role(f['service'], f['path'].split('/', 1)[1]) == role
                          and (secrets_root / f['path']).is_file()]
                if not donors:
                    raise Refused(f'no other DSN of {role} in this tree to take its password from')
                donor = conninfo_to_dict((secrets_root / donors[0]['path']).read_text().strip())
                if not donor.get('password'):
                    raise Refused(f'the DSN of {role} carries no password')
                prefix = (e['secret'] or '').removesuffix('_dsn')
                new[e['path']] = (make_conninfo(**{**donor, 'user': role, 'sslcert': f'/run/secrets/{prefix}_pg_client_cert',
                                                   'sslkey': f'/run/secrets/{prefix}_pg_client_key'}) + '\n').encode()
            elif kind == 'host_model_tariff':
                new[e['path']] = TARIFF.read_bytes()
            elif kind in ('client_cert', 'client_key'):
                stem = name.rsplit('.', 1)[0]
                cert_name = f'{service}-{stem}'
                if not (work / f'{cert_name}.key').is_file():
                    issue_certs.leaf('client', ca_dir, work, cert_name, cn=CLIENT_CERTS.get((service, stem)) or _role(service, _client_dsn(name)))
                new[e['path']] = (work / (f'{cert_name}.chain.crt' if kind == 'client_cert' else f'{cert_name}.key')).read_bytes()
            else:  # token: the service credential of its principal
                role = stage['credential_files'].get(e['path'])
                if role is None:
                    raise Refused(f"credential file without a principal in {PRINCIPALS.name}: {e['path']}")
                existing = [t for k, t in tokens.items() if stage['credential_files'].get(k.split(':', 1)[1]) == role]
                token = existing[0] if existing else secrets.token_urlsafe(48)
                new[e['path']] = token.encode()
                added_tokens['app:' + e['path']] = token
    finally:
        shutil.rmtree(work, ignore_errors=True)
    for path, data in new.items():
        _write(secrets_root / path, data)
    for e in wanted:
        if e['path'] in new:
            e['generated'] = True
            e['sha256'] = hashlib.sha256(new[e['path']]).hexdigest()
            manifest['files'].append(e)
    if added_tokens:
        temporary = store.with_name('.service-secrets.json.new')
        temporary.unlink(missing_ok=True)
        _write(temporary, json.dumps({**tokens, **added_tokens}, indent=1, sort_keys=True))
        os.replace(temporary, store)
    staged = manifest_path.with_name('.manifest.json.new')
    staged.unlink(missing_ok=True)
    _write(staged, json.dumps(manifest, indent=1, sort_keys=True))
    os.replace(staged, manifest_path)
    return {'service': service, 'added': sorted(new), 'credentials_added': sorted(added_tokens)}


def _synthetic_donor_password(out, entries, role):
    from psycopg import ProgrammingError
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    for e in entries:
        if e['host'] != 'app' or e['kind'] != 'dsn' or e['service'] in SYNTHETIC_SERVICES:
            continue
        if _role(e['service'], e['path'].split('/', 1)[1]) != role:
            continue
        donor = out / 'app/secrets' / e['path']
        if not donor.is_file():
            continue
        try:
            fields = conninfo_to_dict(donor.read_text().strip())
        except ProgrammingError:
            raise Refused('invalid donor DSN') from None
        if fields.get('user') == role and fields.get('password'):
            # Keep libpq quoting for a password that was set outside generate.
            return make_conninfo(password=fields['password']).removeprefix('password=')
    raise Refused(f'no DSN with a password for {role} in this tree')


def _install_synthetic_lane(out, staged, paths, metadata):
    # New files must never overwrite a destination. Keep the original metadata
    # inodes until both replacements succeed so rollback restores bytes and modes.
    with ExitStack() as rollback:
        for rel in paths:
            target = out / rel
            if not target.parent.is_dir():
                target.parent.mkdir(mode=0o700)
                rollback.callback(target.parent.rmdir)
            os.link(staged / rel, target)
            rollback.callback(target.unlink)
        for rel in metadata:
            target = out / rel
            backup = staged / (rel + '.original')
            os.link(target, backup)
            os.replace(staged / rel, target)
            rollback.callback(os.replace, backup, target)
        rollback.pop_all()


def add_synthetic_lane(out, ca_dir, params_file, *, compose_app=COMPOSE_APP, compose_data=COMPOSE_DATA):
    """Generate the ADR-048 lane files in a management tree without changing any role password."""
    from fcntl import LOCK_EX, flock

    out, ca_dir = Path(out), Path(ca_dir)
    entries = [e for e in catalog(compose_app, compose_data) if e['host'] == 'app' and e['service'] in SYNTHETIC_SERVICES]
    if {e['service'] for e in entries} != set(SYNTHETIC_SERVICES):
        raise Refused('Compose must list the secret files for both synthetic lane services')
    kinds = {'dsn', 'client_cert', 'client_key', 'server_cert', 'server_key', 'ca_bundle',
             'token', 'signing_key', 'hex_key', 'host_runtime_config'}
    if any(e['kind'] not in kinds or Path(e['path']).parent != Path(e['service']) or
           (e['kind'] == 'token' and e['path'].split('/', 1)[1] != 'service-credential') for e in entries):
        raise Refused('Compose lists an unsupported synthetic lane secret')
    paths = [f"app/secrets/{e['path']}" for e in entries] + [SYNTHETIC_SIGNING]
    if len(paths) != len(set(paths)):
        raise Refused('Compose lists a duplicate synthetic lane secret path')
    store, manifest_path = 'management/service-secrets.json', 'manifest.json'
    parents = ['app', 'app/secrets', 'management', *(f'app/secrets/{s}' for s in SYNTHETIC_SERVICES)]
    if any((out / rel).is_symlink() for rel in [*parents, store, manifest_path]):
        raise Refused('synthetic lane requires non-symlink secret directories and metadata')

    with (out / manifest_path).open('rb') as lock:
        # Serialize this command on the existing manifest. Re-read the path
        # after locking in case an earlier invocation replaced the manifest.
        flock(lock.fileno(), LOCK_EX)
        existing = [rel for rel in paths if os.path.lexists(out / rel)]
        if existing:
            raise Refused('synthetic lane files already exist: ' + ', '.join(existing))
        manifest = json.loads((out / manifest_path).read_text())
        tokens = json.loads((out / store).read_text())
        _require_ca(ca_dir)
        p = _params(params_file)
        roles = {_role(e['service'], e['path'].split('/', 1)[1]) for e in entries if e['kind'] == 'dsn'}
        passwords = {role: _synthetic_donor_password(out, manifest['files'], role) for role in roles}
        principals = _stage_principals()
        role_tokens = {role: token for path, token in tokens.items()
                       if (role := credential_role(path.split(':', 1)[-1], principals)) is not None}
        groups = {name: members for name, members in SHARED_VALUES.items() if name in ('synth-control', 'synth-guard')}
        shared = {name: secrets.token_hex(32) for name in groups}
        bundle = (ca_dir / 'bundle.crt').read_bytes()
        with tempfile.TemporaryDirectory(prefix='.add-synthetic-lane-', dir=out) as temporary:
            staged = Path(temporary)
            # OpenSSL creates and advances ca.srl beside the CA certificate.
            # Use a fresh serial file in staging while issuing with the same CA.
            issuer = staged / '.ca'
            issuer.mkdir(mode=0o700)
            for name in ('ca.crt', 'ca.key'):
                (issuer / name).symlink_to(ca_dir.resolve() / name)
            added_tokens = _generate_entries(staged, issuer, staged / '.issue', p, entries, bundle, shared, passwords, None, role_tokens)
            wanted = {e['path'] for e in entries}
            manifest['files'] = [e for e in manifest['files'] if not (e['host'] == 'app' and e['path'] in wanted)] + entries
            manifest['shared_values'].update(groups)
            signing_path = Path(SYNTHETIC_SIGNING).name
            if signing_path not in manifest['management']:
                manifest['management'].append(signing_path)
            _write(staged / manifest_path, json.dumps(manifest, indent=1, sort_keys=True))
            updated_tokens = {**tokens, **added_tokens}
            metadata = [manifest_path]
            if updated_tokens != tokens:
                _write(staged / store, json.dumps(updated_tokens, indent=1, sort_keys=True))
                metadata.insert(0, store)
            _install_synthetic_lane(out, staged, paths, metadata)
    return {'added': sorted(paths), 'credentials_added': sorted(added_tokens.keys() - tokens.keys())}


def summary(manifest):
    files = manifest['files']
    def count(**kw):
        return sum(all(f.get(k) == v for k, v in kw.items()) for f in files)
    return {'files': len(files), 'generated': count(generated=True), 'manual_or_phase_c': count(generated=False),
            'roles': len(manifest['roles']), 'by_host': {h: count(host=h) for h in ('app', 'data')}}


# ---- phase B: registration (trusted configuration, configurator role only) ---------------------------------------------------
STAGE_SCHEMA = 'nexloop-stage-principals/1'
# The stage grants that may follow successor versions, listed one by one: the effect context registrar's two Actions (L6 Q5) and
# business_owner's Consumer.create (Q5', owner 2026-11-10 "按推荐"): a create follows only a successor whose definition equals :1
# without versions and whose scope moves only the version of the type it creates (service_grants.resolve_follow). No other Action.
FOLLOWABLE = frozenset({'eios:action:nexloop.plan.bind_effect_context:1', 'eios:action:nexloop.effect.configure_control:1',
                        'eios:action:Consumer.create:1'})
# Resource type -> operations a stage principal may hold (the service grants manifest allows action execute and object_type read
# only; the Run holders and the effect executor also need what ADR-020 §3 keeps out of that manifest).
STAGE_ALLOWED = {'action': {'execute'}, 'object_type': {'read'}, 'artifact': {'create', 'read', 'delete'}}


def _stage_principals(path=PRINCIPALS):
    value = json.loads(Path(path).read_text())
    if type(value) is not dict or value.get('schema_version') != STAGE_SCHEMA:
        raise Refused('stage principals: schema_version ' + STAGE_SCHEMA)
    return value


def credential_role(path, principals=None):
    """The principal role of one credential file (`<service>/<file>` below secrets/), or None."""
    return (principals or _stage_principals())['credential_files'].get(path)


def merged_manifest(grants_path=GRANTS, principals_path=PRINCIPALS):
    """service-grants.v1.json (validated as published) plus the stage principals and their grants (validated here)."""
    from nexloop_eios import service_grants as G
    base = G.load(grants_path)
    stage = _stage_principals(principals_path)
    effect_roles = set(stage['effect_roles'])
    roles = {p['role'] for p in base['principals']}
    identifiers = {p[k] for p in base['principals'] for k in ('subject_id', 'principal_id', 'credential_id', 'credential_reference')}
    for item in stage['principals']:
        extra = item.get(G.EXTRA_SCOPES, [])
        if set(item) - {G.EXTRA_SCOPES} != G.PRINCIPAL or item['role'] in roles or item['database_role'] not in G.DATABASE_ROLES \
                or (G.EXTRA_SCOPES in item and (type(extra) is not list or not extra or len(set(extra)) != len(extra) or not set(extra) <= G.ALLOWED_EXTRA_SCOPES)):
            raise Refused('stage principal shape, duplicate role or database role: ' + str(item.get('role')))
        for k in ('subject_id', 'principal_id', 'credential_id', 'credential_reference'):
            if not G._ID.fullmatch(item[k]) or item[k] in identifiers:
                raise Refused(f"stage principal identifier {k} duplicate or invalid: {item['role']}")
            identifiers.add(item[k])
        roles.add(item['role'])
    seen = {(g['principal'], g['resource_id']) for g in base['grants']}
    for g in stage['grants']:
        if set(g) - {G.FOLLOW} != G.GRANT or g['principal'] not in roles:
            raise Refused('stage grant shape or principal: ' + str(g.get('principal')))
        # L6 Q5/Q5' (P0 2026-11-10): follow_latest_version only on the listed Actions, declared grant by grant.
        if G.FOLLOW in g and (g[G.FOLLOW] is not True or g['resource_type'] != 'action' or g['resource_id'] not in FOLLOWABLE):
            raise Refused(f"stage follow_latest_version outside the listed Actions: {g['principal']} {g['resource_id']}")
        if g['resource_type'] not in STAGE_ALLOWED or not set(g['operations']) <= STAGE_ALLOWED[g['resource_type']] or not g['operations']:
            raise Refused(f"stage grant resource type or operation: {g['principal']} {g['resource_id']}")
        effect = any(m in g['resource_id'] for m in G.FORBIDDEN_MARKERS)
        if effect and g['principal'] not in effect_roles:
            raise Refused(f"effect Action granted outside effect_roles: {g['principal']} {g['resource_id']}")
        if (g['principal'], g['resource_id']) in seen:
            raise Refused(f"duplicate grant: {g['principal']} {g['resource_id']}")
        seen.add((g['principal'], g['resource_id']))
    for role in {p['role'] for p in stage['principals']}:
        if not any(g['principal'] == role for g in stage['grants']):
            raise Refused('stage principal without grant: ' + role)
    files = stage['credential_files']
    if not set(files.values()) <= roles or roles - set(files.values()):
        raise Refused('credential_files must name every principal and only known ones')
    for rule in stage.get('source_message_read_rules', []):
        if set(rule) != {'principal', 'fields', 'valid_until', 'purpose', 'source_task'} or rule['principal'] not in {p['role'] for p in stage['principals']}:
            raise Refused('source_message_read_rules shape')
    # G-ROLE-READ (0211): the Source of plan reevaluation Role Runs reads its active plans' objects by SQL derivation, never by
    # per-object grants (those would change its credential scopes). One rule per principal, an effect role only.
    seen_rules = set()
    for rule in stage.get('role_source_read_rules', []):
        if set(rule) != {'principal', 'valid_until', 'purpose', 'source_task'} or rule['principal'] not in {p['role'] for p in stage['principals']} \
                or rule['principal'] not in effect_roles or rule['principal'] in seen_rules:
            raise Refused('role_source_read_rules shape')
        seen_rules.add(rule['principal'])
    # I29 (0381): definition-level READ for the recall gate, the published types listed one by one (sorted, unique, no wildcard).
    seen_rules = set()
    for rule in stage.get('definition_read_rules', []):
        names = rule.get('type_names') if type(rule) is dict else None
        if set(rule) != {'principal', 'type_names', 'valid_until', 'purpose', 'source_task'} or rule['principal'] not in {p['role'] for p in stage['principals']} \
                or rule['principal'] in seen_rules or type(names) is not list or not names or names != sorted(set(names)) \
                or any(type(t) is not str or not re.fullmatch(r'[A-Z][A-Za-z0-9_]{0,63}', t) for t in names):
            raise Refused('definition_read_rules shape')
        seen_rules.add(rule['principal'])
    merged = {**base, 'principals': base['principals'] + stage['principals'], 'grants': base['grants'] + stage['grants']}
    return merged, stage


def _message_read_facts(manifest, stage, tenant):
    from nexloop_eios.message_read import MessageReadRule
    ids = {p['role']: p['principal_id'] for p in manifest['principals']}
    return [('message_read_rule', [ids[r['principal']]], MessageReadRule(tenant_id=tenant, principal_id=ids[r['principal']], type_name='Message',
             fields=tuple(sorted(r['fields'])), active=True, valid_until=r['valid_until'])) for r in stage.get('source_message_read_rules', [])]


def _role_source_read_facts(manifest, stage, tenant):
    from nexloop_eios.property_access import RoleSourceReadRule
    ids = {p['role']: p['principal_id'] for p in manifest['principals']}
    return [('role_source_read_rule', [ids[r['principal']]], RoleSourceReadRule(tenant_id=tenant, principal_id=ids[r['principal']], active=True,
             valid_until=r['valid_until'])) for r in stage.get('role_source_read_rules', [])]


def _definition_read_facts(manifest, stage, tenant):
    from nexloop_eios.property_access import DefinitionReadRule
    ids = {p['role']: p['principal_id'] for p in manifest['principals']}
    return [('definition_read_rule', [ids[r['principal']]], DefinitionReadRule(tenant_id=tenant, principal_id=ids[r['principal']],
             type_names=tuple(r['type_names']), active=True, valid_until=r['valid_until'])) for r in stage.get('definition_read_rules', [])]


def _apply_extra_facts(facts, tenant, *, database_url_file, signing_key_file, signing_key_id):
    """Write trusted configuration facts the service grants compiler does not produce (message_read_rule), only when they
    differ from the current ones (idempotent); configurator role through apply_manifest_with_secrets."""
    import uuid
    from nexloop_eios import service_grants as G
    from nexloop_eios.postgres_artifacts import canonical_payload
    from nexloop_eios.trusted_configuration import apply_manifest_with_secrets
    current = G.inventory(database_url_file, tenant)
    stored = {(r['kind'], tuple(r['key'])): r['payload'] for r in current['facts']}
    writes = [(k, key, f) for k, key, f in facts if stored.get((k, tuple(key))) != json.loads(f.model_dump_json())]
    if not writes:
        return []
    body = {'schema_version': '1.0', 'tenant_id': tenant, 'expected_revision': current['authority_revision'], 'tenant_status': current['tenant_status'] or 'active',
            'object_types': [], 'actions': [], 'functions': [], 'service_credentials': [], 'browser_applications': [], 'browser_business_applications': [],
            'browser_rate_policies': [], 'identity_allowances': [],
            'authority_facts': [{'kind': k, 'key': list(key), 'payload': json.loads(f.model_dump_json())} for k, key, f in writes]}
    body['manifest_id'] = str(uuid.uuid5(G.NAMESPACE, tenant + ':stage-extra:' + str(current['authority_revision']) + ':' + canonical_payload(body)))
    apply_manifest_with_secrets(body, database_url_file=database_url_file, signing_key_file=signing_key_file, signing_key_id=signing_key_id, service_secrets={})
    return [k for k, _, _ in writes]


# G1 (run-34 §2): the browser login chain of the stage api. Values follow the readers, not names:
# - control.nexloop_read_browser_identity (0021) needs an active control.nexloop_browser_applications row per application;
# - browser_http.login_work consumes the rate policy 'local_login' (operator nexloop_identity) before authenticating (0032);
# - control.nexloop_initial_identity_create (0162) needs an enabled allowance per application for initial_identity --create.
# browser_business_applications is read only by the business authority snapshot (0045), not by login: not registered here.
LOGIN_RATE = {'action': 'local_login', 'maximum_attempts': 20, 'window_seconds': 60}
# NX-058 slice B: the workbench reset-code completion (browser_http password/reset) consumes 'password_reset_complete' per source.
RESET_RATE = {'action': 'password_reset_complete', 'maximum_attempts': 10, 'window_seconds': 300}
# NX-058 slice A: the workbench invitation acceptance (browser_http invitation/accept) consumes 'invitation_accept' per source.
INVITE_RATE = {'action': 'invitation_accept', 'maximum_attempts': 10, 'window_seconds': 300}
# NX-058 slice F: the workbench SSO start and callback (browser_http oidc/start, oidc/callback) consume 'oidc_start' per source, each its
# own bucket. Registered whether or not SSO is configured: without a provider file both answer 404 sso_unavailable before any limit.
OIDC_RATE = {'action': 'oidc_start', 'maximum_attempts': 20, 'window_seconds': 300}
_APP_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}')


def browser_entries(*, browser_application_id, workbench_application_id, seal_digest, webchat_accounts=10, workbench_accounts=5,
                    operator_label='stage-owner'):
    """The 0050 browser categories for the WebChat application and the workbench application (http_api requires two ids)."""
    if browser_application_id == workbench_application_id or not all(_APP_ID.fullmatch(x or '') for x in (browser_application_id, workbench_application_id)):
        raise Refused('two different browser application ids are required (http_api: workbench id differs from the browser id)')
    if not re.fullmatch('[0-9a-f]{64}', seal_digest or '') or not _APP_ID.fullmatch(operator_label or ''):
        raise Refused('seal digest (sha256 of the initial identity idempotency key) and operator label are required')
    if not all(type(n) is int and 1 <= n <= 100 for n in (webchat_accounts, workbench_accounts)):
        raise Refused('maximum accounts per application: 1..100')
    apps = [(browser_application_id, webchat_accounts), (workbench_application_id, workbench_accounts)]
    return {'browser_applications': [{'application_id': a, 'active': True} for a, _ in apps],
            'browser_rate_policies': [{**rate, 'operator_principal_id': 'nexloop_identity', 'active': True} for rate in (LOGIN_RATE, RESET_RATE, INVITE_RATE, OIDC_RATE)],
            'identity_allowances': [{'application_id': a, 'enabled': True, 'maximum_accounts': n, 'operator_label': operator_label,
                                     'idempotency_key_digest': seal_digest} for a, n in apps]}


def additional_application_entries(*, application_id, browser_application_id, workbench_application_id, seal_digest, accounts,
                                   operator_label='stage-owner'):
    """One more browser application with its own initial identity allowance (0050), nothing else.

    0050 keys an allowance by (tenant, application) and never raises, resets or reopens it (0381 configure_manifest: 'configuration
    conflict' when maximum_accounts, operator_label or the digest differ, or a closed allowance is sent enabled; 0352
    initial_identity_create closes it at the maximum). More initial accounts therefore need a new application id: login reads an
    account by tenant and username and only requires the login application to be active (0021 read_browser_identity), so an account
    created under this id signs in through the existing WebChat application. No rate policy is sent: they are per tenant and action."""
    if not _APP_ID.fullmatch(application_id or '') or application_id in (browser_application_id, workbench_application_id):
        raise Refused('--additional-application-id: a new application id, different from the WebChat and workbench ids')
    if not re.fullmatch('[0-9a-f]{64}', seal_digest or '') or not _APP_ID.fullmatch(operator_label or ''):
        raise Refused('seal digest (sha256 of the initial identity idempotency key) and operator label are required')
    if type(accounts) is not int or not 1 <= accounts <= 100:
        raise Refused('--additional-accounts: 1..100')
    return {'browser_applications': [{'application_id': application_id, 'active': True}], 'browser_rate_policies': [],
            'identity_allowances': [{'application_id': application_id, 'enabled': True, 'maximum_accounts': accounts,
                                     'operator_label': operator_label, 'idempotency_key_digest': seal_digest}]}


def rate_policy_entries():
    """Only the nexloop_identity browser rate policies (0050 browser_rate_policies; 0381 upserts them by (tenant, action, operator)).

    For a stage whose browser configuration predates a rate policy (G1 registered local_login only; NX-058 slices A, B and F added
    invitation_accept, password_reset_complete and oidc_start, and 0032 nexloop_consume_browser_rate_limit refuses 42501 'identity rate
    limit unavailable' for an action without an active policy, so those routes fail closed). No application and no allowance is sent:
    a full, closed allowance stays as it is (re-running `browser` would be refused for it anyway, never reopen it)."""
    return {'browser_applications': [], 'browser_rate_policies': [{**rate, 'operator_principal_id': 'nexloop_identity', 'active': True}
                                                                  for rate in (LOGIN_RATE, RESET_RATE, INVITE_RATE, OIDC_RATE)],
            'identity_allowances': []}


def browser_state(connection, tenant):
    """Read-only current values of the managed browser rows (for the idempotency check; the window's bootstrap session)."""
    apps = {a: act for a, act in connection.execute('select application_id, active from control.nexloop_browser_applications where tenant_id=%s', (tenant,))}
    rates = {a: (m, w, act) for a, m, w, act in connection.execute(
        "select action, maximum_attempts, window_seconds, active from control.nexloop_browser_rate_policies where tenant_id=%s and operator_principal_id='nexloop_identity'", (tenant,))}
    allowances = {a: (e, m, label, d) for a, e, m, label, d in connection.execute(
        'select application_id, enabled, maximum_accounts, operator_label, idempotency_key_digest from control.nexloop_initial_identity_allowances where tenant_id=%s', (tenant,))}
    return {'applications': apps, 'rates': rates, 'allowances': allowances}


def _browser_pending(entries, state):
    """Entries that differ from the current rows; an allowance that exists with other values is refused (0050 never resets it)."""
    if state is None:
        return entries, []
    pending = {'browser_applications': [e for e in entries['browser_applications'] if state['applications'].get(e['application_id']) is not e['active']],
               'browser_rate_policies': [e for e in entries['browser_rate_policies']
                                         if state['rates'].get(e['action']) != (e['maximum_attempts'], e['window_seconds'], e['active'])],
               'identity_allowances': []}
    conflicts = []
    for e in entries['identity_allowances']:
        current = state['allowances'].get(e['application_id'])
        wanted = (e['enabled'], e['maximum_accounts'], e['operator_label'], e['idempotency_key_digest'])
        if current is None:
            pending['identity_allowances'].append(e)
        elif current != wanted:
            conflicts.append(e['application_id'])
    return pending, conflicts


def apply_browser(out, *, tenant, entries, database_url_file, signing_key_id, state=None, dry_run=False):
    """Register the browser applications, the login rate policy and the initial identity allowances (0050, configurator only).
    With `state` (the current rows) only differing entries are sent and an unchanged configuration publishes nothing."""
    import uuid
    from nexloop_eios import service_grants as G
    from nexloop_eios.postgres_artifacts import canonical_payload
    from nexloop_eios.trusted_configuration import apply_manifest_with_secrets
    pending, conflicts = _browser_pending(entries, state)
    summary = {'applications': [e['application_id'] for e in entries['browser_applications']], 'rate_policies': [e['action'] for e in entries['browser_rate_policies']],
               'allowances': {e['application_id']: e['maximum_accounts'] for e in entries['identity_allowances']}}
    if conflicts:
        raise Refused('identity allowance exists with other values (never reset): ' + ', '.join(sorted(conflicts)))
    if dry_run:
        return {'dry_run': True, **summary}
    if not any(pending.values()):
        return {'changed': False, **summary}
    current = G.inventory(database_url_file, tenant)
    if not current['tenant_present']:
        raise Refused('tenant not configured yet: run register first')
    body = {'schema_version': '1.0', 'tenant_id': tenant, 'expected_revision': current['authority_revision'], 'tenant_status': current['tenant_status'],
            'object_types': [], 'actions': [], 'functions': [], 'authority_facts': [], 'service_credentials': [], 'browser_business_applications': [],
            **pending}
    body['manifest_id'] = str(uuid.uuid5(G.NAMESPACE, tenant + ':stage-browser:' + str(current['authority_revision']) + ':' + canonical_payload(body)))
    result = apply_manifest_with_secrets(body, database_url_file=database_url_file, signing_key_file=Path(out) / 'management' / 'signing.key.hex',
                                         signing_key_id=signing_key_id, service_secrets={})
    return {'changed': True, 'authority_revision': result['authority_revision'], **summary}


def _reference_secrets(out, manifest, stage):
    """credential_reference -> token from management/service-secrets.json (file -> token); a principal's files share one token."""
    tokens = json.loads((Path(out) / 'management' / 'service-secrets.json').read_text())
    by_role = {}
    for key, token in tokens.items():
        path = key.split(':', 1)[1]
        role = stage['credential_files'].get(path)
        if role is None:
            raise Refused('a generated credential file has no principal: ' + path)
        if by_role.setdefault(role, token) != token:
            raise Refused('the credential files of one principal must hold the same token: ' + role)
    reference = {p['role']: p['credential_reference'] for p in manifest['principals']}
    missing = sorted(set(reference) - set(by_role))
    if missing:
        raise Refused('no token generated for principals: ' + ','.join(missing))
    return {reference[role]: token for role, token in by_role.items()}


CONTROL_BUDGET_TARGETS = 'control-budget-targets.json'


def control_budget_targets(out):
    """The private control ids of control_budget_editor (management/control-budget-targets.json, 0600, {"control_ids": [...]});
    none when the file is absent. Stage data: never in the public manifest."""
    if out is None:  # a dry run without a tree
        return []
    path = Path(out) / 'management' / CONTROL_BUDGET_TARGETS
    if not path.exists():
        return []
    from nexloop_eios.trusted_configuration import read_private_text
    try:
        value = json.loads(read_private_text(path, maximum=8192))
    except Exception:
        raise Refused('control budget targets unreadable (private file, 0600)') from None
    if type(value) is not dict or set(value) != {'control_ids'}:
        raise Refused('control budget targets: exactly {"control_ids": [...]}')
    return value['control_ids']


def _action_lifecycle_owner_grants():
    from nexloop_eios import workbench_roles as W

    roles = W.load(ROOT / 'deploy/authorization/workbench-roles.v1.json')
    return sorted(r for r in roles['roles']['owner'] if r.startswith('eios:action:nexloop.action_definition.'))


def register(out, *, tenant, database_url_file, signing_key_id, credential_expires_at, dry_run=False,
             grants_path=GRANTS, principals_path=PRINCIPALS):
    """Phase B: the service principals of the stage, their grants and their credentials through the trusted configuration
    (service_grants.plan/apply: 0050 configurator definer, deterministic facts, idempotent). Tokens are read from
    management/service-secrets.json and never printed; the signing key is the management hex copy."""
    from datetime import datetime
    from nexloop_eios import service_grants as G
    manifest, stage = merged_manifest(grants_path, principals_path)
    targets = control_budget_targets(out)
    listed = manifest
    manifest, private_grants = G.resolve_private_targets(manifest, targets)
    expires = datetime.fromisoformat(credential_expires_at) if isinstance(credential_expires_at, str) else credential_expires_at
    follow = None
    if dry_run and database_url_file and any(g.get(G.FOLLOW) for g in manifest['grants']):
        # L6 Q4: the dry run lists every derived grant with its scope difference; a refused successor stops register here too.
        follow = G.follow_preview(manifest, G.action_lineage(database_url_file, tenant))
        if follow['refused']:
            raise G.ServiceGrantsRejected('follow_latest_refused')
    if dry_run:
        return {'dry_run': True, 'follow_latest': follow, 'workbench_owner_grants': _action_lifecycle_owner_grants(), 'principals': sorted(p['role'] for p in manifest['principals']),
                # The public form: a private target id is never printed, only counted.
                'grants': sorted(f"{g['principal']} {g['resource_type']} {g['resource_id']} {','.join(g['operations'])}" for g in listed['grants']),
                'control_budget_targets': len(targets), 'private_object_grants': private_grants,
                'message_read_rules': [r['principal'] for r in stage.get('source_message_read_rules', [])],
                'role_source_read_rules': [r['principal'] for r in stage.get('role_source_read_rules', [])],
                'definition_read_rules': {r['principal']: len(r['type_names']) for r in stage.get('definition_read_rules', [])},
                'credential_files': len(stage['credential_files'])}
    secrets_map = _reference_secrets(out, manifest, stage)
    # service_grants.apply re-validates a manifest whose grants follow the latest Action version, and that validation refuses the
    # effect Actions of the stage roles; resolve those grants first (same lineage, configurator role) and apply the resolved list.
    # NX-068 N2: the declarations register marks in the grant facts (service_grants.compile_principal keeps the FOLLOWABLE ones).
    follow_marked = {(g['principal'], g['resource_id']) for g in manifest['grants'] if g.get(G.FOLLOW) is True}
    if any(g.get(G.FOLLOW) for g in manifest['grants']):
        lineage = G.action_lineage(database_url_file, tenant)
        derived, refused = G.resolve_follow(manifest, lineage)
        if refused:
            raise G.ServiceGrantsRejected('follow_latest_refused')
        manifest = {**manifest, 'grants': [{k: v for k, v in g.items() if k != G.FOLLOW} for g in manifest['grants'] + derived]}
    management = Path(out) / 'management'
    # A private temporary directory: management/ may be mounted read-only (document §3b, one-off container with --tmpfs /tmp).
    import tempfile
    scratch = Path(tempfile.mkdtemp(prefix='nexloop-register-'))
    staged = scratch / 'register-secrets.json'
    _write(staged, json.dumps(secrets_map))
    try:
        report = G.apply(manifest, tenant, database_url_file=database_url_file, signing_key_file=management / 'signing.key.hex',
                         signing_key_id=signing_key_id, service_secrets_file=staged, credential_expires_at=expires,
                         owner_restrictions=G.load_owner_restrictions(ROOT / 'deploy/authorization/owner-property-restrictions.json'),
                         follow_marked=follow_marked)
    finally:
        staged.unlink(missing_ok=True)
        scratch.rmdir()
    extra = _apply_extra_facts(_message_read_facts(manifest, stage, tenant) + _role_source_read_facts(manifest, stage, tenant)
                               + _definition_read_facts(manifest, stage, tenant), tenant,
                               database_url_file=database_url_file,
                               signing_key_file=management / 'signing.key.hex', signing_key_id=signing_key_id)
    return {'changed': report['changed'] or bool(extra), 'message_read_rules_written': extra.count('message_read_rule'),
            'role_source_read_rules_written': extra.count('role_source_read_rule'),
            'definition_read_rules_written': extra.count('definition_read_rule'), 'credentials_created': sorted(report['credentials_created']),
            'control_budget_targets': len(targets), 'private_object_grants': private_grants,
            'grants_added': len(report['grants_added']), 'grants_revoked': len(report['grants_revoked']),
            'extra_grants_outside_manifest': len(report['extra_grants_outside_manifest']), 'authority_revision': report['authority_revision']}


# I31 (dispatcher 2026-10-31): renewing a service credential before it expires. One credential_id holds two active tokens for a
# while (migration 0384): prepare (management machine) keeps the current token and a new one below management/rotation/<role>/,
# apply (where register runs) adds the new token in the database, switch writes it into the role's credential files, the service
# reloads it, and revoke-credential --old revokes the previous token. Tokens never leave the files; outputs name paths and counts.
ROTATION = 'rotation'


def _rotation_dir(out, role):
    root = Path(out) / 'management' / ROTATION
    for d in (root, root / role):
        d.mkdir(mode=0o700, exist_ok=True)
        os.chmod(d, 0o700)
    return root / role


def _principal(role, grants_path=GRANTS, principals_path=PRINCIPALS):
    manifest, stage = merged_manifest(grants_path, principals_path)
    principal = next((p for p in manifest['principals'] if p['role'] == role), None)
    if principal is None:
        raise Refused('no current principal with this role: ' + role)
    return principal, stage


def _role_keys(tokens, stage, role):
    keys = sorted(k for k in tokens if stage['credential_files'].get(k.split(':', 1)[1]) == role)
    if not keys:
        raise Refused('the tree holds no credential file of ' + role)
    if len({tokens[k] for k in keys}) != 1:
        raise Refused('the credential files of one principal must hold the same token: ' + role)
    return keys


def _replace_private(path, data):
    temporary = path.with_name('.' + path.name + '.new')
    temporary.unlink(missing_ok=True)
    _write(temporary, data)
    os.replace(temporary, path)


def _tree_file(out, key):
    host, path = key.split(':', 1)
    return (Path(out) / path) if host == 'setup' else (Path(out) / host / 'secrets' / path)


def _set_token(out, keys, token):
    """Write token into every credential file of keys, service-secrets.json and the manifest's digests."""
    out = Path(out)
    for key in keys:
        _replace_private(_tree_file(out, key), token)
    store = out / 'management' / 'service-secrets.json'
    tokens = json.loads(store.read_text())
    tokens.update({k: token for k in keys})
    _replace_private(store, json.dumps(tokens, indent=1, sort_keys=True))
    manifest_path = out / 'manifest.json'
    manifest = json.loads(manifest_path.read_text())
    digest = hashlib.sha256(token.encode()).hexdigest()
    for f in manifest['files']:
        if f.get('generated') and f"{f['host']}:{f['path']}" in keys:
            f['sha256'] = digest
    _replace_private(manifest_path, json.dumps(manifest, indent=1, sort_keys=True))


def rotation_prepare(out, role):
    principal, stage = _principal(role)
    tokens = json.loads((Path(out) / 'management' / 'service-secrets.json').read_text())
    keys = _role_keys(tokens, stage, role)
    d = _rotation_dir(out, role)
    if (d / 'pending.json').exists():
        raise Refused('a rotation of this role is already prepared (switch, revoke or remove management/rotation/' + role + ')')
    import uuid
    _write(d / 'current.json', json.dumps({'keys': keys, 'token': tokens[keys[0]]}))
    _write(d / 'pending.json', json.dumps({'request_id': str(uuid.uuid4()), 'credential_id': principal['credential_id'],
                                           'token': secrets.token_urlsafe(48)}))
    return {'role': role, 'credential_id': principal['credential_id'], 'prepared': True, 'files': keys}


def _rotation_state(out, role):
    d = Path(out) / 'management' / ROTATION / role
    try:
        return d, json.loads((d / 'current.json').read_text()), json.loads((d / 'pending.json').read_text())
    except FileNotFoundError:
        raise Refused('no prepared rotation of ' + role) from None


def rotation_apply(out, role, *, tenant, database_url_file, signing_key_id, credential_expires_at, grants_path=GRANTS, principals_path=PRINCIPALS):
    from datetime import datetime
    from nexloop_eios import service_grants as G
    principal, _ = _principal(role)
    _, current, pending = _rotation_state(out, role)
    if pending['credential_id'] != principal['credential_id']:
        raise Refused('the prepared rotation names another credential')
    # S79 (0391): the new token's scopes are compiled from the current service grants, as register compiles them, so a rotation also
    # moves the credential onto the scopes the grants now need (equal scopes: the binding is unchanged). After a scope change the
    # previous token still authenticates but its decisions are stale (EIOS compares the binding with the shared fact) until
    # revoke-credential --previous: switch right after apply.
    manifest, _ = merged_manifest(grants_path, principals_path)
    manifest, _ = G.resolve_private_targets(manifest, [])  # scopes only; control_budget_editor's are fixed whatever the targets
    expires_at = datetime.fromisoformat(credential_expires_at)
    scopes = sorted(G.compile_principal(manifest, tenant, principal, credential_expires_at=expires_at)[0].requested_scopes)
    result = G.rotate_credential(tenant, credential_id=principal['credential_id'], current_secret=current['token'], new_secret=pending['token'],
                                 expires_at=expires_at, request_id=pending['request_id'], database_url_file=database_url_file,
                                 signing_key_file=Path(out) / 'management' / 'signing.key.hex', signing_key_id=signing_key_id,
                                 requested_scopes=scopes)
    return {'role': role, **result}


def rotation_switch(out, role, *, back=False):
    _, current, pending = _rotation_state(out, role)
    _set_token(out, current['keys'], current['token'] if back else pending['token'])
    return {'role': role, 'switched_to': 'current' if back else 'new', 'files_rewritten': current['keys']}


def revoke_previous(out, role, *, tenant, database_url_file, signing_key_id):
    """After switch and the service's check: revoke the previous token (database only; the tree may be mounted read-only here)."""
    import uuid
    from nexloop_eios import service_grants as G
    principal, stage = _principal(role)
    d, current, pending = _rotation_state(out, role)
    tokens = json.loads((Path(out) / 'management' / 'service-secrets.json').read_text())
    if any(tokens.get(k) != pending['token'] for k in current['keys']):
        raise Refused('switch to the new token first: the tree still holds the previous one')
    result = G.revoke_credential(tenant, credential_id=principal['credential_id'], secret=current['token'], request_id=uuid.uuid5(uuid.UUID(pending['request_id']), 'revoke-previous'),
                                 database_url_file=database_url_file, signing_key_file=Path(out) / 'management' / 'signing.key.hex',
                                 signing_key_id=signing_key_id)
    return {'role': role, **result}


def rotation_finish(out, role):
    """After revoke-credential --previous: drop the rotation's files (the previous token is revoked, the new one is in the tree)."""
    d, current, pending = _rotation_state(out, role)
    tokens = json.loads((Path(out) / 'management' / 'service-secrets.json').read_text())
    if any(tokens.get(k) != pending['token'] for k in current['keys']):
        raise Refused('the tree does not hold the new token: switch (and revoke the previous token) first')
    shutil.rmtree(d)
    return {'role': role, 'finished': True}


def revoke_superseded(out, role, *, expires_at, tenant, database_url_file, signing_key_id, request_id):
    """S79: two active tokens and no rotation files (finish already ran, R65): revoke the one that expires exactly at expires_at, keeping
    the token this tree holds (it must expire later). The database checks both; nothing is read from the token beyond its digest."""
    from datetime import datetime
    from nexloop_eios import service_grants as G
    principal, stage = _principal(role)
    if (Path(out) / 'management' / ROTATION / role / 'pending.json').exists():
        raise Refused('a rotation of this role is prepared: use revoke-credential --previous')
    tokens = json.loads((Path(out) / 'management' / 'service-secrets.json').read_text())
    keys = _role_keys(tokens, stage, role)
    result = G.revoke_superseded_credential(tenant, credential_id=principal['credential_id'], keep_secret=tokens[keys[0]],
                                            expires_at=datetime.fromisoformat(expires_at), request_id=request_id,
                                            database_url_file=database_url_file, signing_key_file=Path(out) / 'management' / 'signing.key.hex',
                                            signing_key_id=signing_key_id)
    return {'role': role, **result}


def revoke_retired(out, role, *, credential_id, tenant, database_url_file, signing_key_id, request_id, grants_path=GRANTS):
    from nexloop_eios import service_grants as G
    retired = {r['role'] for r in json.loads(Path(grants_path).read_text()).get(G.RETIRED, [])}
    if role not in retired:
        raise Refused('not a retired principal of the service grants manifest: ' + role)
    result = G.revoke_credential(tenant, credential_id=credential_id, retired=True, request_id=request_id, database_url_file=database_url_file,
                                 signing_key_file=Path(out) / 'management' / 'signing.key.hex', signing_key_id=signing_key_id)
    return {'role': role, **result}


def configurator_window(bootstrap_dsn_file):
    """The configurator login window over the bootstrap socket (document §3b; configurator_window.py)."""
    return _configurator_window(bootstrap_dsn_file, refused=Refused)


def check(out, *, uids=False, compose_app=COMPOSE_APP):
    """deploy_checks.secret_distribution for each host tree, and every generated file unchanged against the manifest."""
    from nexloop_eios import deploy_checks
    out = Path(out)
    manifest = json.loads((out / 'manifest.json').read_text())
    problems = []
    import yaml
    compose = yaml.safe_load(Path(compose_app).read_text())
    for host in ('app', 'data'):
        root = out / host / 'secrets'
        owner_map = None
        if uids:
            owner_map = {f['service']: int(f['owner']) for f in manifest['files'] if f['host'] == host and f['owner'].isdigit()}
            if host == 'app':
                owner_map['api-oidc'] = owner_map['api']
        result = deploy_checks.secret_distribution(root, compose=compose if host == 'app' else None, uids=owner_map)
        problems += [f'{host}:{p}' for p in result['details']['secrets']['problems']]
    for f in manifest['files']:
        path = out / f['host'] / 'secrets' / f['path']
        if f.get('generated'):
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != f['sha256']:
                problems.append(f"changed_or_missing:{f['host']}:{f['path']}")
    for host in ('app', 'data'):
        listed = {f['path'] for f in manifest['files'] if f['host'] == host and f.get('generated')}
        if host == 'app':
            listed.update({'api-oidc/oidc-providers.json', 'api-oidc/oidc-client-secret'})
        present = {str(p.relative_to(out / host / 'secrets')) for p in (out / host / 'secrets').rglob('*') if p.is_file()}
        problems += [f'unlisted:{host}:{p}' for p in sorted(present - listed)]
    problems += metrics_problems(out / 'management' / 'metrics')
    pending = sorted(f"{f['host']}:{f['path']}" for f in manifest['files'] if not f.get('generated'))
    return {'ok': not problems, 'problems': problems, 'pending_manual_or_phase_c': pending}


def metrics_problems(directory):
    """G-METRICS-DSN: the APP_HOST metrics client is complete, owner-only (0600 files, 0700 directory) and certificate-only:
    verify-full, user nexloop_metrics, no password."""
    import stat
    problems = []
    if not directory.is_dir() or stat.S_IMODE(directory.stat().st_mode) != 0o700:
        return ['metrics:directory']
    for name in METRICS_FILES:
        path = directory / name
        if not path.is_file() or stat.S_IMODE(path.stat().st_mode) != 0o600:
            problems.append('metrics:file:' + name)
    if (directory / 'metrics.dsn').is_file():
        fields = dict(item.split('=', 1) for item in (directory / 'metrics.dsn').read_text().split())
        if fields.get('sslmode') != 'verify-full' or fields.get('user') != METRICS_ROLE or 'password' in fields:
            problems.append('metrics:dsn')
    return problems


def _browser_publish(args, entries):
    import psycopg
    from nexloop_eios.trusted_configuration import read_private_text
    if args.dry_run:
        return apply_browser(args.out, tenant=args.tenant, entries=entries, database_url_file=None, signing_key_id=None, dry_run=True)
    if not args.signing_key_id or bool(args.configurator_dsn_file) == bool(args.bootstrap_dsn_file):
        raise Refused('browser needs one of --configurator-dsn-file / --bootstrap-dsn-file and --signing-key-id (or --dry-run)')
    if args.configurator_dsn_file:
        return apply_browser(args.out, tenant=args.tenant, entries=entries, database_url_file=args.configurator_dsn_file, signing_key_id=args.signing_key_id)
    # Window mode: the current rows are read (read-only transaction) through the bootstrap socket, so an unchanged configuration
    # publishes nothing; the writes go through the configurator's own login only.
    with psycopg.connect(read_private_text(args.bootstrap_dsn_file, maximum=16384).strip(), connect_timeout=5) as reader:
        reader.execute('set transaction read only')
        state = browser_state(reader, args.tenant)
    pending, conflicts = _browser_pending(entries, state)
    if not any(pending.values()) and not conflicts:
        return apply_browser(args.out, tenant=args.tenant, entries=entries, database_url_file=None, signing_key_id=args.signing_key_id, state=state)
    with configurator_window(args.bootstrap_dsn_file) as dsn:
        return apply_browser(args.out, tenant=args.tenant, entries=entries, database_url_file=dsn, signing_key_id=args.signing_key_id, state=state)


def browser_rates_main(args):
    """browser-rates: publish only the missing or differing nexloop_identity rate policies (rate_policy_entries)."""
    return _browser_publish(args, rate_policy_entries())


def browser_main(args):
    import hashlib as _h

    from nexloop_eios.trusted_configuration import read_private_text
    seal = bytes.fromhex(read_private_text(args.identity_seal_file, maximum=128).strip())
    if len(seal) != 32:
        raise Refused('--identity-seal-file: 32 bytes as 64 hex')
    if args.additional_application_id:
        entries = additional_application_entries(application_id=args.additional_application_id, browser_application_id=args.browser_application_id,
                                                 workbench_application_id=args.workbench_application_id, seal_digest=_h.sha256(seal).hexdigest(),
                                                 accounts=args.additional_accounts, operator_label=args.operator_label)
    else:
        entries = browser_entries(browser_application_id=args.browser_application_id, workbench_application_id=args.workbench_application_id,
                                  seal_digest=_h.sha256(seal).hexdigest(), webchat_accounts=args.webchat_accounts,
                                  workbench_accounts=args.workbench_accounts, operator_label=args.operator_label)
    return _browser_publish(args, entries)


# Signing key rotation (run-34, 2026-10-15): register one more Authority signing key without changing any authority. 0050/0162
# control.nexloop_configure_manifest inserts (key_id, material, active) on conflict(key_id) do nothing and requires that exact
# row afterwards; every list of the manifest is processed item by item, so a manifest whose lists are all empty writes and revokes
# nothing else (it only appends a publication row and advances authority_revision by one). Existing keys stay active.
def signing_key_state(connection, key_id):
    """The current row of `key_id` (read-only): (material, active) or None."""
    row = connection.execute('select key_material, active from authz.nexloop_authority_signing_keys where key_id=%s', (key_id,)).fetchone()
    return None if row is None else (bytes(row[0]), row[1])


def register_signing_key(out, *, tenant, signing_key_id, database_url_file, state=None, synthetic=False):
    """Publish an empty manifest carrying management/signing.key.hex under `signing_key_id`. With `state` (the current row of that
    key id) an already registered identical key publishes nothing; a key id held by other material is refused."""
    import uuid
    from nexloop_eios import service_grants as G
    from nexloop_eios.postgres_artifacts import canonical_payload
    from nexloop_eios.trusted_configuration import apply_manifest_with_secrets, read_private_text
    hex_file = Path(out) / 'management' / ('synthetic-signing.key.hex' if synthetic else 'signing.key.hex')
    material = bytes.fromhex(read_private_text(hex_file, maximum=128))
    if len(material) != 32 or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', signing_key_id or ''):
        raise Refused('signing key: 32 bytes in management/signing.key.hex and a key id without colons')
    if state is not None:
        if state[0] != material:
            raise Refused('the key id is registered with other key material (key ids are immutable): choose a new key id')
        if state[1]:
            return {'changed': False, 'signing_key_id': signing_key_id}
        raise Refused('the key id is registered but inactive; 0050 never reactivates a key')
    current = G.inventory(database_url_file, tenant)
    if not current['tenant_present']:
        raise Refused('tenant not configured yet: run register first')
    body = {'schema_version': '1.0', 'tenant_id': tenant, 'expected_revision': current['authority_revision'], 'tenant_status': current['tenant_status'],
            'object_types': [], 'actions': [], 'functions': [], 'authority_facts': [], 'service_credentials': [], 'browser_applications': [],
            'browser_business_applications': [], 'browser_rate_policies': [], 'identity_allowances': []}
    body['manifest_id'] = str(uuid.uuid5(G.NAMESPACE, tenant + ':stage-signing-key:' + signing_key_id + ':' + hashlib.sha256(material).hexdigest()))
    result = apply_manifest_with_secrets(body, database_url_file=database_url_file, signing_key_file=hex_file, signing_key_id=signing_key_id, service_secrets={})
    return {'changed': True, 'signing_key_id': signing_key_id, 'authority_revision': result['authority_revision']}


def signing_key_main(args):
    import psycopg
    from nexloop_eios.trusted_configuration import read_private_text
    if bool(args.configurator_dsn_file) == bool(args.bootstrap_dsn_file):
        raise Refused('signing-key needs one of --configurator-dsn-file / --bootstrap-dsn-file')
    if args.configurator_dsn_file:
        return register_signing_key(args.out, tenant=args.tenant, signing_key_id=args.signing_key_id, database_url_file=args.configurator_dsn_file, synthetic=args.synthetic)
    # Window mode: the current row is read (read-only transaction) through the bootstrap socket; an identical registered key opens
    # no window and publishes nothing.
    with psycopg.connect(read_private_text(args.bootstrap_dsn_file, maximum=16384).strip(), connect_timeout=5) as reader:
        reader.execute('set transaction read only')
        state = signing_key_state(reader, args.signing_key_id)
    if state is not None:
        return register_signing_key(args.out, tenant=args.tenant, signing_key_id=args.signing_key_id, database_url_file=None, state=state, synthetic=args.synthetic)
    with configurator_window(args.bootstrap_dsn_file) as dsn:
        return register_signing_key(args.out, tenant=args.tenant, signing_key_id=args.signing_key_id, database_url_file=dsn, synthetic=args.synthetic)


# Setup credentials (NX-032 A1 design §4.4, T6): business_setup and catalog_setup run once per consumer as their own service
# principals (stage-principals.v1.json manifest_version 2). No Compose service mounts their credentials, so they are not in the
# phase A catalog: this adds them to an existing tree below setup/ (outside app/ and data/, which `check` keeps exact) and to
# management/service-secrets.json, where register reads every principal's token. A principal that already has a token (the effect
# executor, the relay Source) gets a copy of it, never a second one. Idempotent: present entries are kept as they are.
SETUP_PREFIX = 'setup/'


def setup_credentials(out, principals_path=PRINCIPALS):
    import os
    out = Path(out)
    stage = _stage_principals(principals_path)
    store = out / 'management' / 'service-secrets.json'
    tokens = json.loads(store.read_text())
    by_role = {}
    for key, token in tokens.items():
        role = stage['credential_files'].get(key.split(':', 1)[1])
        if role is not None:
            by_role.setdefault(role, token)
    wanted = sorted(path for path in stage['credential_files'] if path.startswith(SETUP_PREFIX))
    added = []
    for path in wanted:
        key, target = 'setup:' + path, out / path
        if key in tokens:
            if not target.is_file() or target.read_text() != tokens[key]:
                raise Refused('setup credential file differs from service-secrets.json: ' + path)
            continue
        if target.exists():
            raise Refused('setup credential file exists without a service-secrets.json entry: ' + path)
        role = stage['credential_files'][path]
        token = by_role.setdefault(role, secrets.token_urlsafe(48))
        _write(target, token)
        tokens[key] = token
        added.append(path)
    if added:
        # Replace the store atomically (0600, same directory); earlier entries are unchanged.
        temporary = store.with_name('.service-secrets.json.new')
        temporary.unlink(missing_ok=True)
        _write(temporary, json.dumps(tokens, indent=1, sort_keys=True))
        os.replace(temporary, store)
    return {'changed': bool(added), 'added': added, 'setup_files': len(wanted)}


CATALOG = {'capabilities_path': ROOT / 'deploy/configuration/capabilities.v1.json', 'system_actions_path': ROOT / 'deploy/configuration/system-actions.v1.json',
           'business_actions_path': ROOT / 'deploy/configuration/business-actions.v1.json',
           'system_types_path': ROOT / 'deploy/ontology/system-object-types.v1.json', 'business_types_path': ROOT / 'deploy/ontology/business-object-types.v1.json'}
# Worker configuration files that need no database read (run-41 §4.1, design §4): the shipped settings and an empty match
# configuration. recall-types.json and relay-run-profile.json read the published state: scripts/deploy/tenant_config.py (T6).
WORKER_CONFIG = {'commitments.json': 'deploy/configuration/commitments.v1.json', 'commercial.json': 'deploy/configuration/commercial.v1.json',
                 'plan-reevaluation.json': 'deploy/configuration/plan-reevaluation.v2.json', 'reply-guarantee.json': 'deploy/configuration/reply-guarantee.v4.json'}


def emit_worker_config(directory):
    directory = Path(directory)
    written = []
    for name, source in WORKER_CONFIG.items():
        _write(directory / name, (ROOT / source).read_text())
        written.append(name)
    _write(directory / 'claim-match.json', '{}\n')
    return written + ['claim-match.json']


def publish_main(args):
    from nexloop_eios import catalog_publish as P
    # ADR-045 C1: the stage-only manifest only for a deployment explicitly marked stage, refused before anything is compiled or sent.
    try:
        path = P.stage_only(args.stage_capabilities, args.deployment_marker)
    except P.CatalogPublishRefused as refused:
        raise Refused(str(refused)) from None
    stage = {} if path is None else {'stage_capabilities_path': path}
    compiled = P.compile_catalog(args.tenant, **CATALOG, **stage)
    counts = {'object_types': len(compiled['object_types']), 'actions': len(compiled['actions']), 'functions': len(compiled['functions']),
              **({'stage_manifest': compiled['stage_manifest']} if 'stage_manifest' in compiled else {})}
    emitted = emit_worker_config(args.emit_config) if args.emit_config else None
    dry_run_details = {'workbench_owner_grants': _action_lifecycle_owner_grants()} if args.dry_run else {}
    if args.dry_run and not (args.configurator_dsn_file or args.bootstrap_dsn_file):
        return {'dry_run': True, 'compared': False, **counts, **dry_run_details,
                'actions_to_publish': sorted(a['definition']['stable_name'] for a in compiled['actions']), 'emitted': emitted}
    if not args.signing_key_id or bool(args.configurator_dsn_file) == bool(args.bootstrap_dsn_file):
        raise Refused('publish needs one of --configurator-dsn-file / --bootstrap-dsn-file and --signing-key-id (or --dry-run alone)')
    signing = Path(args.out) / 'management' / 'signing.key.hex'

    def run(dsn):
        return P.publish(compiled, args.tenant, database_url_file=dsn, signing_key_file=signing, signing_key_id=args.signing_key_id, dry_run=args.dry_run)
    if args.configurator_dsn_file:
        result = run(args.configurator_dsn_file)
    else:
        with configurator_window(args.bootstrap_dsn_file) as dsn:
            result = run(dsn)
    return {**result, **dry_run_details, 'emitted': emitted}


def credential_main(args):
    def database(run):
        if bool(args.configurator_dsn_file) == bool(args.bootstrap_dsn_file) or not args.tenant or not args.signing_key_id:
            raise Refused('needs --tenant, --signing-key-id and one of --configurator-dsn-file / --bootstrap-dsn-file')
        if args.configurator_dsn_file:
            return run(args.configurator_dsn_file)
        with configurator_window(args.bootstrap_dsn_file) as dsn:
            return run(dsn)
    if args.command == 'rotate-credential':
        if args.prepare:
            return rotation_prepare(args.out, args.role)
        if args.switch or args.switch_back:
            return rotation_switch(args.out, args.role, back=args.switch_back)
        if args.finish:
            return rotation_finish(args.out, args.role)
        if not args.credential_expires_at:
            raise Refused('--apply needs --credential-expires-at')
        return database(lambda dsn: rotation_apply(args.out, args.role, tenant=args.tenant, database_url_file=dsn, signing_key_id=args.signing_key_id,
                                                   credential_expires_at=args.credential_expires_at))
    if args.previous:
        return database(lambda dsn: revoke_previous(args.out, args.role, tenant=args.tenant, database_url_file=dsn, signing_key_id=args.signing_key_id))
    if args.superseded:
        if not (args.expires_at and args.request_id):
            raise Refused('--superseded needs --expires-at and --request-id')
        return database(lambda dsn: revoke_superseded(args.out, args.role, expires_at=args.expires_at, tenant=args.tenant, database_url_file=dsn,
                                                      signing_key_id=args.signing_key_id, request_id=args.request_id))
    if not (args.credential_id and args.request_id):
        raise Refused('--retired needs --credential-id and --request-id')
    return database(lambda dsn: revoke_retired(args.out, args.role, credential_id=args.credential_id, tenant=args.tenant, database_url_file=dsn,
                                               signing_key_id=args.signing_key_id, request_id=args.request_id))


def lane_mode(args):
    from nexloop_eios.stage_render import load_env
    from nexloop_eios.trusted_configuration import configurator_connection
    mode = load_env(args.stage_env).get('NEXLOOP_LANE_QUEUE_ENFORCE', 'check')
    window = configurator_window(args.bootstrap_dsn_file) if args.bootstrap_dsn_file else nullcontext(args.configurator_dsn_file)
    with window as dsn, configurator_connection(dsn) as db:
        return db.execute('select control.nexloop_lane_queue_mode_set(%s,%s,%s)', (args.tenant, 'real', mode)).fetchone()[0]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    lane = sub.add_parser('lane-mode', help='apply the stage lane mode for one real tenant through the configurator')
    lane.add_argument('--stage-env', required=True)
    lane.add_argument('--tenant', required=True)
    dsn = lane.add_mutually_exclusive_group(required=True)
    dsn.add_argument('--configurator-dsn-file')
    dsn.add_argument('--bootstrap-dsn-file')
    c = sub.add_parser('catalog')
    c.add_argument('--compose-app', type=Path, default=COMPOSE_APP)
    c.add_argument('--compose-data', type=Path, default=COMPOSE_DATA)
    g = sub.add_parser('generate')
    g.add_argument('--out', type=Path, required=True)
    g.add_argument('--ca-dir', type=Path, required=True)
    g.add_argument('--params', type=Path, required=True)
    r = sub.add_parser('register')
    r.add_argument('--out', type=Path, required=True)
    r.add_argument('--tenant', required=True)
    r.add_argument('--configurator-dsn-file', type=Path)
    r.add_argument('--bootstrap-dsn-file', type=Path, help='open a configurator login window over this bootstrap socket DSN (document §3b)')
    r.add_argument('--signing-key-id')
    r.add_argument('--credential-expires-at')
    r.add_argument('--dry-run', action='store_true')
    b = sub.add_parser('browser', help='G1: browser applications, login rate policy and initial identity allowances (0050)')
    b.add_argument('--out', type=Path, required=True)
    b.add_argument('--tenant', required=True)
    b.add_argument('--browser-application-id', required=True)
    b.add_argument('--workbench-application-id', required=True)
    b.add_argument('--identity-seal-file', type=Path, required=True, help='the 32-byte hex idempotency key initial_identity --create will use')
    b.add_argument('--webchat-accounts', type=int, default=10)
    b.add_argument('--workbench-accounts', type=int, default=5)
    b.add_argument('--operator-label', default='stage-owner')
    b.add_argument('--additional-application-id', help='publish only one more application with its own allowance (a full allowance is never raised)')
    b.add_argument('--additional-accounts', type=int, default=5)
    b.add_argument('--configurator-dsn-file', type=Path)
    b.add_argument('--bootstrap-dsn-file', type=Path)
    b.add_argument('--signing-key-id')
    b.add_argument('--dry-run', action='store_true')
    br = sub.add_parser('browser-rates', help='publish only the nexloop_identity browser rate policies (no application, no allowance)')
    br.add_argument('--out', type=Path, required=True)
    br.add_argument('--tenant', required=True)
    br.add_argument('--configurator-dsn-file', type=Path)
    br.add_argument('--bootstrap-dsn-file', type=Path)
    br.add_argument('--signing-key-id')
    br.add_argument('--dry-run', action='store_true')
    sk = sub.add_parser('signing-key', help='register management/signing.key.hex under a new key id (empty manifest; no authority change)')
    sk.add_argument('--out', type=Path, required=True)
    sk.add_argument('--tenant', required=True)
    sk.add_argument('--synthetic', action='store_true', help='register the dedicated synthetic worker signing key')
    sk.add_argument('--signing-key-id', required=True)
    sk.add_argument('--configurator-dsn-file', type=Path)
    sk.add_argument('--bootstrap-dsn-file', type=Path)
    sc = sub.add_parser('setup-credentials', help='A3: the credential files of business_setup/catalog_setup below setup/ (before register)')
    sc.add_argument('--out', type=Path, required=True)
    q = sub.add_parser('publish', help='A1: the tenant catalog (object types, Actions, Functions) through 0050')
    q.add_argument('--out', type=Path, required=True)
    q.add_argument('--tenant', required=True)
    q.add_argument('--configurator-dsn-file', type=Path)
    q.add_argument('--bootstrap-dsn-file', type=Path)
    q.add_argument('--signing-key-id')
    q.add_argument('--dry-run', action='store_true', help='compare only; without a DSN file only the compiled counts')
    q.add_argument('--emit-config', type=Path, help='write the worker configuration files the catalog makes valid (design §4)')
    q.add_argument('--stage-capabilities', type=Path, help='ADR-045: merge deploy/stage/capabilities.stage.v*.json (stage only)')
    q.add_argument('--deployment-marker', type=Path, help='ADR-045: the private marker file of the target deployment (environment stage)')
    rr = sub.add_parser('reissue-role', help='re-issue one service\'s DSN and client certificate for its current PRIMARY_ROLE')
    rr.add_argument('--out', type=Path, required=True)
    rr.add_argument('--ca-dir', type=Path, required=True)
    rr.add_argument('--params', type=Path, required=True)
    rr.add_argument('--service', required=True)
    ad = sub.add_parser('add-service', help='release 53: the files of a backend service new in the Compose file (DSN, client certificate, service credential)')
    ad.add_argument('--out', type=Path, required=True)
    ad.add_argument('--ca-dir', type=Path, required=True)
    ad.add_argument('--params', type=Path, required=True)
    ad.add_argument('--service', required=True)
    synth = sub.add_parser('add-synthetic-lane', help='ADR-048: add both synthetic services to an existing management secret tree')
    synth.add_argument('--out', type=Path, required=True)
    synth.add_argument('--ca-dir', type=Path, required=True)
    synth.add_argument('--params', type=Path, required=True)
    m = sub.add_parser('metrics', help='G-METRICS-DSN: add the read-only metrics client to a tree generated before it existed')
    m.add_argument('--out', type=Path, required=True)
    m.add_argument('--ca-dir', type=Path, required=True)
    m.add_argument('--params', type=Path, required=True)
    mkp = sub.add_parser('machine-key-peppers', help='NX-062 M3: add the machine key peppers to a tree generated before them, or append a version')
    mkp.add_argument('--out', type=Path, required=True)
    mkp.add_argument('--rotate', action='store_true', help='append the next pepper version (old versions keep verifying issued keys); restart api-1 and api-2')
    etk = sub.add_parser('entry-ticket-key', help='S81: the entry ticket key shared by the api and the reference endpoint (ADR-043)')
    etk.add_argument('--out', type=Path, required=True)
    etk.add_argument('--rotate', action='store_true', help='replace the key: every unused staff ticket stops working; restart api and endpoint')
    oidc = sub.add_parser('add-api-oidc-dir', help='prepare the private OIDC directory in an existing APP secret tree')
    oidc.add_argument('--out', type=Path, required=True)
    itk = sub.add_parser('identity-token-key', help='NX-058: add the workbench one-time secret key to a tree generated before it existed')
    itk.add_argument('--out', type=Path, required=True)
    itk.add_argument('--rotate', action='store_true', help='replace the key: every unused code and invitation stops working; restart api and api-2 together')
    rc = sub.add_parser('rotate-credential', help='I31: renew one service credential (prepare, apply, switch, switch-back, finish)')
    rc.add_argument('--out', type=Path, required=True)
    rc.add_argument('--role', required=True)
    rc_mode = rc.add_mutually_exclusive_group(required=True)
    for flag in ('--prepare', '--apply', '--switch', '--switch-back', '--finish'):
        rc_mode.add_argument(flag, action='store_true')
    rc.add_argument('--tenant')
    rc.add_argument('--configurator-dsn-file', type=Path)
    rc.add_argument('--bootstrap-dsn-file', type=Path)
    rc.add_argument('--signing-key-id')
    rc.add_argument('--credential-expires-at')
    rv = sub.add_parser('revoke-credential', help='I31: revoke the previous token after a rotation, a superseded token (S79), or every token of a retired principal')
    rv.add_argument('--out', type=Path, required=True)
    rv.add_argument('--role', required=True)
    rv_mode = rv.add_mutually_exclusive_group(required=True)
    rv_mode.add_argument('--previous', action='store_true')
    rv_mode.add_argument('--retired', action='store_true')
    rv_mode.add_argument('--superseded', action='store_true', help='S79: no rotation files left; revoke the token expiring at --expires-at')
    rv.add_argument('--credential-id', help='with --retired: the retired principal\'s credential id')
    rv.add_argument('--expires-at', help='with --superseded: the exact expiry of the token to revoke (another, later one is kept)')
    rv.add_argument('--request-id', help='with --retired / --superseded: a fixed UUID, so a repeated run is a replay')
    rv.add_argument('--tenant', required=True)
    rv.add_argument('--configurator-dsn-file', type=Path)
    rv.add_argument('--bootstrap-dsn-file', type=Path)
    rv.add_argument('--signing-key-id', required=True)
    k = sub.add_parser('check')
    k.add_argument('--out', type=Path, required=True)
    k.add_argument('--uids', action='store_true', help='also require the intended owners (on the host after install)')
    args = parser.parse_args(argv)
    try:
        if args.command == 'catalog':
            out = {'files': [{k: v for k, v in e.items() if k != 'secret'} for e in catalog(args.compose_app, args.compose_data)]}
            code = 0
        elif args.command == 'lane-mode':
            out, code = lane_mode(args), 0
        elif args.command == 'register':
            if not args.dry_run and (not (args.signing_key_id and args.credential_expires_at)
                                     or bool(args.configurator_dsn_file) == bool(args.bootstrap_dsn_file)):
                raise Refused('register needs one of --configurator-dsn-file / --bootstrap-dsn-file, --signing-key-id and --credential-expires-at (or --dry-run)')
            def run(dsn):
                return register(args.out, tenant=args.tenant, database_url_file=dsn, signing_key_id=args.signing_key_id,
                                credential_expires_at=args.credential_expires_at, dry_run=args.dry_run)
            # R76 step 8: a dry run with --bootstrap-dsn-file opens the configurator window too - the follow preview reads the
            # Action lineage through the configurator role (service_grants.action_lineage); the dry run writes nothing and the
            # window closes as usual.
            if args.bootstrap_dsn_file:
                with configurator_window(args.bootstrap_dsn_file) as dsn:
                    out = run(dsn)
            else:
                out = run(args.configurator_dsn_file)
            code = 0
        elif args.command == 'browser':
            out, code = browser_main(args), 0
        elif args.command == 'browser-rates':
            out, code = browser_rates_main(args), 0
        elif args.command == 'signing-key':
            out, code = signing_key_main(args), 0
        elif args.command == 'setup-credentials':
            out, code = setup_credentials(args.out), 0
        elif args.command == 'publish':
            out, code = publish_main(args), 0
        elif args.command == 'reissue-role':
            out, code = reissue_role(args.out, args.ca_dir, args.params, args.service), 0
        elif args.command == 'add-service':
            out, code = add_service(args.out, args.ca_dir, args.params, args.service), 0
        elif args.command == 'add-synthetic-lane':
            out, code = add_synthetic_lane(args.out, args.ca_dir, args.params), 0
        elif args.command in ('rotate-credential', 'revoke-credential'):
            out, code = credential_main(args), 0
        elif args.command == 'machine-key-peppers':
            out, code = add_machine_key_peppers(args.out, rotate=args.rotate), 0
        elif args.command == 'entry-ticket-key':
            out, code = add_entry_ticket_key(args.out, rotate=args.rotate), 0
        elif args.command == 'add-api-oidc-dir':
            out, code = add_api_oidc_dir(args.out), 0
        elif args.command == 'identity-token-key':
            out, code = add_identity_token_key(args.out, rotate=args.rotate), 0
        elif args.command == 'metrics':
            out, code = add_metrics(args.out, args.ca_dir, args.params), 0
        elif args.command == 'generate':
            out, code = generate(args.out, args.ca_dir, args.params), 0
        else:
            out = check(args.out, uids=args.uids)
            code = 0 if out['ok'] else 1
    except Exception as error:
        from nexloop_eios.service_grants import ServiceGrantsRejected
        if not isinstance(error, (Refused, issue_certs.Refused, ServiceGrantsRejected, OSError, ValueError, KeyError)):
            raise
        if isinstance(error, ServiceGrantsRejected):
            print(json.dumps({'ok': False, 'error': 'ServiceGrantsRejected', 'detail': error.reason}))
            return 2
        print(json.dumps({'ok': False, 'error': type(error).__name__, 'detail': str(error) if isinstance(error, (Refused, issue_certs.Refused)) or type(error).__name__ in ('CatalogPublishRefused', 'CatalogManifestRejected') else None}))
        return 2
    print(json.dumps(out, sort_keys=True))
    return code


if __name__ == '__main__':
    sys.exit(main())
