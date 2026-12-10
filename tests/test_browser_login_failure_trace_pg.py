"""Durable failure evidence for password login through both browser applications."""
import secrets
from datetime import datetime, timedelta

import pytest

from fastapi.testclient import TestClient
from nexloop_eios.http_api import create_app
from test_workbench_read_pg import workbench_login
from test_workbench_member_changes_pg import (
    act, changes, commitments, execution_plan, governed_effect_executor, switching,
)
from support.tenants import TENANT_A
from test_workbench_read_pg import (
    ORIGIN, browser_business, conversations, identity, provision, published_action, uow, workbench,
)


@pytest.mark.parametrize(('role', 'route'), [
    ('customer', '/api/v1/auth/login'),
    ('operator', '/api/v1/workbench/auth/login'),
])
def test_password_login_failure_trace(workbench, admin, role, route):
    provision(workbench)
    human = workbench[role]
    # Admit six attempts for one name/source: five failures and a live-lock check.
    admin.execute(
        "update control.nexloop_browser_rate_policies set maximum_attempts=12, window_seconds=3600 "
        "where tenant_id=%s and action='local_login'", (TENANT_A,),
    )

    def account():
        return admin.execute(
            'select payload from control.nexloop_browser_accounts where tenant_id=%s and username=%s',
            (TENANT_A, human['username']),
        ).fetchone()[0]

    def events():
        return dict(admin.execute(
            'select event_id, jsonb_build_array(subject_id, event_type, outcome, details) '
            'from control.nexloop_browser_login_events where tenant_id=%s', (TENANT_A,),
        ).fetchall())

    wrong = secrets.token_urlsafe(32)
    previous = account()
    assert (previous['failed_attempts'], previous['lockout_level'], previous['locked_until']) == (0, 0, None)
    seen = events()
    with workbench['client']() as client:
        def login(username, password):
            return client.post(route, headers={'Origin': ORIGIN}, json={'username': username, 'password': password})

        assert login('missing-' + secrets.token_hex(8), wrong).status_code == 401
        assert account() == previous and events() == seen

        for attempt in range(1, 6):
            assert login(human['username'], wrong).status_code == 401
            current = account()
            assert current['revision'] == previous['revision'] + 1
            # The failures count per account and source; the fifth locks this source for the account, not the account.
            assert (current['failed_attempts'], current['lockout_level'], current['locked_until']) == (attempt % 5, 0, None)
            if attempt == 5:
                (lock,) = admin.execute('select locked_until-updated_at from control.nexloop_browser_account_source_lockouts '
                                        'where tenant_id=%s and local_account_id=%s', (TENANT_A, current['local_account_id'])).fetchall()
                assert lock == (timedelta(minutes=15),)

            rows = events()
            assert seen.items() <= rows.items()
            (event_id,) = rows.keys() - seen.keys()
            subject, kind, outcome, receipt = rows[event_id]
            assert (subject, kind, outcome) == (human['subject_id'], 'local_authentication', 'failure')
            assert receipt['account_id'] == current['local_account_id']
            assert receipt['account_revision'] == current['revision']
            assert receipt['result_snapshot'] == current
            assert receipt['source_known'] is True
            assert receipt['source_failed_attempts'] == attempt % 5
            assert receipt['source_lockout_level'] == int(attempt == 5)
            assert receipt['source_locked'] is (attempt == 5)
            assert receipt['window_failures'] == attempt
            seen, previous = rows, current

        assert login(human['username'], human['password']).status_code == 401
        assert account() == previous and events() == seen
        refused = login(human['username'], human['password'])
        assert refused.status_code == 429 and int(refused.headers['Retry-After']) > 0
        assert account() == previous and events() == seen


@pytest.mark.parametrize('route', ['/api/v1/auth/login', '/api/v1/workbench/auth/login'])
@pytest.mark.parametrize('state', ['revoked', 'expired', 'multiple'])
def test_membership_refusal(changes, admin, route, state):
    # Both applications can verify this password. Revoke the member through the owner's Action.
    member = changes['operator_member']
    subject = member['subject_id']
    principal = member['principal_id']
    with TestClient(create_app(changes['config']), base_url=ORIGIN) as client:
        if state == 'revoked':
            csrf = workbench_login(client, changes['owner_member']).json()['csrf_token']
            assert act(client, csrf, 'revoke_workbench_member',
                       {'target_principal': principal, 'reason': 'synthetic departure'}).status_code == 200
        elif state == 'expired':
            admin.execute("""update control.nexloop_browser_memberships set payload=payload || jsonb_build_object(
                'valid_from',now()-interval '2 days','valid_until',now()-interval '1 day')
                where tenant_id=%s and principal_id=%s""", (TENANT_A, principal))
        else:
            admin.execute("""insert into control.nexloop_browser_memberships
                select tenant_id,%s,subject_id,payload || jsonb_build_object('principal_id',%s::text)
                from control.nexloop_browser_memberships where tenant_id=%s and principal_id=%s""",
                          (principal + '-second', principal + '-second', TENANT_A, principal))

    def account():
        return admin.execute('select payload from control.nexloop_browser_accounts where tenant_id=%s and subject_id=%s',
                             (TENANT_A, subject)).fetchone()[0]

    def events():
        return dict(admin.execute('select event_id,jsonb_build_array(event_type,outcome,details) from control.nexloop_browser_login_events '
                                  'where tenant_id=%s and subject_id=%s', (TENANT_A, subject)).fetchall())

    def sessions():
        return admin.execute("select session_id from control.nexloop_browser_sessions where tenant_id=%s and payload->>'subject_id'=%s",
                             (TENANT_A, subject)).fetchall()

    def buckets():
        return dict(admin.execute("select action,sum(attempts) from control.nexloop_browser_rate_counters "
                                  "where tenant_id=%s and action in ('local_login:name_source','local_login:name') group by action",
                                  (TENANT_A,)).fetchall())

    with TestClient(create_app(changes['config']), base_url=ORIGIN) as client:
        def login(password):
            return client.post(route, headers={'Origin': ORIGIN}, json={'username': member['username'], 'password': password})

        wrong = login(secrets.token_urlsafe(32))
        assert wrong.status_code == 401
        before, seen, counters, prior_sessions = account(), events(), buckets(), sessions()
        assert before['failed_attempts'] == 1
        refused = login(member['password'])
        assert refused.status_code == 401 and refused.content == wrong.content
        assert 'set-cookie' not in refused.headers and not client.cookies
        rows = events()
        assert seen.items() <= rows.items()
        (event_id,) = rows.keys() - seen.keys()
        assert rows[event_id] == ['local_authentication', 'membership_refused', {
            'reason': 'multiple_active_memberships' if state == 'multiple' else 'no_active_membership',
            'account_id': before['local_account_id'], 'account_revision': before['revision'],
        }]
        assert sessions() == prior_sessions
        assert account() == before
        assert buckets() == {key: counters[key] + 1 for key in ('local_login:name_source', 'local_login:name')}
