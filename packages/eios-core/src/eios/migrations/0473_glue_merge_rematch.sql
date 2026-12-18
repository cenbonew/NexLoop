-- AT-069: hand merged types to the normal matcher in the glue transaction.
create or replace function authz.nexloop_record_candidate_glue(p_digest text,p_world text,p_text text,p_signature text,p_payload text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare a jsonb:=authz.nexloop_assert_claim_match_authority(p_digest,p_world,p_text,p_signature,p_payload);c jsonb:=p_payload::jsonb;
 t text:=a->>'tenant_id';cand ontology.nexloop_candidate_definitions%rowtype;tgt ontology.nexloop_candidate_definitions%rowtype;
 cfg ontology.nexloop_merge_configurations%rowtype;rev bigint;alias_id text;claims text[];v_effects jsonb;conv text;fp text;
begin
 select * into cand from ontology.nexloop_candidate_definitions where tenant_id=t and world=p_world and candidate_id=c->>'candidate_id' for update;
 if not found then raise exception 'candidate unavailable' using errcode='42501';end if;
 -- A later Claim proposing the same text as an already merged candidate is attached
 -- there by exact-text dedupe (0070); it is re-pointed instead of left waiting.
 if cand.kind='relation_type' and c->>'to' is distinct from 'pending_review' then
  raise exception 'relation requires review' using errcode='42501';end if;
 if c->>'to'='repoint' then
  if cand.status<>'merged' then raise exception 'repoint requires a merged candidate' using errcode='42501';end if;
  select array_agg(substr(x,7)) into claims from unnest(cand.dependent_claims) x where x like 'claim:%';
  -- Historical dependencies survive later matches. Only the latest no_match can
  -- attach a late Claim to this merged type; leave other definitions alone.
  with moved as (
   update ontology.nexloop_claims cl set resolution_state='unresolved'
    where cl.tenant_id=t and cl.world=p_world and cl.claim_id=any(claims) and cl.resolution_state='awaiting_definition'
     and (cand.kind<>'object_type' or cand.candidate_id=(
      select case when m.outcome='no_match' then m.candidate_id end from ontology.nexloop_claim_matches m
       where m.tenant_id=t and m.world=p_world and m.claim_id=cl.claim_id
       order by m.recorded_at desc,m.matcher_version desc limit 1))
     -- One hand-off per Claim and merged type: if the matcher again answers no_match onto this same merged
     -- type, the Claim stays awaiting_definition instead of being re-released on every glue tick.
     and (cand.kind<>'object_type' or not exists(select 1 from ontology.nexloop_claim_rematch r
      where r.tenant_id=t and r.world=p_world and r.claim_id=cl.claim_id and r.cause='merge:'||cand.candidate_id))
    returning cl.claim_id)
  select array_agg(claim_id order by claim_id) into claims from moved;
 else
  if cand.status<>'staged' then return jsonb_build_object('replay',true,'status',cand.status,'candidate_id',cand.candidate_id);end if;
  select * into cfg from ontology.nexloop_merge_configurations where tenant_id=t and active;
  if not found or cfg.config_version is distinct from c->>'config_version' then raise exception 'merge configuration changed' using errcode='40001';end if;
  if jsonb_typeof(c->'merge_scores') is distinct from 'object' or c->'merge_scores'->>'config_version' is distinct from cfg.config_version then
   raise exception 'merge scores invalid' using errcode='22023';end if;
  if c->>'to'='superseded' then
   -- Similar open candidate: fold dependent Claims into it, keep this one as evidence.
   select * into tgt from ontology.nexloop_candidate_definitions where tenant_id=t and world=p_world and candidate_id=c->>'superseded_by'
    and candidate_id<>cand.candidate_id and kind=cand.kind and status in ('staged','pending_review') for update;
   if not found then raise exception 'dedupe target unavailable' using errcode='42501';end if;
   if (c->'merge_scores'->>'weighted_total')::numeric<cfg.dedupe_threshold then raise exception 'below dedupe threshold' using errcode='22023';end if;
   update ontology.nexloop_candidate_definitions set dependent_claims=(select array_agg(distinct x order by x) from unnest(tgt.dependent_claims||cand.dependent_claims) x),
    updated_at=clock_timestamp() where tenant_id=t and world=p_world and candidate_id=tgt.candidate_id;
   rev:=ontology.nexloop_candidate_transition(t,p_world,cand.candidate_id,cand.revision,'staged','superseded','service',a->>'principal_id','similar_candidate',
    jsonb_build_object('superseded_by',tgt.candidate_id,'merge_scores',c->'merge_scores','config_version',cfg.config_version));
   return jsonb_build_object('replay',false,'status','superseded','candidate_id',cand.candidate_id,'superseded_by',tgt.candidate_id);
  elsif c->>'to'='merged' then
   if cand.kind not in ('property','vocabulary_value','object_type') or c->>'merge_target_ref' is null
    or (c->'merge_scores'->>'weighted_total')::numeric<cfg.merge_threshold or c->'merge_scores'->>'best_match_ref' is distinct from c->>'merge_target_ref'
    or c->>'alias_text' is null or char_length(btrim(c->>'alias_text')) not between 1 and 200 then
    raise exception 'merge not admissible' using errcode='42501';end if;
   v_effects:=ontology.nexloop_candidate_merge_effects(t,p_world,cand.candidate_id,c->>'merge_target_ref',c->>'alias_text',cfg.config_version);
   alias_id:=v_effects->>'alias_id';
   rev:=ontology.nexloop_candidate_transition(t,p_world,cand.candidate_id,cand.revision,'staged','merged','service',a->>'principal_id','merge_threshold_reached',
    jsonb_build_object('merge_target_ref',c->>'merge_target_ref','merge_scores',c->'merge_scores','config_version',cfg.config_version,'alias_id',alias_id));
   select array_agg(x) into claims from jsonb_array_elements_text(v_effects->'claims') x;
  elsif c->>'to'='pending_review' then
   if (c->'merge_scores'->>'weighted_total')::numeric>=cfg.merge_threshold and cand.kind not in ('object_instance','relation_type') then
    raise exception 'merge threshold reached; not a review case' using errcode='22023';end if;
   rev:=ontology.nexloop_candidate_transition(t,p_world,cand.candidate_id,cand.revision,'staged','pending_review','service',a->>'principal_id',
    coalesce(c->>'reason','below_merge_threshold'),jsonb_build_object('merge_scores',c->'merge_scores','config_version',cfg.config_version));
   return jsonb_build_object('replay',false,'status','pending_review','candidate_id',cand.candidate_id);
  else
   raise exception 'glue verb invalid' using errcode='22023';
  end if;
 end if;

 -- Both the merge effects and repoint return the Claims they moved.
 if cand.kind='object_type' and cardinality(claims)>0 then
  fp:=authz.nexloop_tenant_authority_fingerprint(t);
  insert into ontology.nexloop_claim_rematch as r(tenant_id,world,claim_id,generation,cause,authority_fingerprint)
   select t,p_world,e,1,'merge:'||cand.candidate_id,fp from unnest(claims) e
  on conflict(tenant_id,world,claim_id) do update set generation=r.generation+1,cause=excluded.cause,authority_fingerprint=excluded.authority_fingerprint,released_at=clock_timestamp();
  for conv in select distinct cl.conversation_id from ontology.nexloop_claims cl where cl.tenant_id=t and cl.world=p_world and cl.claim_id=any(claims) loop
   perform authz.nexloop_work_feed_touch(t,p_world,'claim-match',conv,jsonb_build_object('conversation_id',conv));
  end loop;
 end if;
 if c->>'to'='repoint' then
  return jsonb_build_object('status','merged','candidate_id',cand.candidate_id,'claims',to_jsonb(coalesce(claims,'{}')));
 end if;
  return jsonb_build_object('replay',false,'status','merged','candidate_id',cand.candidate_id,'alias_id',alias_id,'claims',to_jsonb(coalesce(claims,'{}')));
end $$;

create or replace function authz.nexloop_review_reflow(p_digest text,p_world text,p_text text,p_signature text,p_payload text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare a jsonb:=authz.nexloop_assert_claim_match_authority(p_digest,p_world,p_text,p_signature,p_payload);c jsonb:=p_payload::jsonb;t text:=a->>'tenant_id';
 v_dec ontology.nexloop_review_decisions%rowtype;x ontology.nexloop_candidate_definitions%rowtype;ap ontology.nexloop_instance_approvals%rowtype;
 fp text;claims text[];eligible text[];healed text[];conv text;open_count integer;grant_wait integer;status text;report jsonb;v_cause text;v_reason text;o ontology.objects%rowtype;
begin
 if c->>'verb'='pending' then
  return coalesce((select jsonb_agg(jsonb_build_object('decision_id',d.decision_id,'candidate_id',d.candidate_id,'outcome',d.outcome,'publication',d.publication,
    'reflow_status',d.reflow_status,'kind',k.kind,'instance_object_id',i.object_id) order by d.decided_at,d.decision_id) from ontology.nexloop_review_decisions d
    join ontology.nexloop_candidate_definitions k on k.tenant_id=d.tenant_id and k.world=d.world and k.candidate_id=d.candidate_id
    left join ontology.nexloop_instance_approvals i on i.tenant_id=d.tenant_id and i.world=d.world and i.candidate_id=d.candidate_id
   where d.tenant_id=t and d.world=p_world and d.reflow_status in ('pending','waiting')),'[]'::jsonb);
 elsif c->>'verb'='record' then
  if c->>'status' not in ('done','waiting') or jsonb_typeof(c->'report') is distinct from 'object' then raise exception 'reflow record invalid' using errcode='22023';end if;
  update ontology.nexloop_review_decisions set reflow_status=c->>'status',reflow_report=c->'report',reflowed_at=clock_timestamp(),
   publication=case when publication is null then null else jsonb_set(publication,'{applied_claim_count}',to_jsonb(coalesce((c->'report'->>'applied')::integer,0))) end,
   record=case when record ? 'publication' then jsonb_set(record,'{publication,applied_claim_count}',to_jsonb(coalesce((c->'report'->>'applied')::integer,0))) else record end
   where tenant_id=t and world=p_world and decision_id=c->>'decision_id' and reflow_status in ('pending','waiting');
  if not found then raise exception 'reflow decision unavailable' using errcode='42501';end if;
  return jsonb_build_object('decision_id',c->>'decision_id','reflow_status',c->>'status');
 elsif c->>'verb'='instance_plan' then
  select * into v_dec from ontology.nexloop_review_decisions where tenant_id=t and world=p_world and decision_id=c->>'decision_id'
   and outcome='published' and reflow_status in ('pending','waiting') for update;
  if not found then raise exception 'reflow decision unavailable' using errcode='42501';end if;
  select * into ap from ontology.nexloop_instance_approvals where tenant_id=t and world=p_world and candidate_id=v_dec.candidate_id for update;
  if not found or ap.object_id is not null then raise exception 'reflow decision unavailable' using errcode='42501';end if;
  report:=ontology.nexloop_instance_create_plan(t,ap);
  if jsonb_array_length(report->'reasons')=0 then return report;end if;
  -- Not creatable as approved any more: back to human review with the reasons (never stuck in waiting).
  select * into x from ontology.nexloop_candidate_definitions where tenant_id=t and world=p_world and candidate_id=ap.candidate_id for update;
  v_reason:=left('returned_to_review: '||(select string_agg(value,', ') from jsonb_array_elements_text(report->'reasons')),500);
  update ontology.nexloop_candidate_definitions set status='pending_review',revision=revision+1,status_reason=v_reason,updated_at=clock_timestamp()
   where tenant_id=t and world=p_world and candidate_id=x.candidate_id and ontology.nexloop_candidate_definitions.status='published';
  if not found then raise exception 'candidate transition conflict' using errcode='40001';end if;
  insert into ontology.nexloop_candidate_events(tenant_id,world,candidate_id,from_status,to_status,actor_kind,actor_ref,reason,details)
   values(t,p_world,x.candidate_id,'published','pending_review','service','reflow:'||v_dec.decision_id,v_reason,
    jsonb_build_object('decision_id',v_dec.decision_id,'reasons',report->'reasons','approved_create_action',ap.create_action));
  delete from ontology.nexloop_instance_approvals where tenant_id=t and world=p_world and candidate_id=ap.candidate_id;
  update ontology.nexloop_review_decisions set reflow_status='done',reflowed_at=clock_timestamp(),
   reflow_report=jsonb_build_object('applied',0,'returned_to_review',true,'reasons',report->'reasons')
   where tenant_id=t and world=p_world and decision_id=v_dec.decision_id;
  return jsonb_build_object('returned_to_review',true,'reasons',report->'reasons','status','done');
 elsif c->>'verb'='instance_created' then
  select * into v_dec from ontology.nexloop_review_decisions where tenant_id=t and world=p_world and decision_id=c->>'decision_id'
   and outcome='published' and reflow_status in ('pending','waiting') for update;
  if not found then raise exception 'reflow decision unavailable' using errcode='42501';end if;
  select * into ap from ontology.nexloop_instance_approvals where tenant_id=t and world=p_world and candidate_id=v_dec.candidate_id for update;
  if not found then raise exception 'reflow decision unavailable' using errcode='42501';end if;
  select * into o from ontology.objects where tenant_id=t and world=p_world and type_name=ap.type_name and object_id=c->>'object_id';
  -- Only the governed object carrying exactly the approved identity can be bound.
  if not found or not (o.properties@>ap.identifying) or (ap.object_id is not null and ap.object_id<>o.object_id) then
   raise exception 'approved instance mismatch' using errcode='42501';end if;
  update ontology.nexloop_instance_approvals set object_id=o.object_id,created_at=coalesce(created_at,clock_timestamp())
   where tenant_id=t and world=p_world and candidate_id=ap.candidate_id;
  return jsonb_build_object('object_id',o.object_id,'type_name',ap.type_name);
 elsif c->>'verb' in ('release','release_type') then
  select * into v_dec from ontology.nexloop_review_decisions where tenant_id=t and world=p_world and decision_id=c->>'decision_id'
   and (outcome='published' or (c->>'verb'='release' and outcome='merged')) and reflow_status in ('pending','waiting') for update;
  if not found then raise exception 'reflow decision unavailable' using errcode='42501';end if;
  select * into x from ontology.nexloop_candidate_definitions where tenant_id=t and world=p_world and candidate_id=v_dec.candidate_id;
  if ((c->>'verb'='release_type' or v_dec.outcome='merged') and x.kind is distinct from 'object_type') or x.kind not in ('object_type','object_instance','property','vocabulary_value') then
   raise exception 'reflow decision unavailable' using errcode='42501';end if;
  if x.kind='object_instance' and not exists(select 1 from ontology.nexloop_instance_approvals i where i.tenant_id=t and i.world=p_world
    and i.candidate_id=x.candidate_id and i.object_id is not null) then
   raise exception 'approved instance not created yet' using errcode='42501';end if;
  v_cause:=case x.kind when 'object_type' then case when v_dec.outcome='merged' then 'merge:' else 'type:' end when 'object_instance' then 'instance:' else 'definition:' end||x.candidate_id;
  fp:=authz.nexloop_tenant_authority_fingerprint(t);
  select coalesce(array_agg(substr(v,7) order by v),'{}') into claims from unnest(x.dependent_claims) v where v like 'claim:%';
  -- Property / vocabulary publications re-point consumer Claims deterministically (0082); only entity Claims are released here.
  if x.kind in ('property','vocabulary_value') then
   select coalesce(array_agg(cl.claim_id),'{}') into claims from ontology.nexloop_claims cl where cl.tenant_id=t and cl.world=p_world
    and cl.claim_id=any(claims) and cl.subject_kind<>'consumer';
  end if;
  -- A later release can replace this decision's cause. Do not reclaim its
  -- generation on the next tick, even after the new feed item completes.
  -- First release per cause: Claims still waiting on this candidate. Again: a Claim the matcher left in
  -- needs_resolution under this cause, only after the authority changed.
  select coalesce(array_agg(cl.claim_id order by cl.claim_id),'{}') into eligible from ontology.nexloop_claims cl
   left join ontology.nexloop_claim_rematch r on r.tenant_id=cl.tenant_id and r.world=cl.world and r.claim_id=cl.claim_id
   where cl.tenant_id=t and cl.world=p_world and cl.claim_id=any(claims)
    and ((cl.resolution_state=case when v_dec.outcome='merged' then 'unresolved' else 'awaiting_definition' end and (r.claim_id is null or
      (r.cause<>v_cause and (x.kind<>'object_type' or r.released_at<v_dec.decided_at))))
     or (r.cause=v_cause and cl.resolution_state='needs_resolution' and r.authority_fingerprint<>fp));
  if cardinality(eligible)>0 then
   update ontology.nexloop_claims set resolution_state='unresolved' where tenant_id=t and world=p_world and claim_id=any(eligible);
   insert into ontology.nexloop_claim_rematch as r(tenant_id,world,claim_id,generation,cause,authority_fingerprint)
    select t,p_world,e,1,v_cause,fp from unnest(eligible) e
   on conflict(tenant_id,world,claim_id) do update set generation=r.generation+1,cause=excluded.cause,authority_fingerprint=excluded.authority_fingerprint,released_at=clock_timestamp();
  end if;
  -- Heal pre-handoff glue only. Use the transition event, since attaching
  -- another Claim also changes the candidate's updated_at.
  if x.kind='object_type' and v_dec.reflow_status='waiting' and p_world='real' then
   with stranded as (
    select cl.claim_id,r.generation,k.candidate_id from ontology.nexloop_claims cl
    join ontology.nexloop_claim_rematch r using(tenant_id,world,claim_id)
    join lateral (
     select m.outcome,m.candidate_id,m.matcher_version,m.recorded_at from ontology.nexloop_claim_matches m
      where m.tenant_id=t and m.world=p_world and m.claim_id=cl.claim_id
      order by m.recorded_at desc,m.matcher_version desc limit 1
    ) last_match on true
    join ontology.nexloop_candidate_definitions k on k.tenant_id=t and k.world=p_world and k.candidate_id=last_match.candidate_id
    where cl.tenant_id=t and cl.world=p_world and cl.claim_id=any(claims) and cl.resolution_state='unresolved'
     and last_match.outcome='no_match' and last_match.matcher_version ~ ('^nx020-matcher/[1-9][0-9]{0,3};rematch:'||r.generation||'$')
     and k.kind='object_type' and k.status='merged' and 'claim:'||cl.claim_id=any(k.dependent_claims)
     and exists(select 1 from ontology.nexloop_candidate_events ev where ev.tenant_id=t and ev.world=p_world
      and ev.candidate_id=k.candidate_id and ev.to_status='merged' and ev.recorded_at>last_match.recorded_at)
     and not exists(select 1 from runtime.nexloop_work_feed f where f.tenant_id=t and f.world=p_world
      and f.feed='claim-match' and f.item_key=cl.conversation_id and f.status='pending')
     and cl.superseded_at is null
     and not exists(select 1 from ontology.nexloop_claims corr where corr.tenant_id=t and corr.world=p_world and corr.corrects_claim_id=cl.claim_id)
     and not runtime.nexloop_consumer_erasing(t,p_world,cl.consumer_id)
     and runtime.nexloop_consumer_persona(t,p_world,cl.consumer_id)='real'
    order by cl.claim_id for update of cl
   ), bumped as (
    insert into ontology.nexloop_claim_rematch as cur(tenant_id,world,claim_id,generation,cause,authority_fingerprint)
     select t,p_world,s.claim_id,s.generation+1,'merge:'||s.candidate_id,fp from stranded s
    on conflict(tenant_id,world,claim_id) do update set generation=cur.generation+1,cause=excluded.cause,
     authority_fingerprint=excluded.authority_fingerprint,released_at=clock_timestamp()
     where cur.generation=excluded.generation-1
    returning claim_id)
   select coalesce(array_agg(claim_id order by claim_id),'{}') into healed from bumped;
   eligible:=eligible||healed;
  end if;
  if cardinality(eligible)>0 then
   for conv in select distinct cl.conversation_id from ontology.nexloop_claims cl where cl.tenant_id=t and cl.world=p_world and cl.claim_id=any(eligible) loop
    perform authz.nexloop_work_feed_touch(t,p_world,'claim-match',conv,jsonb_build_object('conversation_id',conv));
   end loop;
  end if;
  select count(*) filter(where cl.resolution_state='unresolved'),count(*) filter(where cl.resolution_state='needs_resolution')
   into open_count,grant_wait from ontology.nexloop_claims cl where cl.tenant_id=t and cl.world=p_world and cl.claim_id=any(claims);
  status:=case when open_count+grant_wait=0 then 'done' else 'waiting' end;
  report:=jsonb_build_object('applied',0,'released',to_jsonb(eligible),'claims',to_jsonb(claims),
   'reason',case when open_count>0 then 'awaiting_matching' when grant_wait>0 then 'awaiting_grants' else null end);
  -- Property / vocabulary decisions keep their 0082 reflow status (consumer Claims may still wait for grants).
  if x.kind in ('object_type','object_instance') then
   update ontology.nexloop_review_decisions set reflow_status=status,reflow_report=jsonb_strip_nulls(report),reflowed_at=clock_timestamp()
    where tenant_id=t and world=p_world and decision_id=v_dec.decision_id;
  end if;
  return jsonb_strip_nulls(report)||jsonb_build_object('status',status);
 end if;
 raise exception 'reflow verb invalid' using errcode='22023';
end $$;

do $grants$
declare f text;
begin
 foreach f in array array['authz.nexloop_record_candidate_glue(text,text,text,text,text)','authz.nexloop_review_reflow(text,text,text,text,text)'] loop
  execute 'alter function '||f||' owner to nexloop_owner';
  execute 'revoke all on function '||f||' from public,nexloop_api,nexloop_domain_worker,nexloop_action_worker,nexloop_scheduler,nexloop_identity,nexloop_configurator';
 end loop;
end $grants$;
grant execute on function authz.nexloop_review_reflow(text,text,text,text,text) to nexloop_domain_worker;
grant execute on function authz.nexloop_record_candidate_glue(text,text,text,text,text) to nexloop_domain_worker;
