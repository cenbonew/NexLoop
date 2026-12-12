"""Exercise the writing HTTP boundaries with psycopg diagnostics, without a database."""

from types import SimpleNamespace
from uuid import UUID

import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from eios.actions.governance import ActionGovernanceError
from eios.identity.sessions import BrowserSessionService
from nexloop_eios import (
    browser_http,
    commercial_http,
    machine_http,
    machine_writes,
    review_http,
    schema_publication_http,
    web_chat_http,
    workbench_actions_http,
)
from nexloop_eios.conversation_messages import ConversationMessagePort
from nexloop_eios.unavailable_log import log_failure
from test_machine_http_robustness import _Peppers, _Pool, bearer

ORIGIN = 'https://synthetic.example'
KEY = 'synthetic-request-key'
IDENTIFIER = UUID(int=1)
MESSAGE = 'private failure message'
MACHINE = {'capability': 'object.note', 'intent_id': KEY, 'params': {}}
CONTROL = {'scope_kind': 'tenant', 'scope_ref': '*', 'paused': True, 'reason': 'test'}


def violation(kind, constraint):
    info = {psycopg.pq.DiagnosticField.CONSTRAINT_NAME: constraint.encode()} if constraint else {}
    return kind(MESSAGE, info=info)


def application(monkeypatch, tmp_path, module, execute):
    app = FastAPI()
    if module is machine_http:
        monkeypatch.setattr(machine_writes, 'prepare', execute)
        monkeypatch.setattr(machine_writes, 'commit', execute)
        pool = _Pool({'status': 'ok'})
        router = module.router(peppers_for=lambda request: _Peppers(), pool_for=lambda request: pool, signer_for=lambda request: object())
    elif module is commercial_http:
        app.state.backend = SimpleNamespace(_pool=object())
        monkeypatch.setattr(module, 'ingest', execute)
        router = module.router()
    else:
        config = browser_http.BrowserConfiguration(tmp_path / 'dsn', tmp_path / 'key', 'tenant-a', 'synthetic-browser-app', ORIGIN)
        app.state.browser_store = app.state.workbench_store = object()
        monkeypatch.setattr(BrowserSessionService, 'inspect', lambda *args: SimpleNamespace(restricted=False))
        monkeypatch.setattr(BrowserSessionService, 'verify_csrf', lambda *args: None)
        ports = SimpleNamespace(run=execute, decide=execute, publish=execute, hide=execute, migrate_batch=execute)
        if module is web_chat_http:
            ports = SimpleNamespace(create_conversation=execute, accept_message=execute, accept_native_message=execute)
        options = {'cookie': browser_http.WORKBENCH_COOKIE} if module is schema_publication_http else {}
        router = module.router(config, ports_for_browser=lambda *args: ports, **options)
    app.include_router(router)
    return TestClient(app, base_url=ORIGIN, headers=bearer() if module is machine_http else {'Origin': ORIGIN, 'Idempotency-Key': KEY})


@pytest.mark.parametrize(
    'module,path,body,constraint,code',
    [
        (web_chat_http, '/api/v1/conversations', {}, 'nexloop_conversations_tenant_id_world_principal_id_idempote_key', 'conversation_payload_conflict'),
        (
            web_chat_http,
            '/api/v1/conversations/' + '1' * 64 + '/messages',
            {'body': 'test'},
            'nexloop_conversation_messages_tenant_id_world_conversation__key',
            'conversation_payload_conflict',
        ),
        (
            web_chat_http,
            '/api/v1/conversations/' + '1' * 64 + '/native-messages',
            {'body': 'test', 'provider_event_id': str(IDENTIFIER), 'schema_version': 'nexloop.native-message.v1'},
            'nexloop_native_web_transports_pkey',
            'conversation_payload_conflict',
        ),
        (machine_http, '/machine/v1/prepare', MACHINE, 'nexloop_machine_intents_pkey', 'conflict'),
        (machine_http, '/machine/v1/commit', {**MACHINE, 'prepare_digest': 'digest'}, 'nexloop_action_claims_pkey', 'conflict'),
        (workbench_actions_http, '/api/v1/workbench/actions/set_control', CONTROL, 'nexloop_action_claims_pkey', 'conflict'),
        (commercial_http, '/api/v1/webhooks/commercial/synthetic', {}, 'nexloop_commercial_events_pkey', 'event_conflict'),
        (
            review_http,
            f'/api/v1/review/candidates/{IDENTIFIER}/decisions',
            {'decision': 'reject', 'expected_revision': 1, 'rationale': 'test'},
            'nexloop_review_decisions_pkey',
            'candidate_changed',
        ),
        (
            schema_publication_http,
            f'/api/v1/workbench/schema-proposals/{IDENTIFIER}/hide',
            {'rationale': 'test'},
            'nexloop_schema_publications_pkey',
            'conflict',
        ),
        (
            schema_publication_http,
            f'/api/v1/workbench/schema-proposals/{IDENTIFIER}/publish',
            {'rationale': 'test'},
            'nexloop_schema_publications_pkey',
            'conflict',
        ),
    ],
)
@pytest.mark.parametrize(
    'kind,status',
    [
        (psycopg.errors.UniqueViolation, 409),
        (psycopg.errors.ExclusionViolation, 409),
        (psycopg.errors.UniqueViolation, 500),
        (psycopg.errors.ForeignKeyViolation, 500),
        (psycopg.errors.InvalidTextRepresentation, 500),
        (psycopg.errors.ConnectionFailure, 503),
    ],
)
def test_write_boundary(monkeypatch, tmp_path, module, path, body, constraint, code, kind, status):
    if status == 500 and kind is psycopg.errors.UniqueViolation:
        constraint = 'nexloop_commercial_events_received_sequence_key'

    def fail(*args, **kwargs):
        try:
            raise violation(kind, constraint)
        except psycopg.Error as error:
            if module is web_chat_http:
                ConversationMessagePort._raise(error)
            raise

    with application(monkeypatch, tmp_path, module, fail) as client:
        answer = client.post(path, json=body)
    assert answer.status_code == status, answer.text
    outage = 'unavailable' if module in (machine_http, workbench_actions_http, schema_publication_http) else 'dependency_unavailable'
    assert answer.json() == {
        'code': {409: code, 500: 'internal_error', 503: outage}[status],
        'message': 'Resource unavailable' if module is commercial_http else '请求未完成',
        'trace_id': str(UUID(answer.json()['trace_id'])),
        'retryable': status == 503,
        'details': {},
    }


def test_only_direct_scoped_collisions(caplog):
    key = 'nexloop_machine_intents_pkey'
    error = violation(psycopg.errors.UniqueViolation, key)
    assert log_failure('test', 'read', error) == 500
    for name in (None, 'nexloop_action_claims_pkey'):
        assert log_failure('test', 'prepare', violation(psycopg.errors.ExclusionViolation, name), intent_constraints=(key,)) == 500
    cleanup = RuntimeError(MESSAGE)
    cleanup.__context__ = error
    assert log_failure('test', 'prepare', cleanup, intent_constraints=(key,)) == 500
    error.__cause__ = TimeoutError(MESSAGE)
    assert log_failure('test', 'prepare', error, intent_constraints=(key,)) == 503
    assert MESSAGE not in caplog.text and key not in caplog.text


@pytest.mark.parametrize('module', [machine_http, workbench_actions_http])
def test_same_key_after_conflict(monkeypatch, tmp_path, module):
    # Stateful port double. The PG cases independently check production persistence.
    effects = {}
    calls = []

    def execute(*args, **kwargs):
        intent = kwargs['intent_id'] if module is machine_http else args[1]
        calls.append(intent)
        if len(calls) == 2:
            if module is machine_http:
                raise violation(psycopg.errors.UniqueViolation, 'nexloop_machine_intents_pkey')
            raise ActionGovernanceError('action_governance_in_progress', MESSAGE)
        replayed = intent in effects
        outcome = effects.setdefault(intent, len(effects) + 1)
        return {'outcome_id': outcome, 'replayed': replayed}

    with application(monkeypatch, tmp_path, module, execute) as client:
        path, body = (
            ('/machine/v1/commit', {**MACHINE, 'prepare_digest': 'digest'}) if module is machine_http else ('/api/v1/workbench/actions/set_control', CONTROL)
        )
        winner, loser, retry = [client.post(path, json=body) for _ in range(3)]
    assert winner.status_code == retry.status_code == 200
    assert loser.status_code == 409 and loser.json()['code'] == 'conflict'
    assert calls == [KEY if module is machine_http else 'workbench-' + KEY] * 3
    assert retry.json() == {**winner.json(), 'replayed': True} and len(effects) == 1


def test_no_intent_in_migration_batch(monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise violation(psycopg.errors.UniqueViolation, 'nexloop_schema_publications_pkey')

    with application(monkeypatch, tmp_path, schema_publication_http, fail) as client:
        answer = client.post(f'/api/v1/workbench/schema-publications/{IDENTIFIER}/migrate-batch')
    assert answer.status_code == 500 and answer.json()['code'] == 'internal_error'


def test_machine_query_is_not_a_write(monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise violation(psycopg.errors.UniqueViolation, 'nexloop_machine_intents_pkey')

    monkeypatch.setattr(machine_writes, 'intent', fail)
    with application(monkeypatch, tmp_path, machine_http, fail) as client:
        answer = client.get('/machine/v1/intents/' + KEY)
    assert answer.status_code == 500 and answer.json()['code'] == 'internal_error'
