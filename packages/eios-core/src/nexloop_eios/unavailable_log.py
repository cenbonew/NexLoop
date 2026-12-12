"""What an HTTP entry point answers, and logs, for an exception nobody named: 409 for a known intent race, 503 for an outage, 500 for a defect.

Dependency failures and intentional SQL or Python fail-closed refusals keep the entry point's 503 response.
Unhandled programming and SQL defects return 500 internal_error. See docs/implementation/python-static-checks.md §4.1.

The log line records what can be said without a value of the request or of the database: the exception's type, the type of the
exception it was raised from (the identity services raise IdentityUnavailable `from None`, which still keeps the original as
__context__), the code line that raised that original, and its SQLSTATE when it has one. Never a message.
"""

import logging
import traceback
from pathlib import Path

import httpx
import psycopg

from eios.authz.resources import ResourceUnavailableError
from eios.runtime.artifacts import ArtifactUnavailableError
from nexloop_eios.run_outcome_taxonomy import CODE_CLASSES

_CHAIN = 8
_OUTAGE_SUFFIXES = ('Unavailable', 'Closed', 'Busy')
_OUTAGE_TYPES = (psycopg.OperationalError, psycopg.InterfaceError, httpx.TransportError, OSError)
# Registered dispatch refusals, other explicit business refusals, RAISE EXCEPTION, read-only/idle transactions.
_OUTAGE_SQLSTATES = frozenset(CODE_CLASSES) | {
    'EID03',
    'EID04',
    'NXI01',
    'NXK01',
    'NX409',
    'NX410',
    'NX429',
    'P0001',
    '42501',
    '25006',
    '25P03',
}


class DependencyUnavailable(RuntimeError):
    """Raised by an entry point when a dependency it needs is not there (e.g. no store configured): an outage, answered 503."""


def _chain(failure):
    found = [failure]
    for _ in range(_CHAIN):
        earlier = found[-1].__cause__ or found[-1].__context__
        if earlier is None:
            break
        found.append(earlier)
    return found


def is_outage(failure):
    """True for a dependency outage or a fail-closed refusal (answer 503, retryable); False for a defect (answer 500)."""
    chain = _chain(failure)
    for item in chain:
        if isinstance(item, _OUTAGE_TYPES):
            return True
        if isinstance(item, psycopg.Error) and item.sqlstate in _OUTAGE_SQLSTATES:
            return True
    root = chain[-1]
    if isinstance(root, (ValueError, KeyError, TypeError, AttributeError)) and any(
        cls.__name__.endswith('Unavailable') for item in chain[:-1] for cls in type(item).__mro__
    ):
        return True
    return isinstance(root, (ArtifactUnavailableError, ResourceUnavailableError)) or any(cls.__name__.endswith(_OUTAGE_SUFFIXES) for cls in type(root).__mro__)


def describe(failure):
    """{'reason', 'cause', 'at', 'sqlstate'} of an exception: types, the raising line of the original, SQLSTATE; no message."""
    root = _chain(failure)[-1]
    frames = traceback.extract_tb(root.__traceback__)
    at = f'{Path(frames[-1].filename).name}:{frames[-1].lineno}' if frames else None
    sqlstate = getattr(root, 'sqlstate', None)
    return {'reason': type(failure).__name__, 'cause': type(root).__name__, 'at': at, 'sqlstate': sqlstate if type(sqlstate) is str else None}


def log_unavailable(logger, what, failure, **fields):
    """Warn `<what> unavailable {...}` on the named logger. `fields` are the caller's own fixed labels (a route, a method), never a
    value of the request. For a failure that is logged and not answered (the request goes on)."""
    logging.getLogger(logger).warning(f'{what} unavailable %s', {**describe(failure), **fields})


def log_failure(logger, what, failure, *, intent_constraints=(), intent_wrapper=None, **fields):
    """Log an unanswered exception and return the status to answer: 409 for an identified intent collision, 503 (warning `<what> unavailable {...}`) for an outage, 500
    (error `<what> failed {...}`) for a defect. `fields` as for log_unavailable."""
    if is_outage(failure):
        log_unavailable(logger, what, failure, **fields)
        return 503
    # Inspect only the escaping error or a port's explicit one-layer translation.
    # Never infer a collision from an arbitrary earlier error during cleanup.
    error = failure
    if type(failure) is intent_wrapper and failure.__suppress_context__:
        error = failure.__cause__ or failure.__context__
    if intent_constraints and isinstance(error, psycopg.Error) and error.sqlstate in ('23505', '23P01') and error.diag.constraint_name in intent_constraints:
        logging.getLogger(logger).info(f'{what} conflict %s', {**describe(failure), **fields})
        return 409
    logging.getLogger(logger).error(f'{what} failed %s', {**describe(failure), **fields})
    return 500
