"""ADR-031 counterexamples: one relay Source derivation per object per read_object call keeps every per-property refusal.

On the relay fixture (test_enterprise_slot_relay_pg; consumer D enrolled with its reply and enterprise offerings), the relay
Source reads the enrolled catalog objects through authz.nexloop_read_object (0191):
- a property whose group the owner restricted is still refused, in the same call where the object and its other properties
  are allowed; without that property the same read succeeds;
- an object that is allowed does not allow another object: a property of another offering is refused with the first
  object's derivation, and an offering outside every enrollment is refused.
Equivalence with the previous body over the wider corpus is checked by support/read_object_compare.py. Synthetic data.
"""
import json
from datetime import UTC, datetime

import pytest
from psycopg.types.json import Jsonb

from eios.authz.errors import AuthorizationUnavailable
from eios.authz.facts import AuthorizationFactDenied
from eios.authz.operations import Operation
from eios.authz.resources import ResourceType, resource_id
from nexloop_eios.object_reads import AuthorizedObjectReader, projection_counts
from nexloop_eios.postgres_action_claims import ActionAuthorizationDenied
from runtime_effect_fixture import seed_multi_uuid
from nexloop_eios.property_access import PropertyGroupRestriction
from nexloop_eios.service_offerings import BINDING_FIELDS, OFFERING_FIELDS, json_export_example
from test_enterprise_slot_relay_pg import slots  # noqa: F401
from test_relay_multi_consumer_pg import multi  # noqa: F401
from message_runtime_fixture import message_plan  # noqa: F401
from test_conversation_effect_receipts import receipt_plan  # noqa: F401
from test_message_relay import relay_plan  # noqa: F401


@pytest.fixture
def source(slots):  # noqa: F811
    s = slots
    s['enroll']('D')
    return dict(s, source=lambda: s['api'].authenticate(s['slot_source_token'], world='real'), d=s['people']['D'])


def group_of(admin, tenant, type_name, field):
    with admin.transaction():
        admin.execute("select set_config('eios.tenant_id',%s,true)", (tenant,))
        return admin.execute('select ontology.nexloop_property_group_of(definition,%s) from ontology.object_type_versions where tenant_id=%s and type_name=%s '
                             'order by version desc limit 1', (field, tenant, type_name)).fetchone()[0]


def test_a_restricted_group_property_is_still_refused_in_the_call_where_the_object_is_allowed(source, monkeypatch):
    s = source
    offering = s['d']['offerings']['reply'][0]
    assert s['source']().read_object(type_name='ServiceOffering', object_id=offering, fields=OFFERING_FIELDS)['object_id'] == offering
    # The published ServiceOffering schema places no catalog field in a property group; the test gives 'title' one in its
    # disposable database (explicit injection) so that the owner-restricted group path is exercised.
    # (A published schema version is immutable by trigger; the superuser skips triggers for this one statement's transaction.)
    with s['admin'].transaction():
        s['admin'].execute('set local session_replication_role=replica')
        s['admin'].execute("update ontology.object_type_versions set definition=definition||%s where tenant_id=%s and type_name='ServiceOffering'",
                           (Jsonb({'property_groups': [{'group_name': 'preference', 'property_names': ['title']}]}), s['tenant']))
    group = group_of(s['admin'], s['tenant'], 'ServiceOffering', 'title')
    assert group == 'preference'
    assert s['source']().read_object(type_name='ServiceOffering', object_id=offering, fields=OFFERING_FIELDS)['object_id'] == offering
    s['admin'].execute('insert into authz.nexloop_authority_facts values(%s,%s,%s,%s) on conflict(tenant_id,fact_kind,entity_key) do update set payload=excluded.payload',
                       (s['tenant'], 'property_group_restriction', ['ServiceOffering'], Jsonb(PropertyGroupRestriction(
                           tenant_id=s['tenant'], type_name='ServiceOffering', restricted_groups=(group,), decision='synthetic owner decision').model_dump(mode='json'))))
    with pytest.raises(Exception):
        s['source']().read_object(type_name='ServiceOffering', object_id=offering, fields=OFFERING_FIELDS)
    others = tuple(f for f in OFFERING_FIELDS if group_of(s['admin'], s['tenant'], 'ServiceOffering', f) != group)
    assert set(s['source']().read_object(type_name='ServiceOffering', object_id=offering, fields=others)['properties']) == set(others)

    # Compare the complete claims at the same client signing instant. PostgreSQL still owns the unit clock.
    from eios.authz.resources import ResourceType
    from nexloop_eios import object_reads, property_access
    instant = datetime.now(UTC)

    class SigningClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return instant.astimezone(tz)

    monkeypatch.setattr(property_access, 'datetime', SigningClock)
    monkeypatch.setattr(object_reads, 'datetime', SigningClock)
    service = s['source']()
    reader = object_reads.AuthorizedObjectReader(service._backend._pool, service._session, service._backend._signer)
    ref = 'ServiceOffering/' + offering
    fields = ('title', 'missing_field', *others)
    targets = [(ResourceType.OBJECT, ref)] + [(ResourceType.PROPERTY, ref + '/' + field) for field in fields]
    plain = reader._authority
    expected = []
    for kind, name in targets:
        try:
            expected.append(plain(kind, name))
        except Exception as error:
            expected.append((type(error), str(error)))

    from eios.authz.errors import AuthorizationUnavailable
    from eios.authz.facts import AuthorizationFactDenied
    from nexloop_eios.postgres_action_claims import ActionAuthorizationDenied
    denials = (AuthorizationUnavailable, AuthorizationFactDenied, ActionAuthorizationDenied)
    assert all(issubclass(error_type, denials) for error_type, _ in expected[1:3])
    assert all(claim['derivation'] == 'relay-source-v1' for claim in [expected[0], *expected[3:]])
    outcomes, connections = [], []
    catalog_claim = reader._catalog_claim

    def observe(db, target, result):
        connections.append(db)
        try:
            claim = catalog_claim(db, target, result)
        except Exception:
            outcomes.append(None)
            raise
        outcomes.append(claim)
        return claim

    monkeypatch.setattr(reader, '_catalog_claim', observe)
    with pytest.raises(expected[1][0]) as denied:
        reader.projection_authorities('ServiceOffering', offering, fields)
    assert str(denied.value) == expected[1][1]
    assert outcomes == [expected[0], None, None, *expected[3:]]
    assert len(connections) == len(targets) and all(db is connections[0] for db in connections)
    with pytest.raises(expected[2][0]) as missing:
        reader.projection_authorities('ServiceOffering', offering, ('missing_field', *others))
    assert str(missing.value) == expected[2][1]



def test_an_allowed_object_does_not_allow_another_object(source):
    s = source
    admin, tenant = s['admin'], s['tenant']
    reply, enterprise = s['d']['offerings']['reply'][0], s['d']['offerings']['enterprise'][0]
    assert s['source']().read_object(type_name='ServiceOffering', object_id=enterprise, fields=OFFERING_FIELDS)['object_id'] == enterprise
    # The per-property part with one object's derivation never serves a property of another object (same type, same call).
    with admin.transaction():
        admin.execute('set local role nexloop_owner')
        principal = s['source']()._session.authentication.subject_principal_id
        basis = admin.execute("select authz.nexloop_relay_source_derivation(%s,%s,'real',%s,'read')", (tenant, principal, 'eios:object:ServiceOffering/' + reply)).fetchone()[0]
        assert basis is not None
        same = admin.execute("select authz.nexloop_relay_source_property_basis(%s,'real',%s,%s,%s)",
                             (tenant, 'eios:object:ServiceOffering/' + reply, Jsonb(basis), 'eios:property:ServiceOffering/' + reply + '/title')).fetchone()[0]
        other = admin.execute("select authz.nexloop_relay_source_property_basis(%s,'real',%s,%s,%s)",
                              (tenant, 'eios:object:ServiceOffering/' + reply, Jsonb(basis), 'eios:property:ServiceOffering/' + enterprise + '/title')).fetchone()[0]
        assert same is not None and other is None
    # An offering in no enrollment is refused even right after allowed reads of enrolled ones.
    keeper = s['api'].authenticate(s['keeper_token'], world='real')
    stray = keeper.create_object(action_name='ServiceOffering.create', action_version=1, intent_id='stray-offering-0001', type_name='ServiceOffering',
                                 properties=json_export_example(valid_until=s['expiry']))['object_id']
    with pytest.raises(Exception):
        s['source']().read_object(type_name='ServiceOffering', object_id=stray, fields=OFFERING_FIELDS)
    assert s['source']().read_object(type_name='ServiceOffering', object_id=reply, fields=OFFERING_FIELDS)['object_id'] == reply


@pytest.mark.parametrize('type_name,slot_index,fields', [
    ('ServiceOffering', 0, OFFERING_FIELDS),
    ('ConsumerServiceOffering', 1, BINDING_FIELDS),
])
@pytest.mark.parametrize('authority', ['configured', 'relay', 'denied'])
def test_catalog_get_projection_parity(source, monkeypatch, type_name, slot_index, fields, authority):
    api = source['api']
    object_id = source['d']['offerings']['reply'][slot_index]
    ref = f'{type_name}/{object_id}'
    targets = [(ResourceType.OBJECT, ref)] + [(ResourceType.PROPERTY, f'{ref}/{f}') for f in sorted(fields)]
    if authority == 'configured':
        token = seed_multi_uuid(source['admin'], source['tenant'],
                                [(resource_id(kind, name), kind, Operation.READ) for kind, name in targets],
                                suffix='-projection-reader')
    elif authority == 'relay':
        token = source['slot_source_token']
    else:
        token = source['keeper_token']
    session = api.authenticate(token, world='real')._session
    reader = AuthorizedObjectReader(api._pool, session, api._signer)
    envelopes = []
    read_signed = reader.read_signed

    def record_verified(text, signature):
        result = read_signed(text, signature)
        envelopes.append(json.loads(text))
        return result

    def old_projection(name, oid, requested):
        assert (name, oid, requested) == (type_name, object_id, tuple(sorted(fields)))
        return reader.authorities(targets)

    monkeypatch.setattr(reader, 'read_signed', record_verified)
    before = projection_counts['fallback_targets']
    if authority == 'denied':
        denials = (ActionAuthorizationDenied, AuthorizationFactDenied, AuthorizationUnavailable)
        with pytest.raises(denials) as current:
            reader.get(type_name, object_id, fields=fields)
        assert projection_counts['fallback_targets'] - before == 1
        monkeypatch.setattr(reader, 'projection_authorities', old_projection)
        with pytest.raises(denials) as original:
            reader.get(type_name, object_id, fields=fields)
        assert type(current.value) is type(original.value)
        return

    current = reader.get(type_name, object_id, fields=fields)
    assert projection_counts['fallback_targets'] == before
    monkeypatch.setattr(reader, 'projection_authorities', old_projection)
    assert reader.get(type_name, object_id, fields=fields) == current
    assert current['object_id'] == object_id and set(current['properties']) == set(fields)
    projected, original = envelopes
    for envelope in (projected, original):
        claims = [envelope, *envelope['property_authorities']]
        assert [claim['target_resource'] for claim in claims] == [resource_id(*target) for target in targets]
        for claim in claims:
            assert claim.pop('expires_at')
            if authority == 'relay':
                assert claim['derivation'] == 'relay-source-v1'
            else:
                assert claim['facts'] and 'derivation' not in claim
    assert projected == original
