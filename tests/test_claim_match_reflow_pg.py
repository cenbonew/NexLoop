"""AT-069. Scheduled type reflow through the real claim-match feed and review definer."""
import pytest

from nexloop_eios import claim_match_worker
from nexloop_eios.claim_matching import MatchConfiguration,ScriptedMatchProvider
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
