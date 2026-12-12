"""nexloop_eios.unavailable_log: types, the raising line of the original and SQLSTATE; never a message; an outage is 503, a defect 500.
One real entry point each of the WebChat and workbench routers answers 503 and leaves that line. No PostgreSQL."""

import logging

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from eios.authz.resources import ResourceUnavailableError
from eios.control.errors import ApiKeyNotFound
from eios.runtime.artifacts import ArtifactUnavailableError
from nexloop_eios.authorization import MissingConfiguredFact
from nexloop_eios.message_relay import RecipeEnterpriseUnsupported
from nexloop_eios.browser_http import BrowserConfiguration
import psycopg
import pytest
import psycopg_pool

from nexloop_eios.unavailable_log import DependencyUnavailable, describe, is_outage, log_failure, log_unavailable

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
    assert record.getMessage().startswith('synthetic read unavailable') and record.args['method'] == 'list' and SECRET not in caplog.text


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


class IdentityUnavailable(Exception):
    """Stands in for a fail-closed wrapper of the identity services (eios.identity.errors), raised `from None`."""


class BackendClosed(Exception):
    pass


def wrapped(original):
    """original raised, then wrapped `from None` the way the identity services do."""
    try:
        try:
            raise original
        except Exception:
            raise IdentityUnavailable(SECRET) from None
    except IdentityUnavailable as failure:
        return failure


OUTAGES = [
    psycopg.OperationalError(SECRET),
    psycopg.errors.QueryCanceled(SECRET),  # statement timeout
    psycopg.errors.LockNotAvailable(SECRET),  # 55P03
    psycopg.errors.SerializationFailure(SECRET),
    psycopg.InterfaceError(SECRET),  # connection closed
    psycopg_pool.PoolTimeout(SECRET),
    psycopg.errors.InsufficientPrivilege(SECRET),  # the SQL layer's fail-closed refusal
    psycopg.errors.ReadOnlySqlTransaction(SECRET),
    psycopg.errors.IdleInTransactionSessionTimeout(SECRET),
    psycopg.errors.RaiseException(SECRET),  # audit trigger without an explicit SQLSTATE
    httpx.ReadTimeout(SECRET),
    httpx.ConnectError(SECRET),
    TimeoutError(),
    ConnectionRefusedError(),
    FileNotFoundError(),  # a secret file that is not there
    DependencyUnavailable(),
    IdentityUnavailable(),  # a fail-closed check raised on its own
    BackendClosed(),
    MissingConfiguredFact(),
    ApiKeyNotFound(),
    RecipeEnterpriseUnsupported(),
    ArtifactUnavailableError(),
    ResourceUnavailableError(),
]
DEFECTS = [
    RuntimeError(),
    psycopg.errors.UndefinedFunction(SECRET),  # a migration or a call that does not match
    psycopg.errors.InvalidTextRepresentation(SECRET),
]


@pytest.mark.parametrize('failure', OUTAGES, ids=lambda f: type(f).__name__)
def test_outages_are_503_also_under_a_wrapper(failure):
    assert is_outage(failure) and is_outage(wrapped(failure))


@pytest.mark.parametrize('state', ['NXC01', 'NXB01', 'NXC05'])
def test_sql_business_refusal_is_503_even_with_intermediate_exception(state):
    class Refusal(psycopg.DatabaseError):
        sqlstate = state

    try:
        raise Refusal(SECRET)
    except Refusal as refusal:
        intermediate = RuntimeError()
        intermediate.__cause__ = refusal
    assert is_outage(intermediate)


@pytest.mark.parametrize('error_type', [ValueError, KeyError, TypeError, AttributeError])
def test_validation_failure_is_503_only_when_wrapped_as_unavailable(error_type):
    failure = error_type(SECRET)
    assert log_failure('nexloop.synthetic', 'read', failure) == 500

    wrapper = wrapped(failure)
    assert wrapper.__cause__ is None and wrapper.__context__ is failure
    assert log_failure('nexloop.synthetic', 'read', wrapper) == 503


def test_validation_subclass_and_unavailable_base_on_an_intermediate_cause():
    class MissingField(KeyError):
        pass

    class IdentityRefusal(IdentityUnavailable):
        pass

    root = MissingField(SECRET)
    outer = Wrapped()
    outer.__cause__ = root
    assert not is_outage(outer)
    refusal = IdentityRefusal()
    refusal.__cause__ = root
    outer.__cause__ = refusal
    assert is_outage(outer)


@pytest.mark.parametrize('failure', DEFECTS, ids=lambda f: type(f).__name__)
def test_defects_are_500_also_under_a_wrapper_that_names_itself_unavailable(failure):
    assert not is_outage(failure) and not is_outage(wrapped(failure))


def test_log_failure_returns_the_status_and_logs_a_defect_as_an_error(caplog):
    caplog.set_level(logging.WARNING, logger='nexloop.synthetic')
    assert log_failure('nexloop.synthetic', 'synthetic read', KeyError(SECRET), method='list') == 500
    assert log_failure('nexloop.synthetic', 'synthetic read', wrapped(psycopg.OperationalError(SECRET))) == 503
    defect, outage = caplog.records
    assert (defect.levelno, outage.levelno) == (logging.ERROR, logging.WARNING)
    assert defect.getMessage().startswith('synthetic read failed') and defect.args['cause'] == 'KeyError' and defect.args['method'] == 'list'
    assert outage.getMessage().startswith('synthetic read unavailable') and outage.args['cause'] == 'OperationalError'
    assert SECRET not in caplog.text
