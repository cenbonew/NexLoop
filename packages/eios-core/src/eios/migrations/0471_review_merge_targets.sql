-- NX-046. The review read proof binds the query and sets eios.tenant_id.
-- Match the human-only decision boundary, including for a signed service request.
create function authz.nexloop_read_review_merge_targets(p_digest text,p_world text,p_text text,p_signature text,p_payload text)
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

alter function authz.nexloop_read_review_merge_targets(text,text,text,text,text) owner to nexloop_owner;
revoke all on function authz.nexloop_read_review_merge_targets(text,text,text,text,text) from public;
grant execute on function authz.nexloop_read_review_merge_targets(text,text,text,text,text) to nexloop_api;
