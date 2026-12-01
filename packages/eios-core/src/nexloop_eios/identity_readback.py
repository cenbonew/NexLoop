"""Deployment registration (DEPLOY-REGISTRATION-DESIGN r2 D5): the fixed, read-only server-side identity readback of a lane.

    python -m nexloop_eios.identity_readback --database-url-file F --credential-file F [--world real]

It runs inside a lane's message-relay container with the files that container already has, authenticates the container's own
service credential through the existing authenticate_service (0004 identity snapshot, no new grant) and prints one JSON object
with the white-listed fields only: {ok, tenant_id, subject_principal_id, world, read_at}. The credential and the DSN never reach
argv (only their file paths), the output or an error message. Exit 0 ok, 1 authentication denied, 2 input error."""
import argparse
import json
import sys
from datetime import UTC, datetime

FIELDS = ('tenant_id', 'subject_principal_id', 'world', 'read_at')


def readback(pool, token, *, world='real', now=None):
    from nexloop_eios.authorization import authenticate_service
    session = authenticate_service(pool, token, world=world)
    binding = session.authentication
    out = {'tenant_id': str(binding.tenant_id), 'subject_principal_id': str(binding.subject_principal_id), 'world': session.world,
           'read_at': (now or datetime.now(UTC)).replace(microsecond=0).isoformat().replace('+00:00', 'Z')}
    if token in json.dumps(out):  # never: the white-listed fields come from the server, not from the credential
        raise RuntimeError('credential in readback output')
    return out


def _default_pool(conninfo):
    from psycopg_pool import ConnectionPool
    return ConnectionPool(conninfo, min_size=0, max_size=1, open=True)


def main(argv=None, *, pool_factory=None, out=sys.stdout):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--database-url-file', required=True)
    parser.add_argument('--credential-file', required=True)
    parser.add_argument('--world', default='real', choices=('real', 'test'))
    args = parser.parse_args(argv)
    from nexloop_eios.private_configuration import read_private_text
    try:
        token = read_private_text(args.credential_file, maximum=16384).strip()
        dsn = read_private_text(args.database_url_file, maximum=16384).strip()
    except Exception:
        print(json.dumps({'ok': False, 'error': 'private file unreadable'}), file=out)
        return 2
    try:
        pool = (pool_factory or _default_pool)(dsn)
    except Exception:
        print(json.dumps({'ok': False, 'error': 'database unavailable'}), file=out)
        return 2
    try:
        result = readback(pool, token, world=args.world)
    except Exception:
        print(json.dumps({'ok': False, 'error': 'service authentication denied'}), file=out)
        return 1
    finally:
        close = getattr(pool, 'close', None)
        if close:
            close()
    print(json.dumps({'ok': True, **result}, sort_keys=True), file=out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
