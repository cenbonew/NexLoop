"""NX-056 day-2 CLI with a fake Keychain executable and a local HTTPS workbench."""
import io
import json
import os
import runpy
import socket
import ssl
import stat
import subprocess
import sys
import time
from contextlib import redirect_stderr, redirect_stdout
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from threading import Thread
from types import SimpleNamespace

import pytest

MAIN = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/stage/approval_drill.py'))['main']
API = '/api/v1/workbench'
A1, A2, A3, A4 = [f'00000000-0000-4000-9000-{n:012d}' for n in range(1, 5)]
APPROVER3 = 'fake-owner-three'
APPROVER2 = 'fake-owner-two'
PASSWORD = 'fake-password-material'
ACTION = 'eios:action:nexloop.service.request:1'
REASONS = {key: f'fake-reason-{key}' for key in
           ('R1', 'R1_close', 'R1_approve', 'R2', 'W', 'R3', 'R3_reject', 'R4', 'self_approval_probe')}


@pytest.fixture(scope='session')
def tls(tmp_path_factory):
    root = tmp_path_factory.mktemp('drill-tls')
    cert, key = root / 'cert.pem', root / 'key.pem'
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-subj', '/CN=workbench.example', '-addext', 'subjectAltName=DNS:workbench.example',
                    '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)
    return cert, key


@pytest.fixture
def drill(tmp_path, monkeypatch, tls):
    path, log = tmp_path / 'plan.json', tmp_path / 'keychain-calls'
    script = tmp_path / 'security'
    script.write_text(f'#!{sys.executable}\n' + '''
import json, os, sys, time
with open(os.environ['FAKE_KEYCHAIN_LOG'], 'a') as stream:
    stream.write(json.dumps(sys.argv[1:]) + '\\n')
print('fake-keychain-stderr', file=sys.stderr)
mode = os.environ.get('FAKE_KEYCHAIN_MODE')
if sys.argv[3].endswith('two') and mode == 'timeout':
    time.sleep(60)
if '-w' in sys.argv:
    if sys.argv[3].endswith('two') and mode in ('nonzero', 'empty'):
        if mode == 'nonzero':
            print('fake-keychain-stdout')
            sys.exit(3)
        print()
    else:
        sys.stdout.write('fake-password-material \\n\\n')
''')
    script.chmod(0o700)
    monkeypatch.setenv('PATH', str(tmp_path) + os.pathsep + os.environ['PATH'])
    monkeypatch.setenv('FAKE_KEYCHAIN_LOG', str(log))

    requests, replies = [], []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            self.respond()

        def do_GET(self):
            self.respond()

        def respond(self):
            length = int(self.headers.get('Content-Length', 0))
            body = json.loads(self.rfile.read(length)) if length else None
            requests.append((self.command, self.path.removeprefix(API), self.headers, body))
            status, response = replies.pop(0) if replies else (500, {})
            if status is None:
                return  # The request reached the server, but its response was lost.
            self.send_response(status)
            if self.path.endswith('/auth/login'):
                username = body['username']
                self.send_header('Set-Cookie', f'session=cookie-{username}; Path=/; Secure; HttpOnly')
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(response).encode())

        def log_message(self, *args):
            pass

    cert, key = tls
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(cert, key)
    threads = []

    class LocalSocket(socket.socket):
        def setsockopt(self, level, option, value):
            if (level, option) != (socket.IPPROTO_TCP, socket.TCP_NODELAY):
                super().setsockopt(level, option, value)

    # The fake server speaks real HTTP over TLS on a local socket pair. Only connection setup
    # is replaced, so the test needs neither DNS nor permission to bind a listening port.
    def connect(address, timeout, source_address):
        assert address == ('workbench.example', 443)
        client, peer = socket.socketpair()
        client = LocalSocket(fileno=client.detach())
        client.settimeout(timeout)
        peer.settimeout(timeout)

        def respond():
            with peer, context.wrap_socket(peer, server_side=True) as connection:
                Handler(connection, ('workbench.example', 443), None)

        thread = Thread(target=respond, daemon=True)
        threads.append(thread)
        thread.start()
        return client

    monkeypatch.setattr(socket, 'create_connection', connect)
    config = {
        'schema': 'nexloop-approval-drill-plan/1',
        'base_url': 'https://workbench.example',
        'ca_file': str(cert),
        'evidence_file': str(tmp_path / 'private' / 'evidence.jsonl'),
        'ids_file': str(tmp_path / 'private' / 'ids.json'),
        'accounts': {'approver3': {'username': APPROVER3, 'keychain_service': 'fake-entry-three'},
                     'approver2': {'username': APPROVER2, 'keychain_service': 'fake-entry-two'}},
        'switch_action_type': ACTION,
        'reasons': REASONS,
        'pause_after_8_3_seconds': 0,
    }

    class CLI:
        def write(self):
            path.write_text(json.dumps(config))
            path.chmod(0o600)

        def run(self, *args, enter=''):
            stdout, stderr = io.StringIO(), io.StringIO()
            read_fd, write_fd = os.pipe()
            with os.fdopen(write_fd, 'w') as pipe:
                pipe.write(enter)
            with os.fdopen(read_fd) as stdin, monkeypatch.context() as patch, redirect_stdout(stdout), redirect_stderr(stderr):
                patch.setattr(sys, 'stdin', stdin)
                code = MAIN(list(args))
            for thread in threads:
                thread.join(timeout=2)
                assert not thread.is_alive()
            threads.clear()
            return SimpleNamespace(returncode=code, stdout=stdout.getvalue(), stderr=stderr.getvalue())

        def phase(self, phase, *options, enter=''):
            return self.run('plan', '--config', str(path), '--phase', phase, *options, enter=enter)

        def calls(self):
            return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    cli = CLI()
    cli.config, cli.path, cli.requests, cli.replies = config, path, requests, replies
    cli.evidence, cli.ids = Path(config['evidence_file']), Path(config['ids_file'])
    cli.write()
    return cli


def rows(*, mine=(), to_decide=(), to_execute=(), solo=False):
    return 200, dict(mine=list(mine), to_decide=list(to_decide), to_execute=list(to_execute), solo_mode={'enabled': solo})


def row(approval_id, status='waiting_approval', **extra):
    return {'approval_id': approval_id, 'status': status, **extra}


def login(username):
    return 200, {'csrf_token': f'csrf-{username}', 'principal': username}


def refusal(reason):
    return 409, {'code': 'not_allowed_in_state', 'details': {'reason': reason}, 'message': REASONS['R2']}


def assert_clean(drill, result):
    combined = result.stdout + result.stderr
    if drill.evidence.exists():
        combined += drill.evidence.read_text()
    for value in (APPROVER2, APPROVER3, PASSWORD, *REASONS.values(), drill.config['base_url'],
                  'fake-keychain-stderr', 'fake-keychain-stdout', 'fake-entry-', 'drill-', 'csrf-', 'cookie-'):
        assert value not in combined


@pytest.mark.parametrize('key', ['PASSWORD_hint', 'mySecret', 'AccessToken'])
def test_rejects_nested_credential_keys(drill, key):
    drill.config['accounts']['approver2'][key] = 'fake-forbidden-value'
    drill.write()
    result = drill.phase('A')
    assert result.returncode == 2 and 'forbidden_config_key' in result.stderr
    assert 'fake-forbidden-value' not in result.stderr
    assert not drill.calls() and not drill.requests and not drill.evidence.exists()


def test_rejects_credential_key_inside_nested_lists(drill):
    drill.config['accounts']['approver2']['extra'] = [[{'nested': [{'tOkEnHint': 'fake-forbidden-value'}]}]]
    drill.write()
    result = drill.phase('A')
    assert result.returncode == 2 and 'forbidden_config_key' in result.stderr
    assert 'fake-forbidden-value' not in result.stderr
    assert not drill.calls() and not drill.requests


@pytest.mark.parametrize('mode', [0o400, 0o644])
def test_config_requires_exact_0600(drill, mode):
    drill.path.chmod(mode)
    assert drill.phase('0').returncode == 2
    assert not drill.calls() and not drill.requests


def test_config_requires_caller_ownership(drill, monkeypatch):
    other_uid = drill.path.stat().st_uid + 1
    monkeypatch.setattr(os, 'getuid', lambda: other_uid)
    assert drill.phase('0').returncode == 2
    assert not drill.calls() and not drill.requests


@pytest.mark.parametrize('mode', ['nonzero', 'empty'])
def test_failed_or_empty_second_keychain_read_precedes_any_http(drill, monkeypatch, mode):
    monkeypatch.setenv('FAKE_KEYCHAIN_MODE', mode)
    result = drill.phase('A')
    assert result.returncode == 2 and not drill.requests and not drill.evidence.exists()
    assert len(drill.calls()) == 2
    assert_clean(drill, result)


@pytest.mark.parametrize('phase', ['0', 'A'])
def test_keychain_timeout_precedes_any_http(drill, monkeypatch, phase):
    monkeypatch.setenv('FAKE_KEYCHAIN_MODE', 'timeout')
    result = drill.phase(phase)
    assert result.returncode == 2 and 'keychain_timeout' in result.stdout + result.stderr
    assert len(drill.calls()) == 2 and not drill.requests and not drill.evidence.exists()
    assert_clean(drill, result)


@pytest.mark.parametrize('phase', ['0', 'A', 'B', 'C'])
def test_dry_run_never_calls_keychain_or_workbench_or_writes_evidence(drill, phase):
    result = drill.phase(phase, '--dry-run')
    assert result.returncode == 0 and result.stdout
    assert all(json.loads(line)['dry_run'] for line in result.stdout.splitlines())
    assert not drill.calls() and not drill.requests and not drill.evidence.exists() and not drill.ids.exists()
    assert_clean(drill, result)


def test_phase_stops_at_first_mismatch_without_further_http_posts(drill):
    pending = row(A1)
    drill.replies += [login(APPROVER3), (200, pending), rows(mine=[pending]), refusal('unexpected-private-code')]
    result = drill.phase('A')
    assert result.returncode == 1
    assert [req[1] for req in drill.requests] == [
        '/auth/login', '/actions/set_real_dispatch', '/approvals', '/actions/decide_approval']
    assert json.loads(result.stdout.splitlines()[-1])['error'] == 'unexpected_result'
    assert 'unexpected-private-code' not in drill.evidence.read_text() + result.stdout
    assert json.loads(drill.ids.read_text()) == {'A1': A1, 'progress': {'A': {'step': '8.2a', 'status': 'pending'}}}
    assert_clean(drill, result)


def test_phase_a_with_existing_a3_refuses_replay(drill):
    drill.ids.parent.mkdir()
    drill.ids.write_text(json.dumps({'A3': A3}))
    drill.ids.chmod(0o600)
    result = drill.phase('A')
    assert result.returncode == 1
    assert json.loads(result.stdout) == {'phase': 'A', 'error': 'phase_replay_refused', 'next_phase': 'B'}
    assert not drill.requests and not drill.calls() and not drill.evidence.exists()


def test_lost_response_before_approval_id_refuses_replay(drill):
    drill.replies += [login(APPROVER3), (None, None)]
    assert drill.phase('A').returncode == 1
    assert json.loads(drill.ids.read_text()) == {'progress': {'A': {'step': '8.1', 'status': 'pending'}}}
    assert [request[1] for request in drill.requests] == ['/auth/login', '/actions/set_real_dispatch']
    drill.requests.clear()
    result = drill.phase('A')
    assert result.returncode == 1
    assert json.loads(result.stdout) == {'phase': 'A', 'error': 'phase_replay_refused', 'verify_step': '8.1'}
    assert not drill.requests and len(drill.calls()) == 2


def test_all_phases_share_approval_ids_and_keep_account_sessions_separate(drill):
    drill.replies += [login(APPROVER3), rows(), (200, {})]
    result = drill.phase('0')
    assert result.returncode == 0
    assert [json.loads(line)['step'] for line in result.stdout.splitlines()] == ['N9', 'N9', 'N10']
    assert drill.calls() == [
        ['find-generic-password', '-s', 'fake-entry-three'],
        ['find-generic-password', '-s', 'fake-entry-two'],
        ['find-generic-password', '-s', 'fake-entry-three', '-w'],
    ]
    assert_clean(drill, result)

    pending = row(A1)
    frozen = dict(scope_kind='action_type', action_type=ACTION, enabled=True, data_mode=None, reason=REASONS['R1'])
    approved = row(A1, 'approved', inputs=frozen, operation='set_real_dispatch')
    drill.requests.clear()
    drill.replies += [
        login(APPROVER3), (200, pending), rows(mine=[pending]), refusal('self_approval'),
        login(APPROVER2), rows(to_decide=[pending]), (200, row(A1, 'approved')),
        rows(to_execute=[approved]), (200, {'approval': 'consumed'}), (200, {}),
        (200, row(A2)), (200, row(A2, 'cancelled')), refusal('cooldown'), (200, row(A3)),
        (200, {}), (200, {}),
    ]
    drill.config['pause_after_8_3_seconds'] = 1
    drill.write()
    started = time.monotonic()
    result = drill.phase('A')
    assert result.returncode == 0 and not drill.replies
    assert time.monotonic() - started >= 1
    records = [json.loads(line) for line in result.stdout.splitlines()]
    assert [record['step'] for record in records[:-1]] == [
        '8.1', '8.2a-list', '8.2a', '8.2-list', '8.2', '8.3', '8.4',
        '8.5-request', '8.5-cancel', '8.5-cooldown', '8.6']
    assert records[-1] == {'phase': 'A', 'T81': records[0]['at'], '8.3': records[5]['at'],
                           '8.4': records[6]['at'], 'T86': records[10]['at']}
    checkpoint_a = {'A': {'step': '8.6', 'status': 'verified'}}
    assert json.loads(drill.ids.read_text()) == {'A1': A1, 'A2': A2, 'A3': A3, 'progress': checkpoint_a}
    assert stat.S_IMODE(drill.ids.stat().st_mode) == 0o600
    assert stat.S_IMODE(drill.evidence.stat().st_mode) == 0o600
    logins = [req[3] for req in drill.requests if req[1] == '/auth/login']
    assert logins == [{'username': name, 'password': PASSWORD + ' \n'} for name in (APPROVER3, APPROVER2)]
    actions = [req for req in drill.requests if req[1].startswith('/actions/')]
    assert [req[2]['X-CSRF-Token'] for req in actions] == [
        f'csrf-{name}' for name in [APPROVER3, APPROVER3, APPROVER2] + [APPROVER3] * 6]
    assert [req[2]['Cookie'] for req in actions] == [
        f'session=cookie-{name}' for name in [APPROVER3, APPROVER3, APPROVER2] + [APPROVER3] * 6]
    assert actions[0][3] == actions[3][3] == frozen
    assert actions[4][3] == dict(frozen, enabled=False, reason=REASONS['R1_close'])
    assert actions[5][3] == actions[7][3] == dict(frozen, reason=REASONS['R2'])
    assert len({req[2]['Idempotency-Key'] for req in actions}) == len(actions)
    assert_clean(drill, result)

    drill.replies += [login(APPROVER2), (200, row(A3, 'rejected')), login(APPROVER3), (200, row(A4)), (200, {}), (200, {})]
    result = drill.phase('B', enter='\n')
    assert result.returncode == 0 and not drill.replies
    assert json.loads(result.stdout.splitlines()[-1])['T88'] == json.loads(result.stdout.splitlines()[-2])['at']
    checkpoint_b = {**checkpoint_a, 'B': {'step': '8.8', 'status': 'verified'}}
    assert json.loads(drill.ids.read_text()) == {'A1': A1, 'A2': A2, 'A3': A3, 'A4': A4, 'progress': checkpoint_b}
    assert_clean(drill, result)

    expired = rows(mine=[row(A4, 'expired')])
    drill.replies += [login(APPROVER3), expired, expired, (200, {})]
    result = drill.phase('C')
    assert result.returncode == 0 and not drill.replies
    assert json.loads(result.stdout.splitlines()[-1])['error'] == 'not_in_to_execute'
    assert_clean(drill, result)


def test_phase_b_eof_does_not_send_8_8(drill):
    drill.ids.parent.mkdir()
    drill.ids.write_text(json.dumps({'A3': A3}))
    drill.ids.chmod(0o600)
    drill.replies += [login(APPROVER2), (200, row(A3, 'rejected'))]
    result = drill.phase('B')
    assert result.returncode == 1
    assert [req[1] for req in drill.requests] == ['/auth/login', '/actions/decide_approval']
    assert 'confirmation_required' in result.stdout
    drill.requests.clear()
    result = drill.phase('B', enter='\n')
    assert result.returncode == 1
    assert json.loads(result.stdout) == {'phase': 'B', 'error': 'phase_replay_refused', 'next_step': '8.8'}
    assert not drill.requests and len(drill.calls()) == 2


def test_phase_c_accepts_http_409_on_execute(drill):
    drill.ids.parent.mkdir()
    drill.ids.write_text(json.dumps({'A4': A4}))
    drill.ids.chmod(0o600)
    expired = row(A4, 'expired')
    stale = row(A4, 'approved', inputs={'enabled': True}, operation='set_real_dispatch')
    drill.replies += [login(APPROVER3), rows(mine=[expired]), rows(to_execute=[stale]), (409, {}), (200, {})]
    result = drill.phase('C')
    assert result.returncode == 0 and not drill.replies
    assert json.loads(result.stdout.splitlines()[-1])['http'] == 409
    assert_clean(drill, result)


@pytest.mark.parametrize(('command', 'label', 'username', 'extra', 'status'), [
    ('decide', 'approver2', APPROVER2, ['--decision', 'reject'], 'rejected'),
    ('cancel', 'approver3', APPROVER3, [], 'cancelled'),
])
def test_single_step_uses_config_keychain(drill, command, label, username, extra, status):
    args = ('--config', str(drill.path), '--account-label', label, command,
            '--approval-id', A1, '--reason', REASONS['R1'], *extra)
    dry = drill.run('--dry-run', *args)
    assert dry.returncode == 0 and not drill.calls() and not drill.requests
    drill.replies += [login(username), (200, dict(row(A1, status), reason=REASONS['R1'], code=username)), (200, {})]
    result = drill.run(*args)
    assert result.returncode == 0 and not drill.replies
    assert json.loads(result.stdout)['status'] == status
    assert len(drill.calls()) == 1 and drill.calls()[0][-1] == '-w'
    assert drill.requests[0][3]['username'] == username
    assert drill.requests[1][3]['reason'] == REASONS['R1']
    assert_clean(drill, result)
