"""Keeper-private, append-only task delegation. No HTTP issuance or revocation."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import time
import uuid
from typing import NamedTuple


class TaskScope(NamedTuple):
    tenant: str
    world: str
    executor: str
    generation: str
    profile: str


class DeliveryTasks:
    def __init__(self, root, *, tenant, executor, generation, profile, root_identity):
        if not all(isinstance(x, str) and x for x in (tenant, executor, generation, profile)):
            raise ValueError('invalid delivery scope')
        self.scope = TaskScope(tenant, 'real', executor, generation, profile)
        self.root = root
        self.root_identity = root_identity

    @contextmanager
    def _locked(self):
        fd = os.open(self.root, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
        try:
            info = os.fstat(fd)
            if (info.st_uid != os.geteuid() or info.st_mode & 0o077
                    or f'{info.st_dev}:{info.st_ino}' != self.root_identity):
                raise PermissionError()
            # Separate opens also serialize threads. Contention fails closed.
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield fd
        finally:
            os.close(fd)

    def check_store(self):
        """Check the pinned keeper directory before acquiring a database lease."""
        with self._locked():
            pass

    @staticmethod
    def _mark(fd, name, data=b''):
        child = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(child, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(fd)

    def issue(self, ledger, job, *, expires):
        """Trusted dispatcher only. The frozen payload comes from current PG admission."""
        session = ledger._session
        identity = session.authentication
        if ((identity.tenant_id, session.world, identity.subject_principal_id) != (self.scope.tenant, self.scope.world, self.scope.executor)
                or type(expires) is not int or expires <= time.time()):
            raise PermissionError()
        if job['stage'] == 'fresh':
            authorize = ledger.prepare_effect_dispatch
        elif job['stage'] == 'reconcile':
            authorize = ledger.authorize_effect_query
        else:
            raise PermissionError()
        admitted = authorize(intent_id=job['intent_id'], fence=job['fence'], provider_profile_digest=self.scope.profile)
        token = self._register(job['intent_id'], admitted['provider_payload_digest'], expires=expires,
                               send=job['stage'] == 'fresh')
        return token, admitted

    def _register(self, intent, digest, *, expires, send=True):
        if (str(uuid.UUID(intent)) != intent or not re.fullmatch('[a-f0-9]{64}', digest)
                or type(expires) is not int or expires <= time.time() or type(send) is not bool):
            raise ValueError('invalid delivery task')
        token = secrets.token_urlsafe(32)
        record = [self.scope, intent, digest, expires, send, hashlib.sha256(token.encode()).hexdigest()]
        with self._locked() as fd:
            self._mark(fd, intent + '.task', json.dumps(record).encode())
        return token

    def revoke(self, intent):
        if str(uuid.UUID(intent)) != intent:
            raise ValueError('invalid intent')
        with self._locked() as fd:
            self._mark(fd, intent + '.revoked')

    @contextmanager
    def authorize(self, bearer, intent, *, digest=None):
        if str(uuid.UUID(intent)) != intent or not re.fullmatch('[A-Za-z0-9_-]{43}', bearer):
            raise PermissionError()
        with self._locked() as fd:
            child = os.open(intent + '.task', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
            with os.fdopen(child, 'rb') as stream:
                info = os.fstat(child)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077
                        or info.st_nlink != 1 or info.st_size > 4096):
                    raise PermissionError()
                scope, target, body, expires, send, key = json.loads(stream.read(4097))
            try:
                os.stat(intent + '.revoked', dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise PermissionError()
            if (scope != list(self.scope) or target != intent or type(expires) is not int
                    or not secrets.compare_digest(key, hashlib.sha256(bearer.encode()).hexdigest())):
                raise PermissionError()
            def fresh():
                if time.time() >= expires:
                    raise PermissionError()
            fresh()
            if digest is not None:
                if send is not True or body != digest:
                    raise PermissionError()
                self._mark(fd, intent + '.sent')
            elif send:
                os.stat(intent + '.sent', dir_fd=fd, follow_symlinks=False)
            yield fresh
