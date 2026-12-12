"""Exercise the HTTP error boundaries without a database or external services."""

from types import SimpleNamespace
from uuid import UUID

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from eios.identity.sessions import BrowserSessionService
from nexloop_eios import (
    browser_http,
    commercial_http,
    commercial_observe_http,
    context_audit_http,
    conversation_takeover_http,
    data_export_http,
    entry_tickets,
    review_http,
    schema_publication_http,
    workbench_actions_http,
    workbench_http,
)
from nexloop_eios.unavailable_log import DependencyUnavailable

ORIGIN = 'https://synthetic.example'
MARKER = 'private-failure-message'
IDENTIFIER = UUID(int=1)


@pytest.mark.parametrize('module, path, body', [
    (browser_http, 'auth/session', None),
    (commercial_http, 'webhooks/commercial/synthetic', {}),
    (commercial_observe_http, 'costs', None),
    (context_audit_http, f'context/manifests/{IDENTIFIER}/1', None),
    (conversation_takeover_http, 'conversations/' + '1' * 64 + '/handling', None),
    (data_export_http, 'workbench/data-exports/synthetic', None),
    (entry_tickets, 'workbench/entry-tickets', {'target': 'webchat'}),
    (review_http, 'review/queue', None),
    (schema_publication_http, f'workbench/schema-proposals/{IDENTIFIER}/basis', None),
    (workbench_actions_http, 'workbench/actions/set_control', {'scope_kind': 'tenant', 'scope_ref': '*', 'paused': True, 'reason': 'test'}),
    (workbench_http, 'workbench/overview', None),
], ids=lambda value: value.__name__ if hasattr(value, '__name__') else None)
@pytest.mark.parametrize('status', [500, 503])
def test_http_failure(monkeypatch, tmp_path, module, path, body, status):
    config = browser_http.BrowserConfiguration(tmp_path / 'dsn', tmp_path / 'key', 'tenant-a', 'synthetic-browser-app', ORIGIN,
                                               entry_tickets=True, entry_test_webchat_principal='synthetic')
    app = FastAPI()
    app.state.browser_store = app.state.workbench_store = object()
    outage = commercial_http.StorageUnavailable if module is commercial_http else DependencyUnavailable
    failure = TypeError if status == 500 else outage
    calls = []

    def fail(*args, **kwargs):
        calls.append(True)
        raise failure(MARKER)

    if module is commercial_http:
        app.state.backend = SimpleNamespace(_pool=object())
        monkeypatch.setattr(module, 'ingest', fail)
        router = module.router()
    else:
        monkeypatch.setattr(BrowserSessionService, 'inspect', fail)
        options = {
            browser_http: {},
            entry_tickets: {},
            conversation_takeover_http: {'backend_for': fail},
            schema_publication_http: {'ports_for_browser': fail, 'cookie': browser_http.WORKBENCH_COOKIE},
            workbench_http: {'ports_for_workbench': fail},
        }
        router = module.router(config, **options.get(module, {'ports_for_browser': fail}))
    app.include_router(router)
    with TestClient(app, base_url=ORIGIN) as client:
        client.cookies.set(browser_http.WORKBENCH_COOKIE, 'synthetic')
        answer = client.request('GET' if body is None else 'POST', '/api/v1/' + path, json=body,
                                headers={'Origin': ORIGIN, 'Idempotency-Key': 'synthetic-request-key'})
    assert calls == [True]
    assert answer.status_code == status
    assert MARKER not in answer.text and failure.__name__ not in answer.text
    unavailable = 'unavailable' if module in (schema_publication_http, workbench_actions_http) else 'dependency_unavailable'
    expected = {'code': 'internal_error' if status == 500 else unavailable}
    if module is not browser_http:
        message = 'Resource unavailable' if module is commercial_http else '请求未完成'
        expected.update(message=message, trace_id=str(UUID(answer.json()['trace_id'])), retryable=status == 503, details={})
    assert answer.json() == expected
