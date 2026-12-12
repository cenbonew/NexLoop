"""The machine_key realm never answers an unhandled error (machine_http): a deeply nested body is refused 422 before anything recurses
over it; a database outage or a missing admission verdict is 503 (retryable), a database error that is a defect (a missing function, a
malformed value) is 500 internal_error (not retryable), both in the realm's envelope. No PostgreSQL: the pool is a stub. Keys are generated
at run time."""
import psycopg
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from nexloop_eios import machine_http as M
from nexloop_eios import machine_keys as K


class _Rows:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class _Connection:
    def __init__(self, admit, then):
        self.admit, self.then, self.seen = admit, then, []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, query, params=None):
        self.seen.append(query)
        if 'pepper_version' in query:
            return _Rows((None,))
        answer = self.admit if 'nexloop_machine_admit' in query else self.then
        if isinstance(answer, Exception):
            raise answer
        return _Rows((answer,))


class _Pool:
    def __init__(self, admit, then=None):
        self.admit, self.then, self.connections = admit, then, []

    def connection(self):
        self.connections.append(_Connection(self.admit, self.then))
        return self.connections[-1]


class _Peppers:
    versions = {}


def client(pool):
    app = FastAPI()
    app.include_router(M.router(peppers_for=lambda request: _Peppers(), pool_for=lambda request: pool))
    return TestClient(app, raise_server_exceptions=False)


def bearer():
    return {'Authorization': f'Bearer {K.generate().token}'}


def refused(response, status, code):
    assert (response.status_code, response.json()['code']) == (status, code), response.text
    assert response.headers['cache-control'] == 'no-store'
    return response


def nested(depth, leaf='1'):
    return '[' * depth + leaf + ']' * depth


BODIES = [
    ('/machine/v1/read', '{"verb":"object.get","params":{"a":%s}}'),
    ('/machine/v1/prepare', '{"capability":"object.note","intent_id":"intent-00000001","params":{"a":%s}}'),
    ('/machine/v1/commit', '{"capability":"object.note","intent_id":"intent-00000001","prepare_digest":"d","params":{"a":%s}}'),
]


@pytest.mark.parametrize('path,template', BODIES)
@pytest.mark.parametrize('depth', [M.MAX_DEPTH, 900, 1900, 3900])
def test_deep_body_is_422_before_admission(path, template, depth):
    """Under the body limit, with and without a key: 422, and the database is never reached."""
    pool = _Pool({'status': 'ok'})
    with client(pool) as c:
        for headers in ({}, bearer()):
            refused(c.post(path, headers=headers, content=(template % nested(depth)).encode()), 422, 'invalid_request')
            refused(c.post(path, headers=headers, content=(template % ('{"a":' * depth + '1' + '}' * depth)).encode()), 422, 'invalid_request')
    assert pool.connections == []


def test_depth_within_the_cap_is_still_read_and_identity_is_found_at_any_level():
    pool = _Pool({'status': 'denied'})
    with client(pool) as c:
        # read: the body is level 1, params level 2, so a list chain of MAX_DEPTH - 2 inside params is the deepest admitted shape.
        ok = '{"verb":"object.get","params":{"a":%s}}' % nested(M.MAX_DEPTH - 2)
        refused(c.post('/machine/v1/read', headers=bearer(), content=ok.encode()), 401, 'unauthenticated')
        assert len(pool.connections) == 1
        named = '{"verb":"object.get","params":{"a":%s}}' % nested(M.MAX_DEPTH - 3, '{"tenant_id":"t"}')
        refused(c.post('/machine/v1/read', headers=bearer(), content=named.encode()), 422, 'invalid_request')
        assert len(pool.connections) == 1


ADMISSION_OUTAGES = [
    None,                                              # the admission function gave no verdict
    'ok',                                              # ... or one that is not an object
    psycopg.errors.QueryCanceled('timeout'),
    psycopg.OperationalError('down'),
    psycopg.errors.ReadOnlySqlTransaction('read only'),
    psycopg.errors.IdleInTransactionSessionTimeout('idle timeout'),
    psycopg.errors.InsufficientPrivilege('denied'),  # SQL failed closed
]
ADMISSION_DEFECTS = [
    psycopg.errors.UndefinedFunction('gone'),          # a database error that is not an outage
    psycopg.errors.InvalidTextRepresentation('synthetic-malformed-value'),
]


def _every_route(pool):
    with client(pool) as c:
        h = bearer()
        return [
            c.get('/machine/v1/capabilities', headers=h),
            c.post('/machine/v1/read', headers=h, json={'verb': 'object.get', 'params': {}}),
            c.post('/machine/v1/prepare', headers=h, json={'capability': 'object.note', 'intent_id': 'intent-00000001', 'params': {}}),
            c.get('/machine/v1/intents/intent-00000001', headers=h),
        ]


@pytest.mark.parametrize('admit', ADMISSION_DEFECTS, ids=lambda a: type(a).__name__)
def test_admission_defect_is_500_on_every_route(admit):
    pool = _Pool(admit, then={'never': 'reached'})
    for answer in _every_route(pool):
        refused(answer, 500, 'internal_error')
        assert answer.json()['retryable'] is False and 'gone' not in answer.text and 'synthetic-malformed-value' not in answer.text
    assert all(len(connection.seen) == 2 for connection in pool.connections)  # nothing ran after admission failed


@pytest.mark.parametrize('admit', ADMISSION_OUTAGES, ids=lambda a: type(a).__name__ if isinstance(a, Exception) else repr(a))
def test_admission_outage_is_503_on_every_route(admit):
    pool = _Pool(admit, then={'never': 'reached'})
    for answer in _every_route(pool):
        refused(answer, 503, 'unavailable')
        assert answer.json()['retryable'] is True
    assert all(len(connection.seen) == 2 for connection in pool.connections)  # nothing ran after admission failed


def test_unknown_verdict_is_401_and_rate_limit_without_retry_after_is_still_429():
    with client(_Pool({})) as c:
        refused(c.get('/machine/v1/capabilities', headers=bearer()), 401, 'unauthenticated')
    with client(_Pool({'status': 'rate_limited'})) as c:
        assert refused(c.get('/machine/v1/capabilities', headers=bearer()), 429, 'rate_limited').headers['retry-after'] == '60'
    with client(_Pool({'status': 'rate_limited', 'retry_after': 7.2})) as c:
        assert refused(c.get('/machine/v1/capabilities', headers=bearer()), 429, 'rate_limited').headers['retry-after'] == '7'


@pytest.mark.parametrize(
    ('error', 'status', 'code'),
    [(psycopg.errors.UndefinedFunction('gone'), 500, 'internal_error'), (psycopg.errors.QueryCanceled('timeout'), 503, 'unavailable')],
)
def test_database_error_after_admission_is_500_for_a_defect_and_503_for_an_outage(error, status, code):
    with client(_Pool({'status': 'ok'}, then=error)) as c:
        h = bearer()
        refused(c.get('/machine/v1/capabilities', headers=h), status, code)
        refused(c.post('/machine/v1/read', headers=h, json={'verb': 'object.get', 'params': {}}), status, code)
