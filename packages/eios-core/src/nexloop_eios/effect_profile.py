"""ADR-049 step 0. Request-local numeric diagnostics for the guard's effect path."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging
import math
import os
from time import monotonic_ns

import psycopg
from eios.adapters.postgres.database import _SecretSafeConnection
from eios.authz.errors import AuthorizationUnavailable
from eios.authz.facts import AuthorizationFactDenied

_active = ContextVar('effect_request_profile', default=None)
_log = logging.getLogger(__name__)

CAUSES = {
    'activation proof expired': 'proof_expired',
    'Run source authority changed': 'directory_hash_changed',
    'action authority revision changed': 'fact_digest_changed',
    'activation expired': 'lease_or_run_expired',
    'activation lease denied': 'lease_or_binding_denied',
}


STAGES = ('authenticate', 'validate', 'connect', 'resolve', 'run_lock', 'guard_before', 'intent',
          'guard_after', 'receipt', 'commit', 'record_denial')
EVENTS = {'effect_submit_profile', 'effect_find_profile', 'effect_invalid_profile', 'effect_reuse_counts'}


def enabled():
    return os.environ.get('NEXLOOP_EFFECT_PROFILE') == '1'


def numeric_detail(detail):
    """StructuredFormatter allowlist, including nested names and numeric types."""
    def numbers(mapping, names):
        if not isinstance(mapping, dict):
            return {}
        return {k: v for k, v in mapping.items() if k in names and
                (type(v) is int or type(v) is float and math.isfinite(v)) and v >= 0}

    stages = detail.get('stages')
    if not isinstance(stages, dict):
        return {}
    reuse = detail.get('reuse', {})
    counters = ('reuse_hits', 'reuse_misses', 'fallback_targets', 'short_lifetime_rebuilds', 'reuse_refused_then_rebuilt', 'rebuilt_allowed')
    retained = {
        item: numbers(reuse[item], counters) for item in ('action_definition', 'run_proof') if isinstance(reuse, dict) and item in reuse
    }
    return {**({'reuse':retained} if retained else {}), **numbers(detail, ('completed',)),
            'stages': {s: numbers(stages[s], ('wall_ms', 'sql_count', 'connection_setup_ms')) for s in STAGES if s in stages},
            'guard_after_refusals': numbers(detail.get('guard_after_refusals'), (*CAUSES.values(), 'other'))}


class Profile:
    def __init__(self, initial):
        self.started = self.since = monotonic_ns()
        self.stage = initial
        self.stages = {}
        self.reuse = {}
        self.refusals = dict.fromkeys((*CAUSES.values(), 'other'), 0)
        self.enter(initial)

    def enter(self, name):
        now = monotonic_ns()
        if self.stages:
            self.stages[self.stage]['wall_ms'] += (now - self.since) / 1e6
        self.since, self.stage = now, name
        self.stages.setdefault(name, dict(wall_ms=0, sql_count=0, connection_setup_ms=0))

    def finish(self, operation, completed):
        self.stages[self.stage]['wall_ms'] += (monotonic_ns() - self.since) / 1e6
        _log.warning(f'effect_{operation}_profile %s', json.dumps(dict(
            completed=int(completed), stages=self.stages, guard_after_refusals=self.refusals, **({'reuse': self.reuse} if self.reuse else {})),
            separators=(',', ':')))


def stage(name):
    profile = _active.get()
    if profile is not None:
        profile.enter(name)
    return name


def guard_after_error(error):
    profile = _active.get()
    if profile is None:
        return
    denied = isinstance(error, (AuthorizationUnavailable, AuthorizationFactDenied, PermissionError, ValueError))
    # Proof construction wraps storage errors as AuthorizationUnavailable, including
    # `raise ... from None`. Inspect the driver diagnostic before classifying it.
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        if isinstance(error, psycopg.Error):
            if error.sqlstate == '42501':
                profile.refusals[CAUSES.get(error.diag.message_primary, 'other')] += 1
            return
        error = error.__cause__ or error.__context__
    if denied:
        profile.refusals['other'] += 1


@contextmanager
def request_profile(operation, initial='validate'):
    if _active.get() is not None:
        stage(initial)
        yield
        return
    # Never interpolate an unchecked request value in a log message.
    label = operation if operation in ('submit', 'find') else 'invalid'
    profile = Profile(initial)
    token = _active.set(profile)
    completed = False
    try:
        yield
        completed = True
    finally:
        _active.reset(token)
        try:
            profile.finish(label, completed)
        except Exception:
            # A failed operator log sink must not change the result of a committed intent.
            pass


def _statement(connection):
    profile = _active.get()
    # Only the first borrower can claim a physical connect. Pool workers may
    # also establish idle capacity before this request, which costs it nothing.
    setup = connection.profile_setup
    connection.profile_setup = None
    if profile is not None:
        row = profile.stages[profile.stage]
        row['sql_count'] += 1
        if setup and setup[1] >= profile.started:
            row['connection_setup_ms'] += (setup[1] - max(setup[0], profile.started)) / 1e6


class _ProfileCursor(psycopg.Cursor):
    def execute(self, *args, **kwargs):
        _statement(self.connection)
        return super().execute(*args, **kwargs)


class ProfileConnection(_SecretSafeConnection):
    """Opt-in pool connection, preserving the core's credential-safe connect handling."""
    profile_setup = None

    @classmethod
    def connect(cls, *args, **kwargs):
        start = monotonic_ns()
        connection = super().connect(*args, **kwargs)
        connection.profile_setup = (start, monotonic_ns())
        connection.cursor_factory = _ProfileCursor
        return connection

    def _exec_command(self, *args, **kwargs):
        # psycopg sends transaction control outside Cursor.execute().
        _statement(self)
        return super()._exec_command(*args, **kwargs)
