"""A browser auth request that ends as dependency_unavailable (503) is logged first with the exception's type, the type it was raised
from and the code line of that original, never a message. No PostgreSQL: the store is absent or a stand-in."""

import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexloop_eios.browser_http import BrowserConfiguration, router

ORIGIN = 'https://synthetic.example'
SECRET = 'synthetic-value-that-must-not-be-logged'


def client(tmp_path, store=None):
    app = FastAPI()
    app.include_router(router(BrowserConfiguration(tmp_path / 'dsn', tmp_path / 'key', 'tenant-a', 'synthetic-browser-app', ORIGIN)))
    if store is not None:
        app.state.browser_store = store
    return TestClient(app, base_url=ORIGIN)


def logged(caplog):
    return [(r.getMessage(), r.args) for r in caplog.records if r.name == 'nexloop.workbench']


def test_missing_store_is_503_and_logged_by_type(tmp_path, caplog):
    caplog.set_level(logging.WARNING, logger='nexloop.workbench')
    answer = client(tmp_path).get('/api/v1/auth/session')
    assert answer.status_code == 503 and answer.json() == {'code': 'dependency_unavailable'}
    ((message, args),) = logged(caplog)
    assert message.startswith('session unavailable') and args[1] == {'reason': 'RuntimeError', 'cause': 'RuntimeError', 'at': args[1]['at'], 'sqlstate': None}
    assert args[1]['at'].startswith('browser_http.py:')


def test_programming_error_is_logged_with_its_type_and_line_but_not_its_message(tmp_path, caplog):
    class BrokenStore:
        def __getattr__(self, name):
            raise KeyError(SECRET)

    caplog.set_level(logging.WARNING, logger='nexloop.workbench')
    answer = client(tmp_path, BrokenStore()).post('/api/v1/auth/logout', headers={'Origin': ORIGIN})
    assert answer.status_code == 503 and SECRET not in answer.text
    ((message, args),) = logged(caplog)
    assert message.startswith('logout unavailable') and args[1]['cause'] == 'KeyError'
    # the session service answers IdentityUnavailable from None; the original type and its line are still reported
    assert args[1]['reason'] == 'IdentityUnavailable' and args[1]['at'].startswith('test_browser_http_unavailable_log.py:')
    assert SECRET not in caplog.text
