"""Development-machine profile of a first guarded submit against the governed catalog."""

import json
from collections import Counter
from contextvars import ContextVar
from functools import wraps
from time import perf_counter_ns

import psycopg
import pytest

from nexloop_eios import effect_profile, service_offerings
from nexloop_eios.action_definitions import PostgresActionDefinitionReader
from nexloop_eios.runtime_activation import RuntimeActivationPort
from local_message_assembly_fixture import assembled_message, business_plan, configured  # noqa: F401
from test_context_artifacts import active_worker, context_message  # noqa: F401


@pytest.mark.parametrize('sample', range(3))
def test_profile_first_submit(context_message, tmp_path, monkeypatch, caplog, sample):
    monkeypatch.setenv('NEXLOOP_EFFECT_PROFILE', '1')
    monkeypatch.delenv('NEXLOOP_EFFECT_RUN_INPUT_REUSE', raising=False)
    monkeypatch.delenv('NEXLOOP_EFFECT_INTENT_CATALOG_REUSE', raising=False)
    assert context_message['relay'].run_once() == 'queued'
    counts = Counter()
    elapsed = Counter()
    sql = Counter()
    action = ContextVar('profile_action')
    in_catalog = ContextVar('profile_intent_catalog', default=False)
    catalog_statements = Counter()

    def measure(owner, name):
        original = getattr(owner, name)

        @wraps(original)
        def wrapped(*args, **kwargs):
            profile = effect_profile._active.get()
            key = (profile.stage, name)
            counts[key] += 1
            token = action.set(tuple(args[1:3])) if name == 'get_with_schemas' else None
            catalog_token = in_catalog.set(True) if key == ('intent', 'catalog_envelope_from_hint') else None
            before = profile.stages[profile.stage]['sql_count']
            start = perf_counter_ns()
            try:
                return original(*args, **kwargs)
            finally:
                elapsed[key] += perf_counter_ns() - start
                sql[key] += profile.stages[profile.stage]['sql_count'] - before
                if catalog_token is not None:
                    in_catalog.reset(catalog_token)
                if token is not None:
                    action.reset(token)

        monkeypatch.setattr(owner, name, wrapped)

    original_execute = psycopg.Cursor.execute

    def execute(cursor, query, *args, **kwargs):
        if 'authz.nexloop_read_action_bundle(' in str(query):
            counts[(effect_profile._active.get().stage, 'bundle', *action.get())] += 1
        if in_catalog.get():
            if (
                'authz.nexloop_load_authority_facts(' in str(query)
                and 'clock_timestamp()' in str(query)
                and 'authz.nexloop_service_identity_snapshot(' in str(query)
            ):
                catalog_statements['identity_clock_facts'] += 1
            elif str(query) == 'select authz.nexloop_service_identity_snapshot(%s,%s)':
                catalog_statements['identity'] += 1
            else:
                catalog_statements['other_read'] += 1
        return original_execute(cursor, query, *args, **kwargs)

    original_command = effect_profile.ProfileConnection._exec_command

    def command_sql(db, command, *args, **kwargs):
        if in_catalog.get():
            kind = command.split(maxsplit=1)[0]
            labels = {b'BEGIN': 'begin', b'COMMIT': 'commit', b'SAVEPOINT': 'savepoint', b'RELEASE': 'release'}
            catalog_statements[labels.get(kind, 'other_control')] += 1
        return original_command(db, command, *args, **kwargs)

    with active_worker(context_message, tmp_path) as (worker, activation, command, _):
        measure(RuntimeActivationPort, '_run_proofs')
        measure(PostgresActionDefinitionReader, 'get_with_schemas')
        measure(RuntimeActivationPort, '_context_catalog_envelope')
        measure(service_offerings, 'catalog_envelope_from_hint')
        measure(service_offerings, '_catalog_envelope')
        monkeypatch.setattr(psycopg.Cursor, 'execute', execute)
        monkeypatch.setattr(effect_profile.ProfileConnection, '_exec_command', command_sql)
        caplog.clear()
        failure = None
        try:
            result = worker.runtime_effect_tool(
                activation_ref=activation['activation_ref'],
                command=command,
                tool_operation='submit',
                parameters={'message': 'Profile first submit'},
            )
        except Exception as error:
            failure = error

    rows = [
        record.getMessage()
        for record in caplog.records
        if record.name == 'nexloop_eios.effect_profile' and record.getMessage().startswith('effect_submit_profile ')
    ]
    stages = ('guard_before', 'intent', 'guard_after')
    helpers = ('_run_proofs', 'get_with_schemas', '_context_catalog_envelope', 'catalog_envelope_from_hint', '_catalog_envelope')
    for stage in stages:
        for helper in helpers:
            counts.setdefault((stage, helper), 0)
    detail = [dict(stage=k[0], helper=k[1], action=list(k[2:]), calls=n, sql=sql[k], ms=elapsed[k] / 1e6) for k, n in sorted(counts.items())]
    profiles = [json.loads(row.split(' ', 1)[1]) for row in rows]
    print('NX064_BASELINE', json.dumps(dict(sample=sample, helpers=detail, profiles=profiles, catalog_statements=catalog_statements)))
    for row in rows:
        print(row)
    if failure is not None:
        raise failure
    assert result['receipt']['state'] == 'accepted'
    assert len(rows) == 1 and profiles[0]['completed'] == 1
    assert all(counts[(stage, '_run_proofs')] == 1 for stage in ('guard_before', 'guard_after'))
    assert counts[('guard_before', '_context_catalog_envelope')] == 1
    assert counts[('intent', '_catalog_envelope')] == counts[('intent', 'catalog_envelope_from_hint')] == 1
    for stage in stages:
        assert counts[(stage, 'get_with_schemas')] == sum(n for k, n in counts.items() if k[:2] == (stage, 'bundle')) > 0
    projections = (service_offerings.OFFERING_FIELDS, service_offerings.BINDING_FIELDS)
    targets = sum(1 + len(fields) for fields in projections)
    transactions = 1 + len(projections)  # Source identity and the two projection units
    assert catalog_statements == dict(
        begin=transactions, commit=transactions, identity=1, identity_clock_facts=len(projections), savepoint=targets, release=targets
    )
    assert catalog_statements.total() == sql['intent', 'catalog_envelope_from_hint']
