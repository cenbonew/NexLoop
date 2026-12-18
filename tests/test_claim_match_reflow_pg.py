"""AT-069. Scheduled type reflow through the real claim-match feed and review definer."""
import pytest

from nexloop_eios import claim_match_worker
from nexloop_eios.claim_matching import MATCHER_VERSION,MatchConfiguration,ScriptedMatchProvider
from nexloop_eios.recall import RecallConfig
from test_browser_identity_reads import identity  # noqa: F401
from test_browser_session_creation import uow  # noqa: F401
from test_candidate_merge_pg import candidates
from test_claim_matching_pg import decision,env,resolution  # noqa: F401
from test_review_decisions_pg import TENANT,decisions,human,review  # noqa: F401
from test_review_type_actions_pg import create_capability,feed,match_worker,rematch,type_pending

pytestmark=pytest.mark.parametrize('env',[TENANT],indirect=True)


@pytest.mark.parametrize('action',['approve','merge_into'])
@pytest.mark.parametrize('dependent',[True,False])
def test_type_decision_reflows_on_matching_tick(review,monkeypatch,action,dependent):
    f=review
    admin=f['admin']
    claim,cid=type_pending(f)
    admin.execute("delete from runtime.nexloop_work_feed where feed='claim-match'")  # already matched by type_pending
    if not dependent:
        # The array must be nonempty (0070). Only claim: references are Claim dependencies.
        admin.execute("update ontology.nexloop_candidate_definitions set dependent_claims=array['evidence:synthetic'] where candidate_id=%s",(cid,))
    approve=action=='approve'
    if approve:create_capability(f)
    product='eios:object_type:Product'
    result=human(f).decide(candidate_id=cid,decision=action,expected_revision=candidates(admin)[cid][8],
        rationale='审核类型',idempotency_key='synthetic-type-tick-01',merge_target_ref=None if approve else product)
    assert result['reflow_status']=='pending' and feed(admin)==[]
    worker=match_worker(f,claim,suffix='-type-tick',pet_grants=approve)
    if not approve:
        worker.matcher.configuration=MatchConfiguration(edit_actions={'Consumer':('Consumer.edit',1)},create_actions={'Product':('Product.create',1)})
        worker.matcher.provider=ScriptedMatchProvider({claim:decision(type_ref=product,name='布丁')})
    monkeypatch.setattr(claim_match_worker,'REFLOW_INTERVAL_SECONDS',0)
    monkeypatch.setattr(claim_match_worker,'_reflow_started_at',None)
    first=worker.run_once()
    status,report=decisions(admin)[0][-2:]
    if not dependent:
        assert first['reflow']=={'done':1,'waiting':0}
        assert status=='done' and report['claims']==report['released']==[] and feed(admin)==[]
        return
    assert first['reflow']=={'done':0,'waiting':1}
    assert status=='waiting' and report['reason']=='awaiting_matching' and report['released']==[claim]
    assert feed(admin)==[(f['conversation'],'pending')] and resolution(admin,claim)=='unresolved'
    cause=('type:' if approve else 'merge:')+cid
    assert rematch(admin,claim)==(1,cause)
    second=worker.run_once()
    assert second['conversations']==1 and second['matched']==1 and second['reflow']=={'done':1,'waiting':0}
    assert resolution(admin,claim)=='awaiting_definition' and feed(admin)==[] and rematch(admin,claim)==(1,cause)
    assert decisions(admin)[0][-2]=='done'


def test_merge_releases_needs_resolution_only_after_authority_changes(review,monkeypatch):
    f=review
    admin=f['admin']
    claim,cid=type_pending(f)
    admin.execute("delete from runtime.nexloop_work_feed where feed='claim-match'")
    human(f).decide(candidate_id=cid,decision='merge_into',expected_revision=candidates(admin)[cid][8],
        rationale='合并类型',idempotency_key='synthetic-type-grants-01',merge_target_ref='eios:object_type:Product')
    monkeypatch.setattr(claim_match_worker,'REFLOW_INTERVAL_SECONDS',0)
    monkeypatch.setattr(claim_match_worker,'_reflow_started_at',None)
    worker=match_worker(f,claim,suffix='-merge-before',pet_grants=False)
    worker.matcher.provider=ScriptedMatchProvider({claim:decision()})
    worker.run_once()
    assert rematch(admin,claim)==(1,'merge:'+cid)
    assert worker.run_once()['conversations']==1
    assert resolution(admin,claim)=='needs_resolution' and feed(admin)==[]
    assert decisions(admin)[0][-1]['reason']=='awaiting_grants'
    assert worker.run_once()['reflow']=={'done':0,'waiting':1}
    assert rematch(admin,claim)==(1,'merge:'+cid) and feed(admin)==[]
    # Seeding a new service principal changes the tenant authority fingerprint.
    changed=match_worker(f,claim,suffix='-merge-after',pet_grants=False)
    assert changed.run_once()['reflow']=={'done':0,'waiting':1}
    assert rematch(admin,claim)==(2,'merge:'+cid) and feed(admin)==[(f['conversation'],'pending')]


def glue_after_review(f,monkeypatch,action):
    admin=f['admin']
    claim,original=type_pending(f)
    admin.execute("delete from runtime.nexloop_work_feed where feed='claim-match'")
    approve=action=='approve'
    if approve:create_capability(f)
    human(f).decide(candidate_id=original,decision=action,expected_revision=candidates(admin)[original][8],
        rationale='审核类型',idempotency_key='synthetic-glue-type-01',
        merge_target_ref=None if approve else 'eios:object_type:Product')
    worker=match_worker(f,claim,suffix='-glue-type',pet_grants=approve)
    # Keep Product in the synthetic recall set even after Pet is published.
    worker.matcher.recall.config=RecallConfig(top_k=50,candidate_limit=50)
    monkeypatch.setattr(claim_match_worker,'_reflow_due',lambda:True)
    assert worker.run_once()['reflow']=={'done':0,'waiting':1}
    first=(1,('type:' if approve else 'merge:')+original)
    assert rematch(admin,claim)==first
    # Separate the glue transaction from the next scheduled review tick.
    monkeypatch.setattr(claim_match_worker,'_reflow_due',lambda:False)
    worker.matcher.provider=ScriptedMatchProvider({claim:decision(new_type={'name':'Merchandise','display_name':'商品','description':'商品'})})
    tick=worker.run_once()
    assert tick['matched']==tick['conversations']==1
    candidate,=admin.execute("""select candidate_id from ontology.nexloop_claim_matches
        where claim_id=%s and matcher_version=%s and outcome='no_match'""",(claim,MATCHER_VERSION+';rematch:1')).fetchone()
    assert candidate!=original and candidates(admin)[candidate][1:4]==('object_type','merged','eios:object_type:Product')
    assert resolution(admin,claim)=='unresolved'
    return worker,claim,candidate,first


@pytest.mark.parametrize('action',['approve','merge_into'])
def test_glue_hands_type_back_to_matcher(review,monkeypatch,action):
    from test_data_health_pg import health
    f=review
    admin=f['admin']
    worker,claim,candidate,_=glue_after_review(f,monkeypatch,action)
    assert rematch(admin,claim)==(2,'merge:'+candidate)
    assert feed(admin)==[(f['conversation'],'pending')]
    admin.execute("update ontology.nexloop_review_decisions set decided_at=clock_timestamp()-interval '2 hours'")
    assert health(admin,TENANT)['reflow']['oldest_seconds']>=7200
    review_pass(worker)
    assert rematch(admin,claim)==(2,'merge:'+candidate)
    worker.matcher.configuration=MatchConfiguration(edit_actions={'Consumer':('Consumer.edit',1)},create_actions={'Product':('Product.create',1)})
    worker.matcher._schemas.clear()  # the earlier passes cached Product as not writable under the previous configuration
    worker.matcher.provider=ScriptedMatchProvider({claim:decision(type_ref='eios:object_type:Product',name='布丁')})
    monkeypatch.setattr(claim_match_worker,'_reflow_due',lambda:True)
    tick=worker.run_once()
    assert tick['matched']==1 and tick['reflow']=={'done':1,'waiting':0}
    assert worker.matcher.provider.calls==1 and resolution(admin,claim)=='awaiting_definition'
    assert admin.execute('select matcher_version from ontology.nexloop_claim_matches where claim_id=%s order by recorded_at',
        (claim,)).fetchall()==[(MATCHER_VERSION,),(MATCHER_VERSION+';rematch:1',),(MATCHER_VERSION+';rematch:2',)]
    assert decisions(admin)[0][-2]=='done' and feed(admin)==[]
    assert health(admin,TENANT)['reflow']['oldest_seconds']==0


def review_pass(worker):
    reflow=claim_match_worker.ReviewReflowWorker(worker.pool,worker.session,worker.signer,gluer=worker.gluer)
    report,=reflow.run_pending().values()
    assert report['status']=='waiting' and report['released']==[]


def legacy_strand(f,monkeypatch,action,*,pending=False):
    _,claim,candidate,first=glue_after_review(f,monkeypatch,action)
    admin=f['admin']
    # Restore only the two pieces of queue state absent from historical glue.
    admin.execute('update ontology.nexloop_claim_rematch set generation=%s,cause=%s where claim_id=%s',(*first,claim))
    if not pending:
        admin.execute("delete from runtime.nexloop_work_feed where feed='claim-match'")
    assert decisions(admin)[0][-2]=='waiting'
    return claim,candidate,first


@pytest.mark.parametrize('action',['approve','merge_into'])
def test_waiting_type_heals_once(review,monkeypatch,action):
    from test_review_decisions_pg import worker
    admin=review['admin']
    claim,candidate,_=legacy_strand(review,monkeypatch,action)
    reflow=worker(review,suffix='-heal-type')
    for turn,expected in enumerate(([claim],[],[])):
        assert list(reflow.run_pending().values())[0]['released']==expected
        assert decisions(admin)[0][-1]['released']==expected
        assert rematch(admin,claim)==(2,'merge:'+candidate)
        if turn<2:
            assert feed(admin)==[(review['conversation'],'pending')]
        if turn==1:
            # Even without a feed row the previous generation cannot qualify again.
            admin.execute("delete from runtime.nexloop_work_feed where feed='claim-match'")
    assert feed(admin)==[]


@pytest.mark.parametrize('excluded',['pending','superseded','erasing','corrected','simulated','older_merge','other_generation'])
def test_waiting_type_leaves_ineligible_claim_alone(review,monkeypatch,excluded):
    import hashlib
    from test_review_decisions_pg import worker
    admin=review['admin']
    claim,candidate,first=legacy_strand(review,monkeypatch,'merge_into',pending=excluded=='pending')
    if excluded=='superseded':
        admin.execute('update ontology.nexloop_claims set superseded_at=clock_timestamp() where claim_id=%s',(claim,))
    elif excluded=='erasing':
        admin.execute("update ontology.nexloop_claims set consumer_id='pseudonym:'||md5(claim_id) where claim_id=%s",(claim,))
    elif excluded=='corrected':
        correction=review['claims'].add('type-correction','养的宠物','小花',kind='correction')
        admin.execute('update ontology.nexloop_claims set corrects_claim_id=%s where claim_id=%s',(claim,correction))
        # Adding the correction Claim touches the claim-match feed (0093 trigger); only the correction filter is under test here.
        admin.execute("delete from runtime.nexloop_work_feed where feed='claim-match'")
    elif excluded=='simulated':
        other=hashlib.sha256(b'type-simulated-consumer').hexdigest()
        admin.execute('update ontology.nexloop_claims set consumer_id=%s where claim_id=%s',(other,claim))
        admin.execute("""insert into control.nexloop_consumer_personas(tenant_id,world,consumer_id,persona,revision,updated_by)
            values(%s,'real',%s,'simulated_agent',1,'synthetic')""",(TENANT,other))
    elif excluded=='older_merge':
        admin.execute("update ontology.nexloop_candidate_events set recorded_at=recorded_at-interval '1 day' where candidate_id=%s",(candidate,))
    elif excluded=='other_generation':
        first=(2,'merge:'+candidate)
        admin.execute('update ontology.nexloop_claim_rematch set generation=%s,cause=%s where claim_id=%s',(*first,claim))
    before=feed(admin)
    assert before==([(review['conversation'],'pending')] if excluded=='pending' else [])
    result=list(worker(review,suffix='-excluded-type').run_pending().values())[0]
    assert result['released']==[] and result['reason']=='awaiting_matching'
    assert rematch(admin,claim)==first and feed(admin)==before


def test_late_type_dependency_repoints_once(review,monkeypatch):
    worker,claim,candidate,_=glue_after_review(review,monkeypatch,'merge_into')
    admin=review['admin']
    # A later exact-text proposal attaches to the already merged candidate.
    late=[review['claims'].add('late-type-'+name,'商品',name,kind='user_statement',subject='entity',subject_text=name)
          for name in ('背包','手袋')]
    admin.execute("delete from runtime.nexloop_work_feed where feed='claim-match'")
    rows=worker.matcher.claims.read(conversation_id=review['conversation'])['statements']
    for row in rows:
        if row['claim_id'] in late:
            worker.matcher.provider.decisions[row['claim_id']]=worker.matcher.provider.decisions[claim]
            assert worker.matcher.match_claim(row)['candidate_id']==candidate
    outcomes=worker.gluer.repoint_merged()
    assert [(o.candidate_id,o.rematched) for o in outcomes]==[(candidate,{})]
    assert feed(admin)==[(review['conversation'],'pending')]
    assert worker.gluer.repoint_merged()==[]
    assert rematch(admin,claim)==(2,'merge:'+candidate)
    for cid in late:
        assert resolution(admin,cid)=='unresolved' and rematch(admin,cid)==(1,'merge:'+candidate)


def test_repeated_no_match_onto_the_same_merged_type_is_handed_off_once(review,monkeypatch):
    # The matcher answers no_match with the same new type again after the hand-off: exact-text dedupe attaches the Claim
    # to the already merged candidate. The glue must not re-release it (no new generation, no feed item, no model call loop).
    worker,claim,candidate,_=glue_after_review(review,monkeypatch,'merge_into')
    admin=review['admin']
    assert rematch(admin,claim)==(2,'merge:'+candidate) and feed(admin)==[(review['conversation'],'pending')]
    calls=worker.matcher.provider.calls
    tick=worker.run_once()
    assert tick['matched']==1 and worker.matcher.provider.calls==calls+1
    assert admin.execute("""select candidate_id from ontology.nexloop_claim_matches
        where claim_id=%s and matcher_version=%s and outcome='no_match'""",(claim,MATCHER_VERSION+';rematch:2')).fetchone()==(candidate,)
    assert resolution(admin,claim)=='awaiting_definition'
    assert rematch(admin,claim)==(2,'merge:'+candidate) and feed(admin)==[]
    assert worker.gluer.repoint_merged()==[]
    tick=worker.run_once()
    assert tick['matched']==0 and worker.matcher.provider.calls==calls+1
    assert rematch(admin,claim)==(2,'merge:'+candidate) and feed(admin)==[] and resolution(admin,claim)=='awaiting_definition'
