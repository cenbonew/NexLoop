"""The read-only check uses both replicas, token and key endpoints, and the live nft singleton/set forms."""
import ipaddress
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/deploy'))
import oidc_drift_check as oidc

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
