"""Deployment registration D5: nexloop_eios.identity_readback prints the white-listed server-side identity fields only; the
credential and the DSN never reach the output. Offline: authenticate_service is replaced by a stand-in."""
import io
import json
from types import SimpleNamespace

import nexloop_eios.authorization as authorization
from nexloop_eios import identity_readback as I

TOKEN = 'synthetic-service-credential-' + 'q' * 40
DSN_MARK = 'zz-dsn-marker-not-hex'


def files(tmp_path):
    cred, dsn = tmp_path / 'cred', tmp_path / 'dsn'
    cred.write_text(TOKEN)
    dsn.write_text(DSN_MARK)
    for p in (cred, dsn):
        p.chmod(0o600)
    return ['--credential-file', str(cred), '--database-url-file', str(dsn)]


def test_the_readback_prints_only_the_white_listed_fields(tmp_path, monkeypatch):
    seen = {}

    def fake(pool, token, *, world):
        seen.update(pool=pool, token=token, world=world)
        return SimpleNamespace(world=world, authentication=SimpleNamespace(tenant_id='tenant-x', subject_principal_id='relay-p'))
    monkeypatch.setattr(authorization, 'authenticate_service', fake)
    out = io.StringIO()
    assert I.main(files(tmp_path), pool_factory=lambda dsn: ('pool', dsn), out=out) == 0
    doc = json.loads(out.getvalue())
    assert set(doc) == {'ok', *I.FIELDS} and doc['tenant_id'] == 'tenant-x' and doc['world'] == 'real' and doc['read_at'].endswith('Z')
    assert seen == {'pool': ('pool', DSN_MARK), 'token': TOKEN, 'world': 'real'}
    assert TOKEN not in out.getvalue() and DSN_MARK not in out.getvalue()


def test_a_denied_authentication_says_so_without_the_credential(tmp_path, monkeypatch):
    def denied(pool, token, *, world):
        raise authorization.AuthorizationUnavailable('service authentication denied ' + token)
    monkeypatch.setattr(authorization, 'authenticate_service', denied)
    out = io.StringIO()
    assert I.main(files(tmp_path), pool_factory=lambda dsn: object(), out=out) == 1
    assert TOKEN not in out.getvalue() and json.loads(out.getvalue()) == {'ok': False, 'error': 'service authentication denied'}


def test_an_unreadable_private_file_is_an_input_error(tmp_path):
    out = io.StringIO()
    assert I.main(['--credential-file', str(tmp_path / 'none'), '--database-url-file', str(tmp_path / 'none')], out=out) == 2
