"""Input shadow tenant lookup and browser sessions (migration action_input_tenant_live_session; review 2026-12-04 of 0431/0438).
authz.nexloop_action_input_tenant fell back from a refused service identity to the bearer-digest locator
(authz.nexloop_browser_token_realms) alone. A locator row outlives its session (sign-out, expiry and revocation keep it; only member
erasure deletes it), so a caller holding the digest of a dead browser session still read the tenant's candidate input schema and
added to its shadow counts. The fallback now asks authz.nexloop_browser_identity_snapshot, the one definition of a live browser
session: a live session of nexloop_api still resolves its tenant (and a governed browser write is still counted); a signed-out,
revoked, expired or deleted session, or another role holding the digest, resolves none - no candidate, no count.
Real PostgreSQL, the actual app and browser session; synthetic data only."""
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from nexloop_eios.action_governor import SHADOW_FAILURES, shadow_validate
from nexloop_eios.browser_authorization import authenticate_browser_business
from support.tenants import TENANT_A
from test_browser_fingerprint_pg import digest, inspect
from test_browser_http import ORIGIN, browser, identity  # noqa: F401
from test_conversation_messages import browser_business, conversations, published_action, uow  # noqa: F401
from test_web_chat_http import actual_chat  # noqa: F401

RESOURCE = 'eios:action:Conversation.create:1'
ACCEPT_ALL = {'type': 'object'}


def configure(fixture, admin):
    admin.execute('alter role nexloop_configurator login')
    with psycopg.connect(make_conninfo(fixture['pg'], user='nexloop_configurator'), autocommit=True) as c:
        c.execute('select control.nexloop_configure_input_candidates(%s,%s,%s)',
                  (TENANT_A, 'real', Jsonb([{'resource_id': RESOURCE, 'input_schema': ACCEPT_ALL}])))
    return admin.execute('select candidate_digest from control.nexloop_action_input_candidates where tenant_id=%s', (TENANT_A,)).fetchone()[0]


def shadow(fixture, admin, token, candidate, role='nexloop_api'):
    """What a holder of the digest gets: (candidate schema read, count recorded)."""
    admin.execute(f'alter role {role} login')
    with psycopg.connect(make_conninfo(fixture['pg'], user=role), autocommit=True) as c:
        read = c.execute("select authz.nexloop_action_input_candidate(%s,'real',%s)", (token, RESOURCE)).fetchone()[0]
        counted = c.execute("select authz.nexloop_action_input_shadow_record(%s,'real',%s,%s,false)", (token, RESOURCE, candidate)).fetchone()[0]
    return read, counted


def calls(admin):
    return admin.execute('select coalesce(sum(calls),0)::int from runtime.nexloop_action_input_shadow where tenant_id=%s', (TENANT_A,)).fetchone()[0]


def session_payload(admin, token, change):
    admin.execute(f"update control.nexloop_browser_sessions set payload=payload||{change} where session_token_digest=decode(%s,'hex')", (token,))


def test_a_live_browser_session_still_resolves_its_tenant_and_a_governed_write_is_counted(actual_chat, admin):
    client, headers, fixture = actual_chat
    token = digest(admin, fixture['principal'])
    candidate = configure(fixture, admin)
    failures = SHADOW_FAILURES['count']
    assert shadow(fixture, admin, token, candidate) == ({'input_schema': ACCEPT_ALL, 'candidate_digest': candidate}, True)
    assert calls(admin) == 1
    # The governor's own shadow step, on the app's pool and the authenticated session of this browser.
    backend = client.app.state.backend
    session = authenticate_browser_business(backend._pool, inspect(client))
    assert session.token_digest == token
    definition = SimpleNamespace(stable_name='Conversation.create', version=1)
    assert shadow_validate(backend._pool, session, definition, {'any': 'request'}) is False  # validated, not refused by the candidate
    assert calls(admin) == 2 and SHADOW_FAILURES['count'] == failures
    assert client.post('/api/v1/auth/logout', headers=headers).status_code in (200, 204)
    assert shadow_validate(backend._pool, session, definition, {'any': 'request'}) is None  # no candidate for a dead session
    assert calls(admin) == 2 and SHADOW_FAILURES['count'] == failures  # nothing counted, and not a shadow failure either


def test_a_signed_out_session_resolves_no_tenant(actual_chat, admin):
    client, headers, fixture = actual_chat
    token = digest(admin, fixture['principal'])
    candidate = configure(fixture, admin)
    assert client.post('/api/v1/auth/logout', headers=headers).status_code in (200, 204)
    # The locator row is still there: the tenant must not come from it alone.
    assert admin.execute('select count(*) from authz.nexloop_browser_token_realms where token_digest=%s', (token,)).fetchone()[0] == 1
    assert shadow(fixture, admin, token, candidate) == (None, False)
    assert calls(admin) == 0


@pytest.mark.parametrize('change', [
    "jsonb_build_object('revoked_at',to_jsonb(now()))",
    "jsonb_build_object('idle_expires_at',to_jsonb(now()-interval '1 second'))",
    "jsonb_build_object('absolute_expires_at',to_jsonb(now()-interval '1 second'))",
    "jsonb_build_object('restricted',true)",
], ids=['revoked', 'idle_expired', 'absolute_expired', 'restricted'])
def test_a_dead_session_resolves_no_tenant_and_a_restored_one_does_again(actual_chat, admin, change):
    client, headers, fixture = actual_chat
    token = digest(admin, fixture['principal'])
    candidate = configure(fixture, admin)
    before = admin.execute("select payload from control.nexloop_browser_sessions where session_token_digest=decode(%s,'hex')", (token,)).fetchone()[0]
    session_payload(admin, token, change)
    assert shadow(fixture, admin, token, candidate) == (None, False)
    assert calls(admin) == 0
    admin.execute("update control.nexloop_browser_sessions set payload=%s where session_token_digest=decode(%s,'hex')", (Jsonb(before), token))
    assert shadow(fixture, admin, token, candidate)[1] is True and calls(admin) == 1


def test_a_locator_row_without_its_session_resolves_no_tenant(actual_chat, admin):
    client, headers, fixture = actual_chat
    token = digest(admin, fixture['principal'])
    candidate = configure(fixture, admin)
    admin.execute("delete from control.nexloop_browser_sessions where session_token_digest=decode(%s,'hex')", (token,))
    assert admin.execute('select count(*) from authz.nexloop_browser_token_realms where token_digest=%s', (token,)).fetchone()[0] == 1
    assert shadow(fixture, admin, token, candidate) == (None, False)
    assert calls(admin) == 0


def test_a_browser_digest_is_a_credential_of_the_api_role_only(actual_chat, admin):
    client, headers, fixture = actual_chat
    token = digest(admin, fixture['principal'])
    candidate = configure(fixture, admin)
    for role in ('nexloop_domain_worker', 'nexloop_action_worker', 'nexloop_scheduler'):
        assert shadow(fixture, admin, token, candidate, role) == (None, False), role
    assert calls(admin) == 0
