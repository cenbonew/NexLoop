"""Bounded fail-closed assembly; no Memory fallback or administrative DSN."""
from contextlib import contextmanager
from psycopg_pool import ConnectionPool
from eios.adapters.postgres.database import create_pool, StorageUnavailable
from eios.persistence.settings import StorageSettings
from nexloop_eios.bootstrap import verify

APPLICATION_ROLES = frozenset({
    'nexloop_api', 'nexloop_domain_worker', 'nexloop_action_worker', 'nexloop_scheduler',
    # NX-041 S6c (D3): the simulation process group's own roles (0268; no real grant, no real password).
    'nexloop_sim_worker', 'nexloop_sim_guard', 'nexloop_sim_api',
})
# The application roles each runtime process may connect as, per world group (NX-041 S6c).
RUNTIME_WORKER_ROLES = {'real': frozenset({'nexloop_domain_worker', 'nexloop_scheduler'}), 'simulation': frozenset({'nexloop_sim_worker'})}
RUNTIME_GUARD_ROLES = {'real': frozenset({'nexloop_domain_worker', 'nexloop_scheduler'}), 'simulation': frozenset({'nexloop_sim_guard'})}


def database_now(pool):
    """The database clock for an Action claim's requested_at/lease (stage 10-30): the claim SQL and the governor's evaluated_at
    read clock_timestamp(), so a container clock a few ms ahead or behind must not refuse a claim it just wrote."""
    from datetime import UTC
    with pool.connection() as c:
        verify_application_role(c)
        return c.execute('select clock_timestamp()').fetchone()[0].astimezone(UTC)


def connection_now(db):
    """database_now on a connection the caller already holds (no second connection from the pool, L6 S53)."""
    from datetime import UTC
    return db.execute('select clock_timestamp()').fetchone()[0].astimezone(UTC)


def verify_application_role(connection):
    """Reject SET ROLE disguises and inherited paths to elevated authority.

    NX-049 4a: on a backend request's own connection the check runs once per request.
    """
    from nexloop_eios.request_connection import remember_role, verified_role
    cached = verified_role(connection)
    if cached is not None:
        return cached
    role = connection.execute('''
        select current_user, session_user, rolsuper, rolbypassrls, rolcreaterole,
               rolcreatedb, rolreplication,
               exists (
                   select 1 from pg_roles elevated
                   where elevated.rolname <> current_user
                     and (elevated.rolsuper or elevated.rolbypassrls
                          or elevated.rolcreaterole or elevated.rolcreatedb
                          or elevated.rolreplication or elevated.rolname = 'nexloop_owner')
                     and pg_has_role(session_user, elevated.oid, 'MEMBER')
               )
        from pg_roles where rolname=current_user
    ''').fetchone()
    if (not role or role[0] not in APPLICATION_ROLES or role[0] != role[1]
            or any(role[2:])):
        raise StorageUnavailable('application database role is not restricted')
    remember_role(connection, role[0])
    return role[0]


@contextmanager
def open_core(database_url: str, pool_max_size: int = 4):
    # pool_max_size is explicit (NX-049): LifecycleLock admits pool_max_size // 2 requests.
    settings = StorageSettings(database_url=database_url, pool_max_size=pool_max_size)
    from nexloop_eios.effect_profile import enabled
    profile = enabled()
    pool: ConnectionPool = create_pool(settings, open_pool=not profile)
    try:
        if profile:
            from nexloop_eios.effect_profile import ProfileConnection
            pool.connection_class = ProfileConnection
            try:
                pool.open(wait=True, timeout=settings.connect_timeout_seconds)
            except Exception:
                raise StorageUnavailable("PostgreSQL storage is unavailable") from None
        pool.wait(timeout=10)
        with pool.connection() as connection:
            verify_application_role(connection)
            verify(connection)
        yield pool
    finally:
        pool.close()
