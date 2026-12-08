"""Independent recording connection on the guard path. Real SQL coverage lives in test_runtime_effect_bridge."""
from contextlib import contextmanager
import json
from types import SimpleNamespace

import pytest

from nexloop_eios import role_runs, runtime_activation as activation
from nexloop_eios.effect_intents import EffectIntentConflict, EffectIntentPort, EffectIntentUnavailable


class RecordingPool:
    """Synthetic SQL path. Transaction boundaries and writes are visible to the test."""
    def __init__(self):
        self.calls = []
        self.rows = []
        self.profile_setup = None

    @contextmanager
    def connection(self):
        yield self

    @contextmanager
    def transaction(self):
        before = self.rows.copy()
        self.execute('begin')
        try:
            yield
        except Exception:
            self.rows = before
            self.execute('rollback')
            raise
        self.execute('commit')

    def execute(self, query, *args):
        if getattr(self, 'connection_class', None):
            from nexloop_eios.effect_profile import _statement
            _statement(self)
        self.calls.append(query)
        return self

    def fetchone(self):
        return ('operations',)


@pytest.mark.parametrize('outcome', ['allow', 'deny', 'conflict'])
@pytest.mark.parametrize('profiled', [False, True])
def test_effect_path_sql_and_written_rows_match_baseline(monkeypatch, caplog, profiled, outcome):
    pool = RecordingPool()
    if profiled:
        from nexloop_eios.effect_profile import ProfileConnection
        pool.connection_class = ProfileConnection
    port = activation.RuntimeActivationPort(pool, SimpleNamespace(run_context=None, token_digest='opaque', world='real'), None)
    command = dict(run_id='synthetic', consumer_ref='private-subject', goal_version_ref='private-goal')
    run = SimpleNamespace(expires_at=None, run_context=SimpleNamespace(run_id='synthetic',
                          allowed_resources=['eios:action:nexloop.service.request:1']))
    resolved = {'_run_digest': 'private-run'}
    checked = dict(authorized=True, ever_execution_authorized=True)
    def execute(db, envelope):
        verb, final = envelope
        db.execute(verb)
        if outcome == 'deny' and final:
            raise PermissionError('private-error')
        return resolved if verb == 'resolve' else checked

    def intent(self, db, operation, **kwargs):
        db.execute('write')
        if outcome == 'conflict':
            raise EffectIntentConflict()
        pool.rows.append(kwargs['parameters'])
        return dict(intent_id='i', receipt_id='r', state='accepted', payload_digest='p',
                    provider_payload_digest='q', scope='effect_intent', business_action_success=False)

    monkeypatch.setattr(activation, '_command', lambda c: ('text', 'digest'))
    monkeypatch.setattr(activation, 'verify_application_role', lambda db: db.execute('role'))
    monkeypatch.setattr(activation, '_identity', lambda *args: run)
    monkeypatch.setattr(port, '_run_proofs', lambda run, *, capture=None: pool.execute('proof'))
    monkeypatch.setattr(port, '_context_read_proof', lambda _: None)
    monkeypatch.setattr(role_runs, 'role_envelope_for_run', lambda *args: None)
    monkeypatch.setattr(port, '_signed', lambda queue, verb, **kw: (verb, kw.get('final_recheck')))
    monkeypatch.setattr(port, '_execute', execute)
    monkeypatch.setattr(EffectIntentPort, '_execute_in_transaction', intent)
    args = dict(activation_ref='activation_' + '0' * 36, command=command, tool_operation='submit',
                parameters={'message': 'private-body'})
    if outcome == 'deny':
        with pytest.raises(EffectIntentUnavailable, match='^effect intent unavailable$'):
            port.effect_tool(**args)
        assert pool.rows == []
    elif outcome == 'conflict':
        with pytest.raises(EffectIntentConflict) as conflict:
            port.effect_tool(**args)
        assert (conflict.value.http_status, conflict.value.code) == (409, 'intent_payload_conflict')
        assert pool.rows == []
    else:
        assert port.effect_tool(**args)['receipt']['state'] == 'accepted'
        assert pool.rows == [args['parameters']]
    # Frozen from the pre-instrumentation entry point with the same recording pool.
    assert len(pool.calls) == (10 if outcome == 'conflict' else 13)
    messages = [r.getMessage() for r in caplog.records if r.getMessage().startswith('effect_submit_profile ')]
    assert len(messages) == int(profiled)
    if profiled:
        assert 'private' not in messages[0]
        row = json.loads(messages[0].split(' ', 1)[1])
        assert row['completed'] == int(outcome == 'allow')
        assert row['guard_after_refusals']['other'] == int(outcome == 'deny')
        counts = {k: v['sql_count'] for k, v in row['stages'].items()}
        expected = dict(validate=0, connect=1, resolve=3, run_lock=1, guard_before=3, intent=1, guard_after=3)
        if outcome == 'conflict':
            expected.pop('guard_after')
            expected['intent'] += 1
        elif outcome == 'deny':
            expected['guard_after'] += 1
        else:
            expected.update(receipt=0, commit=1)
        assert counts == expected


def test_profile_table_on_mixed_operator_lines():
    import runpy
    from pathlib import Path
    summarize = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/acceptance/nx064_effect_profile.py'))['summarize']
    def line(wall, completed, marker='submit'):
        sample = {name: dict(wall_ms=ms, sql_count=3, connection_setup_ms=2)
                  for name, ms in [('resolve', wall), ('intent', 10)]}
        row = dict(completed=completed, stages=sample, guard_after_refusals=dict(other=1-completed))
        return f'WARNING effect_{marker}_profile ' + json.dumps(row)
    lines = [line(1, 1), line(19, 1), line(8000, 0), line(8000, 1, 'find'), 'unrelated']
    result = summarize(lines)
    assert (result['completed'], result['failed'], result['guard_after_refusals']) == (2, 1, {'other': 1})
    assert result['stages']['resolve'] == dict(count=2, p50_ms=10, p99_bucket=31, p99_upper_ms=19.2,
                                               share_pct=50, sql_per_request=3, connection_setup_ms_per_request=2)
    assert summarize([])['stages'] == {}


def test_physical_connection_setup_counted_only_for_first_use_during_request(monkeypatch, caplog):
    from nexloop_eios import effect_profile as profile
    monkeypatch.setattr(profile, 'monotonic_ns', lambda: 10_000_000)
    with profile.request_profile('submit'):
        profile.stage('guard_before')
        for interval in ((1, 2), (9_000_000, 12_000_000), (11_000_000, 12_000_000)):
            conn = SimpleNamespace(profile_setup=interval)
            profile._statement(conn)
            profile._statement(conn)
    row = json.loads(caplog.records[-1].getMessage().split(' ', 1)[1])
    assert row['stages']['guard_before']['connection_setup_ms'] == 3
    assert row['stages']['guard_before']['sql_count'] == 6


@pytest.mark.parametrize(('primary', 'cause'), [
    ('activation proof expired', 'proof_expired'),
    ('Run source authority changed', 'directory_hash_changed'),
    ('action authority revision changed', 'fact_digest_changed'),
    ('activation expired', 'lease_or_run_expired'),
    ('activation lease denied', 'lease_or_binding_denied'),
    ('private-ambiguous-value', 'other'),
])
def test_refusal_cause_is_allowlisted(primary, cause, caplog):
    import psycopg
    from nexloop_eios import effect_profile as profile
    class Denied(psycopg.errors.InsufficientPrivilege):
        diag = SimpleNamespace(message_primary=primary)
    with profile.request_profile('submit'):
        for error in (Denied(), psycopg.errors.LockNotAvailable()):
            wrapped = PermissionError('private-wrapper')
            wrapped.__context__ = error
            profile.guard_after_error(wrapped)
    message = caplog.records[-1].getMessage()
    counts = json.loads(message.split(' ', 1)[1])['guard_after_refusals']
    assert counts[cause] == sum(counts.values()) == 1
    assert primary not in message


def test_guard_auth_and_tool_emit_one_structured_operator_record(caplog, monkeypatch):
    from pathlib import Path
    import runpy
    from nexloop_eios import effect_profile as profile
    from nexloop_eios.runtime_worker import _FreshGuard
    from nexloop_eios.structured_log import StructuredFormatter
    conn = SimpleNamespace(profile_setup=None)
    def tool(**args):
        with profile.request_profile('submit'):
            profile.stage('resolve')
            profile._statement(conn)
        return 'accepted'
    def service():
        profile._statement(conn)
        return SimpleNamespace(runtime_effect_tool=tool)
    guard = _FreshGuard(SimpleNamespace(_pool=SimpleNamespace(connection_class=profile.ProfileConnection)), None, 'real')
    monkeypatch.setattr(guard, 'service', service)
    assert guard.runtime_effect_tool(tool_operation='submit') == 'accepted'
    assert len(caplog.records) == 1
    line = StructuredFormatter('runtime-guard').format(caplog.records[0])
    summarize = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/acceptance/nx064_effect_profile.py'))['summarize']
    result = summarize([line])
    assert result['completed'] == 1
    assert result['stages']['authenticate']['sql_per_request'] == result['stages']['resolve']['sql_per_request'] == 1


def test_operator_formatter_filters_nested_keys_and_values():
    import logging
    from nexloop_eios.structured_log import StructuredFormatter
    unsafe = dict(tenant='private', stages=dict(private={}, resolve={'sql_count': 'private', 'wall_ms': 3, 'tenant': 'private'}),
                  guard_after_refusals={'private': 1, 'other': 'private'})
    record = logging.LogRecord('nexloop_eios.effect_profile', logging.WARNING, '', 0, 'effect_submit_profile %s', (json.dumps(unsafe),), None)
    line = StructuredFormatter('runtime-guard').format(record)
    assert 'private' not in line
    assert json.loads(line)['detail'] == {'stages': {'resolve': {'wall_ms': 3}}, 'guard_after_refusals': {}}


def test_guard_child_routes_only_profile_to_operator_log(monkeypatch, capfd, tmp_path):
    """Use the production spawn, argv, inherited descriptors and child logger, with a synthetic request."""
    import subprocess
    from nexloop_eios import runtime_guard_worker as worker

    child_body = """
import sys
from nexloop_eios import effect_profile, runtime_guard_worker as worker
def synthetic(args, stop):
    print(worker.READY, flush=True)
    print('private-child-stderr', file=sys.stderr)
    with effect_profile.request_profile('submit'):
        effect_profile.stage('resolve')
    return 0
worker.run_child = synthetic
sys.exit(worker.main())
"""
    popen = subprocess.Popen
    def synthetic_child(argv, **kwargs):
        return popen([argv[0], '-c', child_body, *argv[3:]], **kwargs)
    monkeypatch.setattr(worker.subprocess, 'Popen', synthetic_child)
    monkeypatch.setenv('NEXLOOP_EFFECT_PROFILE', '1')
    files = worker.GuardFiles(tmp_path, tmp_path, 'synthetic', tmp_path, tmp_path, 'real', tmp_path, tmp_path, tmp_path)
    pool = worker.GuardWorkerPool(files, port=16000, workers=2)
    with (tmp_path / 'listener').open('w') as listener:
        pool._listener = listener
        with pool._spawn() as child:
            assert child.wait(timeout=10) == 0
    lines = capfd.readouterr().err.splitlines()
    assert len(lines) == 1
    record = json.loads(lines[0])
    assert record['event'] == 'effect_submit_profile' and record['detail']['completed'] == 1
    assert 'private' not in lines[0]
