"""NX-058 slice E1 (docs/design/nx058-member-erasure.md v2.4; ADR-039 R3 §8.1, §8.6, §8.7) on PostgreSQL through the actual app, with the
slice D fixture (three ripe owners, an operator) and approval policies version 4: an owner erases a departed member under another owner's
approval. Covers the erasure itself (account, subject, sessions, invitations, reset codes, the permanent ledger and the deletion ledger),
the subject scope (C1), the refusals (not revoked, already erased), the invite_owner frozen username (C3), the approval view's erased,
the replay after a restore (C2, I-E4), and the channels that must not bring an erased member back (0198, the configurator, erased-
usernames). Synthetic members only."""
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from nexloop_eios import workbench_member_secrets as W
from nexloop_eios.http_api import create_app
from commitment_fixture import TENANT, commitments  # noqa: F401
from effect_execution_fixture import governed_effect_executor, execution_plan  # noqa: F401
from test_browser_http import ORIGIN
from test_browser_identity_reads import identity  # noqa: F401
from test_browser_session_creation import uow  # noqa: F401
from test_owner_member_actions_pg import approved_run, owners, with_policies  # noqa: F401
from test_real_dispatch_switch_pg import switching  # noqa: F401
from test_workbench_actions_http import act
from test_workbench_invitations_pg import accept
from test_workbench_read_pg import workbench_login


def revoke(c, member):
    return approved_run(c, c['owner_member'], c['second'], 'revoke_workbench_owner' if member is not c['operator_member'] else 'revoke_workbench_member',
                        {'target_principal': member['principal_id'], 'reason': 'synthetic departure'})


def erase(c, member, reason='offboarding'):
    return approved_run(c, c['owner_member'], c['second'], 'erase_workbench_member', {'target_principal': member['principal_id'], 'reason': reason})


def account(admin, member):
    return admin.execute('select username,password_hash,password_history,payload from control.nexloop_browser_accounts where subject_id=%s',
                         (member['subject_id'],)).fetchone()


def test_an_erasure_of_a_revoked_owner(owners, admin):
    c = owners
    with_policies(c)
    t = c['third']
    key = W.load_key(c['config'].workbench.identity_token_key_file)
    assert c['call'](t, 'invite_workbench_member', {'username': 'pending-of-third', 'role': 'reviewer', 'expires_in_hours': 24}).status_code == 200
    with TestClient(create_app(c['config']), base_url=ORIGIN) as session:
        assert workbench_login(session, t).status_code == 200
    revoke(c, t)
    original = account(admin, t)[0]
    # A reset code aimed at the departed member (as an issue before the departure would leave it; written here directly).
    admin.execute("""insert into control.nexloop_workbench_reset_codes(tenant_id,request_id,target_principal,target_subject,code_hmac,issued_by_principal,
        issued_by_subject,issued_at,expires_at,state,revoked_reason) values(%s,'old-code',%s,%s,%s,%s,%s,clock_timestamp(),clock_timestamp()+interval '30 minutes','revoked','member_changed')""",
                  (TENANT, t['principal_id'], t['subject_id'], W.digest(key, W.RESET, TENANT, W.new_code()), c['owner_member']['principal_id'], c['owner_member']['subject_id']))
    # Distinct account rows prove that erasing this member leaves the bystander's source state intact.
    digest = b'synthetic-source-for-erasure'.ljust(32, b'!')
    subjects = [t['subject_id'], c['second']['subject_id']]
    for subject in subjects:
        admin.execute("""insert into control.nexloop_browser_account_source_lockouts
            select tenant_id,local_account_id,%s,(payload->>'session_epoch')::bigint,1,0,null,now()
            from control.nexloop_browser_accounts where tenant_id=%s and subject_id=%s""", (digest, TENANT, subject))
    def marked_subjects():
        return {row[0] for row in admin.execute("""select a.subject_id from control.nexloop_browser_account_source_lockouts l
            join control.nexloop_browser_accounts a using (tenant_id, local_account_id)
            where l.tenant_id=%s and l.source_digest=%s""", (TENANT, digest))}
    assert marked_subjects() == set(subjects)
    erased = erase(c, t)
    assert erased.json()['approval'] == 'consumed' and erased.json()['erased'] is True, erased.json()
    assert marked_subjects() == {c['second']['subject_id']}
    username, password, history, payload = account(admin, t)
    assert username.startswith('erased-') and len(username) == 23 and payload['username'] == username and payload['verified_email'] == username + '@erased.invalid'
    assert (password, history, payload['status']) == (None, [], 'disabled')
    assert admin.execute("select payload->>'status' from control.nexloop_browser_subjects where subject_id=%s", (t['subject_id'],)).fetchone() == ('disabled',)
    assert admin.execute("select count(*) from control.nexloop_browser_sessions where payload->>'subject_id'=%s", (t['subject_id'],)).fetchone() == (0,)
    assert admin.execute('select count(*) from control.nexloop_workbench_reset_codes where target_subject=%s', (t['subject_id'],)).fetchone() == (0,)
    assert admin.execute("select issuer_source from control.nexloop_workbench_invitations where username='pending-of-third'").fetchone() == (None,)  # kept, digest cleared
    ledger = admin.execute('select principals,approval_id::text,erased_by_principal,erased_at from control.nexloop_workbench_member_erasures').fetchall()
    assert [row[:3] for row in ledger] == [([t['principal_id']], erased.json()['approval_id'], c['owner_member']['principal_id'])]  # S-E8: one row
    assert admin.execute("select world,subject_ref,request_ref,cutoff from control.nexloop_deletion_ledger where kind='workbench_member'").fetchall() == [
        ('real', t['subject_id'], erased.json()['approval_id'], ledger[0][3])]
    assert admin.execute('select count(*) from control.nexloop_browser_memberships where principal_id=%s', (t['principal_id'],)).fetchone() == (1,)  # kept
    audit = admin.execute("select payload from runtime.audit_events where action='nexloop.workbench_member.erase_member'").fetchone()[0]
    # principals and counts only: no reason, username or digest
    assert set(audit) == {'target_principal', 'approval_id', 'principals', 'sessions', 'invitations', 'reset_codes', 'frozen_bodies'}
    assert audit['approval_id'] == erased.json()['approval_id']
    with TestClient(create_app(c['config']), base_url=ORIGIN) as client:
        assert workbench_login(client, {'username': original, 'password': t['password']}).status_code == 401
    # The approval view: an owner sees the erased member as erased (ADR-039 R3 §8.6).
    view = admin.execute("select runtime.nexloop_approval_view(%s,'real',%s)", (TENANT, c['owner_member']['principal_id'])).fetchone()[0]
    rows = [r for r in view['mine'] if r['approval_id'] == erased.json()['approval_id']]
    assert rows and rows[0]['target_member'] == {'kind': 'erased'}


def test_only_a_subject_with_every_membership_revoked_is_erased_once(owners, admin):
    c = owners
    with_policies(c)
    t = c['third']
    # Not revoked: the request never opens (target statuses {revoked}).
    refused = c['call'](c['owner_member'], 'erase_workbench_member', {'target_principal': t['principal_id'], 'reason': 'offboarding'})
    assert refused.status_code == 409 and admin.execute("select count(*) from control.nexloop_approval_requests where capability='workbench_member.erase_member'").fetchone() == (0,)
    # C1: the subject holds another, active principal - the revoked one opens, the execution refuses (target_not_revoked).
    payload = admin.execute('select payload from control.nexloop_browser_memberships where principal_id=%s', (t['principal_id'],)).fetchone()[0]
    other = t['principal_id'] + '-second'
    admin.execute('insert into control.nexloop_browser_memberships values(%s,%s,%s,%s)', (TENANT, other, t['subject_id'], Jsonb({**payload, 'principal_id': other})))
    revoke(c, t)
    spent = erase(c, t)
    assert spent.json()['status'] == 'execution_refused' and spent.json()['reason'] == 'target_not_revoked', spent.json()
    assert account(admin, t)[3]['status'] == 'active' and admin.execute('select count(*) from control.nexloop_workbench_member_erasures').fetchone() == (0,)
    admin.execute("""update control.nexloop_browser_memberships set payload=payload||'{"status":"revoked"}' where principal_id=%s""", (other,))
    assert erase(c, t, reason='member_request').json()['erased'] is True
    assert admin.execute('select principals from control.nexloop_workbench_member_erasures').fetchone() == (sorted([t['principal_id'], other]),)
    twice = erase(c, t, reason='other')
    assert twice.json()['status'] == 'execution_refused' and twice.json()['reason'] == 'already_erased', twice.json()


def test_an_invite_owner_members_frozen_username_is_rewritten_and_shown_erased(owners, admin):
    c = owners
    with_policies(c)
    with TestClient(create_app(c['config']), base_url=ORIGIN) as client:
        token = approved_run(c, c['owner_member'], c['second'], 'invite_workbench_owner', {'username': 'joined-owner', 'expires_in_hours': 24}).json()['token']
        assert accept(client, {'token': token, 'password': 'a-good-password-1'}).status_code == 200
    invite_approval = admin.execute("select approval_id::text from control.nexloop_approval_requests where capability='workbench_member.invite_owner'").fetchone()[0]
    principal, subject = admin.execute("select m.principal_id,m.subject_id from control.nexloop_browser_accounts a join control.nexloop_browser_memberships m using (subject_id) where a.username='joined-owner'").fetchone()
    joined = {'principal_id': principal, 'subject_id': subject}
    approved_run(c, c['owner_member'], c['second'], 'revoke_workbench_owner', {'target_principal': principal, 'reason': 'synthetic departure'})
    erase(c, joined)
    pseudonym = account(admin, joined)[0]
    assert admin.execute('select body->>%s from control.nexloop_approval_requests where approval_id=%s', ('username', invite_approval)).fetchone() == (pseudonym,)
    assert admin.execute("select count(*) from control.nexloop_workbench_invitations where username='joined-owner'").fetchone() == (0,)
    view = admin.execute("select runtime.nexloop_approval_view(%s,'real',%s)", (TENANT, c['owner_member']['principal_id'])).fetchone()[0]
    assert [r['target_member'] for r in view['mine'] if r['approval_id'] == invite_approval] == [{'kind': 'erased'}]
    # E1 (owner: A): the original username is free again - a namesake may be invited (same_username_exists false).
    waiting = c['call'](c['owner_member'], 'invite_workbench_owner', {'username': 'joined-owner', 'expires_in_hours': 48})  # another body (NX-056 1-hour rule)
    assert waiting.json()['status'] == 'waiting_approval', waiting.json()
    row = [r for r in admin.execute("select runtime.nexloop_approval_view(%s,'real',%s)", (TENANT, c['second']['principal_id'])).fetchone()[0]['to_decide']
           if r['approval_id'] == waiting.json()['approval_id']]
    assert row[0]['target_member'] == {'kind': 'invitee', 'username': 'joined-owner', 'same_username_exists': False}


def replay(admin, restore, *entries):
    admin.execute('select runtime.nexloop_replay_begin(%s,0)', (restore,))
    return admin.execute('select runtime.nexloop_replay_deletions(%s,%s)', (restore, Jsonb(list(entries)))).fetchone()[0]


def test_a_replay_after_a_restore_erases_again_with_the_original_time_and_executor(owners, admin):
    """C2, I-E4; L6 review of E1 (1): the deletion ledger's entry carries its actor, so a directory restored from before the erasure - no
    consumption to look the executor up in - gets the ledger row back with the entry's time and executor. Replaying twice changes nothing."""
    c = owners
    with_policies(c)
    revoke(c, c['third'])
    first = erase(c, c['third'])
    entry = admin.execute("select request_ref,cutoff,actor from control.nexloop_deletion_ledger where kind='workbench_member'").fetchone()
    assert entry[0] == first.json()['approval_id'] and entry[2] == c['owner_member']['principal_id']  # the executor is in the entry
    journal = admin.execute("select entry from control.nexloop_restore_journal where kind='deletion' and entry->>'kind'='workbench_member'").fetchone()[0]
    assert journal['actor'] == c['owner_member']['principal_id']
    admin.execute("""update control.nexloop_browser_memberships set payload=payload||'{"status":"revoked"}' where principal_id=%s""", (c['operator_member']['principal_id'],))
    at = '2026-10-01T08:00:00+00:00'
    unknown = str(uuid.uuid4())  # an approval this database never saw (the backup predates it)
    out = replay(admin, 'synthetic-restore', {'kind': 'workbench_member', 'tenant_id': TENANT, 'world': 'real', 'subject_ref': c['operator_member']['subject_id'],
                                              'request_ref': unknown, 'cutoff': at, 'actor': c['second']['principal_id']},
                 {'kind': 'workbench_member', 'tenant_id': TENANT, 'world': 'real', 'subject_ref': c['third']['subject_id'], 'request_ref': entry[0], 'cutoff': at,
                  'actor': entry[2]})
    assert out['workbench_members'] == 2
    admin.execute("select set_config('eios.tenant_id',%s,false)", (TENANT,))
    assert admin.execute("select erased_at,erased_by_principal,approval_id::text from control.nexloop_workbench_member_erasures where subject_id=%s",
                         (c['operator_member']['subject_id'],)).fetchone() == (__import__('datetime').datetime.fromisoformat(at), c['second']['principal_id'], unknown)
    assert account(admin, c['operator_member'])[0].startswith('erased-') and account(admin, c['operator_member'])[1] is None
    assert admin.execute('select count(*) from control.nexloop_workbench_member_erasures where subject_id=%s', (c['third']['subject_id'],)).fetchone() == (1,)  # idempotent


def test_a_replay_on_a_backup_older_than_the_revocation_revokes_first(owners, admin):
    """L6 review of E1 (2): the restored directory still has the member active and configured; the replay revokes every membership,
    takes the principal out of the configuration and revokes its grants before erasing."""
    from test_workbench_member_changes_pg import granted
    c = owners
    with_policies(c)
    op = c['operator_member']
    assert granted(admin, op['principal_id'])  # active, configured, granted
    out = replay(admin, 'synthetic-restore-2', {'kind': 'workbench_member', 'tenant_id': TENANT, 'world': 'real', 'subject_ref': op['subject_id'],
                                                'request_ref': str(uuid.uuid4()), 'cutoff': '2026-10-02T08:00:00+00:00', 'actor': c['owner_member']['principal_id']})
    assert out['workbench_members'] == 1
    admin.execute("select set_config('eios.tenant_id',%s,false)", (TENANT,))
    assert admin.execute("select payload->>'status' from control.nexloop_browser_memberships where principal_id=%s", (op['principal_id'],)).fetchone() == ('revoked',)
    assert admin.execute('select members ? %s from control.nexloop_workbench_configurations order by manifest_version desc limit 1', (op['principal_id'],)).fetchone() == (False,)
    assert granted(admin, op['principal_id']) == set()
    assert account(admin, op)[0].startswith('erased-') and account(admin, op)[3]['status'] == 'disabled'


def test_the_requesters_own_revoked_principal_and_a_waiting_namesake_request(owners, admin):
    """target_is_requester (another, revoked principal of the requester's subject); S-E7: a waiting invite_owner request carrying the erased
    member's original username - a namesake's, opened before the erasure - is not rewritten."""
    c = owners
    with_policies(c)
    me = c['owner_member']
    payload = admin.execute('select payload from control.nexloop_browser_memberships where principal_id=%s', (me['principal_id'],)).fetchone()[0]
    alias = me['principal_id'] + '-old'
    admin.execute('insert into control.nexloop_browser_memberships values(%s,%s,%s,%s)',
                  (TENANT, alias, me['subject_id'], Jsonb({**payload, 'principal_id': alias, 'status': 'revoked'})))
    mine = erase(c, {'principal_id': alias})
    assert mine.json()['status'] == 'execution_refused' and mine.json()['reason'] == 'target_is_requester', mine.json()
    revoke(c, c['third'])
    original = account(admin, c['third'])[0]
    waiting = admin.execute('select control.nexloop_approval_open(%s,%s,%s,%s,%s,%s)', (
        TENANT, 'real', 'workbench_member.invite_owner', 'eios:action:nexloop.workbench_member.invite_owner:1', c['second']['principal_id'],
        Jsonb({'operation': 'invite_workbench_owner', 'request_id': uuid.uuid4().hex, 'username': original, 'expires_in_hours': 24}))).fetchone()[0]['approval_id']
    erase(c, c['third'])
    assert admin.execute("select body->>'username' from control.nexloop_approval_requests where approval_id=%s", (waiting,)).fetchone() == (original,)


def test_no_channel_brings_an_erased_member_back(owners, admin, pg):
    from nexloop_eios.workbench_roles import WorkbenchRolesRejected, apply_members
    from test_workbench_read_pg import ROLES, members_file
    c = owners
    with_policies(c)
    t = c['third']
    revoke(c, t)
    erase(c, t)
    # The configurator (design §6): a member file naming the erased principal is refused.
    # (the subject is disabled, so the configuration's own active-Human check refuses first; the erased guard backs it up)
    with pytest.raises((WorkbenchRolesRejected, psycopg.Error), match='member_erased|existing active Human'):
        apply_members(ROLES, members_file((c['owner_member'], 'owner'), (c['second'], 'owner'), (t, 'owner'), (c['operator_member'], 'operator')),
                      database_url_file=c['configurator'], named_revocations=[t['principal_id']])  # past X1: the erased guard refuses
    # 0198: the operator reset refuses a disabled account and subject.
    account_id = admin.execute('select local_account_id from control.nexloop_browser_accounts where subject_id=%s', (t['subject_id'],)).fetchone()[0]
    revision = account(admin, t)[3]['revision']
    with psycopg.connect(make_conninfo(pg, user='nexloop_identity')) as identity_db, pytest.raises(psycopg.Error):
        identity_db.execute('select control.nexloop_operator_reset_browser_password(%s,%s,%s,%s,%s,%s,%s,%s,%s,false)', (
            TENANT, c['config'].workbench.application_id, 'nexloop_identity', account_id, revision, '$argon2id$v=19$m=65536,t=3,p=4$synthetic', 'req-' + uuid.uuid4().hex, 'trace', 'synthetic'))
    assert account(admin, t)[1] is None
    # erased- is reserved: no invitation of such a username (the workbench refuses it; the database too).
    with TestClient(create_app(c['config']), base_url=ORIGIN) as client:
        csrf = workbench_login(client, c['owner_member']).json()['csrf_token']
        assert act(client, csrf, 'invite_workbench_member', {'username': 'erased-0123456789abcdef', 'role': 'operator', 'expires_in_hours': 24}).status_code == 422
    with pytest.raises(psycopg.Error, match='username_reserved'):  # nor an account (trusted configuration's initial accounts, 0050/0162)
        admin.execute("""insert into control.nexloop_browser_accounts select tenant_id,'erased-account',subject_id,'erased-0123456789abcdef',null,'{}',
            payload||'{"local_account_id":"erased-account","username":"erased-0123456789abcdef"}' from control.nexloop_browser_accounts where subject_id=%s""", (c['second']['subject_id'],))
    with pytest.raises(psycopg.Error, match='username_reserved'):
        admin.execute("""insert into control.nexloop_workbench_invitations(tenant_id,request_id,username,role,token_hmac,issued_by_principal,issued_by_subject,
            issued_at,expires_at,state) values(%s,'reserved','erased-0123456789abcdef','operator',repeat('a',64),'x','x',clock_timestamp(),clock_timestamp()+interval '1 hour','issued')""", (TENANT,))


def test_the_configuration_guard_refuses_an_erased_subjects_principal(owners, admin):
    """The second line behind the configurator (design §6): any configuration version naming a principal of an erased subject is refused."""
    c = owners
    with_policies(c)
    revoke(c, c['third'])
    erase(c, c['third'])
    with pytest.raises(psycopg.Error, match='member_erased'):
        admin.execute("""insert into control.nexloop_workbench_configurations(tenant_id,manifest_version,roles_version,application_id,roles,members,roles_digest,recorded_by)
            select tenant_id,manifest_version+1,roles_version,application_id,roles,members||jsonb_build_object(%s::text,'operator'),roles_digest,'synthetic-configurator'
            from control.nexloop_workbench_configurations where tenant_id=%s order by manifest_version desc limit 1""", (c['third']['principal_id'], TENANT))


def test_the_real_restore_path_keeps_the_executor(owners, admin):
    """L6 review of E1 (follow-up): through runtime.nexloop_restore_replay (the restore tool's entry: 0154's wrapper, then the inner
    function with 0147's body) the deletion entry keeps its actor. The erasure row and the approval's consumption are gone, as in a database
    restored from before the erasure; the journal entry alone brings the executor back."""
    from test_real_dispatch_switch_pg import owner_sql
    c = owners
    with_policies(c)
    revoke(c, c['third'])
    approval = erase(c, c['third']).json()['approval_id']
    journal = admin.execute("select entry from control.nexloop_restore_journal where kind='deletion' and entry->>'kind'='workbench_member'").fetchone()[0]
    with admin.transaction():  # the restored state: no erasure row, no consumption (replica mode skips the append-only triggers; test only)
        admin.execute('set local session_replication_role=replica')
        admin.execute("select set_config('eios.tenant_id',%s,true)", (TENANT,))
        admin.execute('delete from control.nexloop_workbench_member_erasures')
        admin.execute('delete from control.nexloop_approval_consumptions where approval_id=%s', (approval,))
    # A pre-erasure backup can still have both kinds of login state.
    account_id = admin.execute("select local_account_id from control.nexloop_browser_accounts where tenant_id=%s and subject_id=%s",
                               (TENANT, c['third']['subject_id'])).fetchone()[0]
    admin.execute("""insert into control.nexloop_browser_account_failure_windows values (%s,%s,now(),1)""", (TENANT, account_id))
    admin.execute("""insert into control.nexloop_browser_account_source_lockouts values (%s,%s,%s,1,1,0,null,now())""",
                  (TENANT, account_id, b'restored-login-source'.ljust(32, b'!')))
    started = admin.execute('select clock_timestamp()').fetchone()[0]
    owner_sql(admin, 'select runtime.nexloop_restore_begin(%s,%s,%s,%s,1)', ('erasure-restore', Jsonb({'backup_id': '20261020-010000F'}), started, started))
    base = admin.execute('select journal_from from control.nexloop_restore_state').fetchone()[0]
    owner_sql(admin, 'select runtime.nexloop_restore_replay(%s,%s)', ('erasure-restore', Jsonb([{'seq': base + 1, 'kind': 'deletion', 'entry': journal}])))
    admin.execute("select set_config('eios.tenant_id',%s,false)", (TENANT,))
    assert admin.execute('select erased_by_principal,approval_id::text from control.nexloop_workbench_member_erasures where subject_id=%s', (c['third']['subject_id'],)).fetchone() == (
        c['owner_member']['principal_id'], approval)
    assert admin.execute('select count(*) from control.nexloop_browser_account_failure_windows where tenant_id=%s and local_account_id=%s',
                         (TENANT, account_id)).fetchone() == (0,)
    assert admin.execute('select count(*) from control.nexloop_browser_account_source_lockouts where tenant_id=%s and local_account_id=%s',
                         (TENANT, account_id)).fetchone() == (0,)


def test_no_column_of_the_database_keeps_an_erased_members_username_email_or_password_hash(owners, admin):
    """Design §2.6 (the staff version of tests/test_erasure_whole_database_pg.py): a member who joined by invitation (the username went
    through the governed command path), failed a login, was revoked and erased. Every text column of the whole database is searched for the
    original username (as a whole value or a JSON string), email and password hash: only the failed-login snapshots hold them, until the
    90-day clearing (slice E2), after which nothing does."""
    import re
    from commercial_fixture import publish_registry_actions
    from test_erasure_whole_database_pg import CANNOT_HOLD, COLUMNS, SEARCHED
    c = owners
    with_policies(c)
    publish_registry_actions(admin, ('nexloop.workbench_member.revoke',))
    with TestClient(create_app(c['config']), base_url=ORIGIN) as client:
        csrf = workbench_login(client, c['owner_member']).json()['csrf_token']
        token = act(client, csrf, 'invite_workbench_member', {'username': 'leaving-joiner', 'role': 'operator', 'expires_in_hours': 24}).json()['token']
        assert accept(client, {'token': token, 'password': 'a-good-password-1'}).status_code == 200
        assert workbench_login(client, {'username': 'leaving-joiner', 'password': 'not-the-password-1'}).status_code == 401  # a failed login
    principal, subject, hashed, email = admin.execute("""select m.principal_id,m.subject_id,a.password_hash,a.payload->>'verified_email'
        from control.nexloop_browser_accounts a join control.nexloop_browser_memberships m using (subject_id) where a.username='leaving-joiner'""").fetchone()
    member = {'principal_id': principal, 'subject_id': subject}
    with TestClient(create_app(c['config']), base_url=ORIGIN) as client:
        csrf = workbench_login(client, c['owner_member']).json()['csrf_token']
        assert act(client, csrf, 'revoke_workbench_member', {'target_principal': principal, 'reason': 'synthetic departure'}).status_code == 200
    # Use a readable marker for the source on this synthetic row, so the all-column scan also checks bytea.
    marker = 'source-of-departed-member'.ljust(32, '!')
    assert admin.execute('''update control.nexloop_browser_account_source_lockouts l set source_digest=%s
        from control.nexloop_browser_accounts a where a.tenant_id=%s and a.subject_id=%s and
        l.tenant_id=a.tenant_id and l.local_account_id=a.local_account_id returning l.local_account_id''',
        (marker.encode(), TENANT, subject)).fetchone()
    assert erase(c, member).json()['erased'] is True
    patterns = ['%' + marker + '%', 'leaving-joiner', '%"leaving-joiner"%', '%' + email + '%', '%' + hashed + '%']

    def hits():
        found = {}
        for schema, table, column, kind in admin.execute(COLUMNS).fetchall():
            if not re.match(SEARCHED, kind):
                assert re.match(CANNOT_HOLD, kind), (schema, table, column, kind)
                continue
            text = f"encode(x.\"{column}\",'escape')" if kind == 'bytea' else f'x."{column}"::text'
            n = admin.execute(f'select count(*) from "{schema}"."{table}" x where {text} like any(%s)', (patterns,)).fetchone()[0]
            if n:
                found[(f'{schema}.{table}', column)] = n
        return found
    assert hits() == {('control.nexloop_browser_login_events', 'details'): 1}  # the failed login's snapshot, until the 90-day clearing
    with admin.transaction():  # 90 days later (replica mode moves the append-only ledger's time; test only)
        admin.execute('set local session_replication_role=replica')
        admin.execute("select set_config('eios.tenant_id',%s,true)", (TENANT,))
        admin.execute("update control.nexloop_workbench_member_erasures set erased_at=erased_at-interval '91 days' where subject_id=%s", (subject,))
    assert admin.execute('select control.nexloop_workbench_member_login_clear(%s,100)', (TENANT,)).fetchone()[0] == {'subjects': 1, 'events': 1}
    assert hits() == {}
