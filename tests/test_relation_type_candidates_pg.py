"""ADR-050. Local PostgreSQL, synthetic Claims, real signed review and release ports."""
import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb

from psycopg_pool import ConnectionPool

from authority_fixture import seed_authority
from eios.adapters.postgres.ontology_registry import PostgresOntologyRegistry
from eios.ontology.semantics import schema_contract_digest
from nexloop_eios.evolution_store import EvaluatorStore
from nexloop_eios.schema_gates import evaluate_schema
from support.tenants import TENANT_OTHER
from test_browser_identity_reads import identity  # noqa: F401
from test_browser_session_creation import uow  # noqa: F401
from test_candidate_merge_pg import candidates, setup
from test_claim_matching_pg import env  # noqa: F401
from test_evolution_e4_pg import evo, hexid, opened  # noqa: F401
from test_evolution_e5_pg import SEED
from test_evolution_traces_pg import private
from test_evolution_v1_pg import register
from test_nx040_f4 import GOOD
from test_nx040_schema_publication_pg import TENANT, forged, port
from nexloop_eios.schema_publication import build
from test_review_decisions_pg import human, review  # noqa: F401

pytestmark = pytest.mark.parametrize('env', [TENANT], indirect=True)
CHANGE = dict(source_type='Consumer', target_type='Consumer', cardinality='many_to_one', inverse_name='referrals')
PARENT = {'types': {'Consumer': {}}}


def pending(f, **over):
    claim = f['claims'].add('referral', '推荐人', '同事', kind='user_statement', quote='我的推荐人是同事')
    proposed = {**CHANGE, 'name': 'referred_by', 'display_name': '推荐人', **over}
    matcher, glue = setup(f, {claim: {'relation_type': proposed, 'rationale': '合成证据'}})
    cid = matcher.process_conversation(f['conversation'])['matches'][claim]['candidate_id']
    glue.process_staged()
    assert candidates(f['admin'])[cid][1:3] == ('relation_type', 'pending_review')
    return claim, cid


def approve(p, cid):
    return p.decide(candidate_id=cid, decision='approve', expected_revision=p.basis(cid)['revision'],
                    rationale='审核合成关系', idempotency_key='synthetic-relation-approval')


def erase(admin, claim):
    admin.execute("""update ontology.nexloop_claims set quote='',subject_text='',condition_text='',time_expression='',
                  value='{"erased":true,"type":"erased","value":null}' where tenant_id=%s and claim_id=%s""", (TENANT, claim))


@pytest.mark.parametrize('over', [dict(source_type=None), dict(target_type=None), dict(cardinality=None),
                                  dict(inverse_name='goal_of'), dict(name='goals')])
def test_unknown_or_reserved_stays_pending(review, over):
    _, cid = pending(review, **over)
    out = approve(human(review), cid)
    assert out['outcome'] == 'publication_failed' and out['publication']['gate_failures']
    assert candidates(review['admin'])[cid][2] == 'pending_review'


def test_endpoint_only_published_in_other_tenant_and_direct_write_are_refused(review):
    f, admin = review, review['admin']
    _, cid = pending(f)
    admin.execute("insert into control.nexloop_tenants(tenant_id,status) values(%s,'active')", (TENANT_OTHER,))
    admin.execute("insert into ontology.object_type_versions(tenant_id,type_name,version,definition) values(%s,'ForeignOnly',1,'{}')", (TENANT_OTHER,))
    # Simulate a stale/forged matcher bypassing the recall fence. The human Action rechecks both ends.
    admin.execute("""update ontology.nexloop_candidate_definitions set candidate=jsonb_set(candidate,'{proposed,target_type}','"ForeignOnly"')
                     where tenant_id=%s and candidate_id=%s""", (TENANT, cid))
    assert approve(human(f), cid)['publication']['gate_failures'] == ['endpoint_unpublished']
    with pytest.raises(psycopg.errors.InsufficientPrivilege) as exc:
        with f['api'].connection() as db, db.transaction():
            db.execute("""insert into ontology.relation_type_versions(tenant_id,relation_name,version,definition)
                          values(%s,'referred_by',1,'{}')""", (TENANT,))
    assert exc.value.sqlstate == '42501'


def test_manual_merge_alias_is_erased_and_never_creates_an_instance(review):
    f, admin = review, review['admin']
    for name, cardinality in [('introduced_by', 'many_to_one'), ('wrong_direction', 'one_to_many')]:
        definition = {**CHANGE, 'cardinality': cardinality, 'relation_name': name, 'inverse_name': name + '_inverse', 'version': 1}
        admin.execute("""insert into ontology.relation_type_versions(tenant_id,relation_name,version,definition)
                         values(%s,%s,1,%s)""", (TENANT, name, Jsonb(definition)))
    claim, cid = pending(f)
    target = 'eios:relation_type:introduced_by'
    assert candidates(admin)[cid][4]['best_match_ref'] == target
    p = human(f)
    assert [x['ref'] for x in p.merge_targets(candidate_id=cid)['items']] == [target]
    out = p.decide(candidate_id=cid, decision='merge_into', expected_revision=p.basis(cid)['revision'],
                   rationale='合成别名', merge_target_ref=target, idempotency_key='synthetic-relation-merge')
    assert out['outcome'] == 'merged' and out['reflow_status'] == 'done'
    query = 'select alias_text from ontology.nexloop_definition_aliases where tenant_id=%s and candidate_id=%s'
    assert admin.execute(query, (TENANT, cid)).fetchall() == [('推荐人',)]
    erase(admin, claim)
    assert admin.execute(query, (TENANT, cid)).fetchall() == []
    assert admin.execute("select candidate->'proposed'->>'display_name' from ontology.nexloop_candidate_definitions where candidate_id=%s",
                         (cid,)).fetchone() == ('已擦除',)
    assert admin.execute('select count(*) from ontology.relations').fetchone() == (0,)


@pytest.mark.parametrize('redact', [False, True])
def test_approved_definition_requires_current_permit_and_live_source(review, evo, tmp_path, redact):
    f, e, admin = review, evo, review['admin']
    claim, cid = pending(f)
    reviewer = human(f)
    basis = reviewer.basis(cid)
    opened(e)
    with pytest.raises(psycopg.errors.InsufficientPrivilege) as denied:
        e['store'].freeze_relation(e['drafts'][0], basis, permission_proof_digest='b' * 64, parent=PARENT)
    assert denied.value.sqlstate == '42501'
    assert approve(reviewer, cid)['outcome'] == 'approved'
    assert reviewer.candidate(cid)['relation_approved']
    assert candidates(admin)[cid][2] == 'pending_review'
    result = e['store'].freeze_relation(e['drafts'][0], basis, permission_proof_digest='b' * 64, parent=PARENT)
    proposal = result['proposal']
    pid, evolution = proposal['proposal_id'], proposal['candidate_id']
    assert proposal['target_ref'] == 'eios:relation_type:referred_by'
    assert proposal['source']['candidate_definition_ids'] == [cid]
    assert port(f).publish(pid, rationale='尚缺许可', idempotency_key='synthetic-no-permit')['codes'] == ['permit_missing']
    frozen = e['store'].freeze_bundle(evolution, seed=SEED)
    token, _ = seed_authority(admin, TENANT, 'eios:artifact:' + 'e' * 32, identity_suffix='-relation-evaluator')
    register(admin, hexid(token), 'evaluator')
    ev = EvaluatorStore(lambda: psycopg.connect(make_conninfo(e['pg'], user='nexloop_evo_evaluator'), autocommit=True),
                        private(tmp_path / 'relation-ev', token))
    assert ev.open(evolution, frozen['bundle_digest'])['opened']
    reserved = ev.reflow_reserve(evolution, 'reflow:' + evolution, '0.5', 'CNY')
    report = evaluate_schema(frozen['bundle'], frozen['bundle_digest'],
                             {'op': 'add_relation_type', 'type_name': 'referred_by', 'change': CHANGE}, PARENT,
                             created_at='2026-10-20T14:00:00Z', inputs={**GOOD, 'reflow_reserved': reserved['reserved'], 'reflow_cost': '0.5'})
    assert ev.conclude(report)['status'] == 'accepted_for_release'
    assert ev.permit_issue(evolution)['issued']
    publisher = port(f)
    publication, compatibility = build(publisher.basis(pid), 'publish')
    publication['schema']['consumer_ownership'] = 'target'
    assert forged(publisher, pid, publication, compatibility)['codes'] == ['schema_not_the_proposal']
    if redact:
        erase(admin, claim)
    args = dict(rationale='审核发布', idempotency_key='synthetic-relation-publication')
    out = port(f).publish(pid, **args)
    assert out['published'] is not redact
    rows = admin.execute("""select version,definition from ontology.relation_type_versions
                            where tenant_id=%s and relation_name='referred_by'""", (TENANT,)).fetchall()
    stored = {**CHANGE, 'relation_name': 'referred_by', 'version': 1, 'description': '', 'properties': [], 'origin': 'tenant_review'}
    assert rows == ([] if redact else [(1, stored)])
    assert candidates(admin)[cid][2] == ('pending_review' if redact else 'published')
    if not redact:
        with ConnectionPool(e['pg'], min_size=1, max_size=1) as pool:
            registry = PostgresOntologyRegistry(pool)
            loaded = registry.get_relation_type(TENANT, 'referred_by')
            assert loaded.origin == 'tenant_review'
            assert loaded.model_dump(mode='json') == rows[0][1]
            digest = schema_contract_digest(loaded)
            assert port(f).publish(pid, **args)['replayed']
            reloaded = registry.get_relation_type(TENANT, 'referred_by')
            assert reloaded.model_dump(mode='json') == rows[0][1]
            assert schema_contract_digest(reloaded) == digest
        assert out['objects_migrated'] == 0 and out['successor_actions'] == []
    assert admin.execute('select count(*) from ontology.relations').fetchone() == (0,)
