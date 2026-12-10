"""Canonical browser identity reads through a dedicated restricted operator pool."""
from contextlib import contextmanager
import json
from datetime import datetime
from eios.identity.errors import IdentityUnavailable
from eios.identity.models import Subject,TenantMembership,LocalAccount,EncodedPasswordHash
from eios.adapters.postgres.database import create_pool
from eios.persistence.settings import StorageSettings
from nexloop_eios.bootstrap import verify


def verify_identity_role(c):
    row=c.execute('''select current_user,session_user,rolsuper,rolbypassrls,rolcreatedb,rolcreaterole,rolreplication,
        exists(select 1 from pg_roles elevated where elevated.rolname<>current_user
         and (elevated.rolsuper or elevated.rolbypassrls or elevated.rolcreatedb or elevated.rolcreaterole or elevated.rolreplication or elevated.rolname='nexloop_owner')
         and pg_has_role(session_user,elevated.oid,'MEMBER')) from pg_roles where rolname=current_user''').fetchone()
    if not row or row[:2]!=('nexloop_identity','nexloop_identity') or any(row[2:]):raise IdentityUnavailable('identity service is unavailable')


@contextmanager
def open_browser_identity(database_url,*,pool_max=4):
    """pool_max: the API's browser identity pool, declared as 'api-browser-identity' in the connection budget (one per API process,
    shared by the customer and workbench realms)."""
    if type(pool_max) is not int or not 1<=pool_max<=8:raise ValueError('identity pool size 1..8')
    pool=create_pool(StorageSettings(database_url=database_url,pool_min_size=1,pool_max_size=pool_max),open_pool=True)
    try:
        pool.wait(timeout=10)
        with pool.connection() as c,c.transaction():
            c.execute('set transaction read only');verify_identity_role(c);verify(c)
        yield pool
    finally:pool.close()


class PostgresBrowserIdentityReader:
    def __init__(self,pool,*,tenant_id,application_id):
        if any(type(value) is not str or not 0<len(value)<=320 or value!=value.strip() for value in (tenant_id,application_id)):raise ValueError('trusted realm binding required')
        self.pool=pool;self.tenant_id=tenant_id;self.application_id=application_id

    def _read(self,kind,key,model):
        try:
            if type(key) is not str or not 0<len(key)<=320:raise ValueError()
            with self.pool.connection() as c,c.transaction():
                c.execute('set transaction read only');verify_identity_role(c)
                value=c.execute('select control.nexloop_read_browser_identity(%s,%s,%s,%s,%s)',
                    (self.tenant_id,self.application_id,'nexloop_identity',kind,key)).fetchone()[0]
                if value is None:return None
                if model is LocalAccount:return decode_local_account(value)
                return model.model_validate_json(json.dumps(value))
        except Exception:raise IdentityUnavailable('identity service is unavailable') from None

    def get_subject(self,subject_id):return self._read('subject',subject_id,Subject)
    def get_membership(self,tenant_id,principal_id):
        if tenant_id!=self.tenant_id:raise IdentityUnavailable('identity service is unavailable')
        return self._read('membership',principal_id,TenantMembership)
    def get_local_account(self,tenant_id,account_id):
        if tenant_id!=self.tenant_id:raise IdentityUnavailable('identity service is unavailable')
        return self._read('account',account_id,LocalAccount)
    def find_by_username(self,tenant_id,username):
        if tenant_id!=self.tenant_id:raise IdentityUnavailable('identity service is unavailable')
        return self._read('account_by_username',username,LocalAccount)


def decode_local_account(value):
    value=dict(value)
    value['password_hash']=None if value['password_hash'] is None else EncodedPasswordHash(value['password_hash'])
    value['password_history']=tuple(EncodedPasswordHash(v) for v in value['password_history'])
    for name in ('created_at','updated_at','locked_until'):
        value[name]=None if value[name] is None else datetime.fromisoformat(value[name])
    return LocalAccount.model_validate(value)


class PostgresBrowserLocalAccountRepository(PostgresBrowserIdentityReader):
    requires_source_lockout = True

    def current_time(self):
        try:
            with self.pool.connection() as c,c.transaction():
                c.execute('set transaction read only');verify_identity_role(c)
                return c.execute('select clock_timestamp()').fetchone()[0]
        except Exception:raise IdentityUnavailable('identity service is unavailable') from None

    def record_authentication_failure(self,command,*,operator,source_digest=None):
        """source_digest: the 32-byte HMAC digest of the request source, or None when no source is known (its own bucket)."""
        from eios.identity.ports import RecordLocalAccountFailureCommand,TrustedIdentityOperator
        try:
            source=_source_bytes(source_digest)
            if type(command) is not RecordLocalAccountFailureCommand or type(operator) is not TrustedIdentityOperator:raise ValueError()
            command=RecordLocalAccountFailureCommand.model_validate(command)
            operator=TrustedIdentityOperator.model_validate(operator)
            if command.tenant_id!=self.tenant_id or operator.operator_principal_id!='nexloop_identity':raise ValueError()
            with self.pool.connection() as c,c.transaction():
                verify_identity_role(c)
                value=c.execute('select control.nexloop_record_browser_account_failure(%s,%s,%s,%s,%s,%s,%s,%s)',
                    (self.tenant_id,self.application_id,operator.operator_principal_id,command.local_account_id,source,command.failed_at,operator.request_id,operator.trace_id)).fetchone()[0]
                result=decode_local_account(value)
            return result
        except Exception:raise IdentityUnavailable('identity service is unavailable') from None


    def source_lockout(self,source_digest,*,operator):
        """The per-request account+source lockout port for LocalAccountService."""
        return PostgresBrowserAccountSourceLockout(self,source_digest,operator=operator)

    def record_membership_refusal(self, account, reason, *, operator):
        from eios.identity.ports import TrustedIdentityOperator

        try:
            operator = TrustedIdentityOperator.model_validate(operator)
            if account.tenant_id != self.tenant_id:
                raise ValueError()
            with self.pool.connection() as c, c.transaction():
                verify_identity_role(c)
                c.execute('select control.nexloop_record_membership_refusal(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                          (self.tenant_id, self.application_id, operator.operator_principal_id, account.subject_id,
                           account.local_account_id, account.revision, reason, operator.request_id, operator.trace_id))
        except Exception:
            raise IdentityUnavailable('identity service is unavailable') from None

    def verify_failure_result(self,before,after,failed_at,operator):
        from eios.identity.ports import TrustedIdentityOperator
        from psycopg.types.json import Jsonb
        try:
            if type(before) is not LocalAccount or type(after) is not LocalAccount or type(operator) is not TrustedIdentityOperator:raise ValueError()
            before=LocalAccount.model_validate(before);after=LocalAccount.model_validate(after)
            operator=TrustedIdentityOperator.model_validate(operator)
            if before.tenant_id!=self.tenant_id or after.tenant_id!=self.tenant_id or operator.operator_principal_id!='nexloop_identity':raise ValueError()
            for name in ('local_account_id','subject_id','username','verified_email','password_hash','password_history','status','session_epoch','must_change_password','created_at'):
                if getattr(before,name)!=getattr(after,name):return False
            if after.revision<before.revision:return False
            snapshot=after.model_dump(mode='json',exclude={'password_hash','password_history'})
            with self.pool.connection() as c,c.transaction():
                verify_identity_role(c)
                return c.execute('select control.nexloop_verify_browser_account_failure(%s,%s,%s,%s,%s,%s,%s)',
                    (self.tenant_id,self.application_id,operator.operator_principal_id,operator.request_id,operator.trace_id,failed_at,Jsonb(snapshot))).fetchone()[0] is True
        except Exception:raise IdentityUnavailable('identity service is unavailable') from None

    def save_local_account(self,command,*,operator):
        from eios.identity.ports import SaveLocalAccountCommand,TrustedIdentityOperator
        from psycopg.types.json import Jsonb
        try:
            if type(command) is not SaveLocalAccountCommand or type(operator) is not TrustedIdentityOperator:raise ValueError()
            command=SaveLocalAccountCommand.model_validate(command)
            operator=TrustedIdentityOperator.model_validate(operator)
            account=LocalAccount.model_validate(command.local_account)
            if account.tenant_id!=self.tenant_id or operator.operator_principal_id!='nexloop_identity' or command.expected_revision is None or account.password_hash is None:raise ValueError()
            body=account.model_dump(mode='json',exclude={'password_hash','password_history'})
            with self.pool.connection() as c,c.transaction():
                verify_identity_role(c)
                value=c.execute('select control.nexloop_save_browser_account_password(%s,%s,%s,%s,%s,%s,%s,%s,%s)',
                    (self.tenant_id,self.application_id,operator.operator_principal_id,command.expected_revision,Jsonb(body),account.password_hash.get_secret_value(),[v.get_secret_value() for v in account.password_history],operator.request_id,operator.trace_id)).fetchone()[0]
                result=decode_local_account(value)
                if result!=account.model_copy(update={'revision':command.expected_revision+1}):raise ValueError()
            return result
        except Exception:raise IdentityUnavailable('identity service is unavailable') from None


def _source_bytes(source_digest):
    if source_digest is None:return None
    if hasattr(source_digest,'get_secret_value'):source_digest=source_digest.get_secret_value()
    if type(source_digest) is not bytes or len(source_digest)!=32:raise ValueError('source digest must be 32 bytes')
    return source_digest


class PostgresBrowserAccountSourceLockout:
    """Failure state of one account from one request source: 5 failures lock only this source for this account; a much
    looser account-wide ceiling (50 in 15 minutes) stays in SQL. The source is the API's HMAC digest, never the address."""

    def __init__(self,repository,source_digest,*,operator):
        from eios.identity.ports import TrustedIdentityOperator
        if not isinstance(repository,PostgresBrowserLocalAccountRepository) or type(operator) is not TrustedIdentityOperator:raise ValueError('trusted repository and operator required')
        self._repository=repository;self._source=_source_bytes(source_digest);self._operator=TrustedIdentityOperator.model_validate(operator)
        if self._operator.operator_principal_id!='nexloop_identity':raise ValueError('trusted repository and operator required')

    def _call(self,function,account,*,read_only):
        repo=self._repository
        try:
            if type(account) is not LocalAccount or account.tenant_id!=repo.tenant_id:raise ValueError()
            with repo.pool.connection() as c,c.transaction():
                if read_only:c.execute('set transaction read only')
                verify_identity_role(c)
                return c.execute(f'select control.{function}(%s,%s,%s,%s,%s)',
                    (repo.tenant_id,repo.application_id,self._operator.operator_principal_id,account.local_account_id,self._source)).fetchone()[0]
        except Exception:raise IdentityUnavailable('identity service is unavailable') from None

    def locked(self,account):
        return self._call('nexloop_browser_account_source_locked',account,read_only=True) is True

    def clear(self,account):
        self._call('nexloop_clear_browser_account_source_lockout',account,read_only=False)

    def record_failure(self,command,*,operator):
        return self._repository.record_authentication_failure(command,operator=operator,source_digest=self._source)
