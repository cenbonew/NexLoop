from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import pytest
import psycopg
from psycopg.types.json import Jsonb
from eios.identity.ports import TrustedIdentityOperator,RecordLocalAccountFailureCommand
from eios.identity.errors import IdentityUnavailable
from nexloop_eios.browser_identity import open_browser_identity,PostgresBrowserLocalAccountRepository
from test_browser_identity_reads import identity
from support.tenants import TENANT_A, TENANT_B

OP=TrustedIdentityOperator(operator_principal_id='nexloop_identity',request_id='synthetic-password-request',trace_id='synthetic-password-trace')

@pytest.fixture
def accounts(identity):
    dsn,subject,membership,account,password=identity
    with open_browser_identity(dsn) as pool:
        yield PostgresBrowserLocalAccountRepository(pool,tenant_id=TENANT_A,application_id='synthetic-browser-app'),dsn,account


SOURCE_A,SOURCE_B=bytes([1])*32,bytes([2])*32


def fail(repo,account,source=None):
    return repo.record_authentication_failure(RecordLocalAccountFailureCommand(tenant_id=account.tenant_id,local_account_id=account.local_account_id,failed_at=repo.current_time()),operator=OP,source_digest=source)


def source_row(admin,source):
    return admin.execute('select failed_attempts,lockout_level,locked_until-updated_at from control.nexloop_browser_account_source_lockouts where source_digest=%s',(source,)).fetchone()


def events(admin):
    return admin.execute('select count(*) from control.nexloop_browser_login_events').fetchone()[0]


def test_five_failures_lock_only_that_source_never_the_account(accounts,admin):
    # 0469 (review 2026-12-06): before, the fifth failure from any source locked the account itself for everyone.
    repo,dsn,account=accounts
    for expected in range(1,6):
        changed=fail(repo,account,SOURCE_A)
        assert changed.failed_attempts==expected%5 and changed.lockout_level==0 and changed.locked_until is None and changed.revision==account.revision+expected
    assert source_row(admin,SOURCE_A)==(0,1,timedelta(minutes=15))
    assert repo.source_lockout(SOURCE_A,operator=OP).locked(account) is True
    assert repo.source_lockout(SOURCE_B,operator=OP).locked(account) is False
    assert repo.source_lockout(None,operator=OP).locked(account) is False
    # A failure from the locked source (a race with the pre-check) is receipted but counts nowhere.
    again=fail(repo,account,SOURCE_A)
    assert again.revision==account.revision+6 and source_row(admin,SOURCE_A)==(0,1,timedelta(minutes=15))
    assert admin.execute('select failures from control.nexloop_browser_account_failure_windows').fetchone()==(5,)
    # Another source keeps its own count; the account stays usable.
    assert fail(repo,account,SOURCE_B).locked_until is None and source_row(admin,SOURCE_B)[:2]==(1,0)
    with open_browser_identity(dsn) as pool:
        reopened=PostgresBrowserLocalAccountRepository(pool,tenant_id=TENANT_A,application_id='synthetic-browser-app')
        assert reopened.source_lockout(SOURCE_A,operator=OP).locked(account) is True
    assert events(admin)==7


def test_no_known_source_is_its_own_bucket(accounts,admin):
    repo,dsn,account=accounts
    for _ in range(5):fail(repo,account)
    assert source_row(admin,b'')==(0,1,timedelta(minutes=15))
    assert repo.source_lockout(None,operator=OP).locked(account) is True and repo.source_lockout(SOURCE_A,operator=OP).locked(account) is False
    assert repo.get_local_account(account.tenant_id,account.local_account_id).locked_until is None


def test_concurrent_failures_lock_the_source_once_and_preserve_latest_revision(accounts,admin):
    repo,dsn,account=accounts
    with ThreadPoolExecutor(max_workers=8) as executor:results=list(executor.map(lambda _:fail(repo,account,SOURCE_A),range(12)))
    current=repo.get_local_account(account.tenant_id,account.local_account_id)
    assert current.revision==account.revision+12 and current.lockout_level==0 and current.locked_until is None
    assert source_row(admin,SOURCE_A)==(0,1,timedelta(minutes=15))
    assert admin.execute('select failures from control.nexloop_browser_account_failure_windows').fetchone()==(5,)
    assert events(admin)==12 and all(r.revision<=current.revision for r in results)


def test_failures_spread_over_many_sources_meet_the_account_ceiling(accounts,admin):
    repo,dsn,account=accounts
    sources=[bytes([n+10])*32 for n in range(10)]
    for n in range(49):
        assert fail(repo,account,sources[n//5]).locked_until is None
    locked=fail(repo,account,sources[9])
    assert locked.lockout_level==1 and locked.failed_attempts==0 and locked.locked_until-locked.updated_at==timedelta(minutes=15)
    assert admin.execute('select count(*) from control.nexloop_browser_account_failure_windows').fetchone()==(0,)
    # The account itself is locked: unchanged, no event, from any source (and every existing locked_until check refuses it).
    assert fail(repo,account,bytes([99])*32)==locked and fail(repo,account)==locked
    assert events(admin)==50


def test_the_ceiling_window_restarts_after_fifteen_minutes(accounts,admin):
    repo,dsn,account=accounts
    for n in range(4):fail(repo,account,bytes([n+20])*32)
    admin.execute("update control.nexloop_browser_account_failure_windows set window_started=window_started-interval '15 minutes'")
    fail(repo,account,SOURCE_A)
    assert admin.execute('select failures,window_started>clock_timestamp()-interval \'1 minute\' from control.nexloop_browser_account_failure_windows').fetchone()==(1,True)


def test_a_password_reset_epoch_releases_the_source_lock_and_clear_removes_only_that_source(accounts,admin):
    repo,dsn,account=accounts
    for _ in range(5):fail(repo,account,SOURCE_A)
    fail(repo,account,SOURCE_B)
    repo.source_lockout(SOURCE_B,operator=OP).clear(account)
    assert source_row(admin,SOURCE_B) is None and source_row(admin,SOURCE_A)[1]==1
    admin.execute("update control.nexloop_browser_accounts set payload=jsonb_set(payload,'{session_epoch}',to_jsonb((payload->>'session_epoch')::int+1))")
    assert repo.source_lockout(SOURCE_A,operator=OP).locked(account) is False
    fail(repo,account,SOURCE_A)  # the stale row restarts at the new epoch
    assert source_row(admin,SOURCE_A)[:2]==(1,0)


def test_future_time_wrong_tenant_operator_and_app_revoke_fail_without_writes(accounts,admin):
    repo,dsn,account=accounts
    cmd=RecordLocalAccountFailureCommand(tenant_id=account.tenant_id,local_account_id=account.local_account_id,failed_at=repo.current_time()+timedelta(days=1))
    with pytest.raises(IdentityUnavailable):repo.record_authentication_failure(cmd,operator=OP)
    cmd=cmd.model_copy(update={'failed_at':repo.current_time(),'tenant_id':TENANT_B})
    with pytest.raises(IdentityUnavailable):repo.record_authentication_failure(cmd,operator=OP)
    with pytest.raises(IdentityUnavailable):repo.record_authentication_failure(cmd.model_copy(update={'tenant_id':account.tenant_id}),operator=OP.model_copy(update={'operator_principal_id':'fake'}))
    admin.execute('update control.nexloop_browser_applications set active=false')
    with pytest.raises(IdentityUnavailable):fail(repo,account)
    with pytest.raises(IdentityUnavailable):fail(repo,account,b'short')
    assert admin.execute('select count(*) from control.nexloop_browser_login_events').fetchone()[0]==0
    assert admin.execute('select count(*) from control.nexloop_browser_account_source_lockouts').fetchone()[0]==0
    assert admin.execute('select (payload->>\'revision\')::int from control.nexloop_browser_accounts').fetchone()[0]==1


def test_role_cannot_directly_edit_credential_or_audit(accounts):
    repo,dsn,account=accounts
    with repo.pool.connection() as c:
        for statement in ['update control.nexloop_browser_accounts set password_hash=null','select * from control.nexloop_browser_login_events',
                          'select * from control.nexloop_browser_account_source_lockouts','delete from control.nexloop_browser_account_source_lockouts',
                          'select * from control.nexloop_browser_account_failure_windows']:
            with pytest.raises(psycopg.errors.InsufficientPrivilege),c.transaction():c.execute(statement)
        # The account-wide 7-argument recorder is gone (0469): no caller can bypass the source dimension.
        with pytest.raises(psycopg.errors.UndefinedFunction),c.transaction():
            c.execute("select control.nexloop_record_browser_account_failure('t','a','nexloop_identity','x',now(),'r','t')")


def test_expired_source_lockout_escalates_30_60_and_caps(accounts,admin):
    repo,dsn,account=accounts
    for prior_level,minutes in [(1,30),(2,60),(3,60)]:
        # Explicit fixture with an already-expired source lock; no clock modification and no claim of waiting 15/30/60 minutes.
        admin.execute("""insert into control.nexloop_browser_account_source_lockouts
            select tenant_id,local_account_id,%s,(payload->>'session_epoch')::bigint,0,%s,clock_timestamp()-interval '1 minute',clock_timestamp()-interval '2 minutes'
            from control.nexloop_browser_accounts on conflict(tenant_id,local_account_id,source_digest) do update set lockout_level=excluded.lockout_level,
            failed_attempts=0,locked_until=excluded.locked_until,updated_at=excluded.updated_at""",(SOURCE_A,prior_level))
        assert repo.source_lockout(SOURCE_A,operator=OP).locked(account) is False
        for _ in range(5):fail(repo,account,SOURCE_A)
        assert source_row(admin,SOURCE_A)==(0,min(prior_level+1,3),timedelta(minutes=minutes))
        assert repo.get_local_account(account.tenant_id,account.local_account_id).locked_until is None


def test_expired_account_ceiling_lock_escalates_30_60_and_caps(accounts,admin):
    repo,dsn,account=accounts
    for prior_level,minutes in [(1,30),(2,60),(3,60)]:
        now=repo.current_time()
        # Explicit canonical auth fixture with an already-expired lock; no clock
        # modification and no claim of waiting 15/30/60 minutes in this test.
        expired=account.model_copy(update={'created_at':now-timedelta(hours=2),'updated_at':now-timedelta(minutes=2),
            'locked_until':now-timedelta(minutes=1),'lockout_level':prior_level,'failed_attempts':0})
        payload=expired.model_dump(mode='json');payload.pop('password_hash');payload.pop('password_history')
        admin.execute('update control.nexloop_browser_accounts set payload=%s',(Jsonb(payload),))
        admin.execute("delete from control.nexloop_browser_account_source_lockouts")
        for n in range(50):locked=fail(repo,account,bytes([n//5+30])*32)
        assert locked.lockout_level==min(prior_level+1,3) and locked.locked_until-locked.updated_at==timedelta(minutes=minutes)
