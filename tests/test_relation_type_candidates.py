"""ADR-050: model proposals, F1 and the evaluator's actual gate set."""
import json

import pytest

from nexloop_eios.claim_matching import MatchRejected, _decision
from nexloop_eios.evolution.schema_compat import judge
from nexloop_eios.schema_publication import build
from test_nx040_f4 import run

CHANGE = dict(source_type='Consumer', target_type='Enterprise', cardinality='many_to_one', inverse_name='employs')
OP = dict(op='add_relation_type', type_name='works_for', change=CHANGE)
PARENT = {'types': {'Consumer': {}, 'Enterprise': {}}}


def test_only_complete_additive_changes_are_manual_minor():
    v = judge(OP, PARENT)
    assert v['allowed'] and not v['auto_publish_eligible']
    assert run(OP, PARENT)['conclusion'] == 'accept'
    basis = dict(operation=OP['op'], type_name=OP['type_name'], change=CHANGE, schema=None, endpoint_types=list(PARENT['types']))
    pub, report = build(basis, 'publish')
    assert report['allowed'] and pub == {'schema': {**CHANGE, 'relation_name': 'works_for', 'origin': 'tenant_review',
                                                    'description': '', 'properties': [], 'version': 1}, 'actions': []}
    assert not build(basis, 'hide')[1]['allowed']
    for name in ('employs', 'works_for'):
        assert not judge(OP, {**PARENT, 'relation_names': [name]})['allowed']
    for endpoint in PARENT['types']:
        assert not judge(OP, {'types': {endpoint: {}}})['allowed']


@pytest.mark.parametrize('extra', [dict(source_type=None), dict(target_type=None), dict(cardinality=None),
                                    dict(cardinality='unknown'), dict(inverse_name='works_for'),
                                    dict(consumer_ownership='target'), dict(source_property='employer'), dict(version=2)])
def test_uncertain_or_unsafe_change_fails_gates(extra):
    op = {**OP, 'change': {**CHANGE, **extra}}
    assert not judge(op, PARENT)['allowed']
    assert run(op, PARENT)['conclusion'] != 'accept'


def test_matcher_accepts_unknowns_without_defaulting_or_accepting_authority():
    proposed = dict(CHANGE, name='works_for', display_name='任职于', cardinality=None, target_type=None)
    wire = dict(relation_type=proposed, rationale='')
    assert _decision(json.dumps(wire)) == wire
    proposed['source_property'] = 'employer'
    with pytest.raises(MatchRejected):
        _decision(json.dumps(wire))


def test_configurator_catalog_names_are_reserved_even_before_installation():
    from pathlib import Path
    from nexloop_eios.relation_catalog import FIRST_BATCH

    migration = Path('packages/eios-core/src/eios/migrations/0472_relation_type_candidates.sql').read_text()
    reserved = migration.split('-- Reserve ADR-038 catalog names')[1].split('then')[0]
    for spec in FIRST_BATCH:
        assert repr(spec.name) in reserved and (not spec.inverse_name or repr(spec.inverse_name) in reserved)


def test_recognized_endpoints_and_unknown_endpoint_are_kept_distinct():
    from types import SimpleNamespace
    from nexloop_eios.claim_matching import ClaimMatcher

    matcher = object.__new__(ClaimMatcher)
    matcher.session = SimpleNamespace(authentication=SimpleNamespace(tenant_id='tenant'), world='real')
    matcher.configuration = SimpleNamespace(consumer_type='Consumer')
    claim = {'subject': {'kind': 'consumer'}, 'claim_id': 'x', 'source': {'content_hash': 'hash', 'message_id': 'm'}, 'extractor_version': 'test'}
    decision = {'relation_type': dict(CHANGE, name='works_for', display_name='任职于')}
    known = matcher._judge(claim, decision, None, {'eios:object_type:Enterprise'}).candidate
    missing = matcher._judge(claim, decision, None, set()).candidate
    assert known['candidate']['proposed']['target_type'] == 'Enterprise'
    assert missing['candidate']['proposed']['target_type'] is None
    assert known['dedupe_key'] != missing['dedupe_key']
