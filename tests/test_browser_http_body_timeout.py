"""The browser auth endpoints that read a body before any session exists (login, invitation accept, password reset, SSO back-channel)
bound the time of that read as web_chat_http and machine_http do: a client that sends its headers and then no body, or the body a
byte at a time, is answered 408 instead of holding the request open. No PostgreSQL: the ASGI application is driven directly and the
store is absent, so a complete body ends as dependency_unavailable."""
import asyncio
import json
import time

import pytest
from fastapi import FastAPI

from nexloop_eios import browser_http
from nexloop_eios.browser_http import BrowserConfiguration, router

ORIGIN = 'https://synthetic.example'
JSON_ROUTES = [('/api/v1/auth/login', 'invalid_request'), ('/api/v1/auth/invitation/accept', 'invitation_invalid'),
               ('/api/v1/auth/password/reset', 'reset_invalid')]


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(browser_http, 'BODY_SECONDS', 0.3)
    application = FastAPI()
    application.include_router(router(BrowserConfiguration(tmp_path / 'dsn', tmp_path / 'key', 'tenant-a', 'synthetic-browser-app', ORIGIN),
                                      member_resets=True))
    return application


def call(app, path, parts, *, content_type='application/json', gap=0.0, stall=False):
    """One POST over raw ASGI. `parts` arrive `gap` seconds apart; with `stall` the last part is never followed by the end of the
    body (the client stays connected and silent). Returns (status, body, seconds); fails if no answer comes within 5 s."""
    async def run():
        pending = list(parts)
        sent = {}

        async def receive():
            if pending:
                await asyncio.sleep(gap)
                part = pending.pop(0)
                return {'type': 'http.request', 'body': part, 'more_body': bool(pending) or stall}
            await asyncio.sleep(3600)

        async def send(message):
            if message['type'] == 'http.response.start':
                sent['status'] = message['status']
            elif message['type'] == 'http.response.body':
                sent['body'] = sent.get('body', b'') + message.get('body', b'')

        scope = {'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1', 'method': 'POST', 'scheme': 'https', 'path': path,
                 'raw_path': path.encode(), 'query_string': b'', 'root_path': '', 'client': ('192.0.2.1', 50000), 'server': ('synthetic.example', 443),
                 'headers': [(b'host', b'synthetic.example'), (b'origin', ORIGIN.encode()), (b'content-type', content_type.encode())]}
        began = time.monotonic()
        await asyncio.wait_for(app(scope, receive, send), 5)
        return sent['status'], json.loads(sent['body']), time.monotonic() - began
    return asyncio.run(run())


@pytest.mark.parametrize('path,_invalid', JSON_ROUTES)
def test_headers_then_no_body_is_answered_408_after_the_bound(app, path, _invalid):
    status, body, seconds = call(app, path, [], stall=True)
    assert (status, body) == (408, {'code': 'request_timeout'}) and 0.25 <= seconds < 2


@pytest.mark.parametrize('path,_invalid', JSON_ROUTES)
def test_a_body_trickled_past_the_bound_is_answered_408_although_every_part_arrives_quickly(app, path, _invalid):
    # ten parts 0.1 s apart: no single wait is long, the whole read is
    status, body, seconds = call(app, path, [b' '] * 10, gap=0.1, stall=True)
    assert (status, body) == (408, {'code': 'request_timeout'}) and seconds < 2


@pytest.mark.parametrize('path,invalid', JSON_ROUTES)
def test_size_limit_and_malformed_body_keep_their_answers(app, path, invalid):
    assert call(app, path, [b'x' * 9000])[:2] == (400, {'code': invalid})
    assert call(app, path, [b'{not json'])[:2] == (400, {'code': invalid})
    # the limit is refused when it is passed, not after the client finished or the time ran out
    status, body, seconds = call(app, path, [b'x' * 9000], stall=True)
    assert (status, body) == (400, {'code': invalid}) and seconds < 0.25


def test_a_complete_login_body_in_time_reaches_the_login_work(app):
    # no store in this application: the work itself answers 503, which shows the body was read and parsed
    body = json.dumps({'username': 'synthetic-user', 'password': 'synthetic-password'}).encode()
    assert call(app, '/api/v1/auth/login', [body[:10], body[10:]], gap=0.05)[:2] == (503, {'code': 'dependency_unavailable'})


def test_sso_backchannel_body_is_bounded_the_same_way(app):
    path, form = '/api/v1/auth/oidc/backchannel/synthetic-provider', 'application/x-www-form-urlencoded'
    status, body, seconds = call(app, path, [b'logout_token='], content_type=form, stall=True)
    assert (status, body) == (408, {'error': 'invalid_request'}) and seconds < 2
    assert call(app, path, [b'x' * 17000], content_type=form)[:2] == (400, {'error': 'invalid_request'})
