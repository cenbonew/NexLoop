from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from nexloop_eios import effect_profile
from nexloop_eios.effect_request_inputs import RequestInputs
from test_batch_authorities import recording_catalog  # noqa: F401


def test_request_lifetime_and_switches(monkeypatch):
    monkeypatch.delenv('NEXLOOP_EFFECT_RUN_INPUT_REUSE', raising=False)
    monkeypatch.delenv('NEXLOOP_EFFECT_INTENT_CATALOG_REUSE', raising=False)
    assert RequestInputs.configured() is None
    monkeypatch.setenv('NEXLOOP_EFFECT_RUN_INPUT_REUSE', '1')
    state = RequestInputs.configured()
    target = 'example'
    state.proofs[target] = {'expires_at': (datetime.now(UTC) + timedelta(seconds=15)).isoformat()}
    state.definitions[target] = ('definition', 'capability')
    assert state.run_input(target) == (state.definitions[target], state.proofs[target])
    assert RequestInputs.configured().run_input(target) is None
    state.proofs[target]['expires_at'] = (datetime.now(UTC) + timedelta(seconds=4)).isoformat()
    assert state.run_input(target) is None
    assert state.counts == {'run_proof': {'short_lifetime_rebuilds': 1}}


@pytest.mark.parametrize('outcome', ['allowed', 'denied', 'storage'])
def test_reused_sql_attempt_rolls_back_before_one_fresh_check(outcome):
    state = RequestInputs()
    rows = []
    attempts = []

    class Connection:
        @contextmanager
        def transaction(self):
            before = rows.copy()
            try:
                yield
            except Exception:
                rows[:] = before
                raise

    def reused():
        rows.append('uncommitted')
        state.hit('run_proof')
        if outcome == 'storage':
            raise psycopg.OperationalError()
        raise psycopg.errors.InsufficientPrivilege()

    def fresh():
        attempts.append(1)
        assert rows == []
        if outcome == 'denied':
            raise psycopg.errors.InsufficientPrivilege()
        rows.append('accepted')
        return rows

    if outcome == 'allowed':
        assert state.attempt(Connection(), reused, fresh) == ['accepted']
    else:
        with pytest.raises(psycopg.Error):
            state.attempt(Connection(), reused, fresh)
        assert not rows
    assert len(attempts) == int(outcome != 'storage')
    assert state.counts['run_proof']['rebuilt_allowed'] == int(outcome == 'allowed')


def test_numeric_reuse_fields_only():
    detail = effect_profile.numeric_detail(
        dict(stages={}, reuse={'run_proof': {'reuse_hits': 2, 'fallback_targets': 'subject', 'actor': 1}, 'subject': {'reuse_hits': 1}})
    )
    assert detail['reuse'] == {'run_proof': {'reuse_hits': 2}}


def test_catalog_switch_alone_preserves_fresh_intent_reads(monkeypatch):
    monkeypatch.delenv('NEXLOOP_EFFECT_RUN_INPUT_REUSE', raising=False)
    monkeypatch.setenv('NEXLOOP_EFFECT_INTENT_CATALOG_REUSE', '1')
    assert RequestInputs.configured() is None


def test_time_dependent_policy_never_captures_a_run_proof(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from eios.authz.policy import Lt, LiteralValue, TrustedTimeRef, canonicalize_policy_expression
    from eios.authz.policy.evaluator import EvaluationContext, evaluate_policy
    from nexloop_eios import runtime_activation

    now = datetime.now(UTC)
    deadline = now + timedelta(seconds=1)
    condition = Lt(
        op='lt',
        node_id='deadline',
        left=TrustedTimeRef(kind='trusted_time', value='now'),
        right=LiteralValue(kind='literal', value_type='datetime', value=deadline),
    )

    def evaluate_at(at):
        values = EvaluationContext(subject={}, application={}, resource={}, object_properties={}, action_parameters={}, trusted_now=at)
        return evaluate_policy(condition, values)

    assert evaluate_at(now).matched
    assert not evaluate_at(deadline).matched and not evaluate_at(deadline).had_error
    rule = SimpleNamespace(canonical_ast_utf8=canonicalize_policy_expression(condition).utf8)
    context = SimpleNamespace(policies=SimpleNamespace(rules=[rule]))
    monkeypatch.setattr(runtime_activation, 'resolve_authority', lambda *args: context)
    decision = SimpleNamespace(allowed=True, authoritative=True, obligations=[], expires_at=now + timedelta(minutes=1))
    monkeypatch.setattr(runtime_activation.AuthorizationDecisionService, 'decide_resolved', lambda self, ctx: decision)
    state = RequestInputs()
    session = Mock(run_context=None)
    port = runtime_activation.RuntimeActivationPort(None, session, None)
    target = 'eios:action:example:1'
    _, proof = port._build_run_input(Mock(), session, target, capture=state)
    assert datetime.fromisoformat(proof['expires_at']) > deadline
    assert not state.proofs
    assert state.run_input(target) is None


def test_final_rebuilds_only_the_target_with_a_short_proof(recording_catalog):
    from types import SimpleNamespace
    from unittest.mock import Mock

    state = RequestInputs()
    run = SimpleNamespace(run_context=SimpleNamespace(allowed_resources=['long', 'short']))
    now = datetime.now(UTC)
    for target, seconds in [('long', 15), ('short', 3)]:
        state.proofs[target] = {'expires_at': (now + timedelta(seconds=seconds)).isoformat()}
        state.definitions[target] = (target, None)
    port = Mock(pool=recording_catalog[0])
    rebuilt = {'fresh': True}
    port._build_run_input.return_value = ((None, None), rebuilt)
    assert state.final_proofs(port, run) == [state.proofs['long'], rebuilt]
    assert port._build_run_input.call_count == 1 and port._build_run_input.call_args.args[1:] == (run, 'short')
    assert state.counts['run_proof'] == {'reuse_hits': 1, 'short_lifetime_rebuilds': 1}
