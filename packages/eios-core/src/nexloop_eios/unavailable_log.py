"""One log line for a request that is answered as unavailable (503) because of an exception nobody named.

The HTTP entry points turn any unexpected exception into a retryable 503. Without a trace a programming error (KeyError,
TypeError) looks exactly like a dependency that is down. `log_unavailable` records what can be said without a value of the request
or of the database: the exception's type, the type of the exception it was raised from (the identity services raise
IdentityUnavailable `from None`, which still keeps the original as __context__), the code line that raised that original, and its
SQLSTATE when it has one. Never a message. The answer to the client is the caller's and does not change.
"""

import logging
import traceback
from pathlib import Path


def describe(failure):
    """{'reason', 'cause', 'at', 'sqlstate'} of an exception: types, the raising line of the original, SQLSTATE; no message."""
    root = failure
    for _ in range(8):
        earlier = root.__cause__ or root.__context__
        if earlier is None:
            break
        root = earlier
    frames = traceback.extract_tb(root.__traceback__)
    at = f'{Path(frames[-1].filename).name}:{frames[-1].lineno}' if frames else None
    sqlstate = getattr(root, 'sqlstate', None)
    return {'reason': type(failure).__name__, 'cause': type(root).__name__, 'at': at, 'sqlstate': sqlstate if type(sqlstate) is str else None}


def log_unavailable(logger, what, failure, **fields):
    """Warn `<what> unavailable {...}` on the named logger. `fields` are the caller's own fixed labels (a route, a method), never a
    value of the request."""
    logging.getLogger(logger).warning('%s unavailable %s', what, {**describe(failure), **fields})
