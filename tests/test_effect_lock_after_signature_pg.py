"""Signature before lock (migrations effect_intent_lock_after_signature and backend_signer_constant_time; review 2026-12-04).
- authz.nexloop_effect_intent_command (outer wrapper of 0085) took the Role Run lock ('nexloop-role-effect:'||run_id) from the
  claims as sent, before their signature was checked: a caller with the nexloop_api role could name any Run in unsigned claims and
  hold its lock. Now unsigned, wrongly signed, unknown-key or expired claims are refused (42501) without waiting for that lock, and
  signed claims still wait for it exactly as before.
- authz.nexloop_verify_backend_signer compares the HMAC by sha256 of both sides; its answers are unchanged.
Real PostgreSQL; synthetic keys and Run ids only."""
import hashlib
import hmac
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

KEY_ID = 'review-lock-after-signature'
RUN = str(uuid.uuid4())


def sign(material, prefix, text):
    return hmac.new(material, (prefix + text).encode(), hashlib.sha256).hexdigest()


@pytest.fixture
def key(admin):
    material = os.urandom(32)
    admin.execute('insert into authz.nexloop_authority_signing_keys values(%s,%s,true)', (KEY_ID, material))
    admin.execute('alter role nexloop_api login')
    return material


def claims(key_id=KEY_ID, seconds=20):
    return json.dumps({'protocol': 'nexloop-effect-intent-v1', 'key_id': key_id, 'tenant_id': 'tenant-review',
                       'expires_at': (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat(),
                       'role_envelope': {'payload': json.dumps({'run_id': RUN})}})


def call_while_run_locked(pg, admin, text, signature):
    """Call the command as nexloop_api while another transaction holds the Run's lock; the SQLSTATE it ends with."""
    with psycopg.connect(pg) as holder:
        holder.execute("select pg_advisory_xact_lock(hashtextextended('nexloop-role-effect:'||%s,0))", (RUN,))
        with psycopg.connect(make_conninfo(pg, user='nexloop_api')) as api:
            api.execute("set lock_timeout='1s'")
            with pytest.raises(psycopg.Error) as refused:
                api.execute("select authz.nexloop_effect_intent_command('no-digest','real',%s,%s,%s)",
                            (text, signature, json.dumps({'verb': 'submit', 'action_version': '1'})))
            return refused.value.sqlstate


def test_unsigned_claims_never_wait_for_the_run_lock(pg, admin, key):
    text = claims()
    assert call_while_run_locked(pg, admin, text, '0' * 64) == '42501'
    assert call_while_run_locked(pg, admin, text, None) == '42501'
    assert call_while_run_locked(pg, admin, text, sign(os.urandom(32), 'nexloop-effect-intent-v1:', text)) == '42501'
    assert call_while_run_locked(pg, admin, text, sign(key, 'nexloop-backend-signer-v1:', text)) == '42501'  # other protocol
    unknown = claims(key_id='no-such-key')
    assert call_while_run_locked(pg, admin, unknown, sign(key, 'nexloop-effect-intent-v1:', unknown)) == '42501'


def test_expired_or_inactive_key_claims_never_wait_for_the_run_lock(pg, admin, key):
    expired = claims(seconds=-5)
    assert call_while_run_locked(pg, admin, expired, sign(key, 'nexloop-effect-intent-v1:', expired)) == '42501'
    text = claims()
    admin.execute('update authz.nexloop_authority_signing_keys set active=false where key_id=%s', (KEY_ID,))
    assert call_while_run_locked(pg, admin, text, sign(key, 'nexloop-effect-intent-v1:', text)) == '42501'


def test_signed_claims_still_serialize_on_the_run_lock(pg, admin, key):
    text = claims()
    assert call_while_run_locked(pg, admin, text, sign(key, 'nexloop-effect-intent-v1:', text)) == '55P03'  # lock_timeout


def test_backend_signer_answers_are_unchanged(pg, admin, key):
    admin.execute('alter role nexloop_api login')
    challenge = hashlib.sha256(b'challenge').hexdigest()
    with psycopg.connect(make_conninfo(pg, user='nexloop_api'), autocommit=True) as api:
        def verify(key_id, signature):
            return api.execute('select authz.nexloop_verify_backend_signer(%s,%s,%s)', (key_id, challenge, signature)).fetchone()[0]
        good = sign(key, 'nexloop-backend-signer-v1:', challenge)
        assert verify(KEY_ID, good) is True
        assert verify(KEY_ID, good[:-1] + ('0' if good[-1] != '0' else '1')) is False
        assert verify(KEY_ID, sign(os.urandom(32), 'nexloop-backend-signer-v1:', challenge)) is False
        assert verify(KEY_ID, good.upper()) is False and verify(KEY_ID, None) is False
        assert verify('no-such-key', good) is False
        admin.execute('update authz.nexloop_authority_signing_keys set active=false where key_id=%s', (KEY_ID,))
        assert verify(KEY_ID, good) is False
    source = admin.execute("select prosrc from pg_proc where oid='authz.nexloop_verify_backend_signer(text,text,text)'::regprocedure").fetchone()[0]
    assert 'return sha256(convert_to(p_signature' in source
