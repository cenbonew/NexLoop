import {useEffect,useState} from 'react';
import {useMutation,useQuery,useQueryClient} from '@tanstack/react-query';
import {BROWSER_REVIEW,DECISION_LABELS,KIND_LABELS,awaitingMessage,decide,decisionMessage,impactMessage,readAwaiting,readCandidate,readMergeTargets,type MergeTarget,readQueue,reviewError,type AwaitingItem,type CandidateDetail,type Decision,type Decisions,type QueueItem,type ReviewEndpoints} from './review-api';

const percent=(value:number)=>`${Math.round(value*100)}%`;

/** Merge targets: existing definitions of the same kind seen in recall / glue scores. */
export function mergeTargets(detail:CandidateDetail):string[]{
  const prefix=detail.kind==='relation_type'?'eios:relation_type:':detail.kind==='property'?'eios:property:':detail.kind==='vocabulary_value'?'nexloop:vocabulary:':detail.kind==='object_type'?'eios:object_type:':null;
  if(!prefix)return [];
  return [...new Set([detail.merge_scores.best_match_ref,...detail.recall.map(h=>h.ref)].filter((r):r is string=>!!r&&r.startsWith(prefix)))];
}

/** Without the governed human review Action the decisions are shown disabled with the reason. */
export function DisabledDecisions({decisions}:{decisions:Decisions}){
  return <div className="decisions" role="group" aria-label="审核决定">
    <div className="decision-actions">{decisions.actions.map(action=><button key={action} type="button" disabled aria-disabled="true" aria-describedby="decisions-disabled">{DECISION_LABELS[action]}</button>)}</div>
    <p id="decisions-disabled" role="status">未启用：审核决定需要受治理的人类审核 Action；当前不会提交任何决定。</p>
  </div>;
}

export function DecisionBar({detail,endpoints=BROWSER_REVIEW}:{detail:CandidateDetail;endpoints?:ReviewEndpoints}){
  if(!detail.decisions.enabled)return <DisabledDecisions decisions={detail.decisions}/>;
  return <DecisionForm key={`${endpoints.base}/${detail.candidate_id}/${detail.revision}`} detail={detail} endpoints={endpoints}/>;
}

function DecisionForm({detail,endpoints}:{detail:CandidateDetail;endpoints:ReviewEndpoints}){
  const cache=useQueryClient();
  const [rationale,setRationale]=useState('');
  const [selected,setSelected]=useState<MergeTarget>();
  const [input,setInput]=useState('');
  const [q,setQuery]=useState('');
  useEffect(()=>{
    const timer=setTimeout(()=>setQuery(input),250);
    return ()=>clearTimeout(timer);
  },[input]);
  const searchable=['relation_type','property','object_type','vocabulary_value'].includes(detail.kind)&&detail.decisions.actions.includes('merge_into');
  const search=useQuery({
    queryKey:['review-merge-targets',endpoints.base,detail.candidate_id,detail.revision,q],
    queryFn:()=>readMergeTargets(detail.candidate_id,q,endpoints),enabled:searchable,retry:false,gcTime:0,
  });
  const allowed=new Map(search.data?.recall.map(item=>[item.ref,item]));
  const options=new Map<string,MergeTarget>();
  const recalled=mergeTargets(detail);
  for(const ref of recalled){
    const item=allowed.get(ref);
    if(item)options.set(ref,item);
  }
  for(const item of search.data?.items??[])options.set(item.ref,item);
  // A new search page can omit a selection. Its independent recall list can also revoke a former hit.
  const revoked=selected&&search.isSuccess&&recalled.includes(selected.ref)&&!allowed.has(selected.ref);
  useEffect(()=>{if(revoked)setSelected(undefined);},[revoked]);
  if(selected&&!revoked&&!options.has(selected.ref))options.set(selected.ref,selected);
  const target=revoked?undefined:selected?.ref;
  const [key,setKey]=useState(()=>crypto.randomUUID());
  const mutation=useMutation({mutationFn:(decision:Decision)=>decide(detail.candidate_id,{decision,expected_revision:detail.revision,rationale,...(decision==='merge_into'?{merge_target_ref:target}:{})},`review-${key}-${decision}`,endpoints),
    retry:false,onSuccess:()=>{setKey(crypto.randomUUID());void cache.invalidateQueries({queryKey:['review-queue']});void cache.invalidateQueries({queryKey:['review-awaiting']});
      void cache.invalidateQueries({queryKey:['workbench','review']});void cache.invalidateQueries({queryKey:['workbench','review-decision']});}});
  const blocked=mutation.isPending||!rationale.trim();
  const impact=impactMessage(detail.kind,detail.derivation_impact);
  const unverified=detail.kind==='property'&&detail.derivation_impact===null;
  return <div className="decisions" role="group" aria-label="审核决定">
    {impact&&<p className="warning" role="note" id="approve-impact">{impact}</p>}
    {/* Owner walkthrough R56: each field on its own row and the decision buttons in their own spaced row, never one squeezed line. */}
    <div className="decision-field"><label htmlFor="decision-rationale">决定理由（必填，将写入审计记录）</label>
    <textarea id="decision-rationale" value={rationale} maxLength={2000} onChange={event=>setRationale(event.target.value)}/></div>
    {searchable&&<div className="decision-field">
      <label htmlFor="merge-target">并入的已有定义</label>
      <input id="merge-target" type="search" placeholder="搜索名称、显示名或别名" maxLength={200} value={input} onChange={event=>setInput(event.target.value)}/>
      {search.isError?<p role="alert">搜索失败，{reviewError(search.error)}</p>
        :search.isFetching||input!==q?<p role="status">正在搜索…</p>
        :!search.data?.items.length&&<p className="note">未找到匹配的已有定义。</p>}
      <div className="merge-options" role="radiogroup" aria-label="并入目标">
        {[...options.values()].map(item=><label className="choice-option" key={item.ref}>
          <input type="radio" name="merge-target" value={item.ref} checked={item.ref===target}
            onChange={()=>setSelected(item)} disabled={mutation.isPending}/>
          <span className="choice-text"><span>{item.display_name}{' '}
            {allowed.has(item.ref)&&<span>召回{detail.merge_scores.best_match_ref===item.ref?` · ${percent(detail.merge_scores.weighted_total)}`:''}</span>}
            {item.matched_alias&&<span> 别名：{item.matched_alias}</span>}
          </span><span className="choice-hint">{item.ref}</span></span>
        </label>)}
      </div>
    </div>}
    <div className="decision-actions">{detail.decisions.actions.map(action=><button key={action} type="button" disabled={blocked||(action==='merge_into'&&!target)||(action==='approve'&&(unverified||detail.relationApproved===true))}
      aria-describedby={action==='approve'&&impact?'approve-impact':undefined} onClick={()=>mutation.mutate(action)}>
      {mutation.isPending&&mutation.variables===action?'正在提交…':DECISION_LABELS[action]}</button>)}</div>
    {!rationale.trim()&&<p className="note">填写理由后才能提交决定。</p>}
    {mutation.isError&&<p role="alert">{reviewError(mutation.error)}</p>}
    {mutation.data&&<p role="status">{decisionMessage(mutation.data)}</p>}
  </div>;
}

export function CandidateView({detail,endpoints=BROWSER_REVIEW}:{detail:CandidateDetail;endpoints?:ReviewEndpoints}){
  return <article className="candidate" aria-labelledby="candidate-heading">
    <h3 id="candidate-heading">{KIND_LABELS[detail.kind]??detail.kind}：{detail.display_name}</h3>
    {detail.relation&&<section aria-label="关系定义">
      <p>关系名 {String(detail.relation.name)} · 反向名 {String(detail.relation.inverse_name)}</p>
      <p>源类型 {String(detail.relation.source_type??'待确认')} → 目标类型 {String(detail.relation.target_type??'待确认')} · 基数 {String(detail.relation.cardinality??'待确认')}</p>
      <p>{detail.relationApproved?'已批准送评，等待 Schema 评估和人工发布。':'批准后送交 Schema 评估，不会自动发布或创建关系实例。'}</p>
    </section>}
    <p className="note">依赖 Claim：{detail.dependent_claim_count} 条 · 粘合配置版本：{detail.config_version}</p>
    <h4>原文证据</h4>
    {detail.evidence.length?<ol className="evidence">{detail.evidence.map(e=><li key={e.claim_id}><q>{e.quote||'（推断，无原文）'}</q>
      <small>{e.span_start===null?'无原文片段':`消息 ${e.source_message_id} 第 ${e.span_start}–${e.span_end} 字符`} · 谓词：{e.predicate} · 状态：{e.resolution_state}</small></li>)}</ol>:<p className="note">没有可显示的原文证据。</p>}
    <h4>粘合分数</h4>
    <dl className="scores"><dt>词相似度</dt><dd>{percent(detail.merge_scores.lexical_similarity)}</dd><dt>核心词包含</dt><dd>{percent(detail.merge_scores.core_term_containment)}</dd>
      <dt>向量聚类</dt><dd>{percent(detail.merge_scores.vector_cluster)}</dd><dt>业务白名单</dt><dd>{percent(detail.merge_scores.rule_whitelist)}</dd>
      <dt>加权总分 / 阈值</dt><dd>{percent(detail.merge_scores.weighted_total)} / {percent(detail.merge_scores.threshold)}</dd>
      {detail.merge_scores.best_match_ref&&<><dt>最接近的已有定义</dt><dd>{detail.merge_scores.best_match_ref}</dd></>}</dl>
    <h4>召回结果</h4>
    {detail.recall.length?<ol>{detail.recall.map(h=><li key={h.ref+h.method}>{h.ref}（{h.method}，{percent(h.score)}）</li>)}</ol>:<p className="note">没有召回结果。</p>}
    <h4>相似候选</h4>
    {detail.similar.length?<ul>{detail.similar.map(s=><li key={s.candidate_id}>{s.display_name}（已并入本候选{s.merge_scores?`，相似度 ${percent(s.merge_scores.weighted_total)}`:''}）</li>)}</ul>:<p className="note">没有相似候选。</p>}
    {detail.cooldown&&<p role="status">同文本候选曾被拒绝，冷却期至 {new Date(detail.cooldown.cooldown_until).toLocaleString('zh-CN')}。</p>}
    <DecisionBar detail={detail} endpoints={endpoints}/>
  </article>;
}

export function QueueList({items,onSelect,selected}:{items:QueueItem[];onSelect:(id:string)=>void;selected:string}){
  if(!items.length)return <p className="note">审核队列为空。</p>;
  return <ul className="queue">{items.map(item=><li key={item.candidate_id}><button type="button" aria-pressed={item.candidate_id===selected} onClick={()=>onSelect(item.candidate_id)}>
    {KIND_LABELS[item.kind]??item.kind}：{item.display_name} · 依赖 {item.dependent_claim_count} 条 · 总分 {percent(item.merge_scores.weighted_total)}</button></li>)}</ul>;
}

export function AwaitingList({items}:{items:AwaitingItem[]}){
  if(!items.length)return null;
  return <section aria-labelledby="awaiting-heading"><h3 id="awaiting-heading">已决定，依赖 Claim 尚未应用</h3>
    <ul className="queue">{items.map(item=><li key={item.decision_id} role="status">{item.display_name}：{awaitingMessage(item)}</li>)}</ul></section>;
}

export function ReviewWorkbench(){
  const [selected,setSelected]=useState('');
  const queue=useQuery({queryKey:['review-queue'],queryFn:()=>readQueue(),retry:false});
  const detail=useQuery({queryKey:['review-candidate',selected],queryFn:()=>readCandidate(selected),enabled:!!selected,retry:false});
  const awaiting=useQuery({queryKey:['review-awaiting'],queryFn:()=>readAwaiting(),enabled:!!queue.data?.visible,retry:false});
  // No current review permission: the queue is not shown at all (AT-070).
  if(queue.data&&!queue.data.visible)return null;
  return <section className="review" aria-labelledby="review-heading"><h2 id="review-heading">候选定义审核</h2>
    {queue.isPending?<p role="status">正在读取审核队列…</p>:queue.isError?<p role="alert">{reviewError(queue.error)}</p>:queue.data?.visible&&<>
      <QueueList items={queue.data.items} selected={selected} onSelect={setSelected}/>
      <button type="button" onClick={()=>{void queue.refetch();void awaiting.refetch();}}>刷新队列</button></>}
    {awaiting.isError?<p role="alert">等待应用的决定暂时无法读取：{reviewError(awaiting.error)}</p>:awaiting.data&&<AwaitingList items={awaiting.data}/>}
    {selected&&(detail.isPending?<p role="status">正在读取候选详情…</p>:detail.isError?<p role="alert">{reviewError(detail.error)}</p>:detail.data&&<CandidateView detail={detail.data}/>)}
  </section>;
}
