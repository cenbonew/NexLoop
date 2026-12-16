import {ApiError,refreshCsrf} from './api';

export type Score={lexical_similarity:number;core_term_containment:number;vector_cluster:number;rule_whitelist:number;weighted_total:number;best_match_ref?:string;threshold:number;config_version:string};
export type RecallHit={ref:string;method:string;score:number};
export type Decision='approve'|'merge_into'|'reject';
export type Decisions={enabled:boolean;reason:string;actions:Decision[]};
export type DecisionResult={replay:boolean;decision_id:string;outcome:'approved'|'rejected'|'merged'|'published'|'publication_failed';reflow_status:'none'|'pending'|'done'|'waiting';
  gate_failures:string[];schema_revision_after:string|null};
export type QueueItem={relationApproved?:boolean;relation?:Record<string,unknown>;candidate_id:string;kind:string;status:'pending_review';revision:number;display_name:string;recall:RecallHit[];merge_scores:Score;config_version:string;created_at:string;dependent_claim_count:number};
export type Evidence={claim_id:string;quote:string;source_message_id:string|null;span_start:number|null;span_end:number|null;predicate:string;resolution_state:string};
export type Similar={candidate_id:string;status:string;display_name:string;merge_scores:Score|null};
/** 0084: who would automatically read/write a new property once approved; null = could not be verified. */
export type DerivationImpact={applies:false}|{applies:true;type_name:string;property_group:string|null;restriction_configured:boolean;restricted:boolean;
  auto_access:{principal_id:string;operations:('read'|'edit')[]}[]};
export type CandidateDetail=QueueItem&{evidence:Evidence[];similar:Similar[];cooldown:{candidate_id:string;cooldown_until:string}|null;decisions:Decisions;derivation_impact:DerivationImpact|null};
/** forbidden: the queue is not visible to this session (no current ontology.schema.review). */
export type Queue={visible:false}|{visible:true;items:QueueItem[];decisions:Decisions};

/** Where the governed review routes live: the NX-046 browser realm (kept) or the workbench login realm (reviewers decide there). */
export type ReviewEndpoints={base:string;csrf:()=>Promise<string>};
export const BROWSER_REVIEW:ReviewEndpoints={base:'/api/v1/review',csrf:async()=>(await refreshCsrf()).csrf};
export const WORKBENCH_REVIEW:ReviewEndpoints={base:'/api/v1/workbench/review-decisions',csrf:async()=>{
  const response=await fetch('/api/v1/workbench/auth/csrf',{method:'POST',credentials:'same-origin',cache:'no-store'});
  if(!response.ok)throw new ApiError(response.status);
  const token=(await response.json() as {csrf_token?:unknown}).csrf_token;if(typeof token!=='string'||!token)throw new Error('响应无效');return token;}};

const uuid=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const kinds=['relation_type','object_type','property','vocabulary_value','alias','object_instance'];
function object(value:unknown):Record<string,unknown>{if(!value||typeof value!=='object'||Array.isArray(value))throw new Error('响应无效');return value as Record<string,unknown>;}
function text(value:unknown):string{if(typeof value!=='string'||!value)throw new Error('响应无效');return value;}
function unit(value:unknown):number{if(typeof value!=='number'||!Number.isFinite(value)||value<0||value>1)throw new Error('响应无效');return value;}
function count(value:unknown):number{if(!Number.isSafeInteger(value)||Number(value)<0)throw new Error('响应无效');return Number(value);}
function score(value:unknown):Score{const v=object(value);return {lexical_similarity:unit(v.lexical_similarity),core_term_containment:unit(v.core_term_containment),vector_cluster:unit(v.vector_cluster),
  rule_whitelist:unit(v.rule_whitelist),weighted_total:unit(v.weighted_total),...(v.best_match_ref===undefined?{}:{best_match_ref:text(v.best_match_ref)}),threshold:unit(v.threshold),config_version:text(v.config_version)};}
function decisions(value:unknown):Decisions{
  const v=object(value);
  if(typeof v.enabled!=='boolean'||!Array.isArray(v.actions))throw new Error('响应无效');
  return {enabled:v.enabled,reason:text(v.reason),actions:v.actions.map(a=>{if(a!=='approve'&&a!=='merge_into'&&a!=='reject')throw new Error('响应无效');return a;})};
}
function displayName(candidate:Record<string,unknown>):string{const proposed=object(candidate.proposed);return text(proposed.display_name);}
export function queueItem(value:unknown):QueueItem{
  const v=object(value);const candidate=object(v.candidate);
  if(!uuid.test(text(v.candidate_id))||!kinds.includes(text(v.kind))||v.status!=='pending_review'||!Number.isSafeInteger(v.revision)||!Number.isFinite(Date.parse(text(v.created_at))))throw new Error('响应无效');
  const recall=Array.isArray(candidate.recall)?candidate.recall.map(h=>{const r=object(h);return {ref:text(r.ref),method:text(r.method),score:unit(r.score)};}):[];
  return {candidate_id:text(v.candidate_id),kind:text(v.kind),status:'pending_review',revision:Number(v.revision),display_name:displayName(candidate),...(v.kind==='relation_type'?{relation:object(candidate.proposed),relationApproved:v.relation_approved===true}:{}),recall,
    merge_scores:score(v.merge_scores),config_version:text(v.config_version),created_at:text(v.created_at),dependent_claim_count:count(v.dependent_claim_count)};
}
export function derivationImpact(value:unknown):DerivationImpact|null{
  if(value===null||value===undefined)return null;
  const v=object(value);
  if(v.applies===false)return {applies:false};
  if(v.applies!==true||typeof v.restriction_configured!=='boolean'||typeof v.restricted!=='boolean'||!Array.isArray(v.auto_access)
    ||(v.property_group!==null&&typeof v.property_group!=='string'))throw new Error('响应无效');
  const auto_access=v.auto_access.map(raw=>{const a=object(raw);if(!Array.isArray(a.operations))throw new Error('响应无效');
    return {principal_id:text(a.principal_id),operations:a.operations.map(o=>{if(o!=='read'&&o!=='edit')throw new Error('响应无效');return o as 'read'|'edit';})};});
  if(v.restricted&&auto_access.length)throw new Error('响应无效');
  return {applies:true,type_name:text(v.type_name),property_group:v.property_group as string|null,restriction_configured:v.restriction_configured,restricted:v.restricted,auto_access};
}
export function candidateDetail(value:unknown):CandidateDetail{
  const v=object(value);if(!Array.isArray(v.evidence)||!Array.isArray(v.similar))throw new Error('响应无效');
  const evidence=v.evidence.map(raw=>{const e=object(raw);const start=e.span_start===null?null:count(e.span_start);const end=e.span_end===null?null:count(e.span_end);
    if((start===null)!==(end===null)||(start!==null&&end!==null&&end<=start)||typeof e.quote!=='string')throw new Error('响应无效');
    return {claim_id:text(e.claim_id),quote:e.quote,source_message_id:e.source_message_id===null?null:text(e.source_message_id),span_start:start,span_end:end,predicate:text(e.predicate),resolution_state:text(e.resolution_state)};});
  const similar=v.similar.map(raw=>{const s=object(raw);return {candidate_id:text(s.candidate_id),status:text(s.status),display_name:text(object(s.proposed).display_name),merge_scores:s.merge_scores===null?null:score(s.merge_scores)};});
  const cooldown=v.cooldown===null||v.cooldown===undefined?null:(()=>{const c=object(v.cooldown);return {candidate_id:text(c.candidate_id),cooldown_until:text(c.cooldown_until)};})();
  return {...queueItem(v),evidence,similar,cooldown,decisions:decisions(v.decisions),derivation_impact:derivationImpact(v.derivation_impact)};
}
async function request(path:string):Promise<unknown>{const response=await fetch(path,{credentials:'same-origin',cache:'no-store'});if(!response.ok)throw new ApiError(response.status);return response.json();}
export async function readQueue(limit=50,endpoints:ReviewEndpoints=BROWSER_REVIEW):Promise<Queue>{
  try{const v=object(await request(`${endpoints.base}/queue?limit=${limit}`));if(!Array.isArray(v.items))throw new Error('响应无效');return {visible:true,items:v.items.map(queueItem),decisions:decisions(v.decisions)};}
  catch(error){if(error instanceof ApiError&&error.status===403)return {visible:false};throw error;}
}
export async function readCandidate(candidateId:string,endpoints:ReviewEndpoints=BROWSER_REVIEW):Promise<CandidateDetail>{
  if(!uuid.test(candidateId))throw new Error('候选编号无效');
  return candidateDetail(await request(`${endpoints.base}/candidates/${candidateId}`));
}
export type MergeTarget={ref:string;display_name:string;matched_alias?:string};
function parseTarget(value:unknown):MergeTarget{
  const v=object(value);
  return {ref:text(v.ref),display_name:text(v.display_name),...(v.matched_alias===undefined?{}:{matched_alias:text(v.matched_alias)})};
}
export async function readMergeTargets(candidateId:string,q='',endpoints:ReviewEndpoints=BROWSER_REVIEW,limit=20){
  if(!uuid.test(candidateId))throw new Error('候选编号无效');
  const params=new URLSearchParams({q,limit:String(limit)});
  const v=object(await request(`${endpoints.base}/candidates/${candidateId}/merge-targets?${params}`));
  if(!Array.isArray(v.items)||!Array.isArray(v.recall))throw new Error('响应无效');
  return {items:v.items.map(parseTarget),recall:v.recall.map(parseTarget)};
}
export function decisionResult(value:unknown):DecisionResult{
  const v=object(value);const outcome=v.outcome;const reflow=v.reflow_status;
  if(typeof v.replay!=='boolean'||!uuid.test(text(v.decision_id))||!['approved','rejected','merged','published','publication_failed'].includes(String(outcome))||!['none','pending','done','waiting'].includes(String(reflow)))throw new Error('响应无效');
  const publication=v.publication===null||v.publication===undefined?null:object(v.publication);
  const gates=publication&&Array.isArray(publication.gate_failures)?publication.gate_failures.map(text):[];
  if(outcome==='publication_failed'&&!gates.length)throw new Error('响应无效');
  return {replay:v.replay,decision_id:text(v.decision_id),outcome:outcome as DecisionResult['outcome'],reflow_status:reflow as DecisionResult['reflow_status'],gate_failures:gates,
    schema_revision_after:publication&&typeof publication.schema_revision_after==='string'?publication.schema_revision_after:null};
}
export async function decide(candidateId:string,body:{decision:Decision;expected_revision:number;rationale:string;merge_target_ref?:string},idempotencyKey:string,endpoints:ReviewEndpoints=BROWSER_REVIEW):Promise<DecisionResult>{
  if(!uuid.test(candidateId))throw new Error('候选编号无效');
  if(!body.rationale.trim())throw new Error('请填写决定理由');
  const csrf=await endpoints.csrf();
  const response=await fetch(`${endpoints.base}/candidates/${candidateId}/decisions`,{method:'POST',credentials:'same-origin',cache:'no-store',
    headers:{'Content-Type':'application/json','X-CSRF-Token':csrf,'Idempotency-Key':idempotencyKey},body:JSON.stringify(body)});
  if(!response.ok)throw new ApiError(response.status);
  return decisionResult(await response.json());
}
export function decisionMessage(result:DecisionResult):string{
  const prefix=result.replay?'（重复提交，已返回首次结果）':'';
  if(result.outcome==='approved')return prefix+'已批准送评，须通过 Schema 评估并取得许可后人工发布。';
  if(result.outcome==='merged'&&result.reflow_status==='done')return prefix+'已并入关系类型并记录别名。';
  if(result.outcome==='rejected')return prefix+'已拒绝：依赖 Claim 保留为原文证据，同文本在冷却期内不再排队。';
  if(result.outcome==='merged')return prefix+'已并入已有定义：别名已记录，依赖 Claim 将由服务回流后自动应用。';
  if(result.outcome==='published')return prefix+`已发布（${result.schema_revision_after??'新版本'}）：依赖 Claim 仍为等待状态；新版本 Action 与新属性的授权经可信配置授予并完成回流后才会应用。`;
  return prefix+'发布未通过门槛，候选仍在审核队列：'+result.gate_failures.join('；');
}
export function reviewError(error:unknown):string{
  if(error instanceof ApiError){if(error.status===401)return '登录已失效，请重新登录。';if(error.status===403)return '你没有审核权限。';if(error.status===404)return '该候选已不在审核队列中。';if(error.status===422)return '请求无效。';
    if(error.status===409)return '候选已被处理或已更新，请刷新后重新审核。';if(error.status===501)return '审核决定未启用。';}
  if(error instanceof Error&&error.message==='请填写决定理由')return '请填写决定理由。';
  if(error instanceof Error&&error.message==='响应无效')return '审核数据格式无效，未显示任何内容。';
  return '审核服务暂不可用（权限或数据暂时无法核验），请稍后重试。';
}
export const GROUP_LABELS:Record<string,string>={demographics:'人口属性',needs_intent:'需求意图',purchase_behavior:'购买行为',preference:'偏好',pain_point:'痛点',
  spending_power:'消费能力',sentiment_attitude:'情感态度',lifestyle:'生活方式',channel_tech:'渠道与技术',other:'其他'};
const OPERATION_LABELS={read:'读',edit:'写'};
/** Approve warning for a new property: null when not applicable. Unverifiable impact is its own message (approve stays disabled). */
export function impactMessage(kind:string,impact:DerivationImpact|null):string|null{
  if(kind!=='property')return null;
  if(impact===null)return '无法核验批准后的服务主体自动读写影响，已暂停“批准发布”；请稍后刷新。';
  if(!impact.applies)return null;
  const group=impact.property_group?`“${GROUP_LABELS[impact.property_group]??impact.property_group}”（${impact.property_group}）`:'“未分组”';
  if(!impact.restriction_configured)return `该属性所属组：${group}。负责人尚未为 ${impact.type_name} 记录受限组决定，批准后不会有服务主体自动读写此属性。`;
  if(impact.restricted)return `该属性所属组：${group}，是受限组。批准后服务主体不会自动读写它，只能经可信配置逐对象授权。`;
  if(!impact.auto_access.length)return `该属性所属组：${group}，非受限组。当前没有服务主体的派生规则包含此组，批准后不会被自动读写。`;
  const who=impact.auto_access.map(a=>`${a.principal_id}（${a.operations.map(o=>OPERATION_LABELS[o]).join('、')}）`).join('；');
  return `注意：批准后，以下服务主体将自动读写全部 ${impact.type_name} 对象的此属性，无需逐对象授权：${who}。所属组：${group}，非受限组。`;
}
export const KIND_LABELS:Record<string,string>={relation_type:'新关系类型',object_type:'新对象类型',property:'新属性',vocabulary_value:'新词表值',alias:'别名',object_instance:'新实例'};
export const DECISION_LABELS:Record<string,string>={approve:'批准发布',merge_into:'并入已有定义',reject:'拒绝'};

export type AwaitingItem={decision_id:string;candidate_id:string;decision:Decision;outcome:'merged'|'published';display_name:string;reflow_status:'pending'|'waiting';reason:string|null;published_refs:string[];waiting_claim_count:number};
export function awaitingItem(value:unknown):AwaitingItem{
  const v=object(value);
  if(!uuid.test(text(v.decision_id))||!uuid.test(text(v.candidate_id))||!['merged','published'].includes(String(v.outcome))||!['pending','waiting'].includes(String(v.reflow_status))
    ||!['approve','merge_into','reject'].includes(String(v.decision))||!Array.isArray(v.published_refs)||(v.reason!==null&&v.reason!==undefined&&typeof v.reason!=='string'))throw new Error('响应无效');
  return {decision_id:text(v.decision_id),candidate_id:text(v.candidate_id),decision:v.decision as Decision,outcome:v.outcome as AwaitingItem['outcome'],display_name:text(v.display_name),
    reflow_status:v.reflow_status as AwaitingItem['reflow_status'],reason:(v.reason as string|null|undefined)??null,published_refs:v.published_refs.map(text),waiting_claim_count:count(v.waiting_claim_count)};
}
export async function readAwaiting(endpoints:ReviewEndpoints=BROWSER_REVIEW):Promise<AwaitingItem[]>{
  const v=object(await request(`${endpoints.base}/awaiting`));if(!Array.isArray(v.items))throw new Error('响应无效');return v.items.map(awaitingItem);
}
export function awaitingMessage(item:AwaitingItem):string{
  const what=item.outcome==='published'?'已发布':'已并入已有定义';
  if(item.reflow_status==='waiting'&&item.reason==='awaiting_grants')return `${what}，等待授权：新版本 Action 或新属性的授权尚未经可信配置授予，${item.waiting_claim_count} 条依赖 Claim 仍在等待。`;
  if(item.reflow_status==='waiting')return `${what}，回流未完成：${item.waiting_claim_count} 条依赖 Claim 尚未应用（${item.reason??'原因待核对'}）。`;
  return `${what}，等待服务回流：${item.waiting_claim_count} 条依赖 Claim 尚未应用。`;
}
