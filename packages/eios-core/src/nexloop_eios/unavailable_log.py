"""What an HTTP entry point answers, and logs, for an exception nobody named: 503 for an outage, 500 for a defect.

An outage is retryable: a dependency is down or slow (a database connection, a pool or statement timeout, a lock or serialization
conflict, a network or file error), or a fail-closed check refused: SQL raised insufficient_privilege (42501, the SQL layer's fail-closed
signal) or Python raised its own *Unavailable/*Closed/*Busy exception with nothing under it (a store that is not configured, a backend
that is closing, a client peer that cannot be trusted). Both stay 503 as before. Anything else (KeyError, TypeError, a SQL error no
handler maps, e.g. a missing function) is a defect: 500, not retryable, so callers do not retry it and monitoring does not count it as
an outage. `is_outage` decides,
`log_failure` logs and returns the status. The client answer names a fixed code only, never the exception.

The log line records what can be said without a value of the request or of the database: the exception's type, the type of the
exception it was raised from (the identity services raise IdentityUnavailable `from None`, which still keeps the original as
__context__), the code line that raised that original, and its SQLSTATE when it has one. Never a message.
"""

import logging
import traceback
from pathlib import Path

import psycopg

_CHAIN = 8
# A fail-closed exception raised on its own (no exception under it) by these names is an outage, not a defect.
_OUTAGE_SUFFIXES = ('Unavailable', 'Closed', 'Busy')
# Dependency failures anywhere in the chain. psycopg's OperationalError covers SQLSTATE classes 08 (connection), 40 (serialization,
# deadlock), 53 (resources), 55 (lock not available), 57 (statement timeout, shutdown) and 58, and psycopg_pool.PoolTimeout. OSError
# covers TimeoutError, ConnectionError, socket and URL errors, and a missing or unreadable secret file. InsufficientPrivilege (42501) is
# how the SQL functions fail closed (a disabled policy, an unverified identity, a missing grant): a refusal, never a defect here.
_OUTAGE_TYPES = (psycopg.OperationalError, psycopg.InterfaceError, psycopg.errors.InsufficientPrivilege, OSError)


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
    if any(isinstance(item, _OUTAGE_TYPES) for item in chain):
        return True
    return type(chain[-1]).__name__.endswith(_OUTAGE_SUFFIXES)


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
    logging.getLogger(logger).warning('%s unavailable %s', what, {**describe(failure), **fields})


def log_failure(logger, what, failure, **fields):
    """Log an unanswered exception and return the status to answer: 503 (warning `<what> unavailable {...}`) for an outage, 500
    (error `<what> failed {...}`) for a defect. `fields` as for log_unavailable."""
    if is_outage(failure):
        log_unavailable(logger, what, failure, **fields)
        return 503
    logging.getLogger(logger).error('%s failed %s', what, {**describe(failure), **fields})
    return 500
