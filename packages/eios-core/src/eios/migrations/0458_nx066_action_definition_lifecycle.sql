-- ADR-047 §2.3: owner decisions after publication. The migration installs the entry points only.
-- A deployment's exact-version pins outside PostgreSQL are supplied by the trusted configurator.

-- The 0008 epoch bump stays immediate for catalog writes. Lifecycle handlers
-- defer this trigger until commit so the governed entry can recheck the signed
-- tenant epoch before this transaction invalidates it.
drop trigger action_definition_authority_revision on control.nexloop_action_definitions;
create constraint trigger action_definition_authority_revision
 after insert or update or delete on control.nexloop_action_definitions
 deferrable initially immediate for each row execute function authz.nexloop_authority_epoch_guard();

-- Durable lifecycle history. The audit copy can expire without affecting execution.
create table control.nexloop_action_definition_revisions (
 tenant_id text not null references control.nexloop_tenants(tenant_id),
 world text not null check(world='real'),
 resource_id text not null,
 revision bigint not null check(revision>0),
 revision_id uuid not null unique,
 state text not null check(state in ('retired','active')),
 principal_id text not null,
 reason text not null,
 judgment jsonb not null check(jsonb_typeof(judgment)='object'),
 recorded_at timestamptz not null,
 primary key(tenant_id,world,resource_id,revision),
 foreign key(tenant_id,world,resource_id) references control.nexloop_action_definitions(tenant_id,world,resource_id),
 check((state='retired' and reason='retirement_preconditions_met') or (state='active' and reason='owner_restoration'))
);
alter table control.nexloop_action_definition_revisions owner to nexloop_owner;
alter table control.nexloop_action_definition_revisions enable row level security;
alter table control.nexloop_action_definition_revisions force row level security;
create policy tenant_boundary on control.nexloop_action_definition_revisions to nexloop_owner
 using(tenant_id=current_setting('eios.tenant_id',true)) with check(tenant_id=current_setting('eios.tenant_id',true));
revoke all on control.nexloop_action_definition_revisions from public,nexloop_api,nexloop_domain_worker,nexloop_scheduler,
 nexloop_action_worker,nexloop_runtime,nexloop_identity,nexloop_metrics,nexloop_configurator;

create function control.nexloop_action_definition_revisions_append_only() returns trigger
 language plpgsql set search_path=pg_catalog,pg_temp as $$
begin
 raise exception 'Action definition revisions are append-only' using errcode='42501';
end $$;
create trigger action_definition_revisions_append_only before update or delete on control.nexloop_action_definition_revisions
 for each row execute function control.nexloop_action_definition_revisions_append_only();
create trigger action_definition_revisions_no_truncate before truncate on control.nexloop_action_definition_revisions
 for each statement execute function control.nexloop_action_definition_revisions_append_only();

create table control.nexloop_action_pin_inventory (
 tenant_id text primary key references control.nexloop_tenants(tenant_id),
 release_ref text not null,
 pinned_resources text[] not null
);
alter table control.nexloop_action_pin_inventory owner to nexloop_owner;
alter table control.nexloop_action_pin_inventory enable row level security;
alter table control.nexloop_action_pin_inventory force row level security;
create policy tenant_boundary on control.nexloop_action_pin_inventory to nexloop_owner
 using(tenant_id=current_setting('eios.tenant_id',true)) with check(tenant_id=current_setting('eios.tenant_id',true));
revoke all on control.nexloop_action_pin_inventory from public;
insert into control.nexloop_real_effect_tables(table_name,guarded,reason) values
 ('control.nexloop_action_pin_inventory',false,'trusted release inventory of exact Action resource pins; contains no personal data or external effects'),
 ('control.nexloop_action_definition_revisions',false,'durable real-world Action lifecycle state and owner decisions; no external effects');

create function control.nexloop_record_action_pins(p_tenant text,p_release text,p_resources text[]) returns void
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
begin
 if session_user<>'nexloop_configurator' then raise exception 'trusted configuration only' using errcode='42501';end if;
 if coalesce(p_release,'') !~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$' or p_resources is null
   or exists(select 1 from unnest(p_resources) r where r is null or r !~ '^eios:action:[A-Za-z][A-Za-z0-9_.-]{0,159}:[1-9][0-9]{0,8}$') then
  raise exception 'invalid Action pin inventory' using errcode='22023';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 p_resources:=array(select distinct r from unnest(p_resources) r order by r);
 insert into control.nexloop_action_pin_inventory values(p_tenant,p_release,p_resources)
 on conflict(tenant_id) do update set release_ref=excluded.release_ref,pinned_resources=excluded.pinned_resources
 where nexloop_action_pin_inventory.release_ref<>excluded.release_ref
    or nexloop_action_pin_inventory.pinned_resources=excluded.pinned_resources;
 if not found then raise exception 'Action pin inventory release conflict' using errcode='22023';end if;
end $$;

-- Pure decision over a snapshot. NULL/unknown evidence fails closed.
create function control.nexloop_action_retire_reason(p_has_successor boolean,p_oldest boolean,p_followed boolean,
 p_effect_ready boolean,p_drained boolean,p_unpinned boolean) returns text
 language sql immutable set search_path=pg_catalog,pg_temp as $$
 select case
  when p_has_successor is not true then 'latest_active'
  when p_oldest is not true then 'older_active'
  when p_followed is not true then 'authorization_not_followed'
  when p_effect_ready is not true then 'effect_successor_not_ready'
  when p_drained is not true then 'in_flight'
  when p_unpinned is null then 'configuration_inventory_missing'
  when not p_unpinned then 'configuration_pinned'
 end
$$;

-- Check the binding that 0453 would choose. A' remains usable only if its executed definition and a valid proof both survive.
create function control.nexloop_retirement_effect_covered(p_tenant text,p_retiring text,p_slot text,p_consumer_version integer)
 returns boolean language plpgsql stable set search_path=pg_catalog,pg_temp as $$
declare r text;d control.nexloop_action_definitions;base control.nexloop_effect_actions;v integer;
 legacy_fallback boolean:=to_regprocedure(
  'authz.nexloop_effect_scope_successor_proof(uuid,text,text,control.nexloop_action_definitions,integer)') is not null;
begin
 select * into base from control.nexloop_effect_actions where slot_identity=p_slot;
 begin
  v:=authz.nexloop_effect_action_version(p_tenant,'real',p_slot,p_consumer_version);
  r:='eios:action:'||base.stable_name||':'||v;
 exception when insufficient_privilege then
  -- An ambiguous admitted binding is not a fallback. Otherwise the current A' selector uses the baseline.
  if not legacy_fallback or exists(select 1 from control.nexloop_effect_action_admissions a
   join control.nexloop_action_definitions x on x.tenant_id=a.tenant_id and x.world=a.world and x.resource_id=a.resource_id and x.active
   where a.tenant_id=p_tenant and a.world='real' and a.stable_name=base.stable_name and a.retired_at is null
    and x.definition#>'{governance,change_scope,object_types}' @>
     jsonb_build_array(jsonb_build_object('tenant_id',p_tenant,'stable_name','Consumer','version',p_consumer_version))) then
   return false;
  end if;
  r:=base.resource_id;
 end;
 if legacy_fallback and r<>base.resource_id and exists(select 1 from authz.nexloop_authority_facts f
  where f.tenant_id=p_tenant and f.fact_kind='grants' and f.entity_key[2]=base.resource_id
   and not exists(select 1 from authz.nexloop_authority_facts g
    where g.tenant_id=f.tenant_id and g.fact_kind='grants' and g.entity_key=array[f.entity_key[1],r])) then
  r:=base.resource_id;
 end if;
 if r is null or r=p_retiring then return false;end if;
 select * into d from control.nexloop_action_definitions
  where tenant_id=p_tenant and world='real' and resource_id=r and active;
 if not found then return false;end if;
 if d.definition#>'{governance,change_scope,object_types}' @>
    jsonb_build_array(jsonb_build_object('tenant_id',p_tenant,'stable_name','Consumer','version',p_consumer_version)) then
  return true;
 end if;
 if not legacy_fallback then return false;end if;
 -- Use the same ordered proof candidates and stop codes as the execution path in 0449, excluding the retiring version.
 return coalesce((
  select (j.verdict->>'admissible')::boolean from control.nexloop_action_definitions s
  left join lateral (
   select q.* from ontology.nexloop_schema_publications q
   where q.tenant_id=s.tenant_id and q.world=s.world and q.type_name='Consumer'
    and q.version_after=p_consumer_version and s.resource_id=any(q.successor_actions)
   order by (q.published_by like 'human:%' and q.permission_digest_before=q.permission_digest_after) desc,q.published_at limit 1
  ) p on true
  join ontology.object_type_versions tv on tv.tenant_id=s.tenant_id and tv.type_name='Consumer' and tv.version=p_consumer_version
  join ontology.object_type_versions tb on tb.tenant_id=s.tenant_id and tb.type_name='Consumer'
   and d.definition#>'{governance,change_scope,object_types}' @>
    jsonb_build_array(jsonb_build_object('tenant_id',p_tenant,'stable_name','Consumer','version',tb.version))
  cross join lateral (select authz.nexloop_effect_successor_admissible(p_tenant,'Consumer',to_jsonb(d),to_jsonb(s),
   tb.definition,tv.definition,p_consumer_version,to_jsonb(p)) as verdict) j
  where s.tenant_id=p_tenant and s.world='real' and s.active and s.resource_id not in (p_retiring,r)
   and s.definition->>'stable_name'=d.definition->>'stable_name'
   and (j.verdict->>'admissible'='true' or j.verdict->>'code'
    not in ('successor_scope_wrong_version','successor_capability_differs','successor_not_equivalent'))
  order by (s.definition->>'version')::integer desc limit 1),false);
end $$;

create function control.nexloop_action_retire_judgment(p_tenant text,p_resource text,p_now timestamptz) returns jsonb
 language plpgsql stable set search_path=pg_catalog,pg_temp as $$
declare d control.nexloop_action_definitions;s control.nexloop_action_definitions;
 name text;v integer;slot text;release text;pins text[];publication uuid;review text;
 oldest boolean;followed boolean;effect_ready boolean:=true;drained boolean;unpinned boolean;refusal text;
begin
 select * into d from control.nexloop_action_definitions
  where tenant_id=p_tenant and world='real' and resource_id=p_resource and active;
 if not found then return jsonb_build_object('resource_id',p_resource,'retirable',false,'reason','active_definition_missing');end if;
 name:=d.definition->>'stable_name';
 v:=(d.definition->>'version')::integer;
 select * into s from control.nexloop_action_definitions
  where tenant_id=p_tenant and world='real' and active and definition->>'stable_name'=name
   and (definition->>'version')::integer>v
  order by (definition->>'version')::integer desc limit 1;
 select release_ref,pinned_resources into release,pins from control.nexloop_action_pin_inventory where tenant_id=p_tenant;
 if s.resource_id is not null then
  select p.publication_id into publication from ontology.nexloop_schema_publications p
   where p.tenant_id=p_tenant and p.world='real' and s.resource_id=any(p.successor_actions)
   order by p.published_at desc,p.publication_id limit 1;
  select r.decision_id into review from ontology.nexloop_review_decisions r
   where r.tenant_id=p_tenant and r.world='real' and r.outcome='published' and r.publication->'published_refs' ? s.resource_id
   order by r.decided_at desc,r.decision_id limit 1;
 end if;
 oldest:=not exists(select 1 from control.nexloop_action_definitions
  where tenant_id=p_tenant and world='real' and active and definition->>'stable_name'=name and (definition->>'version')::integer<v);
 followed:=not exists(
  select 1 from authz.nexloop_authority_facts f
  cross join lateral jsonb_array_elements(f.payload->'grants') old_grant
  where f.tenant_id=p_tenant and f.fact_kind='grants' and f.entity_key[2]=p_resource
   and old_grant->'resource'->>'resource_id'=p_resource and old_grant->'operations' ? 'execute'
   and least(coalesce((old_grant->>'valid_until')::timestamptz,'infinity'),
     coalesce((f.payload->>'valid_until')::timestamptz,'infinity'))>p_now
   and not exists(
    select 1 from authz.nexloop_authority_facts g
    cross join lateral jsonb_array_elements(g.payload->'grants') new_grant
    where g.tenant_id=f.tenant_id and g.fact_kind='grants' and g.entity_key=array[f.entity_key[1],s.resource_id]
     and new_grant->'resource'->>'resource_id'=s.resource_id and new_grant->'operations' ? 'execute'
     and coalesce((new_grant->>'valid_from')::timestamptz,'-infinity')<=greatest(p_now,(old_grant->>'valid_from')::timestamptz)
     and least(coalesce((new_grant->>'valid_until')::timestamptz,'infinity'),coalesce((g.payload->>'valid_until')::timestamptz,'infinity'))
      >=least(coalesce((old_grant->>'valid_until')::timestamptz,'infinity'),coalesce((f.payload->>'valid_until')::timestamptz,'infinity'))))
  and not exists(
   select 1 from ontology.objects role_definition join ontology.objects ceiling
    on ceiling.tenant_id=role_definition.tenant_id and ceiling.world=role_definition.world
    and ceiling.type_name='RoleExecutionCeiling' and ceiling.object_id=role_definition.properties->>'ceiling_ref'
   where role_definition.tenant_id=p_tenant and role_definition.world='real' and role_definition.type_name='RoleDefinition'
    and ceiling.properties->'action_resources' ? p_resource
    and not (ceiling.properties->'action_resources' ? s.resource_id));
 select slot_identity into slot from control.nexloop_effect_actions where stable_name=name;
 if slot is not null and s.resource_id is not null then
  effect_ready:=exists(select 1 from control.nexloop_effect_action_admissions a
   where a.tenant_id=p_tenant and a.world='real' and a.resource_id=s.resource_id and a.retired_at is null)
   and not exists(
    select 1 from (
     select schema_version from ontology.objects where tenant_id=p_tenant and world='real' and type_name='Consumer'
     union
     select max(version) from ontology.object_type_versions where tenant_id=p_tenant and type_name='Consumer'
    ) versions where schema_version is not null
     and not control.nexloop_retirement_effect_covered(p_tenant,p_resource,slot,schema_version));
 end if;
 drained:=not exists(
  select 1 from control.nexloop_effect_contexts c
  left join control.nexloop_effect_actions e on e.slot_identity=c.slot_identity
  where c.tenant_id=p_tenant and c.world='real' and c.valid_until>p_now and coalesce(c.action_resource,e.resource_id)=p_resource)
  and not exists(select 1 from runtime.nexloop_effect_intents i where i.tenant_id=p_tenant and i.world='real'
   and i.action_name=name and i.action_version=v and i.state in ('accepted','dispatching','unknown','observed_fulfilled'))
  and not exists(select 1 from authz.nexloop_run_credentials r join authz.nexloop_service_credentials c on c.token_digest=r.source_digest
   where c.tenant_id=p_tenant and r.world='real' and r.status='active' and r.expires_at>p_now and p_resource=any(r.allowed_resources));
 unpinned:=not (p_resource=any(pins))
  and not exists(select 1 from ontology.objects offering where offering.tenant_id=p_tenant and offering.world='real'
   and offering.type_name='ServiceOffering' and offering.properties->'active'='true'::jsonb
   and 'eios:action:'||(offering.properties->>'delivery_action')=p_resource);
 refusal:=control.nexloop_action_retire_reason(s.resource_id is not null,oldest,followed,effect_ready,drained,unpinned);
 return jsonb_build_object('resource_id',p_resource,'successor',s.resource_id,'release_ref',release,
  'schema_publication_id',publication,'review_decision_id',review,'retirable',refusal is null,'reason',refusal,
  'authorization_followed',followed,'effect_ready',effect_ready,'drained',drained,'unpinned',unpinned);
end $$;

-- Available to the technical configurator. Only active coexistence candidates appear; the same judgment is repeated on execution.
create function control.nexloop_preview_action_retirements(p_tenant text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare inspected_at timestamptz:=clock_timestamp();
begin
 if session_user<>'nexloop_configurator' then raise exception 'trusted configuration only' using errcode='42501';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 return coalesce((select jsonb_agg(control.nexloop_action_retire_judgment(p_tenant,a.resource_id,inspected_at)
   order by a.definition->>'stable_name',(a.definition->>'version')::integer)
  from control.nexloop_action_definitions a where a.tenant_id=p_tenant and a.world='real' and a.active
   and exists(select 1 from control.nexloop_action_definitions s where s.tenant_id=a.tenant_id and s.world=a.world and s.active
    and s.definition->>'stable_name'=a.definition->>'stable_name' and (s.definition->>'version')::integer>(a.definition->>'version')::integer)),
  '[]'::jsonb);
end $$;

create function control.nexloop_action_retirement_revision(p_tenant text,p_world text,p_resource text) returns jsonb
 language sql stable set search_path=pg_catalog,pg_temp as $$
 select jsonb_build_object('revision_id',r.revision_id,'revision',r.revision,'resource_id',r.resource_id,
   'active',r.state='active','reason',r.reason,'judgment',r.judgment)
 from control.nexloop_action_definition_revisions r
 where r.tenant_id=p_tenant and r.world=p_world and r.resource_id=p_resource order by r.revision desc limit 1
$$;

create function control.nexloop_governed_set_action_definition_status(p_tenant text,p_world text,p_principal text,p_subject text,p_intent text,body jsonb)
 returns jsonb language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare resource text:=body->>'resource_id';activate boolean;judgment jsonb;previous jsonb;revision jsonb;is_active boolean;action text;
 revision_id uuid;revision_number bigint;new_state text;reason text;recorded_at timestamptz;
begin
 perform control.nexloop_machine_access_check(p_tenant,p_world,p_principal,p_subject,body,array['resource_id']);
 activate:=case body->>'operation' when 'retire_action_definition' then false when 'reactivate_action_definition' then true end;
 if activate is null or coalesce(resource,'') !~ '^eios:action:[A-Za-z][A-Za-z0-9_.-]{0,159}:[1-9][0-9]{0,8}$' then
  raise exception 'action definition: invalid' using errcode='22023';end if;
 -- These locks fence the judgment against concurrent writers. Fail fast instead of blocking the live write paths.
 if current_setting('transaction_isolation')<>'read committed' then
  raise exception 'action definition requires read committed' using errcode='40001';end if;
 lock table control.nexloop_action_definitions in share row exclusive mode nowait;
 select active into is_active from control.nexloop_action_definitions
  where tenant_id=p_tenant and world=p_world and resource_id=resource for update nowait;
 if not found then raise exception 'action definition: definition_missing' using errcode='22023';end if;
 previous:=control.nexloop_action_retirement_revision(p_tenant,p_world,resource);
 if activate then
  if is_active or previous->'active' is distinct from 'false'::jsonb then
   raise exception 'action definition: not_retired' using errcode='22023';end if;
  judgment:=previous->'judgment'||jsonb_build_object('restores_retirement',previous->>'revision_id');
 else
  lock table authz.nexloop_authority_facts,ontology.objects,ontology.object_type_versions,control.nexloop_effect_action_admissions,
   control.nexloop_effect_contexts,runtime.nexloop_effect_intents,authz.nexloop_run_credentials,control.nexloop_action_pin_inventory
   in share mode nowait;
  judgment:=control.nexloop_action_retire_judgment(p_tenant,resource,clock_timestamp());
  if judgment->'retirable' is distinct from 'true'::jsonb then
   raise exception 'action definition: %',judgment->>'reason' using errcode='22023';end if;
 end if;
 set constraints control.action_definition_authority_revision deferred;
 update control.nexloop_action_definitions set active=activate where tenant_id=p_tenant and world='real' and resource_id=resource;
 revision_id:=gen_random_uuid();
 revision_number:=coalesce((previous->>'revision')::bigint,0)+1;
 new_state:=case when activate then 'active' else 'retired' end;
 reason:=case when activate then 'owner_restoration' else 'retirement_preconditions_met' end;
 recorded_at:=clock_timestamp();
 insert into control.nexloop_action_definition_revisions
  (tenant_id,world,resource_id,revision,revision_id,state,principal_id,reason,judgment,recorded_at)
 values(p_tenant,p_world,resource,revision_number,revision_id,new_state,p_principal,reason,judgment,recorded_at);
 action:=case when activate then 'nexloop.action_definition.reactivate' else 'nexloop.action_definition.retire' end;
 revision:=jsonb_build_object('revision_id',revision_id,'revision',revision_number,'resource_id',resource,
  'active',activate,'reason',reason,'judgment',judgment);
 insert into runtime.audit_events(event_id,action,tenant_id,actor_id,trace_id,request_id,capability_name,payload,created_at)
  values(revision_id::text,action,p_tenant,p_principal,'action_definition_lifecycle',p_intent,action,revision,recorded_at);
 return revision;
exception when lock_not_available then raise exception 'action definition state is changing' using errcode='40001';
end $$;

-- Enrich only the lineage used by workbench roles. Inactive versions from other mechanisms retain the §2.1 refusal.
create function control.nexloop_workbench_action_lineage(p_tenant text) returns jsonb
 language sql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
 select coalesce(jsonb_agg(
  case when line->>'world'='real' and line->'active'='false'::jsonb
       and control.nexloop_action_retirement_revision(p_tenant,line->>'world',line->>'resource_id')->'active'='false'::jsonb
   then line||'{"retired":true}'::jsonb else line end),'[]'::jsonb)
 from jsonb_array_elements(control.nexloop_service_grant_action_lineage(p_tenant)) line
$$;

-- A retirement must raise manifest_version even when another publication raises the derived count at the same time.
create function control.nexloop_check_workbench_action_retirements(p_tenant text,p_previous integer,p_next integer,p_roles jsonb) returns boolean
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
begin
 if session_user<>'nexloop_configurator' then raise exception 'trusted configuration only' using errcode='42501';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 -- Serialize with lifecycle writes through the end of this workbench apply.
 lock table control.nexloop_action_definitions in row exclusive mode;
 return not exists(
  select 1 from control.nexloop_action_definitions d cross join lateral jsonb_each(p_roles) r
  where d.tenant_id=p_tenant and d.world='real' and not d.active and r.value ? d.resource_id
   and control.nexloop_action_retirement_revision(p_tenant,d.world,d.resource_id)->'active'='false'::jsonb
 ) and not exists(
  select 1 from (select distinct on (role) role,grant_facts from control.nexloop_workbench_role_templates
    where tenant_id=p_tenant order by role,version desc) template
  cross join lateral jsonb_array_elements(template.grant_facts) fact
  join control.nexloop_action_definitions d on d.tenant_id=p_tenant and d.world='real' and not d.active
   and d.resource_id=fact->'key'->>1 and fact->>'kind'='grants'
  where control.nexloop_action_retirement_revision(p_tenant,d.world,d.resource_id)->'active'='false'::jsonb
   and (case when p_next>=1000 then p_next/1000 else p_next end)
     <=(case when p_previous>=1000 then p_previous/1000 else p_previous end));
end $$;

-- Template rewrites revoke grants that have an instance record. The workbench
-- configurator also publishes Human facts directly, including for seeded members.
-- Reconcile those facts against the roles that were just installed.
create function control.nexloop_revoke_retired_workbench_grants(p_tenant text) returns void
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare cfg control.nexloop_workbench_configurations;
begin
 if session_user<>'nexloop_configurator' then raise exception 'trusted configuration only' using errcode='42501';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 perform control.nexloop_workbench_member_lock(p_tenant);
 lock table control.nexloop_action_definitions in row exclusive mode;
 cfg:=control.nexloop_workbench_current(p_tenant);
 if cfg.tenant_id is null then return;end if;

 with changed as (
  select f.entity_key, f.payload||jsonb_build_object('grants',g.remaining) as payload
  from authz.nexloop_authority_facts f
  join control.nexloop_action_definitions d on d.tenant_id=f.tenant_id and d.world='real'
   and d.resource_id=f.entity_key[2] and not d.active
  cross join lateral (
   select coalesce(jsonb_agg(e order by n) filter(where not workbench),'[]'::jsonb) as remaining,
    bool_or(workbench) as removed
   from (
    select e,n,coalesce(e->>'role_id' in ('nexloop-workbench-role:owner','nexloop-workbench-role:operator',
     'nexloop-workbench-role:reviewer'),false) as workbench
    from jsonb_array_elements(f.payload->'grants') with ordinality as entries(e,n)
   ) classified
  ) g
  where f.tenant_id=p_tenant and f.fact_kind='grants' and f.payload->>'subject_kind'='human' and g.removed
   and control.nexloop_action_retirement_revision(p_tenant,d.world,d.resource_id)->'active'='false'::jsonb
   and not exists(select 1 from jsonb_each(cfg.roles) r where r.value ? d.resource_id)
  order by f.entity_key for update of f
 )
 update authz.nexloop_authority_facts f
 set payload=c.payload||jsonb_build_object('snapshot_digest',
  control.nexloop_authority_digest(c.payload-'snapshot_digest'-'repository_witness'))
 from changed c where f.tenant_id=p_tenant and f.fact_kind='grants' and f.entity_key=c.entity_key;
end $$;

-- Generic Run issuance can carry a grant for an inactive predecessor until the next workbench apply.
-- Fence it at persistence, including a Run that authorized before this retirement committed.
create function authz.nexloop_reject_retired_run_resources() returns trigger
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare tenant text;prior text:=current_setting('eios.tenant_id',true);d record;
begin
 if new.world<>'real' then return new;end if;
 select tenant_id into tenant from authz.nexloop_service_credentials where token_digest=new.source_digest;
 perform set_config('eios.tenant_id',tenant,true);
 for d in select resource_id,active from control.nexloop_action_definitions
  where tenant_id=tenant and world=new.world and resource_id=any(new.allowed_resources) order by resource_id for share loop
  if not d.active and control.nexloop_action_retirement_revision(tenant,new.world,d.resource_id)->'active'='false'::jsonb then
   raise exception 'Run cannot name a retired Action' using errcode='42501';end if;
 end loop;
 perform set_config('eios.tenant_id',coalesce(prior,''),true);
 return new;
end $$;
create trigger nx066_retired_run_resources before insert or update of allowed_resources on authz.nexloop_run_credentials
 for each row execute function authz.nexloop_reject_retired_run_resources();

do $$declare f text;begin
 foreach f in array array[
  'control.nexloop_record_action_pins(text,text,text[])',
  'control.nexloop_action_retire_reason(boolean,boolean,boolean,boolean,boolean,boolean)',
  'control.nexloop_retirement_effect_covered(text,text,text,integer)',
  'control.nexloop_action_retire_judgment(text,text,timestamptz)',
  'control.nexloop_preview_action_retirements(text)',
  'control.nexloop_action_definition_revisions_append_only()',
  'control.nexloop_action_retirement_revision(text,text,text)',
  'control.nexloop_governed_set_action_definition_status(text,text,text,text,text,jsonb)',
  'control.nexloop_workbench_action_lineage(text)',
  'control.nexloop_check_workbench_action_retirements(text,integer,integer,jsonb)',
  'control.nexloop_revoke_retired_workbench_grants(text)',
  'authz.nexloop_reject_retired_run_resources()'] loop
  execute format('alter function %s owner to nexloop_owner',f);
  execute format('revoke all on function %s from public',f);
 end loop;
end $$;
grant execute on function control.nexloop_record_action_pins(text,text,text[]),control.nexloop_preview_action_retirements(text),
 control.nexloop_workbench_action_lineage(text),control.nexloop_check_workbench_action_retirements(text,integer,integer,jsonb),
 control.nexloop_revoke_retired_workbench_grants(text) to nexloop_configurator;

insert into control.nexloop_governed_capabilities(capability,operation,subject_rule,handler,source_task) values
 ('action_definition.retire','retire_action_definition','human','control.nexloop_governed_set_action_definition_status(text,text,text,text,text,jsonb)','NX-066'),
 ('action_definition.reactivate','reactivate_action_definition','human','control.nexloop_governed_set_action_definition_status(text,text,text,text,text,jsonb)','NX-066');
