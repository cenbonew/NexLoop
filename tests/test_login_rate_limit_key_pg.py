"""L6 C11 (2026-10-22): the login rate limit's keys.

Behind the gateway every browser login reached the API from loopback and the limit keyed on request.client.host only, so one source's
attempts could lock the whole tenant out. Now: the client address from the gateway's X-NexLoop-Client-IP, trusted only from a
configured proxy peer (eios.identity.client_ip, vendored), never a client-supplied header; and the account name (NFKC, trimmed,
case-folded), since review 2026-12-05 (0465) limited mainly together with the source address plus a looser name-only ceiling, both
cleared by a successful login, so another source cannot lock an account out; now the account lockout itself is also per
account and source. Any bucket over its limit is 429. Real identity PostgreSQL, the actual application; synthetic accounts only
(addresses from the RFC 5737 documentation ranges).
"""
import secrets

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request
from eios.identity.client_ip import TrustedProxyIdentityClientIpResolver

from nexloop_eios.browser_http import BrowserConfiguration, login_source_key
from nexloop_eios.http_api import ApiConfiguration, create_app
from support.tenants import TENANT_A
from test_browser_identity_reads import identity  # noqa: F401

ORIGIN = 'https://synthetic.example'
def v4(a, b, c, d):
    return '.'.join(map(str, (a, b, c, d)))


def v6(subnet, host):
    return ':'.join(('2001', 'db8', '0', str(subnet), '', str(host)))


GATEWAY = (v4(127, 0, 0, 1), 50000)
HEADER = 'X-NexLoop-Client-IP'
LIMIT = 4  # local_login maximum: name_source allows 2 (half, rounded up), the name-only ceiling 20 (five times), 0465


@pytest.fixture
def apps(identity, admin, tmp_path):  # noqa: F811
    dsn = tmp_path / 'identity-dsn'
    dsn.write_text(identity[0])
    dsn.chmod(0o600)
    key = tmp_path / 'rate-key'
    key.write_text(secrets.token_hex(32))
    key.chmod(0o600)
    admin.execute("insert into control.nexloop_browser_rate_policies values(%s,'local_login','nexloop_identity',%s,60,true)", (TENANT_A, LIMIT))

    def app(peers=()):
        browser = BrowserConfiguration(dsn, key, TENANT_A, 'synthetic-browser-app', ORIGIN, trusted_proxy_peers=tuple(peers))
        return create_app(ApiConfiguration(tmp_path / 'missing', tmp_path / 'missing-key', tmp_path / 'unused', 'missing', browser,mode='test'))
    return {'proxied': app((GATEWAY[0],)), 'direct': app(), 'identity': identity}


def login(app, username, password, *, peer=GATEWAY, headers=None):
    with TestClient(app, base_url=ORIGIN, client=peer) as client:
        return client.post('/api/v1/auth/login', headers={'Origin': ORIGIN, **(headers or {})}, json={'username': username, 'password': password}).status_code


def test_two_sources_behind_the_gateway_do_not_share_a_bucket(apps):
    a = apps
    account = a['identity'][3].username
    for n in range(LIMIT):
        assert login(a['proxied'], f'nobody-{n}', 'wrong', headers={HEADER: v4(198, 51, 100, 7)}) == 401
    assert login(a['proxied'], 'nobody-x', 'wrong', headers={HEADER: v4(198, 51, 100, 7)}) == 429  # that source is limited
    # Another source through the same gateway (the same loopback peer) is not: before the fix both were one bucket.
    assert login(a['proxied'], account, a['identity'][-1], headers={HEADER: v4(198, 51, 100, 8)}) == 200


def test_client_supplied_addresses_are_never_trusted(apps):
    a = apps
    # Directly (no trusted peer): the socket peer only; a changing X-NexLoop-Client-IP or X-Forwarded-For does not open new buckets.
    for n in range(LIMIT):
        assert login(a['direct'], f'nobody-d{n}', 'wrong', peer=(v4(203, 0, 113, 5), 40000),
                     headers={HEADER: v4(198, 51, 100, n + 10), 'X-Forwarded-For': v4(198, 51, 100, n + 20)}) == 401
    assert login(a['direct'], 'nobody-dx', 'wrong', peer=(v4(203, 0, 113, 5), 40000), headers={HEADER: v4(198, 51, 100, 99)}) == 429
    # Behind the gateway X-Forwarded-For is ignored: the gateway's own header decides.
    for n in range(LIMIT):
        assert login(a['proxied'], f'nobody-p{n}', 'wrong', headers={HEADER: v4(198, 51, 100, 30), 'X-Forwarded-For': v4(198, 51, 100, n + 40)}) == 401
    assert login(a['proxied'], 'nobody-px', 'wrong', headers={HEADER: v4(198, 51, 100, 30), 'X-Forwarded-For': v4(198, 51, 100, 99)}) == 429
    # A peer that is not the gateway cannot speak for a client: refused (503), never keyed on its header.
    assert login(a['proxied'], 'nobody-q', 'wrong', peer=(v4(203, 0, 113, 9), 40000), headers={HEADER: v4(198, 51, 100, 31)}) == 503
    # The gateway's header must be one canonical address.
    assert login(a['proxied'], 'nobody-r', 'wrong', headers={HEADER: ', '.join((v4(198, 51, 100, 32), v4(198, 51, 100, 33)))}) == 503
    assert login(a['proxied'], 'nobody-s', 'wrong') == 503  # the gateway always sets it; without it nothing is keyed


def test_one_source_cannot_lock_an_account_out_for_other_sources(apps):
    a = apps
    account, password = a['identity'][3].username, a['identity'][-1]
    # Case and spaces fold into one account name: the third try of that name from one source is refused (name_source holds 2).
    assert login(a['proxied'], account.upper(), 'wrong', headers={HEADER: v4(198, 51, 100, 50)}) == 401
    assert login(a['proxied'], f'  {account} ', 'wrong', headers={HEADER: v4(198, 51, 100, 50)}) == 401
    assert login(a['proxied'], account, password, headers={HEADER: v4(198, 51, 100, 50)}) == 429
    # The owner of the account, from another source, still logs in: before 0465 the name bucket was shared by every source.
    assert login(a['proxied'], account, password, headers={HEADER: v4(198, 51, 100, 51)}) == 200


def test_sixth_same_source_login_is_rate_limited_before_account_lockout(apps, admin):
    account, password = apps['identity'][3:]
    headers = {HEADER: v4(198, 51, 100, 53)}
    admin.execute("update control.nexloop_browser_rate_policies set maximum_attempts=10 where tenant_id=%s and action='local_login'",
                  (TENANT_A,))

    def lock_state():
        return admin.execute(
            "select (payload->>'failed_attempts')::int, (payload->>'lockout_level')::int, (payload->>'locked_until')::timestamptz, "
            "(select lockout_level from control.nexloop_browser_account_source_lockouts) "
            "from control.nexloop_browser_accounts where tenant_id=%s and local_account_id=%s",
            (TENANT_A, account.local_account_id),
        ).fetchone()

    for _ in range(5):
        assert login(apps['proxied'], account.username, 'wrong', headers=headers) == 401
    before = lock_state()
    # The fifth failure locks this source for this account (level 1), not the account itself.
    assert before == (0, 0, None, 1)
    assert login(apps['proxied'], account.username, password, headers=headers) == 429
    assert lock_state() == before


def test_five_wrong_passwords_lock_only_that_source_for_the_account(apps, admin):
    # Review 2026-12-06: before, five wrong passwords from anywhere locked the account and refused its owner everywhere.
    account, password = apps['identity'][3:]
    admin.execute("update control.nexloop_browser_rate_policies set maximum_attempts=20 where tenant_id=%s and action='local_login'",
                  (TENANT_A,))
    attacker, owner = {HEADER: v4(198, 51, 100, 60)}, {HEADER: v4(198, 51, 100, 61)}
    for _ in range(5):
        assert login(apps['proxied'], account.username, 'wrong', headers=attacker) == 401
    assert login(apps['proxied'], account.username, password, headers=attacker) == 401  # locked source: the right password too
    assert login(apps['proxied'], account.username, password, headers=owner) == 200  # the owner, elsewhere, is not locked out
    # The owner's success clears only the owner's source; the attacker's source stays locked.
    assert login(apps['proxied'], account.username, password, headers=attacker) == 401
    locked = admin.execute("select count(*) from control.nexloop_browser_account_source_lockouts where locked_until>clock_timestamp()").fetchone()
    assert locked == (1,)
    # Only digests are stored, never the address.
    assert admin.execute("select bool_and(length(source_digest)=32) from control.nexloop_browser_account_source_lockouts").fetchone() == (True,)


def test_a_successful_login_clears_the_name_buckets_but_not_the_source(apps):
    a = apps
    account, password = a['identity'][3].username, a['identity'][-1]
    peer = {HEADER: v4(198, 51, 100, 52)}
    assert login(a['proxied'], account, 'wrong', headers=peer) == 401
    assert login(a['proxied'], account, password, headers=peer) == 200
    # Without the clear the next one would be the name_source bucket's third: refused.
    assert login(a['proxied'], account, 'wrong', headers=peer) == 401
    assert login(a['proxied'], account, 'wrong', headers=peer) == 401
    # The source bucket was not cleared by the success: four attempts used, the fifth is refused for any name.
    assert login(a['proxied'], 'nobody-else', 'wrong', headers=peer) == 429


def test_one_name_from_many_sources_meets_the_looser_ceiling(apps):
    a = apps
    ceiling = LIMIT * 5
    for n in range(ceiling):
        assert login(a['proxied'], 'Nobody-Target', 'wrong', headers={HEADER: v4(198, 51, 100, n + 100)}) == 401
    fresh = {HEADER: v4(198, 51, 100, 200)}
    assert login(a['proxied'], 'nobody-target', 'wrong', headers=fresh) == 429  # the name alone is over its ceiling
    # That source and every other account are not affected.
    assert login(a['proxied'], a['identity'][3].username, a['identity'][-1], headers=fresh) == 200


def test_the_name_buckets_are_identity_only_and_never_clear_a_source(apps, admin):
    import psycopg
    rows = dict(admin.execute('select action, count(*) from control.nexloop_browser_rate_counters group by action').fetchall())
    assert set(rows) <= {'local_login', 'local_login:name_source', 'local_login:name'}
    digest = bytes(32)
    args = (TENANT_A, digest, digest, 'nexloop_identity', 'synthetic-request', 'synthetic-trace')
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # only nexloop_identity may clear, and only the two name actions
        admin.execute('select control.nexloop_clear_browser_login_rate(%s,%s,%s,%s,%s,%s)', args)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):  # the source dimension is never served by the name function
        admin.execute('select * from control.nexloop_consume_browser_login_rate(%s,%s,%s,%s,%s,%s)',
                      (TENANT_A, 'source', digest, 'nexloop_identity', 'synthetic-request', 'synthetic-trace'))


def test_the_stage_gateway_writes_the_header_and_the_api_trusts_only_it():
    from pathlib import Path
    import yaml
    stage = Path(__file__).resolve().parents[1] / 'deploy/stage'
    caddy = (stage / 'config/Caddyfile.template').read_text()
    assert f'header_up {HEADER} {{remote_host}}' in caddy and 'header_up -X-Forwarded-For' in caddy
    compose = yaml.safe_load((stage / 'compose.app.example.yaml').read_text())['services']
    apis = [s for s in compose.values() if s.get('labels', {}).get('nexloop.budget-service') == 'api,api-browser-identity'
            or (isinstance(s.get('command'), list) and '--identity-pool-max' in s['command'])]
    assert len(apis) == 2
    for spec in apis:
        command = [str(c) for c in spec['command']]
        assert command[command.index('--trusted-proxy-peer') + 1] == v4(127, 0, 0, 1) and command.count('--trusted-proxy-peer') == 1


def test_trusted_proxy_accepts_dotted_and_hex_mapped_ipv4():
    from ipaddress import ip_address

    ipv4 = v4(192, 0, 2, 17)
    dotted = '::ffff:' + ipv4
    resolver = TrustedProxyIdentityClientIpResolver([GATEWAY[0]])
    for spelling in (dotted, str(ip_address(dotted)), ipv4):
        scope = {'type': 'http', 'client': GATEWAY, 'headers': [(HEADER.lower().encode(), spelling.encode())]}
        assert login_source_key(resolver.resolve(Request(scope))) == login_source_key(ipv4)


SOURCE_GROUPS = (
    (v6(1, 1), v6(1, 2), v6(2, 1)),
    ('::ffff:' + v4(192, 0, 2, 1), v4(192, 0, 2, 1), v4(192, 0, 2, 2)),
)


@pytest.mark.parametrize('first, same, other', SOURCE_GROUPS)
def test_login_source_groups(first, same, other):
    assert login_source_key(first) == login_source_key(same)
    assert login_source_key(first) != login_source_key(other)


@pytest.mark.parametrize('first, same, other', SOURCE_GROUPS)
def test_gateway_login_shares_source_lock(first, same, other, apps, admin):
    account, password = apps['identity'][3:]
    admin.execute("update control.nexloop_browser_rate_policies set maximum_attempts=20 where tenant_id=%s and action='local_login'",
                  (TENANT_A,))
    for source in [first, same, first, same, first]:
        assert login(apps['proxied'], account.username, 'wrong', headers={HEADER: source}) == 401
    assert login(apps['proxied'], account.username, password, headers={HEADER: same}) == 401
    assert login(apps['proxied'], account.username, password, headers={HEADER: other}) == 200
