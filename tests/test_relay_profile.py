"""Relay probe output contracts with a synthetic cursor and no database."""
import json
from types import SimpleNamespace

import psycopg
import pytest

from test_load_chain_pg import profile_message, relay_profile


def test_statement_windows_and_public_output(monkeypatch, capsys):
    private = 'private fixture value'
    cursor = SimpleNamespace(connection=None)
    cursor.execute = lambda query, params: psycopg.Cursor.execute(cursor, query, params)
    monkeypatch.setattr(psycopg.Cursor, 'execute', lambda *args, **kwargs: 'ok')
    monkeypatch.setattr(psycopg, 'ClientCursor', lambda _: SimpleNamespace(mogrify=lambda q, p: str((q, p))))

    class Relay:
        def _mark(self, step):
            pass

        def run_once(self):
            for step, count in [('issue', 1), ('effect_bind', 2), ('context_prepare', 7), ('message_bind', 3),
                                ('route_authorize', 1), ('runtime_accept', 0), ('ack', 0), ('release', 0)]:
                for _ in range(count):
                    assert cursor.execute('private query text', (private,)) == 'ok'
                self._mark(step)
            return 'queued'

    def database_report():
        assert cursor.execute('outside the message window', ()) == 'ok'
        return {'function_times': []}

    report = profile_message(Relay(), monkeypatch, database_report=database_report)
    assert report['client_sql'] == 14
    assert report['context_sql_by_caller']['driver'] == {'sql': 7, 'same_statement_and_params_again': 6}
    for step, count in [('effect_bind', 2), ('context_prepare', 7), ('message_bind', 3)]:
        detail = report['sql_timings'][step]
        assert detail['by_caller']['driver']['sql'] == count
        assert len(detail['slowest']) == min(count, 5)
        assert all(set(row) == {'site', 'sql', 'ms'} for row in detail['slowest'])
    public = capsys.readouterr().out
    assert json.loads(public) == report
    assert private not in public and 'private query text' not in public


def test_function_deltas_and_scale_table():
    before = {'authz.used()': (8, 4, 3), 'authz.idle()': (1, 2, 2)}
    after = {**before, 'authz.used()': (10, 7, 5), 'authz.new()': (1, 1, 1)}
    rows = relay_profile.function_delta(before, after)
    assert {row['function']: row['calls'] for row in rows} == {'authz.used()': 2, 'authz.new()': 1}
    assert all(set(row) == {'function', 'calls', 'self_ms', 'total_ms'} for row in rows)
    record = {'function_times': rows, 'total_ms': 1,
              'steps_by_time': {s: {'ms': 1, 'sql': 1} for s in relay_profile.NEXT_STEP.values()},
              'sql_timings': {s: {'by_caller': {'driver': {'ms': 1}}} for s in relay_profile.NEXT_STEP.values()}}
    lines = [json.dumps(dict(record, tenant_scale={'enrolled': n, 'objects': n * 5})) for n in (8, 2)]
    table = list(relay_profile.comparison(['pytest output', *lines]))
    assert len(table) == 8
    assert table[2].startswith('| 2 | 10 |') and table[5].startswith('| 8 | 40 |')
    with pytest.raises(ValueError):
        list(relay_profile.comparison(lines[:1]))


def test_snapshots_flush_every_pool_slot_before_reading():
    from contextlib import contextmanager

    active = []
    flushed = []

    class Connection:
        def execute(self, query):
            if query == 'show track_functions':
                return SimpleNamespace(fetchone=lambda: ('all',))
            assert query in ('select pg_stat_force_next_flush()', 'select 1')
            if query == 'select pg_stat_force_next_flush()':
                assert len(active) == 2
                flushed.append(self)

        def commit(self):
            assert self in flushed

    @contextmanager
    def checkout():
        conn = Connection()
        active.append(conn)
        try:
            yield conn
        finally:
            active.remove(conn)

    def read(query):
        assert not active and len(set(flushed)) == 2
        assert 'pg_stat_user_functions' in query
        return SimpleNamespace(fetchall=lambda: [('authz.sample()', 3, 1, 1)])

    snapshot = relay_profile.function_snapshot(SimpleNamespace(max_size=2, connection=checkout),
                                               SimpleNamespace(execute=read))
    assert snapshot['authz.sample()'][0] == 3
