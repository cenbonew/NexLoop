"""ADR-048: the queue a service uses for a Consumer's Run, as SQL advises it (authz.nexloop_lane_queue_hint).

Advisory only. Registration (authz.nexloop_runtime_activation_command, verb register) re-derives the lane from the Run's bound
rows and refuses a synthetic task whose Run is not deterministic-test, and in enforce mode any other queue than the lane. In
check mode the hint is always 'operations' (the behaviour before ADR-048)."""
import psycopg

from nexloop_eios.assembly import verify_application_role

SYNTHETIC = 'synthetic'
SYNTHETIC_PROFILE = 'deterministic-test'


def _pool_and_session(services):
    backend = getattr(services, '_backend', None)
    if backend is not None and hasattr(backend, '_pool') and hasattr(services, '_session'):
        return backend._pool, services._session
    if hasattr(services, 'pool') and hasattr(services, 'session'):
        return services.pool, services.session
    return None, None


def lane_queue_hint(services, consumer_id):
    """'synthetic', 'operations', or None when the services object reaches no database (test doubles) or the database predates
    the lane (rolling deploy): the caller then keeps its configured queue, which registration still checks."""
    pool, session = _pool_and_session(services)
    if pool is None or session is None or not isinstance(consumer_id, str):
        return None
    try:
        with pool.connection() as db, db.transaction():
            verify_application_role(db)
            return db.execute('select authz.nexloop_lane_queue_hint(%s,%s,%s)',
                              (session.token_digest, session.world, consumer_id)).fetchone()[0]
    except psycopg.errors.UndefinedFunction:
        return None


def lane_choice(services, consumer_id, queue, runtime_profile):
    """(queue, runtime_profile) for a Run: the synthetic lane always runs deterministic-test (ADR-048 §2.3)."""
    if lane_queue_hint(services, consumer_id) == SYNTHETIC:
        return SYNTHETIC, SYNTHETIC_PROFILE
    return queue, runtime_profile
