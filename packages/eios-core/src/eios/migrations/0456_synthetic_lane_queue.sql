-- ADR-048 batch 2 (synthetic lane isolation). Temporary number; the dispatcher renumbers.
-- 1. control.nexloop_lane_queue_modes: per tenant and world, 'check' (default when absent) or 'enforce'; written only by the
--    configurator through control.nexloop_lane_queue_mode_set.
-- 2. control.nexloop_queue_claimants: the principals that may lease a queue's tasks, beyond holding its Action (ADR-048 §2.2);
--    written only by the configurator through control.nexloop_queue_claimant_register / _revoke. Enforced for queue 'synthetic'.
-- 3. runtime.nexloop_lane_enrollments: per task, the lane SQL derived at Run registration (from the bound rows, never from a
--    caller value), the queue the task was accepted into, the Run's runtime_profile and whether they disagreed (check mode).
--    No Consumer id is stored (persona revision only).
-- 4. authz.nexloop_lane_queue(tenant, world, consumer): synthetic for persona simulated_agent / synthetic, operations otherwise
--    (a missing persona row falls back to the real lane, ADR-048 §2.1). authz.nexloop_run_lane(tenant, world, run): the Consumer
--    of a Run read from its bound rows only - the Role Run binding, the message route's effect context, or the MessageAssignment
--    of the message (or fallback) Run issuance.
-- 5. authz.nexloop_lane_queue_hint(digest, world, consumer): the effective queue a caller should use (enforce: the lane; check:
--    operations). Advisory only; registration re-derives.
-- 6. authz.nexloop_runtime_activation_command wrapped (renamed once): verb register derives the lane; a task accepted into
--    'synthetic' whose Run is not deterministic-test is refused (the lane-level zero-cost invariant, every Run kind); enforce
--    refuses a queue that differs from the lane; check records the difference. Then the enrollment is recorded.
-- 7. authz.nexloop_queue_command wrapped (renamed once): on queue 'synthetic', claim/renew/finish/assert_lease need an active
--    claimant row for the caller's principal; a claimed synthetic task must carry a deterministic-test enrollment (defense in depth).

create table control.nexloop_lane_queue_modes (
 tenant_id text not null references control.nexloop_tenants(tenant_id),world text not null check(world='real'),
 mode text not null check(mode in ('check','enforce')),revision bigint not null check(revision>=1),
 updated_by text not null,updated_at timestamptz not null default clock_timestamp(),
 primary key(tenant_id,world)
);
create table control.nexloop_queue_claimants (
 tenant_id text not null references control.nexloop_tenants(tenant_id),world text not null check(world='real'),
 queue text not null check(queue ~ '^[A-Za-z][A-Za-z0-9_-]{0,63}$'),principal_id text not null check(length(principal_id) between 1 and 255),
 registered_by text not null,registered_at timestamptz not null default clock_timestamp(),
 revoked_by text,revoked_at timestamptz,check((revoked_at is null)=(revoked_by is null)),
 primary key(tenant_id,world,queue,principal_id)
);
create table runtime.nexloop_lane_enrollments (
 tenant_id text not null references control.nexloop_tenants(tenant_id),world text not null,task_id text not null,
 run_id uuid not null,queue text not null,lane text not null check(lane in ('operations','synthetic')),
 persona_revision bigint,runtime_profile text not null,mode text not null check(mode in ('check','enforce')),
 mismatch boolean not null,recorded_at timestamptz not null default clock_timestamp(),
 primary key(tenant_id,world,task_id),check(mode='check' or not mismatch)
);
alter table control.nexloop_lane_queue_modes owner to nexloop_owner;
alter table control.nexloop_queue_claimants owner to nexloop_owner;
alter table runtime.nexloop_lane_enrollments owner to nexloop_owner;
alter table control.nexloop_lane_queue_modes enable row level security;
alter table control.nexloop_lane_queue_modes force row level security;
alter table control.nexloop_queue_claimants enable row level security;
alter table control.nexloop_queue_claimants force row level security;
alter table runtime.nexloop_lane_enrollments enable row level security;
alter table runtime.nexloop_lane_enrollments force row level security;
create policy lane_mode_tenant on control.nexloop_lane_queue_modes to nexloop_owner
 using(tenant_id=current_setting('eios.tenant_id',true)) with check(tenant_id=current_setting('eios.tenant_id',true));
create policy queue_claimant_tenant on control.nexloop_queue_claimants to nexloop_owner
 using(tenant_id=current_setting('eios.tenant_id',true)) with check(tenant_id=current_setting('eios.tenant_id',true));
create policy lane_enrollment_tenant on runtime.nexloop_lane_enrollments to nexloop_owner
 using(tenant_id=current_setting('eios.tenant_id',true)) with check(tenant_id=current_setting('eios.tenant_id',true));
revoke all on control.nexloop_lane_queue_modes,control.nexloop_queue_claimants,runtime.nexloop_lane_enrollments
 from public,nexloop_api,nexloop_scheduler,nexloop_domain_worker,nexloop_action_worker,nexloop_identity,nexloop_configurator;

-- Trusted configuration only (the configurator's own session, as 0451).
create function control.nexloop_lane_queue_mode_set(p_tenant text,p_world text,p_mode text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare r control.nexloop_lane_queue_modes;
begin
 if session_user is distinct from 'nexloop_configurator' then raise exception 'trusted configuration only' using errcode='42501';end if;
 if p_mode not in ('check','enforce') or p_world is distinct from 'real' then raise exception 'lane mode invalid';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 insert into control.nexloop_lane_queue_modes(tenant_id,world,mode,revision,updated_by) values(p_tenant,p_world,p_mode,1,session_user)
 on conflict(tenant_id,world) do update set mode=excluded.mode,revision=control.nexloop_lane_queue_modes.revision+1,
  updated_by=excluded.updated_by,updated_at=clock_timestamp()
 returning * into r;
 return jsonb_build_object('tenant_id',r.tenant_id,'world',r.world,'mode',r.mode,'revision',r.revision);
end $$;
create function control.nexloop_queue_claimant_register(p_tenant text,p_world text,p_queue text,p_principal text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
begin
 if session_user is distinct from 'nexloop_configurator' then raise exception 'trusted configuration only' using errcode='42501';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 insert into control.nexloop_queue_claimants(tenant_id,world,queue,principal_id,registered_by) values(p_tenant,p_world,p_queue,p_principal,session_user)
 on conflict(tenant_id,world,queue,principal_id) do update set registered_by=excluded.registered_by,registered_at=clock_timestamp(),revoked_by=null,revoked_at=null
  where control.nexloop_queue_claimants.revoked_at is not null;
 return jsonb_build_object('queue',p_queue,'principal_id',p_principal,'active',true);
end $$;
create function control.nexloop_queue_claimant_revoke(p_tenant text,p_world text,p_queue text,p_principal text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare n integer;
begin
 if session_user is distinct from 'nexloop_configurator' then raise exception 'trusted configuration only' using errcode='42501';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 update control.nexloop_queue_claimants set revoked_by=session_user,revoked_at=clock_timestamp()
  where tenant_id=p_tenant and world=p_world and queue=p_queue and principal_id=p_principal and revoked_at is null;
 get diagnostics n=row_count;
 return jsonb_build_object('queue',p_queue,'principal_id',p_principal,'revoked',n=1);
end $$;
alter function control.nexloop_lane_queue_mode_set(text,text,text) owner to nexloop_owner;
alter function control.nexloop_queue_claimant_register(text,text,text,text) owner to nexloop_owner;
alter function control.nexloop_queue_claimant_revoke(text,text,text,text) owner to nexloop_owner;
revoke all on function control.nexloop_lane_queue_mode_set(text,text,text),control.nexloop_queue_claimant_register(text,text,text,text),
 control.nexloop_queue_claimant_revoke(text,text,text,text) from public;
grant execute on function control.nexloop_lane_queue_mode_set(text,text,text),control.nexloop_queue_claimant_register(text,text,text,text),
 control.nexloop_queue_claimant_revoke(text,text,text,text) to nexloop_configurator;

-- The configurator reads the active claimants of a queue (service_grants apply plans its changes from them).
create function control.nexloop_queue_claimants_active(p_tenant text,p_world text,p_queue text) returns table(principal_id text)
 language plpgsql stable security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
begin
 if session_user is distinct from 'nexloop_configurator' then raise exception 'trusted configuration only' using errcode='42501';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 return query select c.principal_id from control.nexloop_queue_claimants c
  where c.tenant_id=p_tenant and c.world=p_world and c.queue=p_queue and c.revoked_at is null order by 1;
end $$;
alter function control.nexloop_queue_claimants_active(text,text,text) owner to nexloop_owner;
revoke all on function control.nexloop_queue_claimants_active(text,text,text) from public;
grant execute on function control.nexloop_queue_claimants_active(text,text,text) to nexloop_configurator;

-- The lane of a Consumer (ADR-048 §2.1). No persona row: operations, the real lane.
create function authz.nexloop_lane_queue(p_tenant text,p_world text,p_consumer text,out lane text,out persona_revision bigint)
 language plpgsql stable security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare v_persona text;
begin
 perform set_config('eios.tenant_id',p_tenant,true);
 select p.persona,p.revision into v_persona,persona_revision from control.nexloop_consumer_personas p
  where p.tenant_id=p_tenant and p.world=p_world and p.consumer_id=p_consumer;
 lane:=case when v_persona in ('simulated_agent','synthetic') then 'synthetic' else 'operations' end;
end $$;
-- The Consumer of a Run, from its bound rows only (never a caller value): Role Run binding, message route effect context,
-- MessageAssignment of the message or fallback Run issuance. null when none is bound.
create function authz.nexloop_run_lane_consumer(p_tenant text,p_world text,p_run uuid) returns text
 language plpgsql stable security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare v text;
begin
 perform set_config('eios.tenant_id',p_tenant,true);
 select b.consumer_id into v from authz.nexloop_role_run_bindings b where b.run_id=p_run and b.tenant_id=p_tenant and b.world=p_world;
 if v is not null then return v;end if;
 select c.consumer_id into v from runtime.nexloop_message_routes r join control.nexloop_effect_contexts c on c.context_id=r.context_id
  where r.run_id=p_run and r.tenant_id=p_tenant and r.world=p_world and c.tenant_id=p_tenant;
 if v is not null then return v;end if;
 select o.properties->>'consumer_id' into v from (
   select i.assignment_id from authz.nexloop_message_run_issuances i where i.run_id=p_run and i.tenant_id=p_tenant and i.world=p_world
   union all
   select f.assignment_id from authz.nexloop_message_fallback_issuances f where f.run_id=p_run and f.tenant_id=p_tenant and f.world=p_world) a
  join ontology.objects o on o.tenant_id=p_tenant and o.world=p_world and o.object_id=a.assignment_id and o.type_name='MessageAssignment'
  limit 1;
 return v;
end $$;
create function authz.nexloop_lane_mode(p_tenant text,p_world text) returns text
 language plpgsql stable security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare v text;
begin
 perform set_config('eios.tenant_id',p_tenant,true);
 select m.mode into v from control.nexloop_lane_queue_modes m where m.tenant_id=p_tenant and m.world=p_world;
 return coalesce(v,'check');
end $$;
alter function authz.nexloop_lane_queue(text,text,text) owner to nexloop_owner;
alter function authz.nexloop_run_lane_consumer(text,text,uuid) owner to nexloop_owner;
alter function authz.nexloop_lane_mode(text,text) owner to nexloop_owner;
revoke all on function authz.nexloop_lane_queue(text,text,text),authz.nexloop_run_lane_consumer(text,text,uuid),authz.nexloop_lane_mode(text,text) from public;

-- Advisory: the queue a service should use for a Consumer's Run (enforce: its lane; check: operations, the current behaviour).
create function authz.nexloop_lane_queue_hint(p_digest text,p_world text,p_consumer text) returns text
 language plpgsql stable security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare ident jsonb;tenant text;
begin
 ident:=authz.nexloop_service_identity_snapshot(p_digest,p_world);
 if ident->'run_context' is distinct from 'null'::jsonb or ident->'binding'->>'subject_kind' is distinct from 'service' then
  raise exception 'lane hint unavailable' using errcode='42501';end if;
 tenant:=ident->'binding'->>'tenant_id';
 if authz.nexloop_lane_mode(tenant,p_world)='enforce' then return (authz.nexloop_lane_queue(tenant,p_world,p_consumer)).lane;end if;
 return 'operations';
end $$;
alter function authz.nexloop_lane_queue_hint(text,text,text) owner to nexloop_owner;
revoke all on function authz.nexloop_lane_queue_hint(text,text,text) from public;
grant execute on function authz.nexloop_lane_queue_hint(text,text,text) to nexloop_api,nexloop_scheduler,nexloop_domain_worker;

-- Registration: lane, zero-cost invariant, enforce/check, enrollment.
alter function authz.nexloop_runtime_activation_command(text,text,text,text,text) rename to nexloop_runtime_activation_command_before_lane_v0456;
create function authz.nexloop_runtime_activation_command(p_digest text,p_world text,p_text text,p_signature text,p_payload text)
 returns jsonb language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare p jsonb;cmd jsonb;r jsonb;ident jsonb;tenant text;run uuid;q text;consumer text;v_lane text;v_rev bigint;v_mode text;v_profile text;
begin
 begin p:=p_payload::jsonb;exception when others then p:=null;end;
 if p is null or jsonb_typeof(p) is distinct from 'object' or p->>'verb' is distinct from 'register' then
  return authz.nexloop_runtime_activation_command_before_lane_v0456(p_digest,p_world,p_text,p_signature,p_payload);
 end if;
 begin cmd:=(p->>'command_text')::jsonb;run:=(cmd->>'run_id')::uuid;exception when others then cmd:=null;run:=null;end;
 q:=p->>'queue';
 if run is null or q is null or jsonb_typeof(cmd->'runtime_profile') is distinct from 'string' then
  -- Malformed: the original refuses it with its own error.
  return authz.nexloop_runtime_activation_command_before_lane_v0456(p_digest,p_world,p_text,p_signature,p_payload);
 end if;
 ident:=authz.nexloop_service_identity_snapshot(p_digest,p_world);tenant:=ident->'binding'->>'tenant_id';
 if tenant is null then return authz.nexloop_runtime_activation_command_before_lane_v0456(p_digest,p_world,p_text,p_signature,p_payload);end if;
 consumer:=authz.nexloop_run_lane_consumer(tenant,p_world,run);
 v_lane:='operations';
 if consumer is not null then select x.lane,x.persona_revision into v_lane,v_rev from authz.nexloop_lane_queue(tenant,p_world,consumer) x;end if;
 v_mode:=authz.nexloop_lane_mode(tenant,p_world);v_profile:=cmd->>'runtime_profile';
 if q='synthetic' and v_profile is distinct from 'deterministic-test' then
  raise exception 'synthetic lane requires deterministic-test' using errcode='42501';end if;
 if v_mode='enforce' and q is distinct from v_lane then
  raise exception 'lane queue mismatch' using errcode='42501';end if;
 r:=authz.nexloop_runtime_activation_command_before_lane_v0456(p_digest,p_world,p_text,p_signature,p_payload);
 perform set_config('eios.tenant_id',tenant,true);
 insert into runtime.nexloop_lane_enrollments(tenant_id,world,task_id,run_id,queue,lane,persona_revision,runtime_profile,mode,mismatch)
  values(tenant,p_world,p->>'task_id',run,q,v_lane,v_rev,v_profile,v_mode,q is distinct from v_lane)
  on conflict(tenant_id,world,task_id) do nothing;
 return r;
end $$;
alter function authz.nexloop_runtime_activation_command(text,text,text,text,text) owner to nexloop_owner;
revoke all on function authz.nexloop_runtime_activation_command(text,text,text,text,text) from public;

-- Lease: claimant registry and defense in depth on queue 'synthetic'.
alter function authz.nexloop_queue_command(text,text,text,text,text) rename to nexloop_queue_command_before_lane_v0456;
create function authz.nexloop_queue_command(p_digest text,p_world text,p_text text,p_signature text,p_payload text)
 returns jsonb language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare p jsonb;r jsonb;ident jsonb;tenant text;principal text;e runtime.nexloop_lane_enrollments;
begin
 begin p:=p_payload::jsonb;exception when others then p:=null;end;
 if p is null or jsonb_typeof(p) is distinct from 'object' or p->>'queue' is distinct from 'synthetic'
  or p->>'verb' not in ('claim','renew','finish','assert_lease') then
  return authz.nexloop_queue_command_before_lane_v0456(p_digest,p_world,p_text,p_signature,p_payload);
 end if;
 ident:=authz.nexloop_service_identity_snapshot(p_digest,p_world);
 tenant:=ident->'binding'->>'tenant_id';principal:=ident->'binding'->>'subject_principal_id';
 perform set_config('eios.tenant_id',tenant,true);
 if tenant is null or principal is null or not exists(select 1 from control.nexloop_queue_claimants c where c.tenant_id=tenant and c.world=p_world
   and c.queue='synthetic' and c.principal_id=principal and c.revoked_at is null) then
  raise exception 'queue claimant denied' using errcode='42501';end if;
 r:=authz.nexloop_queue_command_before_lane_v0456(p_digest,p_world,p_text,p_signature,p_payload);
 if p->>'verb'='claim' and r is not null and r ? 'task_id' then
  perform set_config('eios.tenant_id',tenant,true);
  select * into e from runtime.nexloop_lane_enrollments x where x.tenant_id=tenant and x.world=p_world and x.task_id=r->>'task_id';
  if not found or e.runtime_profile is distinct from 'deterministic-test' then
   raise exception 'synthetic lane requires deterministic-test' using errcode='42501';end if;
 end if;
 return r;
end $$;
alter function authz.nexloop_queue_command(text,text,text,text,text) owner to nexloop_owner;
revoke all on function authz.nexloop_queue_command(text,text,text,text,text) from public;

-- The wrappers keep exactly the grants of the functions they wrap (application and simulation roles alike).
do $$declare g record;begin
 for g in select a.grantee::regrole::text grantee,'authz.nexloop_runtime_activation_command(text,text,text,text,text)' f
   from pg_proc pr cross join aclexplode(pr.proacl) a
   where pr.oid='authz.nexloop_runtime_activation_command_before_lane_v0456(text,text,text,text,text)'::regprocedure
    and a.privilege_type='EXECUTE' and a.grantee<>0 and a.grantee<>pr.proowner
  union all
  select a.grantee::regrole::text,'authz.nexloop_queue_command(text,text,text,text,text)'
   from pg_proc pr cross join aclexplode(pr.proacl) a
   where pr.oid='authz.nexloop_queue_command_before_lane_v0456(text,text,text,text,text)'::regprocedure
    and a.privilege_type='EXECUTE' and a.grantee<>0 and a.grantee<>pr.proowner
 loop
  execute format('grant execute on function %s to %I',g.f,g.grantee);
 end loop;
end $$;
-- ... and the renamed originals are no longer callable directly (as 0131, 0171).
do $$declare g record;begin
 for g in select a.grantee::regrole::text grantee,pr.oid::regprocedure::text f from pg_proc pr cross join aclexplode(pr.proacl) a
   where pr.oid in ('authz.nexloop_runtime_activation_command_before_lane_v0456(text,text,text,text,text)'::regprocedure,
                    'authz.nexloop_queue_command_before_lane_v0456(text,text,text,text,text)'::regprocedure)
    and a.privilege_type='EXECUTE' and a.grantee<>0 and a.grantee<>pr.proowner
 loop
  execute format('revoke execute on function %s from %I',g.f,g.grantee);
 end loop;
end $$;
revoke all on function authz.nexloop_runtime_activation_command_before_lane_v0456(text,text,text,text,text),
 authz.nexloop_queue_command_before_lane_v0456(text,text,text,text,text) from public;
