"""NX-046 live merge targets, signed browser reads and real NX-044 decisions."""
import hashlib

import psycopg
import pytest
from psycopg.types.json import Jsonb

from nexloop_eios.candidate_merge import KNOWLEDGE_READ_ACTION, ReviewQueueReader
from nexloop_eios.postgres_artifacts import canonical_payload
from support.tenants import TENANT_OTHER
from test_browser_identity_reads import identity  # noqa: F401
from test_browser_session_creation import uow  # noqa: F401
from test_candidate_merge_pg import candidates, setup
from test_claim_matching_pg import consumer_schema, decision, env  # noqa: F401
from test_review_decisions_pg import TENANT, human, pending, review  # noqa: F401
from test_review_http import grant_human, put_candidate
from test_review_type_actions_pg import type_pending
from test_review_workbench_pg import to_review

pytestmark = pytest.mark.parametrize('env', [TENANT], indirect=True)
SPORT = 'eios:property:Consumer/favorite_sport'


def merge(f, port, cid, item):
    result = port.decide(candidate_id=cid, decision='merge_into', expected_revision=candidates(f['admin'])[cid][8],
                         rationale='已有定义', idempotency_key='merge-search-' + cid, merge_target_ref=item['ref'])
    assert result['outcome'] == 'merged' and result['record']['merge_target_ref'] == item['ref']
    with pytest.raises(psycopg.errors.SerializationFailure):
        port.merge_targets(candidate_id=cid)


def test_property_names_aliases_literal_search_and_valid_recall(review):
    f = review
    admin = f['admin']
    _, cid, _, _ = pending(f, 'm1', '平时的消遣', '钓鱼', '平时的消遣是钓鱼', 'pastime')
    admin.execute("""insert into ontology.nexloop_definition_aliases
        (tenant_id,world,alias_id,alias_text,canonical_ref,candidate_id,config_version)
        values(%s,'real',%s,%s,%s,%s,'test')""",
        (TENANT, 'alias-' + hashlib.sha256(cid.encode()).hexdigest()[:32], 'My%Hobby', SPORT, cid))
    port = human(f)
    items = port.merge_targets(candidate_id=cid)['items']
    assert items and all(row['ref'].startswith('eios:property:Consumer/') for row in items)
    assert items == sorted(items, key=lambda row: (row['display_name'], row['ref']))
    hit = {'ref': SPORT, 'display_name': '喜欢的运动'}
    for query in ('RiTe_Sp', '运动'):
        assert port.merge_targets(candidate_id=cid, q=query)['items'] == [hit]
    for query in ('%', 'y%h', 'HOB'):
        assert port.merge_targets(candidate_id=cid, q=query)['items'] == [dict(hit, matched_alias='My%Hobby')]
    assert port.merge_targets(candidate_id=cid, q='favoriteXsport')['items'] == []
    assert port.merge_targets(candidate_id=cid, q='顾客自述')['items'] == []
    assert port.merge_targets(candidate_id=cid, limit=1)['items'] == items[:1]
    merge(f, port, cid, next(row for row in items if row == hit))


def next_consumer_version(admin):
    schema = consumer_schema().model_dump(mode='json')
    schema['version'] = 2
    for prop in schema['properties']:
        if prop['property_name'] == 'favorite_sport':
            prop['visibility'] = 'hidden'
        if prop['property_name'] == 'display_name':
            prop['type_descriptor'] = {'kind': 'string', 'enum': ['其他词表']}
    admin.execute("""insert into ontology.object_type_versions(tenant_id,type_name,version,definition)
        values(%s,'Consumer',2,%s)""", (TENANT, Jsonb(schema)))


def test_hidden_recall_is_removed_even_when_it_is_best_match(review):
    f = review
    cid = put_candidate(f['admin'], 'real', '新属性', [hashlib.sha256(b'claim').hexdigest()])
    port = human(f)
    assert port.merge_targets(candidate_id=cid, q='无匹配')['recall'] == [{'ref': SPORT, 'display_name': '喜欢的运动'}]
    next_consumer_version(f['admin'])
    port = human(f)  # a schema change makes the earlier session stale
    assert port.merge_targets(candidate_id=cid, q='运动') == {'items': [], 'recall': []}


def test_vocabulary_only_under_the_same_property(review):
    f = review
    claim, _ = to_review(f, 'v1', '预算区间', '一万元以上', '预算一万元以上', 'x')
    matcher, gluer = setup(f, {claim: decision('eios:property:Consumer/budget_level', '一万元以上')})
    cid = matcher.process_conversation(f['conversation'])['matches'][claim]['candidate_id']
    gluer.process_staged()
    next_consumer_version(f['admin'])
    port = human(f)
    items = port.merge_targets(candidate_id=cid)['items']
    assert len(items) == 3 and all(row['ref'].startswith('nexloop:vocabulary:Consumer/budget_level/') for row in items)
    merge(f, port, cid, items[0])


def test_type_scope_tenant_and_limit(review):
    f = review
    _, cid = type_pending(f)
    admin = f['admin']
    admin.execute("insert into control.nexloop_tenants(tenant_id,status) values(%s,'active')", (TENANT_OTHER,))
    admin.execute("""insert into ontology.object_type_versions(tenant_id,type_name,version,definition)
        values(%s,'ForeignOnly',1,'{}')""", (TENANT_OTHER,))
    port = human(f)
    items = port.merge_targets(candidate_id=cid)['items']
    assert {row['ref'] for row in items} == {'eios:object_type:Consumer', 'eios:object_type:Product'}
    admin.execute("""insert into ontology.object_type_versions(tenant_id,type_name,version,definition)
        select %s,'Type_'||i,1,'{"display_name":"同名"}' from generate_series(1,51) i""", (TENANT,))
    port = human(f)  # a schema change makes the earlier session stale
    page = port.merge_targets(candidate_id=cid, q='_', limit=50)['items']
    assert len(page) == 50 and all(row['ref'].startswith('eios:object_type:Type_') for row in page)
    assert page == sorted(page, key=lambda row: row['ref'])
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        port._call('nexloop_read_review_merge_targets', {'candidate_id': cid, 'limit': 51})
    merge(f, port, cid, items[0])


def test_missing_and_bad_proofs_are_denied(review):
    f = review
    _, cid = type_pending(f)
    payload = {'candidate_id': cid, 'q': '', 'limit': 20}
    body = canonical_payload(payload)
    port = human(f)
    text, signature = port._claims(body)
    for claims, proof in ((None, None), (text, signature + 'wrong')):
        with pytest.raises(psycopg.errors.InsufficientPrivilege) as denied:
            with f['api'].connection() as db, db.transaction():
                db.execute('select authz.nexloop_read_review_merge_targets(%s,%s,%s,%s,%s)',
                           (port.session.token_digest, 'real', claims, proof, body))
        assert denied.value.sqlstate == '42501'

def test_knowledge_read_alone_cannot_search(review):
    f = review
    _, cid = type_pending(f)
    payload = {'candidate_id': cid, 'q': '', 'limit': 20}
    grant_human(f['admin'], f['uow'], f['identity'], 'eios:action:nexloop.knowledge.read:1')
    reader = ReviewQueueReader(f['api'], human(f, grant=False).session, f['signer'], action=KNOWLEDGE_READ_ACTION)
    assert reader.candidate(cid)['candidate_id'] == cid
    with pytest.raises(psycopg.errors.InsufficientPrivilege) as denied:
        reader._call('nexloop_read_review_merge_targets', payload)
    assert denied.value.sqlstate == '42501'
