-- ADR-050 / NX-040. Existing signed entry points keep their ACLs. No new application grants.
alter table ontology.nexloop_candidate_definitions drop constraint nexloop_candidate_definitions_kind_check,
 add constraint nexloop_candidate_definitions_kind_check check(kind in ('object_type','property','vocabulary_value','alias','object_instance','relation_type'));
alter table ontology.nexloop_review_decisions drop constraint nexloop_review_decisions_outcome_check,
 add constraint nexloop_review_decisions_outcome_check check(outcome in ('approved','rejected','merged','published','publication_failed'));

-- Locate the unnamed parent-version invariant independently of other CHECK numbering.
do $parent$
declare k name;
begin
 select conname into strict k from pg_constraint where conrelid='ontology.nexloop_schema_proposals'::regclass and contype='c'
  and pg_get_constraintdef(oid) like '%add_object_type%' and pg_get_constraintdef(oid) like '%parent_schema_version%';
 execute format('alter table ontology.nexloop_schema_proposals drop constraint %I',k);
end $parent$;
alter table ontology.nexloop_schema_proposals drop constraint nexloop_schema_proposals_operation_check,
 drop constraint nexloop_schema_proposals_target_ref_check,
 add constraint nexloop_schema_proposals_operation_check check(operation in ('add_optional_property','add_vocabulary_value','add_object_type','add_relation_type')),
 add constraint nexloop_schema_proposals_target_ref_check check(target_ref~'^eios:(object_type|property|relation_type):[A-Za-z][A-Za-z0-9_.]{0,200}$'
  and ((operation='add_relation_type')=(target_ref='eios:relation_type:'||type_name))),
 add constraint nexloop_schema_proposals_new_parent check((operation in ('add_object_type','add_relation_type'))=(parent_schema_version=0));

create function ontology.nexloop_relation_matches(p jsonb,d jsonb) returns boolean
 language sql immutable set search_path=pg_catalog,pg_temp as $$
 select coalesce(p->>'source_type'=d->>'source_type' and p->>'target_type'=d->>'target_type'
  and p->>'cardinality'=d->>'cardinality',false)
$$;
revoke all on function ontology.nexloop_relation_matches(jsonb,jsonb) from public;
alter function ontology.nexloop_relation_matches(jsonb,jsonb) owner to nexloop_owner;

-- Serialize both writers. Legacy system profiles retain their original naming rules among themselves.
create function ontology.nexloop_relation_namespace_guard() returns trigger
 language plpgsql set search_path=pg_catalog,pg_temp as $$
begin
 perform pg_advisory_xact_lock(hashtextextended('relation-types:'||new.tenant_id,0));
 if exists(select 1 from ontology.relation_type_versions r where r.tenant_id=new.tenant_id
  and (new.definition->>'origin'='tenant_review' or r.definition->>'origin'='tenant_review')
  and array[r.relation_name,r.definition->>'inverse_name'] && array[new.relation_name,new.definition->>'inverse_name']) then
  raise exception 'relation name occupied' using errcode='23505';end if;
 return new;
end $$;
revoke all on function ontology.nexloop_relation_namespace_guard() from public;
alter function ontology.nexloop_relation_namespace_guard() owner to nexloop_owner;
create trigger nexloop_relation_namespace_guard before insert on ontology.relation_type_versions
 for each row execute function ontology.nexloop_relation_namespace_guard();

-- NX-029 redacts Claim values in place. Remove derived free text and invalidate prior approval.
create function ontology.nexloop_relation_candidate_redact() returns trigger
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare cid text;prior text:=current_setting('eios.tenant_id',true);
begin
 perform set_config('eios.tenant_id',new.tenant_id,true);
 for cid in update ontology.nexloop_candidate_definitions d set
  candidate=jsonb_set(d.candidate,'{proposed}','{"name":"erased","display_name":"已擦除","source_type":null,"target_type":null,"cardinality":null,"inverse_name":"removed"}'),
  revision=d.revision+1,status_reason='source_erased',updated_at=clock_timestamp()
  where d.tenant_id=new.tenant_id and d.world=new.world and d.kind='relation_type' and 'claim:'||new.claim_id=any(d.dependent_claims)
  returning d.candidate_id loop
  delete from ontology.nexloop_definition_aliases where tenant_id=new.tenant_id and world=new.world and candidate_id=cid;
 end loop;
 perform set_config('eios.tenant_id',coalesce(prior,''),true);
 return new;
end $$;
revoke all on function ontology.nexloop_relation_candidate_redact() from public;
alter function ontology.nexloop_relation_candidate_redact() owner to nexloop_owner;
create trigger nexloop_relation_candidate_redact after update of value on ontology.nexloop_claims
 for each row when (new.value ? 'erased' and not (old.value ? 'erased')) execute function ontology.nexloop_relation_candidate_redact();


create or replace function runtime.nexloop_schema_change_valid(p_operation text,p_type text,p_change jsonb) returns boolean
 language sql immutable set search_path=pg_catalog,pg_temp as $$
 select coalesce(case p_operation
  when 'add_relation_type' then p_type~'^[a-z][a-z0-9_]{0,63}$'
   and (select array_agg(k order by k) from jsonb_object_keys(p_change) k)=array['cardinality','inverse_name','source_type','target_type']
   and p_change->>'inverse_name'~'^[a-z][a-z0-9_]{0,63}$' and p_change->>'inverse_name'<>p_type
   and p_change->>'source_type'~'^[A-Za-z][A-Za-z0-9_]{0,127}$' and p_change->>'target_type'~'^[A-Za-z][A-Za-z0-9_]{0,127}$'
   and p_change->>'cardinality' in ('one_to_one','one_to_many','many_to_one','many_to_many')
  when 'add_optional_property' then runtime.nexloop_schema_optional_property_valid(p_change)
  when 'add_vocabulary_value' then (select array_agg(k order by k) from jsonb_object_keys(p_change) k)=array['property_name','value']
   and p_change->>'property_name'~'^[a-z][a-z0-9_]{0,63}$' and jsonb_typeof(p_change->'value')='string' and char_length(p_change->>'value') between 1 and 200
  when 'add_object_type' then (select array_agg(k order by k) from jsonb_object_keys(p_change) k)=array['properties']
   and jsonb_typeof(p_change->'properties')='array' and jsonb_array_length(p_change->'properties') between 1 and 64
   and not exists(select 1 from jsonb_array_elements(p_change->'properties') e where jsonb_typeof(e)<>'object'
     or (select array_agg(k order by k) from jsonb_object_keys(e) k) is distinct from array['property_name','value_type']
     or e->>'property_name'!~'^[a-z][a-z0-9_]{0,63}$' or e->>'value_type' not in ('string','integer','number','boolean','datetime'))
   and (select count(distinct e->>'property_name') from jsonb_array_elements(p_change->'properties') e)=jsonb_array_length(p_change->'properties')
  else false end,false)
$$;

create function ontology.nexloop_relation_candidate_gates(t text,x ontology.nexloop_candidate_definitions,n text,ch jsonb,approved boolean)
 returns text[] language plpgsql stable set search_path=pg_catalog,pg_temp as $$
begin
 if x.tenant_id is distinct from t or x.world is distinct from 'real' or x.kind is distinct from 'relation_type'
  or x.status is distinct from 'pending_review' or x.candidate->'proposed'->>'name' is distinct from n
  or (x.candidate->'proposed')-'display_name'-'name' is distinct from ch
  or runtime.nexloop_schema_change_valid('add_relation_type',n,ch) is not true then return array['relation_incomplete'];end if;
 if exists(select 1 from unnest(x.dependent_claims) ref where not exists(
  select 1 from ontology.nexloop_claims cl where cl.tenant_id=t and cl.world='real' and 'claim:'||cl.claim_id=ref
   and not (cl.value ? 'erased') and (cl.consumer_id is null or not runtime.nexloop_consumer_erasing(t,'real',cl.consumer_id)))) then
  return array['source_erased'];end if;
 if approved and not exists(select 1 from ontology.nexloop_review_decisions d where d.tenant_id=t and d.world='real'
  and d.candidate_id=x.candidate_id and d.expected_revision=x.revision and d.decision='approve' and d.outcome='approved') then
  return array['approval_missing'];end if;
 if exists(select 1 from unnest(array[ch->>'source_type',ch->>'target_type']) endpoint where not exists(
  select 1 from ontology.object_type_versions o where o.tenant_id=t and o.type_name=endpoint)) then return array['endpoint_unpublished'];end if;
 -- Reserve ADR-038 catalog names even before the configurator installs the profiles.
 if array[n,ch->>'inverse_name'] && array['assessment_evidence', 'assessments', 'assignment_control', 'assignment_for_message', 'assignment_goal', 'assignment_of', 'assignment_step', 'assignments', 'commercial_record_of', 'commercial_records', 'commitment_for_goal', 'commitment_to', 'commitments', 'consumer_links', 'consumer_offerings', 'control_of', 'conversation_of', 'conversations', 'effect_controls', 'goal_of', 'goals', 'incentive_offering_of', 'incentive_offering_ref', 'incentive_offerings', 'message_assignments', 'message_in', 'messages', 'owned_by', 'ownerships', 'plan_step_of', 'plan_steps', 'role_link_of', 'role_link_role', 'role_links', 'role_scopes', 'scope_for_consumer', 'scope_of_role', 'scopes', 'service_offering_of', 'service_offering_ref', 'service_offerings', 'step_in_goal', 'step_under_control', 'steps', 'superseded_by', 'supersedes'] then
  return array['relation_name_taken'];end if;
 if exists(select 1 from ontology.relation_type_versions r where r.tenant_id=t
  and array[r.relation_name,r.definition->>'inverse_name'] && array[n,ch->>'inverse_name']) then return array['relation_name_taken'];end if;
 return '{}'::text[];
end $$;
revoke all on function ontology.nexloop_relation_candidate_gates(text,ontology.nexloop_candidate_definitions,text,jsonb,boolean) from public;
alter function ontology.nexloop_relation_candidate_gates(text,ontology.nexloop_candidate_definitions,text,jsonb,boolean) owner to nexloop_owner;


create or replace function ontology.nexloop_candidate_merge_effects(p_tenant text,p_world text,p_candidate text,p_target text,p_alias text,p_config text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare cand ontology.nexloop_candidate_definitions%rowtype;v_alias text;claims text[];
begin
 select * into cand from ontology.nexloop_candidate_definitions where tenant_id=p_tenant and world=p_world and candidate_id=p_candidate for update;
 if not found then raise exception 'candidate unavailable' using errcode='42501';end if;
 if cand.kind not in ('property','vocabulary_value','object_type','relation_type') then
  raise exception 'instance merge requires identity resolution, not an alias' using errcode='42501';end if;
 if p_target is null or p_target!~'^[A-Za-z][A-Za-z0-9_.-]*:[^\s]+$' or p_alias is null or char_length(btrim(p_alias)) not between 1 and 200 then
  raise exception 'merge effects invalid' using errcode='22023';end if;
 v_alias:='alias-'||left(encode(sha256(convert_to(p_tenant||'|'||p_world||'|'||p_target||'|'||btrim(p_alias),'UTF8')),'hex'),32);
 insert into ontology.nexloop_definition_aliases(tenant_id,world,alias_id,alias_text,canonical_ref,candidate_id,config_version)
  values(p_tenant,p_world,v_alias,btrim(p_alias),p_target,cand.candidate_id,coalesce(p_config,'review')) on conflict do nothing;
 if cand.kind='relation_type' then return jsonb_build_object('alias_id',v_alias,'claims','[]'::jsonb);end if;
 select array_agg(substr(x,7)) into claims from unnest(cand.dependent_claims) x where x like 'claim:%';
 select array_agg(claim_id order by claim_id) into claims from ontology.nexloop_claims where tenant_id=p_tenant and world=p_world and claim_id=any(claims)
  and resolution_state='awaiting_definition';
 update ontology.nexloop_claims set resolution_state='unresolved' where tenant_id=p_tenant and world=p_world and claim_id=any(claims);
 return jsonb_build_object('alias_id',v_alias,'claims',to_jsonb(coalesce(claims,'{}')));
end $$;

create or replace function authz.nexloop_read_candidate_glue(p_digest text,p_world text,p_text text,p_signature text,p_payload text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare a jsonb:=authz.nexloop_assert_claim_match_authority(p_digest,p_world,p_text,p_signature,p_payload);c jsonb:=p_payload::jsonb;t text:=a->>'tenant_id';
begin
 if c->>'verb'='configuration' then
  return (select to_jsonb(x)-'tenant_id' from ontology.nexloop_merge_configurations x where x.tenant_id=t and x.active);
 elsif c->>'verb'='candidates' then
  return coalesce((select jsonb_agg(to_jsonb(x)-'tenant_id' order by x.created_at,x.candidate_id) from ontology.nexloop_candidate_definitions x
   where x.tenant_id=t and x.world=p_world and (c->'status' is null or x.status=any(array(select jsonb_array_elements_text(c->'status'))))),'[]'::jsonb);
 elsif c->>'verb'='relation_targets' then
  return coalesce((select jsonb_object_agg('eios:relation_type:'||r.relation_name,jsonb_build_array(r.relation_name))
   from ontology.nexloop_candidate_definitions d join ontology.relation_type_versions r on r.tenant_id=d.tenant_id
   where d.tenant_id=t and d.world=p_world and d.candidate_id=c->>'candidate_id' and d.kind='relation_type' and d.status='staged'
    and ontology.nexloop_relation_matches(d.candidate->'proposed',r.definition)
    and r.version=(select max(v.version) from ontology.relation_type_versions v where v.tenant_id=t and v.relation_name=r.relation_name)),'{}'::jsonb);
 elsif c->>'verb'='aliases' then
  return coalesce((select jsonb_agg(jsonb_build_object('alias_id',x.alias_id,'alias_text',x.alias_text,'canonical_ref',x.canonical_ref) order by x.alias_id)
   from ontology.nexloop_definition_aliases x where x.tenant_id=t and x.world=p_world),'[]'::jsonb);
 elsif c->>'verb'='claims' then
  -- Locator only: Claim content is read through the Conversation-READ view (NX-019).
  return coalesce((select jsonb_agg(jsonb_build_object('claim_id',x.claim_id,'conversation_id',x.conversation_id) order by x.claim_id)
   from ontology.nexloop_claims x where x.tenant_id=t and x.world=p_world and x.claim_id=any(array(select jsonb_array_elements_text(c->'claim_ids')))),'[]'::jsonb);
 end if;
 raise exception 'glue read verb invalid' using errcode='22023';
end $$;

create or replace function authz.nexloop_record_candidate_glue(p_digest text,p_world text,p_text text,p_signature text,p_payload text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare a jsonb:=authz.nexloop_assert_claim_match_authority(p_digest,p_world,p_text,p_signature,p_payload);c jsonb:=p_payload::jsonb;
 t text:=a->>'tenant_id';cand ontology.nexloop_candidate_definitions%rowtype;tgt ontology.nexloop_candidate_definitions%rowtype;
 cfg ontology.nexloop_merge_configurations%rowtype;rev bigint;alias_id text;claims text[];v_effects jsonb;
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
  select array_agg(claim_id) into claims from ontology.nexloop_claims where tenant_id=t and world=p_world and claim_id=any(claims) and resolution_state='awaiting_definition';
  update ontology.nexloop_claims set resolution_state='unresolved' where tenant_id=t and world=p_world and claim_id=any(claims);
  return jsonb_build_object('status','merged','candidate_id',cand.candidate_id,'claims',to_jsonb(coalesce(claims,'{}')));
 end if;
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
  return jsonb_build_object('replay',false,'status','merged','candidate_id',cand.candidate_id,'alias_id',alias_id,'claims',to_jsonb(coalesce(claims,'{}')));
 elsif c->>'to'='pending_review' then
  if (c->'merge_scores'->>'weighted_total')::numeric>=cfg.merge_threshold and cand.kind not in ('object_instance','relation_type') then
   raise exception 'merge threshold reached; not a review case' using errcode='22023';end if;
  rev:=ontology.nexloop_candidate_transition(t,p_world,cand.candidate_id,cand.revision,'staged','pending_review','service',a->>'principal_id',
   coalesce(c->>'reason','below_merge_threshold'),jsonb_build_object('merge_scores',c->'merge_scores','config_version',cfg.config_version));
  return jsonb_build_object('replay',false,'status','pending_review','candidate_id',cand.candidate_id);
 end if;
 raise exception 'glue verb invalid' using errcode='22023';
end $$;

create or replace function authz.nexloop_read_review_candidate(p_digest text,p_world text,p_text text,p_signature text,p_payload text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare t text:=authz.nexloop_assert_knowledge_read(p_digest,p_world,p_text,p_signature,p_payload);c jsonb:=p_payload::jsonb;x ontology.nexloop_candidate_definitions%rowtype;
begin
 select * into x from ontology.nexloop_candidate_definitions d where d.tenant_id=t and d.world=p_world and d.candidate_id=c->>'candidate_id' and d.status='pending_review';
 if not found then return null;end if;
 return jsonb_build_object('candidate_id',x.candidate_id,'kind',x.kind,'status',x.status,'revision',x.revision,'candidate',x.candidate,
  'merge_scores',x.merge_scores,'config_version',x.config_version,'created_at',x.created_at,'dependent_claim_count',cardinality(x.dependent_claims),
  'relation_approved',x.kind='relation_type' and x.status_reason='awaiting_schema_proposal',
  'evidence',(select coalesce(jsonb_agg(jsonb_build_object('claim_id',cl.claim_id,'quote',cl.quote,'source_message_id',cl.source_message_id,
     'span_start',cl.span_start,'span_end',cl.span_end,'predicate',cl.predicate,'value',cl.value,'resolution_state',cl.resolution_state)
     order by cl.source_sequence,cl.claim_id),'[]'::jsonb)
    from ontology.nexloop_claims cl where cl.tenant_id=x.tenant_id and cl.world=x.world and 'claim:'||cl.claim_id=any(x.dependent_claims)),
  'similar',(select coalesce(jsonb_agg(jsonb_build_object('candidate_id',s.candidate_id,'status',s.status,'proposed',s.candidate->'proposed',
     'merge_scores',s.merge_scores) order by s.created_at,s.candidate_id),'[]'::jsonb)
    from ontology.nexloop_candidate_definitions s where s.tenant_id=x.tenant_id and s.world=x.world and s.superseded_by=x.candidate_id),
  'cooldown',(select jsonb_build_object('candidate_id',r.candidate_id,'cooldown_until',r.cooldown_until) from ontology.nexloop_candidate_rejections r
    where r.tenant_id=x.tenant_id and r.world=x.world and r.kind=x.kind and r.dedupe_key=x.dedupe_key order by r.rejected_at desc limit 1));
end $$;

create or replace function authz.nexloop_read_review_merge_targets(p_digest text,p_world text,p_text text,p_signature text,p_payload text)
 returns jsonb language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare
 t text;
 c jsonb;
 ident jsonb;
 x ontology.nexloop_candidate_definitions%rowtype;
 needle text;
 n integer;
begin
 if nullif(p_signature,'') is null then raise exception 'review proof required' using errcode='42501';end if;
 t:=authz.nexloop_assert_review_read(p_digest,p_world,p_text,p_signature,p_payload);
 if not exists(select 1 from authz.nexloop_browser_token_realms where token_digest=p_digest) then
  raise exception 'human session required' using errcode='42501';
 end if;
 ident:=authz.nexloop_service_identity_snapshot(p_digest,p_world)->'binding';
 if ident->>'subject_kind' is distinct from 'human' or ident->>'tenant_id' is distinct from t
  or ident->>'subject_principal_id' is distinct from p_text::jsonb->>'principal_id' then
  raise exception 'human session required' using errcode='42501';
 end if;
 c:=p_payload::jsonb;
 needle:=lower(coalesce(c->>'q',''));
 if (c ? 'limit' and (jsonb_typeof(c->'limit')<>'number' or c->>'limit' !~ '^([1-9]|[1-4][0-9]|50)$'))
  or (c ? 'q' and jsonb_typeof(c->'q')<>'string') or char_length(needle)>200 then
  raise exception 'invalid search' using errcode='22023';
 end if;
 n:=coalesce((c->>'limit')::integer,20);
 select * into x from ontology.nexloop_candidate_definitions
  where tenant_id=t and world=p_world and candidate_id=c->>'candidate_id' and status='pending_review';
 if not found then raise exception 'candidate changed' using errcode='40001';end if;

 return (
  with latest as (
   select type_name,max(version) as version from ontology.object_type_versions
   where tenant_id=t and (x.kind='object_type'
    or (x.kind in ('property','vocabulary_value') and type_name=ontology.nexloop_review_owner_type(x.candidate,x.kind)))
   group by type_name
  ), targets as (
   select d.ref,coalesce((array_agg(d.body order by d.ord) filter(where d.field='display_name'))[1],
     min(d.body) filter(where d.field in ('name','vocabulary_value'))) as display_name,
     bool_or(strpos(lower(d.body),needle)>0) as name_hit
   from latest l cross join lateral ontology.nexloop_recall_definition_rows(t,l.type_name,l.version)
    with ordinality d(ref,target_kind,gate_type,gate_property,field,property_group,body,ord)
   where d.target_kind=x.kind and char_length(d.ref)<=512 and d.ref!~ '[[:space:]]'
    and d.field in ('name','display_name','vocabulary_value')
    and (x.kind<>'property' or 'eios:object_type:'||d.gate_type=x.candidate->'proposed'->>'owner_type_ref')
    and (x.kind<>'vocabulary_value' or 'eios:property:'||d.gate_type||'/'||d.gate_property=x.candidate->'proposed'->>'property_ref')
   group by d.ref
   union all
   select 'eios:relation_type:'||r.relation_name,r.relation_name,
    strpos(lower(r.relation_name),needle)>0 or strpos(lower(r.definition->>'inverse_name'),needle)>0
   from ontology.relation_type_versions r where x.kind='relation_type' and r.tenant_id=t
    and ontology.nexloop_relation_matches(x.candidate->'proposed',r.definition)
    and r.version=(select max(v.version) from ontology.relation_type_versions v where v.tenant_id=t and v.relation_name=r.relation_name)
  ), live_aliases as (
   select canonical_ref,alias_text from ontology.nexloop_definition_aliases where tenant_id=t and world=p_world
   union all
   select i.ref,i.body from ontology.nexloop_semantic_release_items i
    join ontology.nexloop_semantic_release_pointers p using(tenant_id,world,release_id)
    where i.tenant_id=t and i.world=p_world and i.kind='alias'
   union all
   select ref,body from ontology.nexloop_recall_entries where tenant_id=t and world=p_world
    and index_kind='definition' and field='alias' and gloss_source is not null
  ), aliases as (
   select canonical_ref,min(alias_text) as matched_alias from live_aliases
    where needle<>'' and strpos(lower(alias_text),needle)>0 group by canonical_ref
  ), hits as (
   select r.ref,r.display_name,a.matched_alias from targets r left join aliases a on a.canonical_ref=r.ref
    where r.name_hit or a.matched_alias is not null order by r.display_name,r.ref limit n
  ), recalled as (
   select x.merge_scores->>'best_match_ref' as ref
   union select h->>'ref' from jsonb_array_elements(x.candidate->'recall') h
  )
  select jsonb_build_object(
   'items',coalesce((select jsonb_agg(jsonb_strip_nulls(to_jsonb(h)) order by h.display_name,h.ref) from hits h),'[]'::jsonb),
   'recall',coalesce((select jsonb_agg(jsonb_build_object('ref',r.ref,'display_name',r.display_name) order by r.ref)
    from targets r join recalled using(ref)),'[]'::jsonb))
 );
end $$;

create or replace function authz.nexloop_review_decide_v0082(p_digest text,p_world text,p_text text,p_signature text,p_payload text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare a jsonb:=p_text::jsonb;c jsonb:=p_payload::jsonb;k bytea;ident jsonb;t text;principal text;x ontology.nexloop_candidate_definitions%rowtype;
 prior ontology.nexloop_review_decisions%rowtype;outcome text;reflow text:='none';gates text[];pub jsonb;effects jsonb;authority jsonb;fp_before text;
 owner text;oldv integer;target_ok boolean;alias text;rev bigint;act jsonb;now_ts timestamptz:=clock_timestamp();record jsonb;published_refs jsonb:='[]'::jsonb;upgraded bigint:=0;
begin
 if session_user<>'nexloop_api' or p_world is null or octet_length(p_text)>1048576 or octet_length(p_payload)>2097152
  or a->>'protocol' is distinct from 'nexloop-review-decision-v1' or a->>'operation' is distinct from 'execute'
  or a->>'action_resource' is distinct from 'eios:action:ontology.schema.review:1'
  or a->>'parameters_digest' is distinct from encode(sha256(convert_to(p_payload,'UTF8')),'hex') then
  raise exception 'review decision unavailable' using errcode='42501';end if;
 select key_material into k from authz.nexloop_authority_signing_keys where key_id=a->>'key_id' and active;
 if not found or p_signature is distinct from encode(extensions.hmac(convert_to('nexloop-review-decision-v1:'||p_text,'UTF8'),k,'sha256'),'hex')
  or (a->>'expires_at')::timestamptz>clock_timestamp()+interval '30 seconds' then
  raise exception 'review decision unavailable' using errcode='42501';end if;
 -- Only a browser Human: service and agent (model) credentials never enter a browser realm.
 if not exists(select 1 from authz.nexloop_browser_token_realms where token_digest=p_digest) then
  raise exception 'review decisions require a human session' using errcode='42501';end if;
 ident:=authz.nexloop_service_identity_snapshot(p_digest,p_world);
 if ident->'binding'->>'subject_kind' is distinct from 'human' or ident->'binding'->>'tenant_id' is distinct from a->>'tenant_id'
  or ident->'binding'->>'subject_principal_id' is distinct from a->>'principal_id' then
  raise exception 'review decisions require a human session' using errcode='42501';end if;
 perform authz.nexloop_assert_action_authority(p_digest,p_world,a);
 t:=a->>'tenant_id';principal:=a->>'principal_id';
 perform set_config('eios.tenant_id',t,true);
 if c->>'decision' not in ('approve','merge_into','reject') or c->>'decision_id'!~'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
  or c->>'decision_id' is null or jsonb_typeof(c->'expected_revision') is distinct from 'number' or char_length(coalesce(c->>'rationale',''))not between 1 and 2000
  or ((c->>'decision')='merge_into')<>(c->>'merge_target_ref' is not null) then
  raise exception 'review decision invalid' using errcode='22023';end if;
 select * into prior from ontology.nexloop_review_decisions where tenant_id=t and world=p_world and decision_id=c->>'decision_id';
 if found then
  if prior.candidate_id<>c->>'candidate_id' or prior.decision<>c->>'decision' or prior.reviewer_principal<>principal then
   raise exception 'review decision id reused' using errcode='40001';end if;
  return jsonb_build_object('replay',true,'decision_id',prior.decision_id,'outcome',prior.outcome,'record',prior.record,'publication',prior.publication,'reflow_status',prior.reflow_status);
 end if;
 select * into x from ontology.nexloop_candidate_definitions where tenant_id=t and world=p_world and candidate_id=c->>'candidate_id' for update;
 if not found then raise exception 'candidate unavailable' using errcode='42501';end if;
 if x.status<>'pending_review' or x.revision<>(c->>'expected_revision')::bigint then
  raise exception 'candidate changed; reload the review item' using errcode='40001';end if;
 authority:=jsonb_build_object('facts',a->'facts','directory_hash',a->>'directory_hash','credential_id',a->>'credential_id');
 if c->>'decision'='reject' then
  rev:=ontology.nexloop_candidate_transition(t,p_world,x.candidate_id,x.revision,'pending_review','rejected','human','human:'||principal,left(c->>'rationale',500),null);
  outcome:='rejected';
 elsif c->>'decision'='merge_into' then
  if x.kind='relation_type' then
   if exists(select 1 from ontology.nexloop_claims cl where cl.tenant_id=t and cl.world=p_world and 'claim:'||cl.claim_id=any(x.dependent_claims)
    and (cl.value ? 'erased' or runtime.nexloop_consumer_erasing(t,p_world,cl.consumer_id))) then
    raise exception 'source erased' using errcode='42501';end if;
   owner:='relation_type';
   select ontology.nexloop_relation_matches(x.candidate->'proposed',r.definition) into target_ok
    from ontology.relation_type_versions r where r.tenant_id=t and 'eios:relation_type:'||r.relation_name=c->>'merge_target_ref'
    order by version desc limit 1;
  else
  if x.kind not in ('property','vocabulary_value','object_type') then raise exception 'instance merge requires identity resolution, not an alias' using errcode='42501';end if;
  owner:=substring(c->>'merge_target_ref' from '^(?:eios:object_type:|eios:property:|nexloop:vocabulary:)([A-Za-z][A-Za-z0-9_]*)');
  select exists(select 1 from ontology.nexloop_recall_definition_rows(t,owner,ontology.nexloop_recall_latest_version(t,owner)) d
   where d.ref=c->>'merge_target_ref' and d.target_kind=x.kind
    and (x.kind<>'vocabulary_value' or d.ref like 'nexloop:vocabulary:'||substr(x.candidate->'proposed'->>'property_ref',15)||'/%')
    and (x.kind<>'property' or d.ref like 'eios:property:'||substring(x.candidate->'proposed'->>'owner_type_ref' from '^eios:object_type:(.*)$')||'/%'))
   into target_ok;
  end if;
  if owner is null or not coalesce(target_ok,false) then raise exception 'merge target is not a live definition of the same kind and scope' using errcode='22023';end if;
  alias:=case x.kind when 'vocabulary_value' then x.candidate->'proposed'->>'value' else x.candidate->'proposed'->>'display_name' end;
  effects:=ontology.nexloop_candidate_merge_effects(t,p_world,x.candidate_id,c->>'merge_target_ref',alias,'review:'||(c->>'decision_id'));
  rev:=ontology.nexloop_candidate_transition(t,p_world,x.candidate_id,x.revision,'pending_review','merged','human','human:'||principal,left(c->>'rationale',500),
   jsonb_build_object('merge_target_ref',c->>'merge_target_ref','alias_id',effects->>'alias_id','decision_id',c->>'decision_id'));
  outcome:='merged';reflow:=case when x.kind='relation_type' then 'done' else 'pending' end;
 elsif x.kind='relation_type' then
  gates:=ontology.nexloop_relation_candidate_gates(t,x,x.candidate->'proposed'->>'name',
   (x.candidate->'proposed')-'name'-'display_name',false);
  if p_world<>'real' then gates:=array['real_only'];end if;
  outcome:=case when cardinality(gates)=0 then 'approved' else 'publication_failed' end;
  pub:=jsonb_build_object('schema_revision_before','relation@none','gate_failures',to_jsonb(gates),'applied_claim_count',0);
  update ontology.nexloop_candidate_definitions set status_reason=case when cardinality(gates)=0 then 'awaiting_schema_proposal'
   else left('publication_failed: '||array_to_string(gates,', '),500) end,updated_at=now_ts
   where tenant_id=t and world=p_world and candidate_id=x.candidate_id;
 else
  pub:=c->'publication';
  gates:=ontology.nexloop_review_publication_gates(t,p_world,x,pub);
  owner:=ontology.nexloop_review_owner_type(x.candidate,x.kind);
  select max(version) into oldv from ontology.object_type_versions where tenant_id=t and type_name=owner;
  if cardinality(gates)>0 then
   -- Publication refused: the candidate stays pending_review with the reason; nothing retries.
   update ontology.nexloop_candidate_definitions set status_reason=left('publication_failed: '||array_to_string(gates,', '),500),updated_at=now_ts
    where tenant_id=t and world=p_world and candidate_id=x.candidate_id;
   outcome:='publication_failed';
   pub:=jsonb_build_object('schema_revision_before',owner||'@'||coalesce(oldv::text,'none'),'gate_failures',to_jsonb(gates),'applied_claim_count',0);
  else
   fp_before:=authz.nexloop_tenant_authority_fingerprint(t);
   insert into ontology.object_type_versions(tenant_id,type_name,version,definition) values(t,owner,(pub->'schema'->>'version')::integer,pub->'schema');
   for act in select value from jsonb_array_elements(coalesce(pub->'actions','[]'::jsonb)) loop
    insert into control.nexloop_action_definitions(tenant_id,world,resource_id,definition,capability,active)
     values(t,'real','eios:action:'||(act->'definition'->>'stable_name')||':'||(act->'definition'->>'version'),act->'definition',act->'capability',true);
    published_refs:=published_refs||to_jsonb('eios:action:'||(act->'definition'->>'stable_name')||':'||(act->'definition'->>'version'));
   end loop;
   -- Additive change: existing objects stay valid; they move to the published version.
   if oldv is not null then
    update ontology.objects set schema_version=oldv+1,updated_at=now_ts where tenant_id=t and type_name=owner and schema_version=oldv;
    get diagnostics upgraded=row_count;
   end if;
   if authz.nexloop_tenant_authority_fingerprint(t) is distinct from fp_before then
    raise exception 'publication must not change authority' using errcode='42501';end if;
   rev:=ontology.nexloop_candidate_transition(t,p_world,x.candidate_id,x.revision,'pending_review','published','human','human:'||principal,left(c->>'rationale',500),
    jsonb_build_object('decision_id',c->>'decision_id'));
   -- Dependent Claims stay awaiting_definition until the service reflow applies them;
   -- applying needs grants for the successor Action / new property from trusted configuration.
   select coalesce(jsonb_agg(substr(d,7) order by d),'[]'::jsonb) into effects from unnest(x.dependent_claims) d where d like 'claim:%';
   published_refs:=jsonb_build_array(case x.kind when 'property' then 'eios:property:'||owner||'/'||(x.candidate->'proposed'->>'name')
     when 'vocabulary_value' then 'nexloop:vocabulary:'||owner||'/'||substring(x.candidate->'proposed'->>'property_ref' from '/([A-Za-z][A-Za-z0-9_]*)$')||'/'||ontology.nexloop_recall_ref_part(x.candidate->'proposed'->>'value')
     else 'eios:object_type:'||owner end,'eios:object_type:'||owner||':'||(pub->'schema'->>'version'))||published_refs;
   pub:=jsonb_build_object('schema_revision_before',owner||'@'||coalesce(oldv::text,'none'),'schema_revision_after',owner||'@'||(pub->'schema'->>'version'),
    'published_refs',published_refs,'applied_claim_count',0,'gate_failures','[]'::jsonb,'upgraded_objects',upgraded,'waiting_claims',effects);
   outcome:='published';reflow:='pending';
  end if;
 end if;
 record:=jsonb_build_object('schema_version','1.0','decision_id',c->>'decision_id','tenant_id',t,'world_id',p_world,'mode',case when p_world='real' then 'real' else 'test' end,
  'candidate_ref','candidate:'||x.candidate_id,'reviewer_ref','human:'||principal,'decision',c->>'decision','rationale',c->>'rationale',
  'expected_candidate_status','pending_review','decided_at',to_char(now_ts at time zone 'UTC','YYYY-MM-DD"T"HH24:MI:SS.US"Z"'))
  ||case when c->>'decision'='merge_into' then jsonb_build_object('merge_target_ref',c->>'merge_target_ref') else '{}'::jsonb end
  ||case when c->>'decision'='approve' then jsonb_build_object('publication',pub-'upgraded_objects'-'waiting_claims') else '{}'::jsonb end;
 insert into ontology.nexloop_review_decisions values(t,p_world,c->>'decision_id',x.candidate_id,c->>'decision',outcome,'human:'||principal,principal,
  (c->>'expected_revision')::bigint,c->>'rationale',c->>'merge_target_ref',record,case when c->>'decision'='approve' then pub end,authority,reflow,null,now_ts,null);
 return jsonb_build_object('replay',false,'decision_id',c->>'decision_id','outcome',outcome,'record',record,'publication',pub,'reflow_status',reflow);
end $$;

create or replace function authz.nexloop_evo_candidate_propose(p_digest text,p_body jsonb) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare v_tenant text:=runtime.nexloop_evo_writer_tenant(p_digest);b jsonb:=p_body;c jsonb;p jsonb;d runtime.nexloop_evo_diagnoses;x runtime.nexloop_evo_candidates;
 v_design text[];v_validation text[];v_scope text[];v_targets text[];v_terms text[];v_patch_runs text[];v_sources text[];v_runs text[];v_patch uuid;
 v_cost numeric;
begin
 c:=b->'candidate';p:=b->'patch';
 if jsonb_typeof(b) is distinct from 'object' or (select array_agg(k order by k) from jsonb_object_keys(b) k)
   is distinct from array['candidate','case_groups','category','diagnosis_id','patch','regroups','source_consumer_ids']
  or jsonb_typeof(c) is distinct from 'object' or jsonb_typeof(p) is distinct from 'object' or jsonb_typeof(b->'case_groups') is distinct from 'object'
  or jsonb_typeof(b->'source_consumer_ids') is distinct from 'array' or jsonb_typeof(b->'regroups') is distinct from 'number'
  or coalesce(b->>'diagnosis_id','')!~'^[0-9a-f-]{36}$' or coalesce(c->>'candidate_id','')!~'^[0-9a-f-]{36}$'
  or c->>'schema_version' is distinct from '1.0' or c->'publication_permit_ref' is distinct from 'null'::jsonb or c->>'status' is distinct from 'proposed'
  or jsonb_typeof(c->'maximum_rounds') is distinct from 'number' or jsonb_typeof(c->'design_case_ids') is distinct from 'array'
  or jsonb_typeof(c->'validation_case_ids') is distinct from 'array' or jsonb_typeof(c->'allowed_change_scope') is distinct from 'array' then
  raise exception 'evolution candidate invalid' using errcode='22023';end if;
 -- NX-040 D21: ontology_schema opens as a proposal input only (evaluation of that dimension stays closed: NX-039's open dimension
 -- list, dimension_closed); every other dimension stays closed.
 if c->>'dimension' is null or c->>'dimension' not in ('semantic_content','ontology_schema') then
  raise exception 'evolution dimension % not open',c->>'dimension' using errcode='22023';end if;  -- D19
 if (c->>'maximum_rounds')::numeric not in (1,2,3) then raise exception 'evolution candidate round budget over 3' using errcode='22023';end if;  -- D20
 select * into d from runtime.nexloop_evo_diagnoses where tenant_id=v_tenant and world='real' and diagnosis_id=(b->>'diagnosis_id')::uuid for update;
 if not found then raise exception 'evolution diagnosis unknown' using errcode='22023';end if;
 select * into x from runtime.nexloop_evo_candidates where tenant_id=v_tenant and world='real' and candidate_id=(c->>'candidate_id')::uuid;
 if found then
  if x.diagnosis_id<>d.diagnosis_id then raise exception 'evolution candidate id reused' using errcode='22023';end if;
  return jsonb_build_object('proposed',true,'replayed',true,'candidate',runtime.nexloop_evo_candidate_wire(x));
 end if;
 if d.status<>'open' then raise exception 'evolution diagnosis %',d.status using errcode='22023';end if;
 if clock_timestamp()>=d.deadline then  -- §12.2: the diagnosis wall clock is spent
  perform runtime.nexloop_evo_diagnosis_incomplete(v_tenant,d.diagnosis_id,'budget_exhausted','status_changed',jsonb_build_object('tier','diagnosis_time'),'service:evolution');
  return jsonb_build_object('proposed',false,'reason','budget_exhausted','tier','diagnosis_time');
 end if;
 if c->>'tenant_id' is distinct from v_tenant or c->>'input_snapshot_digest' is distinct from d.input_snapshot_digest
  or c->>'parent_revision' is distinct from d.parent_revision or c->>'evaluator_version' is distinct from d.evaluator_version
  or c->>'model_profile' is distinct from d.model_profile then
  raise exception 'evolution candidate differs from its frozen diagnosis' using errcode='22023';end if;
 v_design:=array(select e#>>'{}' from jsonb_array_elements(c->'design_case_ids') e);
 v_validation:=array(select e#>>'{}' from jsonb_array_elements(c->'validation_case_ids') e);
 v_scope:=array(select e#>>'{}' from jsonb_array_elements(c->'allowed_change_scope') e);
 v_runs:=array(select r::text from unnest(d.run_ids) r);
 if cardinality(v_design) not between 1 and 256 or cardinality(v_validation) not between 1 and 256 or cardinality(v_scope) not between 1 and 256
  or (select count(distinct e) from unnest(v_design||v_validation) e)<>cardinality(v_design)+cardinality(v_validation)
  or not (v_design||v_validation)<@v_runs then
  raise exception 'evolution candidate cases are not the diagnosis Runs' using errcode='22023';end if;
 if p->>'change_kind'='add_relation_type' then
  if c->>'dimension' is distinct from 'ontology_schema' or cardinality(v_scope)<>1
   or coalesce(v_scope[1],'')!~'^eios:relation_type:[a-z][a-z0-9_]{0,63}$'
   or p->'target_refs' is distinct from to_jsonb(v_scope) then
   raise exception 'evolution patch invalid: relation scope' using errcode='22023';end if;
  if not exists(select 1 from ontology.nexloop_candidate_definitions cd
   where cd.tenant_id=v_tenant and cd.world='real' and cd.kind='relation_type' and cd.status='pending_review'
    and 'eios:relation_type:'||(cd.candidate->'proposed'->>'name')=v_scope[1]
    and p->'term_hashes'=jsonb_build_array(encode(sha256(convert_to(runtime.nexloop_canonical_json(
     (cd.candidate->'proposed')-'display_name'-'name'),'UTF8')),'hex'))
    and ontology.nexloop_relation_candidate_gates(v_tenant,cd,cd.candidate->'proposed'->>'name',
     (cd.candidate->'proposed')-'display_name'-'name',true)='{}'::text[]) then
   raise exception 'relation review required' using errcode='42501';end if;
 else
 if exists(select 1 from unnest(v_scope) s where s!~'^(eios:object_type:|eios:property:|nexloop:vocabulary:)[^[:cntrl:][:space:]]+$' or char_length(s)>512) then
  raise exception 'evolution change scope not allowed' using errcode='42501';end if;  -- AT-024
 -- NX-040 D21: an ontology_schema candidate names Object Types and Properties only (no vocabulary-only ref, no Action, grant or tool).
 if c->>'dimension'='ontology_schema' and exists(select 1 from unnest(v_scope) s where s!~'^eios:(object_type|property):') then
  raise exception 'evolution change scope not allowed' using errcode='42501';end if;
 end if;
 -- AT-048: every case has a cluster, and no cluster is on both sides.
 if (select array_agg(k order by k) from jsonb_object_keys(b->'case_groups') k) is distinct from (select array_agg(e order by e) from unnest(v_design||v_validation) e)
  or exists(select 1 from jsonb_each(b->'case_groups') g where jsonb_typeof(g.value)<>'string' or g.value#>>'{}'!~'^[A-Za-z0-9:._-]{1,190}$') then
  raise exception 'evolution case groups invalid' using errcode='22023';end if;
 if exists(select 1 from unnest(v_design) a join unnest(v_validation) v on (b->'case_groups'->>a)=(b->'case_groups'->>v)) then
  raise exception 'evolution validation leak: a cluster is on both sides' using errcode='22023';end if;
 -- The patch: ids, hashes and refs only; no free text, no Action, grant or tool.
 if (select array_agg(k order by k) from jsonb_object_keys(p) k) is distinct from array['change_kind','run_ids','target_refs','term_hashes']
  or p->>'change_kind' is null
  or p->>'change_kind' <> all(case when c->>'dimension'='ontology_schema' then array['add_optional_property','add_vocabulary_value','add_object_type','add_relation_type']
    else array['alias','description'] end)  -- NX-040 §4.1 whitelist for ontology_schema
  or jsonb_typeof(p->'target_refs') is distinct from 'array' or jsonb_typeof(p->'term_hashes') is distinct from 'array' or jsonb_typeof(p->'run_ids') is distinct from 'array' then
  raise exception 'evolution patch invalid' using errcode='22023';end if;
 v_targets:=array(select e#>>'{}' from jsonb_array_elements(p->'target_refs') e);
 v_terms:=array(select e#>>'{}' from jsonb_array_elements(p->'term_hashes') e);
 v_patch_runs:=array(select e#>>'{}' from jsonb_array_elements(p->'run_ids') e);
 if cardinality(v_targets)<1 or not v_targets<@v_scope or cardinality(v_terms)>16 or array_to_string(v_terms,',')!~'^([0-9a-f]{64}(,[0-9a-f]{64})*)?$'
  or cardinality(v_patch_runs)<1 or not v_patch_runs<@v_runs then
  raise exception 'evolution patch invalid' using errcode='22023';end if;
 v_sources:=array(select distinct e#>>'{}' from jsonb_array_elements(b->'source_consumer_ids') e order by 1);
 if not v_sources<@d.consumer_ids then raise exception 'evolution patch source is not in the diagnosis' using errcode='22023';end if;
 if exists(select 1 from unnest(v_sources) s where runtime.nexloop_consumer_erasing(v_tenant,'real',s)) then
  raise exception 'evolution patch source erased' using errcode='22023';end if;
 v_patch:=gen_random_uuid();
 v_cost:=least(10,d.cost_limit);
 insert into runtime.nexloop_evo_patches(tenant_id,world,patch_id,candidate_id,body,body_digest)
  values(v_tenant,'real',v_patch,(c->>'candidate_id')::uuid,p,encode(sha256(convert_to(p::text,'UTF8')),'hex'));
 insert into runtime.nexloop_evo_patch_sources(tenant_id,world,patch_id,consumer_id) select v_tenant,'real',v_patch,s from unnest(v_sources) s;
 insert into runtime.nexloop_evo_candidates(tenant_id,world,candidate_id,diagnosis_id,category,dimension,parent_revision,candidate_revision,primary_hypothesis,patch_id,
   input_snapshot_digest,design_case_ids,validation_case_ids,case_groups,regroups,evaluator_version,model_profile,maximum_rounds,allowed_change_scope,status,cost_limit,unit)
  values(v_tenant,'real',(c->>'candidate_id')::uuid,d.diagnosis_id,b->>'category',c->>'dimension',d.parent_revision,c->>'candidate_revision',c->>'primary_hypothesis',v_patch,
   d.input_snapshot_digest,v_design,v_validation,b->'case_groups',(b->>'regroups')::integer,d.evaluator_version,d.model_profile,(c->>'maximum_rounds')::integer,v_scope,
   'proposed',v_cost,d.unit) returning * into x;
 perform runtime.nexloop_evo_event(v_tenant,d.diagnosis_id,x.candidate_id,'proposed',null,'proposed',null,
  jsonb_build_object('category',x.category,'design',cardinality(v_design),'validation',cardinality(v_validation),'regroups',x.regroups,'sources',cardinality(v_sources)),
  'service:evolution');
 return jsonb_build_object('proposed',true,'replayed',false,'candidate',runtime.nexloop_evo_candidate_wire(x));
end $$;

create or replace function authz.nexloop_schema_proposal_freeze(p_digest text,p_body jsonb) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare v_tenant text:=runtime.nexloop_evo_writer_tenant(p_digest);b jsonb:=p_body;x runtime.nexloop_evo_candidates;old ontology.nexloop_schema_proposals;
 v_type text:=b->>'type_name';v_op text:=b->>'operation';v_target text;v_version integer;v_definition jsonb;v_parent text;v_change_digest text;
 v_claims text[];v_definitions text[];r ontology.nexloop_schema_proposals;
begin
 if jsonb_typeof(b) is distinct from 'object' or (select array_agg(k order by k) from jsonb_object_keys(b) k) is distinct from
   array['candidate_definition_ids','candidate_id','change','claim_ids','compatibility_report_digest','operation','permission_proof_digest','proposal_id','type_name']
  or coalesce(b->>'proposal_id','')!~'^[0-9a-f-]{36}$' or coalesce(b->>'candidate_id','')!~'^[0-9a-f-]{36}$'
  or coalesce(v_type,'')!~'^[A-Za-z][A-Za-z0-9_]{0,127}$' or v_op is null or v_op not in ('add_optional_property','add_vocabulary_value','add_object_type','add_relation_type')
  or coalesce(b->>'compatibility_report_digest','')!~'^[0-9a-f]{64}$' or coalesce(b->>'permission_proof_digest','')!~'^[0-9a-f]{64}$'
  or jsonb_typeof(b->'claim_ids') is distinct from 'array' or jsonb_typeof(b->'candidate_definition_ids') is distinct from 'array'
  or jsonb_typeof(b->'change') is distinct from 'object' or not runtime.nexloop_schema_change_valid(v_op,v_type,b->'change') then
  raise exception 'schema proposal invalid' using errcode='22023';end if;
 v_claims:=array(select e#>>'{}' from jsonb_array_elements(b->'claim_ids') e);
 v_definitions:=array(select e#>>'{}' from jsonb_array_elements(b->'candidate_definition_ids') e);
 select * into old from ontology.nexloop_schema_proposals where tenant_id=v_tenant and world='real' and proposal_id=(b->>'proposal_id')::uuid;
 if found then  -- a replay of the same freeze returns it; anything else is a new proposal, never an edit
  if old.candidate_id<>(b->>'candidate_id')::uuid or old.operation<>v_op or old.type_name<>v_type or old.change<>b->'change'
   or old.claim_ids<>v_claims or old.candidate_definition_ids<>v_definitions or old.compatibility_report_digest<>b->>'compatibility_report_digest'
   or old.permission_proof_digest<>b->>'permission_proof_digest' then
   raise exception 'schema proposal is frozen' using errcode='42501';end if;
  return jsonb_build_object('frozen',true,'replayed',true,'proposal',runtime.nexloop_schema_proposal_wire(old));
 end if;
 select * into x from runtime.nexloop_evo_candidates where tenant_id=v_tenant and world='real' and candidate_id=(b->>'candidate_id')::uuid for share;
 if not found then raise exception 'schema proposal candidate unknown' using errcode='22023';end if;
 if x.dimension<>'ontology_schema' then raise exception 'schema proposal needs an ontology_schema candidate' using errcode='22023';end if;
 if x.status not in ('proposed','evaluating','accepted_for_release') then raise exception 'schema proposal candidate is %',x.status using errcode='22023';end if;
 v_target:=case when v_op='add_relation_type' then 'eios:relation_type:'||v_type when v_op='add_object_type' then 'eios:object_type:'||v_type else 'eios:property:'||v_type||'.'||(b->'change'->>'property_name') end;
 if not (v_target=any(x.allowed_change_scope) or ('eios:object_type:'||v_type)=any(x.allowed_change_scope)) then
  raise exception 'schema proposal outside the candidate scope' using errcode='42501';end if;  -- AT-024
 -- The parent: the latest published version of the type and the digest of its definition, read now and frozen.
 select version,definition into v_version,v_definition from ontology.object_type_versions where tenant_id=v_tenant and type_name=v_type order by version desc limit 1;
 if v_op='add_relation_type' then
  if x.allowed_change_scope is distinct from array[v_target] or cardinality(v_definitions)<>1
   or not exists(select 1 from runtime.nexloop_evo_patches ep where ep.tenant_id=v_tenant and ep.world='real'
    and ep.patch_id=x.patch_id and ep.body->>'change_kind'=v_op and ep.body->'term_hashes'=
     jsonb_build_array(encode(sha256(convert_to(runtime.nexloop_canonical_json(b->'change'),'UTF8')),'hex')))
   or not exists(select 1 from ontology.nexloop_candidate_definitions cd where cd.tenant_id=v_tenant and cd.world='real'
    and cd.candidate_id=v_definitions[1] and ontology.nexloop_relation_candidate_gates(v_tenant,cd,v_type,b->'change',true)='{}'::text[]) then
   raise exception 'relation proposal requires matching approval and patch' using errcode='42501';end if;
  v_version:=0;v_parent:=encode(sha256(convert_to('nexloop:schema-parent:none:'||v_target,'UTF8')),'hex');
 elsif v_op='add_object_type' then
  if v_version is not null then raise exception 'schema proposal: object type exists' using errcode='22023';end if;
  v_version:=0;v_parent:=encode(sha256(convert_to('nexloop:schema-parent:none:'||v_type,'UTF8')),'hex');
 else
  if v_version is null then raise exception 'schema proposal: object type unknown' using errcode='22023';end if;
  v_parent:=encode(sha256(convert_to(runtime.nexloop_canonical_json(v_definition),'UTF8')),'hex');
 end if;
 v_change_digest:=encode(sha256(convert_to(runtime.nexloop_canonical_json(jsonb_build_object('operation',v_op,'type_name',v_type,'change',b->'change')),'UTF8')),'hex');
 insert into ontology.nexloop_schema_proposals(tenant_id,world,proposal_id,candidate_id,operation,type_name,target_ref,change,change_digest,parent_schema_version,
   parent_schema_digest,input_snapshot_digest,candidate_definition_ids,claim_ids,compatibility_report_digest,permission_proof_digest,frozen_by)
  values(v_tenant,'real',(b->>'proposal_id')::uuid,x.candidate_id,v_op,v_type,v_target,b->'change',v_change_digest,v_version,v_parent,x.input_snapshot_digest,
   v_definitions,v_claims,b->>'compatibility_report_digest',b->>'permission_proof_digest','service:evolution') returning * into r;
 insert into ontology.nexloop_schema_proposal_events(tenant_id,world,proposal_id,from_status,to_status,recorded_by) values(v_tenant,'real',r.proposal_id,null,'frozen','service:evolution');
 return jsonb_build_object('frozen',true,'replayed',false,'proposal',runtime.nexloop_schema_proposal_wire(r));
end $$;

create or replace function authz.nexloop_read_schema_publication_basis(p_digest text,p_world text,p_text text,p_signature text,p_payload text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare t text:=authz.nexloop_assert_review_read(p_digest,p_world,p_text,p_signature,p_payload);c jsonb:=p_payload::jsonb;r ontology.nexloop_schema_proposals;
 v integer;s jsonb;
begin
 perform set_config('eios.tenant_id',t,true);
 if coalesce(c->>'proposal_id','')!~'^[0-9a-f-]{36}$' then raise exception 'schema publication basis invalid' using errcode='22023';end if;
 select * into r from ontology.nexloop_schema_proposals where tenant_id=t and world=p_world and proposal_id=(c->>'proposal_id')::uuid;
 if not found then return null;end if;
 if r.operation='add_relation_type' then
  return jsonb_build_object('proposal_id',r.proposal_id,'status',r.status,'operation',r.operation,'type_name',r.type_name,'change',r.change,
   'parent_schema_version',0,'latest_version',null,'schema',null,'actions','[]'::jsonb,'object_count',0,
   'relation_names',array(select r.type_name from ontology.relation_type_versions d where d.tenant_id=t
    and array[d.relation_name,d.definition->>'inverse_name'] && array[r.type_name,r.change->>'inverse_name'] limit 1),
   'endpoint_types',array(select distinct type_name from ontology.object_type_versions where tenant_id=t
    and type_name in (r.change->>'source_type',r.change->>'target_type') order by type_name));
 end if;
 select d.version,d.definition into v,s from ontology.object_type_versions d where d.tenant_id=t and d.type_name=r.type_name order by d.version desc limit 1;
 return jsonb_build_object('proposal_id',r.proposal_id,'status',r.status,'operation',r.operation,'type_name',r.type_name,'change',r.change,
  'parent_schema_version',r.parent_schema_version,'latest_version',v,'schema',s,'restricted_names',to_jsonb(ontology.nexloop_schema_restricted_names(t)),
  'object_count',(select count(*) from ontology.objects o where o.tenant_id=t and o.world='real' and o.type_name=r.type_name and o.schema_version=v),
  'actions',coalesce((select jsonb_agg(jsonb_build_object('resource_id',a.resource_id,'definition',a.definition,'capability',a.capability) order by a.resource_id)
   from control.nexloop_action_definitions a where a.tenant_id=t and a.world='real' and a.active and v is not null
    and exists(select 1 from jsonb_array_elements(a.definition->'object_types') x where x->>'stable_name'=r.type_name and (x->>'version')::integer=v)),'[]'::jsonb));
end $$;

create or replace function ontology.nexloop_schema_publication_gates(p_tenant text,r ontology.nexloop_schema_proposals,p_kind text,p_pub jsonb,p_hide text)
 returns text[] language plpgsql stable security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare g text[];v jsonb;cd ontology.nexloop_candidate_definitions;
begin
 if r.operation='add_relation_type' then
  if p_kind is distinct from 'publish' or p_pub is distinct from jsonb_build_object('actions','[]'::jsonb,'schema',
   r.change||jsonb_build_object('relation_name',r.type_name,'version',1,'description','','properties','[]'::jsonb,'origin','tenant_review'))
   then return array['schema_not_the_proposal'];end if;
  select * into cd from ontology.nexloop_candidate_definitions where tenant_id=p_tenant and world='real'
    and candidate_id=r.candidate_definition_ids[1] and cardinality(r.candidate_definition_ids)=1;
  if not found then return array['approval_missing'];end if;
  g:=ontology.nexloop_relation_candidate_gates(p_tenant,cd,r.type_name,r.change,true);
 else
  g:=ontology.nexloop_schema_publication_gates_before_publish_gate(p_tenant,r,p_kind,p_pub,p_hide);
 end if;
 if cardinality(g)>0 then return g;end if;
 v:=authz.nexloop_schema_publish_gate(p_tenant,r.type_name,p_pub);
 perform set_config('eios.tenant_id',p_tenant,true);
 return coalesce((select array_agg('publish_gate:'||(i->>'code') order by n) from jsonb_array_elements(v->'items') with ordinality q(i,n)
  where i->>'level'='refuse'),'{}'::text[]);
end $$;

create or replace function authz.nexloop_schema_proposal_publish(p_digest text,p_world text,p_text text,p_signature text,p_payload text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare a jsonb:=p_text::jsonb;c jsonb:=p_payload::jsonb;k bytea;ident jsonb;t text;principal text;r ontology.nexloop_schema_proposals;
 prior ontology.nexloop_schema_publications;gates text[];pub jsonb:=c->'publication';v_kind text:=c->>'kind';oldv integer;fp_before text;
 perm_before text;perm_after text;pm runtime.nexloop_evo_release_permits;v_latest text;v_permit text;v_left integer:=0;successors text[]:='{}';act jsonb;n integer:=0;v_report text;
begin
 if session_user<>'nexloop_api' or p_world is distinct from 'real' or octet_length(p_text)>1048576 or octet_length(p_payload)>2097152
  or a->>'protocol' is distinct from 'nexloop-schema-publication-v1' or a->>'operation' is distinct from 'execute'
  or a->>'action_resource' is distinct from 'eios:action:ontology.schema.review:1'
  or a->>'parameters_digest' is distinct from encode(sha256(convert_to(p_payload,'UTF8')),'hex') then
  raise exception 'schema publication unavailable' using errcode='42501';end if;
 select key_material into k from authz.nexloop_authority_signing_keys where key_id=a->>'key_id' and active;
 if not found or p_signature is distinct from encode(extensions.hmac(convert_to('nexloop-schema-publication-v1:'||p_text,'UTF8'),k,'sha256'),'hex')
  or (a->>'expires_at')::timestamptz>clock_timestamp()+interval '30 seconds' then
  raise exception 'schema publication unavailable' using errcode='42501';end if;
 -- D22: a person, never a service, a Run or an Agent.
 if not exists(select 1 from authz.nexloop_browser_token_realms where token_digest=p_digest) then
  raise exception 'schema publication requires a human session' using errcode='42501';end if;
 ident:=authz.nexloop_service_identity_snapshot(p_digest,p_world);
 if ident->'binding'->>'subject_kind' is distinct from 'human' or ident->'binding'->>'tenant_id' is distinct from a->>'tenant_id'
  or ident->'binding'->>'subject_principal_id' is distinct from a->>'principal_id' then
  raise exception 'schema publication requires a human session' using errcode='42501';end if;
 perform authz.nexloop_assert_action_authority(p_digest,p_world,a);
 t:=a->>'tenant_id';principal:=a->>'principal_id';
 perform set_config('eios.tenant_id',t,true);
 if coalesce(c->>'publication_id','')!~'^[0-9a-f-]{36}$' or coalesce(c->>'proposal_id','')!~'^[0-9a-f-]{36}$' or v_kind not in ('publish','hide') or v_kind is null
  or char_length(coalesce(c->>'rationale',''))not between 1 and 2000 or jsonb_typeof(pub) is distinct from 'object'
  or jsonb_typeof(c->'compatibility_report') is distinct from 'object' then
  raise exception 'schema publication invalid' using errcode='22023';end if;
 select * into prior from ontology.nexloop_schema_publications where tenant_id=t and world=p_world and publication_id=(c->>'publication_id')::uuid;
 if found then
  if prior.proposal_id<>(c->>'proposal_id')::uuid or prior.kind<>v_kind then raise exception 'schema publication id reused' using errcode='40001';end if;
  return jsonb_build_object('published',true,'replayed',true,'publication_id',prior.publication_id,'version_after',prior.version_after,
   'permission_digest',prior.permission_digest_after);
 end if;
 select * into r from ontology.nexloop_schema_proposals where tenant_id=t and world=p_world and proposal_id=(c->>'proposal_id')::uuid for update;
 if not found then raise exception 'schema proposal unknown' using errcode='22023';end if;
 if (v_kind='publish' and r.status<>'frozen') or (v_kind='hide' and r.status<>'published') then
  raise exception 'schema proposal % cannot be %ed',r.status,v_kind using errcode='22023';end if;
 -- The backend's F1 verdict must allow it; SQL then re-derives the version itself.
 if (c->'compatibility_report'->>'allowed')::boolean is not true or c->'compatibility_report'->>'op' is distinct from
   (case when v_kind='hide' then 'hide_property' else r.operation end) or jsonb_array_length(coalesce(c->'compatibility_report'->'codes','[]'::jsonb))>0 then
  return jsonb_build_object('published',false,'codes',coalesce(c->'compatibility_report'->'codes','["breaking_change"]'::jsonb),'source','compatibility');
 end if;
 v_report:=encode(sha256(convert_to(runtime.nexloop_canonical_json(c->'compatibility_report'),'UTF8')),'hex');
 -- NX-040 F4 (39 design §12.4): a publication uses the candidate's release permit once - present, unexpired, unused, and naming the
 -- candidate's latest accepted report, a minor change class and the nx040 gates. A hide (rollback) is the person's own decision.
 if v_kind='publish' then
  select * into pm from runtime.nexloop_evo_release_permits where tenant_id=t and world='real' and candidate_id=r.candidate_id order by issued_at desc limit 1 for update;
  select rp.report_digest into v_latest from runtime.nexloop_evo_reports rp where rp.tenant_id=t and rp.world='real' and rp.candidate_id=r.candidate_id
   order by rp.recorded_at desc limit 1;
  v_permit:=case when pm.permit_id is null then 'permit_missing' when pm.used_at is not null then 'permit_used' when pm.expires_at<=clock_timestamp() then 'permit_expired'
   when pm.report_digest is distinct from v_latest or pm.change_class<>'minor' or pm.gates_version<>'nx040-gates-1' then 'permit_mismatch' end;
  if v_permit is not null then return jsonb_build_object('published',false,'codes',jsonb_build_array(v_permit),'source','permit');end if;
 end if;
 if r.operation='add_relation_type' then
  perform 1 from ontology.nexloop_candidate_definitions where tenant_id=t and world='real' and candidate_id=r.candidate_definition_ids[1] for update;
  perform pg_advisory_xact_lock(hashtextextended('relation-types:'||t,0));
 end if;
 gates:=ontology.nexloop_schema_publication_gates(t,r,v_kind,pub,c->>'property_name');
 if cardinality(gates)>0 then
  if 'parent_moved'=any(gates) and r.status='frozen' then
   update ontology.nexloop_schema_proposals set status='withdrawn',withdraw_reason='parent_moved',finished_at=clock_timestamp()
    where tenant_id=t and world=p_world and proposal_id=r.proposal_id;
   insert into ontology.nexloop_schema_proposal_events(tenant_id,world,proposal_id,from_status,to_status,reason,recorded_by)
    values(t,p_world,r.proposal_id,'frozen','withdrawn','parent_moved','human:'||principal);
  end if;
  return jsonb_build_object('published',false,'codes',to_jsonb(gates),'source','gates');
 end if;
 select max(version) into oldv from ontology.object_type_versions where tenant_id=t and type_name=r.type_name;
 fp_before:=authz.nexloop_tenant_authority_fingerprint(t);
 perm_before:=authz.nexloop_schema_permission_digest(t,'{}');
 if r.operation='add_relation_type' then
  oldv:=null;
  insert into ontology.relation_type_versions(tenant_id,relation_name,version,definition) values(t,r.type_name,1,pub->'schema');
  perform ontology.nexloop_candidate_transition(t,p_world,cd.candidate_id,cd.revision,'pending_review','published','human',
   'human:'||principal,'schema published',jsonb_build_object('proposal_id',r.proposal_id))
   from ontology.nexloop_candidate_definitions cd where cd.tenant_id=t and cd.world=p_world and cd.candidate_id=r.candidate_definition_ids[1];
 else
 insert into ontology.object_type_versions(tenant_id,type_name,version,definition) values(t,r.type_name,(pub->'schema'->>'version')::integer,pub->'schema');
 end if;
 for act in select value from jsonb_array_elements(coalesce(pub->'actions','[]'::jsonb)) loop
  insert into control.nexloop_action_definitions(tenant_id,world,resource_id,definition,capability,active)
   values(t,'real','eios:action:'||(act->'definition'->>'stable_name')||':'||(act->'definition'->>'version'),act->'definition',act->'capability',true);
  successors:=successors||('eios:action:'||(act->'definition'->>'stable_name')||':'||(act->'definition'->>'version'));
 end loop;
 if oldv is not null then
  -- Additive: existing objects stay valid and only move to the published version (values untouched).
  -- D25: at most 10 000 objects in the publishing transaction; a batched publication leaves the rest to authz.nexloop_schema_migrate_batch.
  update ontology.objects o set schema_version=oldv+1,updated_at=clock_timestamp() from (select type_name,object_id from ontology.objects where tenant_id=t and world='real'
    and type_name=r.type_name and schema_version=oldv order by object_id limit 10000) q
   where o.tenant_id=t and o.world='real' and o.type_name=q.type_name and o.object_id=q.object_id;
  get diagnostics n=row_count;
  select count(*) into v_left from ontology.objects where tenant_id=t and world='real' and type_name=r.type_name and schema_version=oldv;
 end if;
 if authz.nexloop_tenant_authority_fingerprint(t) is distinct from fp_before then
  raise exception 'publication must not change authority' using errcode='42501';end if;
 perm_after:=authz.nexloop_schema_permission_digest(t,successors);
 if perm_after is distinct from perm_before then raise exception 'publication must not change any permission' using errcode='42501';end if;
 insert into ontology.nexloop_schema_publications(tenant_id,world,publication_id,proposal_id,kind,type_name,version_before,version_after,successor_actions,
   objects_migrated,permission_digest_before,permission_digest_after,compatibility_report_digest,published_by,rationale)
  values(t,p_world,(c->>'publication_id')::uuid,r.proposal_id,v_kind,r.type_name,coalesce(oldv,0),(pub->'schema'->>'version')::integer,successors,n,
   perm_before,perm_after,v_report,'human:'||principal,c->>'rationale');
 if v_left>0 then
  insert into ontology.nexloop_schema_migration_batches(tenant_id,world,publication_id,type_name,from_version,to_version,remaining)
   values(t,p_world,(c->>'publication_id')::uuid,r.type_name,oldv,oldv+1,v_left);
 end if;
 if v_kind='publish' then
  update runtime.nexloop_evo_release_permits set used_at=clock_timestamp(),used_by='publication:'||(c->>'publication_id')
   where tenant_id=t and world='real' and permit_id=pm.permit_id;
  perform runtime.nexloop_schema_proposal_mark_published(t,r.proposal_id,'permit:'||pm.permit_id,'human:'||principal);
 end if;
 perform runtime.nexloop_schema_watch_start(t,p_world,(c->>'publication_id')::uuid,r.type_name);
 return jsonb_build_object('published',true,'replayed',false,'publication_id',c->>'publication_id','version_after',(pub->'schema'->>'version')::integer,
  'successor_actions',to_jsonb(successors),'objects_migrated',n,'objects_remaining',v_left,'permit',case when v_kind='publish' then 'permit:'||pm.permit_id end,
  'permission_digest',perm_after);
end $$;
