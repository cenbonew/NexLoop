"""ADR-049 warm equivalence, with actual guard SQL and rollback on the disposable PG fixture."""

from collections import Counter
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from functools import wraps
import json

import httpx
import psycopg
import pytest

from test_agent_host import files, trusted_tls
from test_runtime_host_admission import guard_server

from nexloop_eios import effect_profile, service_offerings
from nexloop_eios.action_definitions import PostgresActionDefinitionReader
from nexloop_eios.effect_intents import EffectIntentPort, EffectIntentUnavailable
from nexloop_eios.runtime_activation import RuntimeActivationPort
from local_message_assembly_fixture import assembled_message, business_plan, configured  # noqa: F401
from test_context_artifacts import active_worker, context_message  # noqa: F401


def written(admin):
    tables = (
        'runtime.nexloop_effect_intents',
        'runtime.nexloop_effect_outbox',
        'runtime.nexloop_effect_submissions',
        'runtime.nexloop_effect_control_reservations',
        'control.nexloop_effect_contexts',
        'control.nexloop_effect_control_ledger',
        'authz.nexloop_runtime_execution_markers',
        'runtime.nexloop_effect_dispatch_controls',
        'runtime.nexloop_commitments',
        'runtime.nexloop_commitment_events',
        'runtime.nexloop_commitment_evidence',
        'control.nexloop_effect_scope_proofs',
    )
    return [admin.execute('select * from ' + table + ' order by 1').fetchall() for table in tables]


@pytest.mark.parametrize('scenario', ['first', 'success', 'short', 'exception', 'deactivate', 'directory', 'scoped', 'catalog_sql'])
@pytest.mark.parametrize('switch', ['run', 'catalog', 'both'])
def test_request_equivalence(context_message, tmp_path, admin, pg, monkeypatch, caplog, scenario, switch):
    monkeypatch.setenv('NEXLOOP_EFFECT_PROFILE', '1')
    f = context_message
    assert f['relay'].run_once() == 'queued'
    denied = scenario in ('deactivate', 'directory', 'catalog_sql')
    with active_worker(f, tmp_path) as (worker, activation, command, _):
        args = dict(activation_ref=activation['activation_ref'], command=command, tool_operation='submit', parameters={'message': 'Measured governed submit'})
        if scenario == 'scoped':
            args['request_scope'] = dict(offering_id=f['f']['recipe']['offering_id'], offering_revision=1, requested_guarantees=[], requested_discounts=[])
        if not denied and scenario != 'first':
            # Same committed intent and frozen provider payload for both arms.
            worker.runtime_effect_tool(**args)
        baseline_rows = written(admin)
        summaries, outcomes, writes, signatures = [], [], [], []
        closing_commands = []
        expected_savings = Counter()
        sqlstates = []
        helper_calls = []
        _, guard_key = files(tmp_path)
        for on in (False, True):
            with monkeypatch.context() as patch:
                run_on = on and switch in ('run', 'both')
                catalog_on = on and switch in ('catalog', 'both')
                patch.setenv('NEXLOOP_EFFECT_RUN_INPUT_REUSE', str(int(run_on)))
                patch.setenv('NEXLOOP_EFFECT_INTENT_CATALOG_REUSE', str(int(catalog_on)))
                if scenario == 'first' and not on:
                    # Measure the original first-write path and leave the same initial state
                    # for the second arm. Only the outer test transaction is discarded.
                    transaction = psycopg.Connection.transaction

                    def baseline_transaction(db, *args, **kwargs):
                        profile = effect_profile._active.get()
                        if profile is not None and profile.stage == 'connect':
                            kwargs['force_rollback'] = True
                        return transaction(db, *args, **kwargs)

                    patch.setattr(psycopg.Connection, 'transaction', baseline_transaction)
                close = []
                closing_commands.append(close)
                original_command = effect_profile.ProfileConnection._exec_command

                def observe_close(db, command, *args, **kwargs):
                    profile = effect_profile._active.get()
                    if profile is not None and profile.stage == 'commit':
                        labels = {b'ROLLBACK': 'rollback', b'COMMIT': 'commit', b'DEALLOCATE ALL': 'clear_prepared'}
                        close.append(labels.get(command, 'other'))
                    return original_command(db, command, *args, **kwargs)

                patch.setattr(effect_profile.ProfileConnection, '_exec_command', observe_close)
                cost = Counter()
                calls = Counter()
                texts = {}

                def instrument(owner, name):
                    original = getattr(owner, name)

                    @wraps(original)
                    def wrapper(*args, **kwargs):
                        profile = effect_profile._active.get()
                        stage = profile.stage
                        calls[stage, name] += 1
                        before = profile.stages[stage]['sql_count']
                        result = original(*args, **kwargs)
                        cost[stage, name] += profile.stages[stage]['sql_count'] - before
                        if name == '_context_catalog_envelope':
                            texts['before'] = result
                        if name == 'preflight_scope':
                            texts['intent'] = args[-1]
                        if name == '_run_proofs' and stage == 'guard_before' and scenario == 'short':
                            for proof in result:
                                proof['expires_at'] = (datetime.now(UTC) + timedelta(seconds=4)).isoformat()
                        if name == '_run_proofs' and kwargs.get('capture') and scenario == 'exception':

                            class Fault(dict):
                                def __getitem__(self, key):
                                    raise ValueError('synthetic lookup failure')

                            kwargs['capture'].proofs = Fault()
                        return result

                    patch.setattr(owner, name, wrapper)

                for owner, name in (
                    (RuntimeActivationPort, '_context_catalog_envelope'),
                    (RuntimeActivationPort, '_run_proofs'),
                    (PostgresActionDefinitionReader, 'get_with_schemas'),
                    (service_offerings, 'catalog_envelope_from_hint'),
                    (service_offerings, 'preflight_scope'),
                ):
                    instrument(owner, name)
                if scenario == 'catalog_sql':
                    original_catalog = service_offerings.catalog_envelope_from_hint

                    def invalid_catalog(*args, **kwargs):
                        envelope = original_catalog(*args, **kwargs)
                        if effect_profile._active.get().stage == 'intent':
                            return {**envelope, 'signature': 'invalid'}
                        return envelope

                    patch.setattr(service_offerings, 'catalog_envelope_from_hint', invalid_catalog)
                if scenario in ('deactivate', 'directory'):
                    # The production guard holds a share lock on the tenant revision. A competing
                    # writer cannot commit between guards. Change the disposable fixture inside its
                    # own dispatch transaction; every application statement runs as the worker.
                    dispatch = []
                    original_connection = worker._backend._pool.connection

                    @contextmanager
                    def connection(*args, **kwargs):
                        profile = effect_profile._active.get()
                        if profile is not None and profile.stage == 'connect':
                            with effect_profile.ProfileConnection.connect(pg, autocommit=True) as db:
                                db.execute('set session authorization nexloop_domain_worker')
                                dispatch.append(db)
                                yield db
                        elif profile is not None and profile.stage == 'guard_after':
                            # The injected revision is uncommitted. The individual reader must
                            # observe it too, without waiting for its own test transaction.
                            yield dispatch[0]
                        else:
                            with original_connection(*args, **kwargs) as db:
                                yield db

                    patch.setattr(worker._backend._pool, 'connection', connection)
                    original_intent = EffectIntentPort._execute_in_transaction

                    def change(self, db, *args, **kwargs):
                        receipt = original_intent(self, db, *args, **kwargs)
                        db.execute('reset session authorization')
                        tenant = self.session.authentication.tenant_id
                        if scenario == 'deactivate':
                            changed = db.execute(
                                'update control.nexloop_action_definitions set active=false where tenant_id=%s and world=%s and resource_id=%s and active returning active',
                                (tenant, self.session.world, 'eios:action:nexloop.service.request:1'),
                            ).fetchall()
                            assert changed == [(False,)]
                        else:
                            changed = db.execute(
                                'update control.nexloop_tenants set authority_revision=authority_revision+1 where tenant_id=%s returning tenant_id', (tenant,)
                            ).fetchall()
                            assert changed == [(tenant,)]
                        db.execute('set session authorization nexloop_domain_worker')
                        return receipt

                    patch.setattr(EffectIntentPort, '_execute_in_transaction', change)
                original_tool = RuntimeActivationPort._effect_tool

                def observed_tool(self, **kwargs):
                    try:
                        result = original_tool(self, **kwargs)
                    except EffectIntentUnavailable as error:
                        sqlstates.append(error.diagnosis['sqlstate'])
                        raise
                    sqlstates.append(None)
                    return result

                patch.setattr(RuntimeActivationPort, '_effect_tool', observed_tool)
                caplog.clear()
                with guard_server(worker, tmp_path, guard_key) as port:
                    address = '.'.join(('127', '0', '0', '1'))
                    with httpx.Client(verify=trusted_tls(guard_key), trust_env=False, timeout=10) as client:
                        response = client.post(
                            f'https://{address}:{port}/internal/v1/runtime/effects/submit',
                            headers={'Authorization': 'Bearer ' + guard_key.read_text()},
                            json={k: v for k, v in args.items() if k != 'tool_operation'},
                        )
                        result = response.status_code, response.json()
                outcomes.append(result)
                helper_calls.append([{'stage': k[0], 'helper': k[1], 'calls': n, 'sql': cost[k]} for k, n in sorted(calls.items())])
                writes.append(written(admin))
                profiles = [
                    json.loads(r.getMessage().split(' ', 1)[1])
                    for r in caplog.records
                    if r.name == 'nexloop_eios.effect_profile' and r.getMessage().startswith('effect_submit_profile ')
                ]
                if len(profiles) != 1:
                    print(
                        'NX064_EQUIVALENCE',
                        json.dumps(dict(scenario=scenario, switch=switch, on=on, status=result[0], profiles=profiles, helpers=helper_calls)),
                    )
                    pytest.fail('expected one submit profile per arm')
                summaries.append(profiles[0])
                signatures.append(texts.get('before') is not None and texts.get('before') == texts.get('intent'))
                if not on:
                    savepoint_pair = len(('SAVEPOINT', 'RELEASE'))
                    if switch in ('run', 'both'):
                        expected_savings['intent'] -= savepoint_pair
                        expected_savings['intent'] += cost['intent', 'get_with_schemas']
                        expected_savings['guard_after'] = cost['guard_after', '_run_proofs'] - savepoint_pair
        stages = [{k: r['sql_count'] for k, r in row['stages'].items()} for row in summaries]
        delta = sum(stages[0].values()) - sum(stages[1].values())
        delta_by_stage = {s: stages[0].get(s, 0) - stages[1].get(s, 0) for s in stages[0].keys() | stages[1].keys()}
        business_savings = expected_savings.total()
        fixture_cleanup = closing_commands[0].count('clear_prepared') if scenario == 'first' else 0
        expected_savings['commit'] = fixture_cleanup
        counts = summaries[1].get('reuse', {})
        print(
            'NX064_EQUIVALENCE',
            json.dumps(
                dict(
                    scenario=scenario,
                    switch=switch,
                    status=[r[0] for r in outcomes],
                    sql=stages,
                    helpers=helper_calls,
                    delta_by_stage=delta_by_stage,
                    sqlstates=sqlstates,
                    guard_after_refusals=[r['guard_after_refusals'] for r in summaries],
                    delta=delta,
                    predicted_success_delta=expected_savings.total(),
                    predicted_business_savings=business_savings,
                    closing_commands=closing_commands,
                    reuse=counts,
                    identical_envelope=signatures,
                )
            ),
        )
        assert not (outcomes[0][0] != 200 and outcomes[1][0] == 200)
        assert outcomes[0][0] == outcomes[1][0] == (403 if denied else 200)
        assert len(sqlstates) == 2 and sqlstates[0] == sqlstates[1]
        if scenario == 'first':
            assert writes[0] == baseline_rows
            assert len(writes[1][0]) == len(baseline_rows[0]) + 1
            assert len(writes[1][1]) == len(baseline_rows[1]) + 1
            # The rolled-back insert generated its own IDs. Check all other receipt
            # fields, then verify the committed IDs and all written rows by plain replay.
            for key, value in outcomes[0][1]['receipt'].items():
                if key not in ('receipt_id', 'intent_id'):
                    assert outcomes[1][1]['receipt'][key] == value
            assert worker.runtime_effect_tool(**args) == outcomes[1][1]
            assert written(admin) == writes[1]
        else:
            assert outcomes[0] == outcomes[1]
            assert writes == [baseline_rows, baseline_rows]
        if denied:
            assert outcomes[0][1] == {'code': 'effect_intent_unavailable'}
        if denied:
            assert all(sum(r['guard_after_refusals'].values()) == int(scenario != 'catalog_sql') for r in summaries)
            if run_on and scenario != 'catalog_sql':
                assert counts['run_proof']['reuse_refused_then_rebuilt'] >= 1
        if scenario in ('first', 'success'):
            assert closing_commands[1] == ['commit']
            if scenario == 'first':
                assert closing_commands[0] in (['rollback'], ['rollback', 'clear_prepared'])
            else:
                assert closing_commands[0] == ['commit']
            assert stages[0]['commit'] == len(closing_commands[0])
            assert stages[1]['commit'] == len(closing_commands[1])
            assert Counter(delta_by_stage) == expected_savings
            assert delta == expected_savings.total()
            assert (business_savings > 0) == run_on
        if scenario == 'short' and run_on:
            assert counts['run_proof']['short_lifetime_rebuilds'] >= 1
        if scenario == 'exception':
            if run_on:
                assert counts['run_proof']['fallback_targets'] > 0
        if catalog_on:
            assert 'catalog_envelope' not in counts
            assert all(
                any(row['stage'] == 'intent' and row['helper'] == 'catalog_envelope_from_hint' and row['calls'] >= 1 for row in arm) for arm in helper_calls
            )
