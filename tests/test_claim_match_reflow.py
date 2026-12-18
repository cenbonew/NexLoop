"""Review reflow scheduling, redaction and per-decision fault isolation."""
from types import SimpleNamespace

import pytest

from nexloop_eios import claim_match_worker as service
from nexloop_eios.review_actions import ReviewReflowWorker


def tick():
    matcher=SimpleNamespace(process_conversation=lambda key:{'matches':{'claim':{}},'applied':{'proposal':'applied'}})
    worker=service.ClaimMatchWorker(None,SimpleNamespace(run_context=None),None,matcher=matcher,
        gluer=SimpleNamespace(process_staged=lambda:[]))
    worker.feed=SimpleNamespace(claim=lambda **kw:[{'payload':{'conversation_id':'conversation'},'item_key':'key','fence':1}],
        complete=lambda **kw:'completed')
    worker._settled=lambda item:False
    return worker.run_once()


def test_interval_survives_worker_rebuild_and_batch_failure(monkeypatch,caplog):
    now=0
    monkeypatch.setattr(service,'time',SimpleNamespace(monotonic=lambda:now))
    monkeypatch.setattr(service,'_reflow_started_at',None)
    calls=[]

    def pending(self):
        calls.append(now)
        if len(calls)==1:raise RuntimeError('sensitive text')
        return {'a':{'status':'done','claims':['private']},'b':{'status':'waiting'}}

    monkeypatch.setattr(ReviewReflowWorker,'run_pending',pending)
    summary=tick()
    assert summary['reflow']=='failed'
    assert summary['conversations']==summary['matched']==summary['applied']==1
    assert 'RuntimeError' in caplog.text and 'sensitive text' not in caplog.text
    now=service.REFLOW_INTERVAL_SECONDS-1
    assert 'reflow' not in tick() and calls==[0]
    now+=1
    assert tick()['reflow']=={'done':1,'waiting':1} and calls==[0,now]


@pytest.mark.parametrize('verb,error,reason',[
    ('release',PermissionError,'awaiting_grants'),('instance_plan',ValueError,'reflow_error')])
def test_failed_decision_and_failed_record_do_not_block_later_decisions(verb,error,reason):
    gluer=SimpleNamespace(indexer=SimpleNamespace(index_object_type=lambda owner:None))
    worker=ReviewReflowWorker(None,None,None,gluer=gluer)
    published={'outcome':'published','kind':'object_type','publication':{'published_refs':['eios:object_type:Pet']}}
    failing=dict(published,kind='object_instance' if verb=='instance_plan' else 'object_type')
    recorded=[]

    def call(function,payload):
        if payload['verb']=='pending':
            return [dict(failing,decision_id='first'),dict(failing,decision_id='second'),dict(published,decision_id='last')]
        if payload['decision_id']=='last':
            assert payload['verb']=='release'
            return {'status':'done'}
        if payload['verb']=='record':
            if payload['decision_id']=='first':raise RuntimeError()
            recorded.append(payload)
            return {}
        assert payload['verb']==verb
        raise error('sensitive text')

    worker.port.call=call
    results=worker.run_pending()
    assert set(results)=={'second','last'} and results['last']=={'status':'done'}
    report={'reason':reason,'error':error.__name__,'claims':{},'applied':0}
    assert recorded==[{'verb':'record','decision_id':'second','status':'waiting','report':report}]
    assert results['second']=={'status':'waiting',**report}


def test_type_merge_indexes_alias_then_releases_without_direct_repoint():
    from nexloop_eios.candidate_merge import CandidateGluer

    calls=[]
    item={'decision_id':'d','candidate_id':'c','kind':'object_type','outcome':'merged'}
    candidate=dict(item,merge_target_ref='eios:object_type:Product',candidate={'proposed':{'display_name':'商品'}})
    alias={'canonical_ref':candidate['merge_target_ref'],'alias_text':'商品','alias_id':'alias'}
    indexer=SimpleNamespace(index_alias=lambda *args:calls.append(args))
    gluer=CandidateGluer(None,None,None,indexer=indexer,matcher=None,provider=None)
    gluer._read=lambda payload:[candidate] if payload['verb']=='candidates' else [alias]
    recorded=[]
    gluer._record=lambda payload:recorded.append(payload) or {'claims':[]}
    assert gluer.repoint_merged()==[]
    assert recorded==[{'candidate_id':'c','to':'repoint'}]
    assert gluer._rematch(candidate,candidate['merge_target_ref'],['late'])=={}
    worker=ReviewReflowWorker(None,None,None,gluer=gluer)

    def call(function,payload):
        if payload['verb']=='pending':return [item]
        calls.append(payload)
        return {'status':'waiting','reason':'awaiting_matching'}

    worker.port.call=call
    assert worker.run_pending()=={'d':{'status':'waiting','reason':'awaiting_matching'}}
    assert calls==[('alias',candidate['merge_target_ref'],'商品'),{'verb':'release','decision_id':'d'}]
