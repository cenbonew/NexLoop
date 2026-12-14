"""The read-only check uses both replicas, token and key endpoints, and the live nft singleton/set forms."""
import ipaddress
import json
import shutil
import socket
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/deploy'))
import oidc_drift_check as oidc

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'deploy/stage'))
_write_bytecode = sys.dont_write_bytecode
sys.dont_write_bytecode = True  # deploy/stage is read as text by test_connection_budget: leave no __pycache__ there
import oidc_drift_reader as reader  # noqa: E402

sys.dont_write_bytecode = _write_bytecode

CIDR = '203.0.113.24/29'
A, B = (str(ipaddress.IPv4Address(bytes((192, 0, 3, last)))) for last in (110, 111))
DOC = {'providers': [{'token_endpoint': 'https://token.invalid/token', 'jwks_uri': 'https://keys.invalid/jwks'}]}
ENV = {'DATA_HOST_ADDR': '192.0.2.20', 'MODEL_PROVIDER_ALLOWLIST': '203.0.113.5', 'APP_CONTAINER_CIDR': CIDR, 'PG_PORT': '55432', 'VALKEY_PORT': '56379', 'OIDC_PROVIDER_ALLOWLIST': A + ',' + B}


def rules(allowed):
    prefix = 'ip saddr ' + CIDR + ' '
    lines = [prefix + 'ip daddr ' + ENV['MODEL_PROVIDER_ALLOWLIST'] + ' drop',
             prefix + 'ip daddr ' + ENV['DATA_HOST_ADDR'] + ' tcp dport { 55432, 56379 } accept']
    if allowed:
        lines.append(prefix + 'ip daddr ' + allowed + ' tcp dport 443 counter packets 17 bytes 1020 accept')
    return '\n'.join(lines + [prefix + 'ct state new drop'])


@pytest.mark.parametrize('documents,allowed,loaded,answers,want', [
    ([None, None], '', '', {}, 'oidc_not_configured'),
    ([None, None], A, A, {}, 'oidc_unused_allowlist'),
    ([None, None], '', A, {}, 'oidc_loaded_allowlist_differs'),
    ([DOC, DOC], '', '', {}, 'oidc_allowlist_empty'),
    ([{'providers': [{'token_endpoint': 'http://token.invalid'}]}] * 2, A, A, {}, 'oidc_endpoint_invalid'),
    ([DOC, None], A, A, {}, 'oidc_replica_configuration_differs'),
    ([DOC, DOC], A, A, {}, 'oidc_provider_unresolved'),
    ([DOC, DOC], A, A, {'keys.invalid': {A}, 'token.invalid': {A, B}}, 'oidc_address_outside_allowlist'),
    ([DOC, DOC], A, A, {'keys.invalid': {'2001:db8::1'}}, 'oidc_address_outside_allowlist'),
    ([DOC, DOC], A + ',' + B, A, {'keys.invalid': {B}, 'token.invalid': {A}}, 'oidc_loaded_allowlist_differs'),
    ([DOC, DOC], A, '{ ' + A + ', ' + B + ' }', {'keys.invalid': {A}, 'token.invalid': {A}}, 'oidc_loaded_allowlist_differs'),
    ([DOC, DOC], A + ',' + B, '{ ' + A + ', ' + B + ' }', {'keys.invalid': {B}, 'token.invalid': {A}}, 'oidc_no_drift'),
    ([DOC, DOC], A, A, {'keys.invalid': {A}, 'token.invalid': {A}}, 'oidc_no_drift'),
])
def test_check(documents, allowed, loaded, answers, want, monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['oidc_drift_check.py', '--env', 'stage.env'])
    monkeypatch.setattr(oidc.stage_render, 'load_env', lambda path: {**ENV, 'OIDC_PROVIDER_ALLOWLIST': allowed})
    monkeypatch.setattr(oidc, 'api_container', lambda project, service: service)
    monkeypatch.setattr(oidc, 'read_document', dict(zip(('api-1', 'api-2'), documents)).__getitem__)
    monkeypatch.setattr(oidc, 'output', lambda *args: rules(loaded))
    monkeypatch.setattr(oidc, 'replica_resolver', lambda containers, host: answers.get(host, set()))
    assert oidc.main() == (0 if want in {'oidc_no_drift', 'oidc_not_configured'} else 1)
    report = json.loads(capsys.readouterr().out)
    assert report['result'] == want
    # The same samples through the timer path must give the exact CLI report, with no local fallback.
    sample = reader.sample()
    monkeypatch.setattr(oidc, 'read_sample', lambda path: sample)
    monkeypatch.setattr(oidc, 'output', lambda *args: pytest.fail('unexpected local inspection'))
    monkeypatch.setattr(oidc, 'replica_resolver', lambda *args: pytest.fail('unexpected local lookup'))
    sys.argv.extend(['--reader-socket', 'reader.sock'])
    assert oidc.main() == (0 if want in {'oidc_no_drift', 'oidc_not_configured'} else 1)
    assert json.loads(capsys.readouterr().out) == report
    if want == 'oidc_not_configured':
        assert report['message'] == 'not configured'


def test_absent_wide_or_duplicate_loaded_rule_is_detected():
    with pytest.raises(ValueError, match='oidc_rules_missing'):
        oidc.loaded_rule('', ENV)
    for broken in [rules(A).replace('tcp dport 443 ', ''), rules(A).replace('counter packets 17 bytes 1020 ', ''),
                   rules(A) + '\n' + rules(A)]:
        with pytest.raises(ValueError, match='oidc_rules_unexpected'):
            oidc.loaded_rule(broken, ENV)


def test_provider_switch_discovery():
    flag = '--workbench-oidc-providers-file'
    path = '/run/secrets/provider-configuration'
    assert oidc.provider_file(['--mode', 'stage']) is None
    assert oidc.provider_file([flag, path]) == oidc.provider_file([flag + '=' + path]) == path


def test_read_document_uses_each_containers_configured_path(monkeypatch):
    paths = {'first': '/run/config/one', 'second': '/run/config/two'}

    def output(*args):
        if args[1] == 'inspect':
            return json.dumps(['--workbench-oidc-providers-file', paths[args[-1]]])
        _, action, container, reader, delimiter, path = args
        assert (action, reader, delimiter, path) == ('exec', 'cat', '--', paths[container])
        return json.dumps(DOC)

    monkeypatch.setattr(oidc, 'output', output)
    assert [oidc.read_document(container) for container in paths] == [DOC, DOC]


def test_resolver_includes_every_answer_from_each_replica(monkeypatch):
    answers = {'first': [A], 'second': [B]}
    monkeypatch.setattr(oidc, 'output', lambda *args: json.dumps(answers[args[2]]))
    assert oidc.replica_resolver(answers, 'keys.invalid') == {A, B}
    answers['second'] = []
    assert oidc.replica_resolver(answers, 'keys.invalid') == set()


@pytest.mark.parametrize('allowed,loaded,expected,status', [
    ('', '', {'result': 'oidc_rule_not_loaded'}, 0),
    (A, '', {'result': 'oidc_rule_not_loaded'}, 1),
    (A, A, {'packets': 17, 'bytes': 1020}, 0),
    (A + ',' + B, '{ ' + A + ', ' + B + ' }', {'packets': 17, 'bytes': 1020}, 0),
])
def test_counter_readback(monkeypatch, capsys, allowed, loaded, expected, status):
    monkeypatch.setattr(sys, 'argv', ['oidc_drift_check.py', '--env', 'stage.env', '--counter'])
    monkeypatch.setattr(oidc.stage_render, 'load_env', lambda path: {**ENV, 'OIDC_PROVIDER_ALLOWLIST': allowed})

    def output(*args):
        assert args == ('nft', '-n', 'list', 'chain', 'inet', 'nexloop_stage', 'forward')
        return rules(loaded) + '\nip saddr 192.0.2.0/28 ip daddr ' + A + ' tcp dport 443 counter packets 88 bytes 999 accept'

    monkeypatch.setattr(oidc, 'output', output)
    assert oidc.main() == status
    assert json.loads(capsys.readouterr().out) == expected


@pytest.mark.parametrize(
    'command',
    [
        [],
        ['--workbench-oidc-providers-file', ''],
        ['--workbench-oidc-providers-file='],
    ],
)
def test_disabled_replica_only_inspects_command(command, monkeypatch):
    def inspect(*args):
        assert args == ('docker', 'inspect', '--format', '{{json .Config.Cmd}}', 'api')
        return json.dumps(command)

    monkeypatch.setattr(oidc, 'output', inspect)
    assert oidc.read_document('api') is None


def test_reader_only_samples_fixed_stage_targets(monkeypatch):
    calls = []

    def output(*args):
        calls.append(args)
        if args == ('nft', '-n', 'list', 'chain', 'inet', 'nexloop_stage', 'forward'):
            return rules(A)
        if args[:3] == ('docker', 'ps', '-q'):
            assert args[3:6] == ('--filter', 'label=com.docker.compose.project=nexloop-app', '--filter')
            return {'label=com.docker.compose.service=api-1': 'first',
                    'label=com.docker.compose.service=api-2': 'second'}[args[6]]
        if args[:2] == ('docker', 'inspect'):
            return json.dumps(['--workbench-oidc-providers-file=/run/api-oidc/oidc-providers.json'])
        assert args[:2] == ('docker', 'exec')
        if args[3] == 'cat':
            assert args[4:] == ('--', '/run/api-oidc/oidc-providers.json')
            return json.dumps(DOC)
        assert args[3:6] == ('python', '-I', '-c')
        return json.dumps([A if args[2] == 'first' else B])

    monkeypatch.setattr(oidc, 'output', output)
    assert reader.sample() == {'chain': rules(A), 'documents': [DOC, DOC],
                               'answers': {'keys.invalid': [A, B], 'token.invalid': [A, B]}}
    assert [(c[2], c[-1]) for c in calls if c[3] == 'python'] == [
        (replica, host) for host in ('keys.invalid', 'token.invalid') for replica in ('first', 'second')]


@pytest.mark.parametrize('case,want', [
    ('disabled', 'oidc_not_configured'),
    ('missing', 'oidc_api_replica_missing'),
    ('denied', 'oidc_inspection_failed'),
    ('truncated', 'oidc_inspection_failed'),
    ('one_replica', 'oidc_inspection_failed'),
])
def test_socket_report(case, want, monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['check', '--env', 'stage.env', '--reader-socket', 'reader.sock'])
    monkeypatch.setattr(oidc.stage_render, 'load_env', lambda path: {**ENV, 'OIDC_PROVIDER_ALLOWLIST': ''})

    def output(*args):
        if case == 'denied':
            raise PermissionError('private diagnostic')
        if args[0] == 'nft':
            return rules('')
        if args[1] == 'ps':
            return '' if case == 'missing' else args[-1]
        return '[]'

    monkeypatch.setattr(oidc, 'output', output)
    reader.main()
    payload = capsys.readouterr().out.encode()
    if case == 'truncated':
        payload = payload[:1]
    if case == 'one_replica':
        payload = json.dumps({'documents': [None], 'chain': rules(''), 'answers': {}}).encode()

    # A connected Unix pair needs no filesystem listener in the local test sandbox.
    client, server = socket.socketpair()
    with server:
        server.sendall(payload)
    with client:
        def connect(sock, path):
            assert sock is client and path == 'reader.sock'

        monkeypatch.setattr(socket.socket, 'connect', connect)
        monkeypatch.setattr(socket, 'socket', lambda family, kind: client)
        monkeypatch.setattr(oidc, 'output', lambda *args: pytest.fail('unexpected local inspection'))
        assert oidc.main() == int(case != 'disabled')
    assert json.loads(capsys.readouterr().out) == {'result': want, 'message': want[5:].replace('_', ' ')}


def test_isolated_reader_uses_only_installed_files(tmp_path):
    source = Path(__file__).resolve().parents[1]
    for relative in ('deploy/stage/oidc_drift_reader.py', 'scripts/deploy/oidc_drift_check.py',
                     'packages/eios-core/src/nexloop_eios/__init__.py', 'packages/eios-core/src/nexloop_eios/stage_render.py'):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / relative, target)
    # Only synthetic commands are visible. The socket matches the reader's stdin/stdout under systemd.
    for name, body in [('nft', "echo 'sample chain'"),
                       ('docker', 'case "$1" in ps) echo replica;; inspect) echo "[]";; *) exit 1;; esac')]:
        cmd = tmp_path / name
        cmd.write_text('#!/bin/sh\n' + body + '\n')
        cmd.chmod(0o700)
    client, server = socket.socketpair()
    with client, server:
        subprocess.run([sys.executable, '-ISB', 'deploy/stage/oidc_drift_reader.py'], cwd=tmp_path,
                       env={'PATH': str(tmp_path)}, stdin=server, stdout=server, check=True, timeout=10)
        server.shutdown(socket.SHUT_WR)
        with client.makefile('rb') as stream:
            assert json.load(stream) == {'chain': 'sample chain\n', 'documents': [None, None], 'answers': {}}
