"""Durable failure evidence for password login through both browser applications."""
import secrets
from datetime import datetime, timedelta

import pytest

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
            if attempt < 5:
                assert (current['failed_attempts'], current['lockout_level'], current['locked_until']) == (attempt, 0, None)
            else:
                assert (current['failed_attempts'], current['lockout_level']) == (0, 1)
                assert datetime.fromisoformat(current['locked_until']) - datetime.fromisoformat(current['updated_at']) == timedelta(minutes=15)

            rows = events()
            assert seen.items() <= rows.items()
            (event_id,) = rows.keys() - seen.keys()
            subject, kind, outcome, receipt = rows[event_id]
            assert (subject, kind, outcome) == (human['subject_id'], 'local_authentication', 'failure')
            assert receipt['account_id'] == current['local_account_id']
            assert receipt['account_revision'] == current['revision']
            assert receipt['result_snapshot'] == current
            seen, previous = rows, current

        assert login(human['username'], human['password']).status_code == 401
        assert account() == previous and events() == seen
        refused = login(human['username'], human['password'])
        assert refused.status_code == 429 and int(refused.headers['Retry-After']) > 0
        assert account() == previous and events() == seen
