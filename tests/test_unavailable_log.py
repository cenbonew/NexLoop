"""nexloop_eios.unavailable_log: types, the raising line of the original and SQLSTATE; never a message. One real entry point each of
the WebChat and workbench routers answers 503 and leaves that line. No PostgreSQL."""

import logging

from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexloop_eios.browser_http import BrowserConfiguration
from nexloop_eios.unavailable_log import describe, log_unavailable

ORIGIN = 'https://synthetic.example'
SECRET = 'synthetic-value-that-must-not-be-logged'


class Wrapped(Exception):
    pass


class WithState(Exception):
    sqlstate = '55P03'


def test_describe_follows_from_none_to_the_original_and_never_carries_a_message():
    try:
        try:
            raise WithState(SECRET)
        except Exception:
            raise Wrapped(SECRET) from None
    except Wrapped as failure:
        found = describe(failure)
    assert found == {'reason': 'Wrapped', 'cause': 'WithState', 'at': found['at'], 'sqlstate': '55P03'}
    assert found['at'].startswith('test_unavailable_log.py:') and SECRET not in repr(found)


def test_describe_of_an_exception_never_raised_and_a_non_text_sqlstate():
    failure = KeyError(SECRET)
    setattr(failure, 'sqlstate', 55)
    assert describe(failure) == {'reason': 'KeyError', 'cause': 'KeyError', 'at': None, 'sqlstate': None}


def test_log_line_has_the_callers_labels(caplog):
    caplog.set_level(logging.WARNING, logger='nexloop.synthetic')
    log_unavailable('nexloop.synthetic', 'synthetic read', TypeError(SECRET), method='list')
    (record,) = caplog.records
    assert record.getMessage().startswith('synthetic read unavailable') and record.args[1]['method'] == 'list' and SECRET not in caplog.text


def config(tmp_path):
    return BrowserConfiguration(tmp_path / 'dsn', tmp_path / 'key', 'tenant-a', 'synthetic-app', ORIGIN)


def test_webchat_and_workbench_503_leave_the_line(tmp_path, caplog):
    from nexloop_eios import web_chat_http, workbench_http

    caplog.set_level(logging.WARNING)
    app = FastAPI()
    app.include_router(web_chat_http.router(config(tmp_path), ports_for_browser=lambda request, session: None))
    app.include_router(workbench_http.router(config(tmp_path), ports_for_workbench=lambda request, session: None))
    client = TestClient(app, base_url=ORIGIN)
    for path in ('/api/v1/conversations', '/api/v1/workbench/overview'):
        assert client.get(path).status_code == 503, path
    names = {record.name for record in caplog.records if 'unavailable' in record.getMessage()}
    assert {'nexloop.webchat', 'nexloop.workbench'} <= names
