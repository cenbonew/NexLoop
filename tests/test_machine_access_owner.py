"""Exercise the owner CLI against a local fake workbench HTTP server."""

import io
from http.server import BaseHTTPRequestHandler
import json
import secrets
import socket
import subprocess
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/deploy'))
import machine_access_owner as cli  # noqa: E402


ORIGIN = 'https://stage.example.test'
LOGIN = '/api/v1/workbench/auth/login'
LOGOUT = '/api/v1/workbench/auth/logout'
CSRF = '/api/v1/workbench/auth/csrf'
ACTIONS = '/api/v1/workbench/actions/'
KEY_ID = '00000000-0000-4000-8000-000000000001'
BODIES = {
    'grant_machine_capability': {'client_id': 'example-client', 'capability': 'object.get', 'object_types': ['Commitment']},
    'issue_machine_key': {'client_id': 'example-client', 'world': 'test', 'scope': ['object.get'], 'expires_in_days': 7},
    'revoke_machine_grant': {'client_id': 'example-client', 'capability': 'object.get', 'reason': 'Trial complete'},
    'revoke_machine_key': {'key_id': KEY_ID, 'reason': 'Trial complete'},
    'register_machine_client': {'client_id': 'example-client', 'display_name': 'Example', 'purpose': 'Trial'},
    'activate_machine_client': {'client_id': 'example-client', 'reason': 'Resume trial'},
    'deactivate_machine_client': {'client_id': 'example-client', 'reason': 'Trial complete'},
}


def test_help_in_isolated_mode(tmp_path):
    script = Path(cli.__file__).resolve()
    result = subprocess.run(
        [sys.executable, '-I', str(script), '--help'],
        cwd=tmp_path,
        env={'PYTHONPATH': ''},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert 'usage:' in result.stdout


@pytest.fixture
def desk(monkeypatch):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            data = self.rfile.read(int(self.headers.get('Content-Length', '0')))
            body = json.loads(data) if data else None
            server = self.server
            server.requests.append((self.path, self.headers, body))
            status, headers = 200, {}
            if self.path == LOGIN:
                headers['Set-Cookie'] = f'__Host-nexloop_workbench={server.cookie}; Secure; Path=/'
                result = server.login_result
            elif self.path == CSRF:
                result = {'csrf_token': server.csrf}
            elif self.path == LOGOUT:
                result = {'code': 'logged_out'}
            else:
                status, result = server.action_response
            if result is None:
                return  # Close the socket before sending any response.
            data = result if isinstance(result, bytes) else json.dumps(result).encode()
            self.send_response(status)
            declared = len(data) + int(self.path.startswith(ACTIONS) and server.truncate_action)
            self.send_header('Content-Length', str(declared))
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

    server = SimpleNamespace(requests=[], cookie=secrets.token_hex(16), csrf=secrets.token_hex(16), truncate_action=False)
    server.login_result = {'csrf_token': server.csrf, 'restricted': False}
    server.action_response = (200, {'client_id': 'example-client'})
    threads = []

    def handle(peer):
        with peer:
            Handler(peer, None, server)

    def connect(host, port, *, timeout, context):
        # Send real HTTP over a local socket pair without listening on a TCP port.
        connection = cli.http.client.HTTPConnection(host, port, timeout=timeout)
        connection.sock, peer = socket.socketpair()
        thread = threading.Thread(target=handle, args=(peer,), daemon=True)
        thread.start()
        threads.append(thread)
        return connection

    monkeypatch.setattr(cli.http.client, 'HTTPSConnection', connect)
    yield server
    for thread in threads:
        thread.join()


@pytest.fixture
def invoke(tmp_path, monkeypatch):
    username = tmp_path / 'username'
    username.write_text('example-owner\n')
    username.chmod(0o600)
    config = tmp_path / 'config.json'
    # Exercise the CLI arguments and transport without requiring a TLS certificate for the fake server.
    monkeypatch.setattr('real_dispatch_switch.ssl.create_default_context', lambda *, cafile: object())

    def call(operation='grant_machine_capability', *, body=None, mode=0o600, stdin='', password_flag=True, extra=(), config_fields=None):
        config.write_text(json.dumps({'operation': operation, 'body': BODIES.get(operation, {}) if body is None else body,
                                      **(config_fields or {})}))
        config.chmod(mode)
        argv = ['--origin', ORIGIN, '--ca-file', str(tmp_path / 'stage-ca.pem'),
                '--username-file', str(username), '--config', str(config), *extra]
        if password_flag:
            argv.append('--password-stdin')
        return cli.main(argv, stdin=io.StringIO(stdin))

    return call


def assert_session(desk, operation):
    assert [path for path, _, _ in desk.requests[-3:]] == [LOGIN, ACTIONS + operation, LOGOUT]
    for _, headers, _ in desk.requests[-2:]:
        assert headers['Cookie'] == '__Host-nexloop_workbench=' + desk.cookie
        assert headers['X-CSRF-Token'] == desk.csrf
        assert headers['Origin'] == ORIGIN


def test_refuses_open_config(desk, invoke):
    assert invoke(mode=0o644) == 2
    assert not desk.requests


@pytest.mark.parametrize('operation, body', [
    ('rotate_machine_key', {}),
    ('grant_machine_capability', {**BODIES['grant_machine_capability'], 'request_id': 'extra'}),
    ('issue_machine_key', {**BODIES['issue_machine_key'], 'reason': 'extra'}),
    ('issue_machine_key', {**BODIES['issue_machine_key'], 'expires_in_days': True}),
    ('grant_machine_capability', {**BODIES['grant_machine_capability'], 'object_types': [{}]}),
])
def test_refuses_invalid_config(desk, invoke, operation, body):
    assert invoke(operation, body=body) == 2
    assert not desk.requests


def test_password_only_from_stdin(desk, invoke, monkeypatch, capsys):
    password, env_value = secrets.token_hex(12), secrets.token_hex(12)
    monkeypatch.setenv('PASSWORD', env_value)
    assert invoke() == 2
    assert invoke(extra=('--password', password)) == 2
    assert invoke(password_flag=False, stdin=password) == 2
    assert not desk.requests
    assert invoke(stdin=password + '\n') == 0
    assert desk.requests[0][2] == {'username': 'example-owner', 'password': password}
    captured = capsys.readouterr()
    assert all(value not in captured.out + captured.err for value in (password, env_value, desk.cookie, desk.csrf))


def test_issue_refuses_existing_key_out_before_request(desk, invoke, tmp_path):
    path = tmp_path / 'key'
    path.write_bytes(b'existing contents')
    assert invoke('issue_machine_key', stdin='synthetic\n', extra=('--key-out', str(path))) == 2
    assert path.read_bytes() == b'existing contents'
    assert not desk.requests


def test_issue_refuses_unavailable_output_directory_before_request(desk, invoke, tmp_path):
    path = tmp_path / 'missing-directory' / 'key'
    assert invoke('issue_machine_key', stdin='synthetic\n', extra=('--key-out', str(path))) == 2
    assert not desk.requests


def test_issue_writes_only_the_key_and_prints_safe_metadata(desk, invoke, tmp_path, capsys):
    prefix = 'abcdefghijkl'
    key = f'nxm_{prefix}_{secrets.token_urlsafe(32)}'
    expires = '2030-01-01T00:00:00+00:00'
    desk.action_response = (200, {'key': key, 'key_prefix': prefix, 'key_id': KEY_ID, 'expires_at': expires,
                                  'world': 'test', 'scope': ['object.get'], 'private': 'unexpected response field'})
    output = tmp_path / 'key'
    options = ('--key-out', str(output))
    assert invoke('issue_machine_key', stdin='synthetic\n', extra=options) == 0
    assert output.stat().st_mode & 0o777 == 0o600
    assert output.read_bytes() == key.encode()
    captured = capsys.readouterr()
    assert key not in captured.out + captured.err
    assert json.loads(captured.out) == {'key_id': KEY_ID, 'prefix': prefix, 'expires_at': expires,
                                       'world': 'test', 'scope': ['object.get'], 'status': 200}
    assert_session(desk, 'issue_machine_key')

    # The server refuses reuse or returns a replay without the one-time secret.
    desk.action_response = (409, {'code': 'conflict'})
    second = tmp_path / 'second-key'
    assert invoke('issue_machine_key', stdin='synthetic\n', extra=('--key-out', str(second))) == 1
    assert not second.exists()
    assert desk.requests[1][1]['Idempotency-Key'] == desk.requests[4][1]['Idempotency-Key']
    assert_session(desk, 'issue_machine_key')


def test_issue_refused_does_not_create_key_out(desk, invoke, tmp_path, monkeypatch, capsys):
    desk.action_response = (403, {'code': 'forbidden'})
    output = tmp_path / 'key'
    opened = []
    original_open = cli.os.open

    def observe_open(path, flags, *args, **kwargs):
        if path == str(output):
            opened.append(flags)
        return original_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(cli.os, 'open', observe_open)
    assert invoke('issue_machine_key', stdin='synthetic\n', extra=('--key-out', str(output))) == 1
    assert not opened
    assert not output.exists()
    assert json.loads(capsys.readouterr().out) == {'status': 403}
    assert_session(desk, 'issue_machine_key')


def test_issue_write_failure_reports_key_id_without_secret(desk, invoke, tmp_path, monkeypatch, capsys):
    prefix = 'abcdefghijkl'
    key = f'nxm_{prefix}_{secrets.token_urlsafe(32)}'
    desk.action_response = (200, {'key': key, 'key_prefix': prefix, 'key_id': KEY_ID, 'expires_at': '2030-01-01T00:00:00+00:00',
                                  'world': 'test', 'scope': ['object.get']})
    output = tmp_path / 'key'
    original_write = cli.os.write

    def fail_key_write(fd, data):
        if data != key.encode():
            return original_write(fd, data)
        assert [path for path, _, _ in desk.requests] == [LOGIN, ACTIONS + 'issue_machine_key']
        assert output.stat().st_mode & 0o777 == 0o600
        original_write(fd, data[:5])
        raise OSError(key)

    monkeypatch.setattr(cli.os, 'write', fail_key_write)
    assert invoke('issue_machine_key', stdin='synthetic\n', extra=('--key-out', str(output))) == 1
    assert not output.exists()
    captured = capsys.readouterr()
    assert key not in captured.out + captured.err
    assert json.loads(captured.out) == {'code': 'issued_secret_lost', 'key_id': KEY_ID}
    assert_session(desk, 'issue_machine_key')


@pytest.mark.parametrize('operation, extra', [
    ('grant_machine_capability', ()),
    ('revoke_machine_grant', ()),
    ('revoke_machine_key', ()),
    ('deactivate_machine_client', ('--allow-register',)),
])
def test_action_intent_and_logout(desk, invoke, operation, extra, capsys):
    body = BODIES[operation]
    desk.action_response = (200, {k: v for k, v in body.items() if k in ('client_id', 'key_id')})
    assert invoke(operation, stdin='synthetic\n', extra=extra) == 0
    assert_session(desk, operation)
    desk.action_response = (200, {'replayed': True, 'operation': operation})
    assert invoke(operation, body=dict(reversed(list(body.items()))), stdin='synthetic\n', extra=extra) == 0
    assert_session(desk, operation)
    first, second = desk.requests[1], desk.requests[4]
    assert first[2] == second[2] == body
    assert first[1]['Idempotency-Key'] == second[1]['Idempotency-Key'] == cli.idempotency_key(operation, body)
    if 'reason' in body:
        assert first[1]['Idempotency-Key'] != cli.idempotency_key(operation, {**body, 'reason': 'Different reason'})
    assert capsys.readouterr().out.splitlines() == ['{"status": 200}'] * 2


@pytest.mark.parametrize('operation', ['grant_machine_capability', 'revoke_machine_grant'])
def test_top_level_reason_changes_only_idempotency_key(desk, invoke, operation):
    reasons = ['Window A', 'Window A', 'Window B']
    for reason in reasons:
        assert invoke(operation, stdin='synthetic\n', config_fields={'reason': reason}) == 0
        assert_session(desk, operation)
    actions = desk.requests[1::3]
    assert [body for _, _, body in actions] == [BODIES[operation]] * 3
    first, same, different = [headers['Idempotency-Key'] for _, headers, _ in actions]
    assert first == same
    assert first != different


@pytest.mark.parametrize('response', [
    (200, None), (503, {'code': 'unavailable'}), (200, b'<malformed>'),
])
def test_unknown_result_logs_out_without_retry(desk, invoke, tmp_path, capsys, response):
    desk.action_response = response
    key_out = tmp_path / 'key'
    assert invoke('issue_machine_key', stdin='synthetic\n', extra=('--key-out', str(key_out))) != 0
    assert capsys.readouterr().out == 'unknown\n'
    assert not key_out.exists()
    assert len(desk.requests) == 3
    assert_session(desk, 'issue_machine_key')


@pytest.mark.parametrize('key_id_fields, expected_key_id', [
    ({'key_id': KEY_ID}, KEY_ID),
    ({}, None),
    ({'key_id': 'invalid-id'}, None),
])
def test_replayed_issue_is_unverified(desk, invoke, tmp_path, capsys, key_id_fields, expected_key_id):
    prefix = 'abcdefghijkl'
    key = f'nxm_{prefix}_{secrets.token_urlsafe(32)}'
    desk.action_response = (200, {'replayed': True, 'key': key, 'key_prefix': prefix,
                                  'expires_at': '2030-01-01T00:00:00+00:00', 'world': 'test',
                                  'scope': ['object.get'], **key_id_fields})
    key_out = tmp_path / 'key'
    assert invoke('issue_machine_key', stdin='synthetic\n', extra=('--key-out', str(key_out))) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {'ok': False, 'code': 'issuance_unverified', 'key_id': expected_key_id}
    assert key not in captured.out + captured.err
    assert not key_out.exists()
    assert_session(desk, 'issue_machine_key')


def test_issue_with_invalid_metadata_is_unverified(desk, invoke, tmp_path, capsys):
    prefix = 'abcdefghijkl'
    key = f'nxm_{prefix}_{secrets.token_urlsafe(32)}'
    desk.action_response = (200, {'key': key, 'key_prefix': prefix, 'key_id': KEY_ID,
                                  'expires_at': 'invalid-date', 'world': 'test', 'scope': ['object.get']})
    key_out = tmp_path / 'key'
    assert invoke('issue_machine_key', stdin='synthetic\n', extra=('--key-out', str(key_out))) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out) == {'ok': False, 'code': 'issuance_unverified', 'key_id': KEY_ID}
    assert key not in captured.out + captured.err
    assert not key_out.exists()
    assert_session(desk, 'issue_machine_key')


def test_login_with_bad_body_still_attempts_logout(desk, invoke, capsys):
    desk.login_result = b'<malformed>'
    assert invoke(stdin='synthetic\n') == 1
    assert capsys.readouterr().out == 'unknown\n'
    assert [path for path, _, _ in desk.requests] == [LOGIN, CSRF, LOGOUT]
    assert desk.requests[-1][1]['X-CSRF-Token'] == desk.csrf


def test_truncated_response_is_unknown_even_if_received_json_is_valid(desk, invoke, capsys):
    desk.truncate_action = True
    assert invoke(stdin='synthetic\n') == 1
    assert capsys.readouterr().out == 'unknown\n'
    assert len(desk.requests) == 3
    assert_session(desk, 'grant_machine_capability')


@pytest.mark.parametrize('operation', ['register_machine_client', 'activate_machine_client', 'deactivate_machine_client'])
def test_machine_client_lifecycle_requires_explicit_flag(desk, invoke, operation, capsys):
    assert invoke(operation, stdin='synthetic\n') == 2
    assert '--allow-register' in capsys.readouterr().err
    assert not desk.requests
    assert invoke(operation, stdin='synthetic\n', extra=('--allow-register',)) == 0
    assert_session(desk, operation)


@pytest.mark.parametrize('body, error', [
    ({'client_id': 'example-client'}, 'invalid Action fields'),
    ({'client_id': 'example-client', 'purpose': 'Trial complete'}, 'invalid Action fields'),
    ({**BODIES['deactivate_machine_client'], 'request_id': 'extra'}, 'invalid Action fields'),
    ({**BODIES['deactivate_machine_client'], 'client_id': 'Example_Client'}, 'invalid Action body'),
    ({**BODIES['deactivate_machine_client'], 'reason': '   '}, 'invalid Action body'),
    ({**BODIES['deactivate_machine_client'], 'reason': 'x' * 501}, 'invalid Action body'),
])
def test_deactivate_refuses_invalid_body(desk, invoke, body, error, capsys):
    assert invoke('deactivate_machine_client', body=body, stdin='synthetic\n', extra=('--allow-register',)) == 2
    assert error in capsys.readouterr().err
    assert not desk.requests
