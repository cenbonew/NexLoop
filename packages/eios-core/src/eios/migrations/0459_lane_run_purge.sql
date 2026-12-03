-- ADR-048 G1: use the immutable enrollment fact for both file dispatch and acknowledgement.
-- The existing erasure Action and service role govern all access; no enrollment table grants.
create index nexloop_lane_enrollment_run_idx
 on runtime.nexloop_lane_enrollments(tenant_id,world,run_id,lane);

alter function authz.nexloop_erasure_command(text,text,text,text,text) rename to nexloop_erasure_command_before_purge_v0459;
revoke all on function authz.nexloop_erasure_command_before_purge_v0459(text,text,text,text,text)
 from public,nexloop_domain_worker;

create function authz.nexloop_erasure_command(p_digest text,p_world text,p_text text,p_signature text,p_payload text)
 returns jsonb language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare
 c jsonb:=p_payload::jsonb; verb text:=c->>'verb'; t text; actor text; v_limit integer; runs jsonb:='[]';
 v_lane text; recorded_lane text; outcome text:=c->>'outcome'; item runtime.nexloop_run_purge_items; candidate record;
 request control.nexloop_consumer_erasures;
begin
 if verb is null or verb not in ('step','run_purges','run_purged','synthetic_run_purges_pending','residual_run_purges','residual_run_checked') then
  return authz.nexloop_erasure_command_before_purge_v0459(p_digest,p_world,p_text,p_signature,p_payload);
 end if;
 t:=authz.nexloop_plan_port_tenant(p_digest,p_world,p_text,p_signature,p_payload,'nexloop-erasure-v1',
  'eios:action:nexloop.erasure.execute:1',array['nexloop_domain_worker']);
 actor:='service:'||((p_text::jsonb)->>'principal_id');
 perform set_config('eios.tenant_id',t,true);
 if verb='step' then
  if coalesce(c->>'request_id','')!~'^[A-Za-z0-9._:-]{1,190}$' then
   raise exception 'erasure command invalid' using errcode='22023';
  end if;
  -- An expiry item can predate the erasure and keep its own request_ref (the queue is unique per Run).
  -- Lock the request before checking the final phase so concurrent steps cannot advance past this guard.
  select e.* into request from control.nexloop_consumer_erasures e
   where e.tenant_id=t and e.world=p_world and e.request_id=c->>'request_id' for update skip locked;
  if not found then
   return jsonb_build_object('request_id',c->>'request_id','progress',false);
  end if;
  if request.phase='consumer' and exists(
   select 1 from runtime.nexloop_run_purge_items i
   where i.tenant_id=t and i.world=p_world and i.state='pending'
    and i.run_id in (select runtime.nexloop_consumer_runs(t,p_world,request.consumer_id))
  ) then
   return jsonb_build_object('request_id',request.request_id,'state','purging','phase','consumer','progress',false,'waiting','files');
  end if;
  return authz.nexloop_erasure_command_before_purge_v0459(p_digest,p_world,p_text,p_signature,p_payload);
 end if;
 v_lane:=c->>'lane';
 if v_lane is null or v_lane not in ('operations','synthetic')
  or (verb in ('residual_run_purges','residual_run_checked','synthetic_run_purges_pending') and v_lane<>'synthetic') then
  raise exception 'erasure purge lane invalid' using errcode='22023';
 end if;

 if verb='run_purges' then
  v_limit:=coalesce((c->>'limit')::integer,50);
  if v_limit not between 1 and 200 then raise exception 'erasure command invalid' using errcode='22023';end if;
  for candidate in
   select i.*,e.lane as enrolled_lane from runtime.nexloop_run_purge_items i
   left join lateral (
    select x.lane from runtime.nexloop_lane_enrollments x
    where x.tenant_id=i.tenant_id and x.world=i.world and x.run_id=i.run_id
    order by (x.lane='synthetic') desc limit 1
   ) e on true
   where i.tenant_id=t and i.world=p_world and i.state='pending' and coalesce(e.lane,'operations')=v_lane
    and not exists(select 1 from authz.nexloop_runtime_run_bindings b
     join runtime.jobs j on j.tenant_id=b.tenant_id and j.job_id=b.task_id
     where b.tenant_id=t and b.world=p_world and b.run_id=i.run_id
      and j.status not in ('succeeded','failed','dead_lettered','cancelled'))
   order by i.attempts,i.created_at,i.run_id limit v_limit
  loop
   if candidate.enrolled_lane is null then
    insert into runtime.audit_events(event_id,action,tenant_id,actor_id,trace_id,request_id,payload,created_at)
     values('run-purge-lane-missing:'||candidate.run_id,'nexloop.erasure.run_purge_lane_missing',t,actor,'erasure',
      candidate.request_ref,jsonb_build_object('run_id',candidate.run_id,'lane',v_lane),clock_timestamp()) on conflict do nothing;
   end if;
   runs:=runs||jsonb_build_array(candidate.run_id);
  end loop;
  return jsonb_build_object('runs',runs);
 elsif verb='synthetic_run_purges_pending' then
  return jsonb_build_object('pending',(select count(*) from runtime.nexloop_run_purge_items i
   where i.tenant_id=t and i.world=p_world and i.state='pending'
    and exists(select 1 from runtime.nexloop_lane_enrollments e
     where e.tenant_id=t and e.world=p_world and e.run_id=i.run_id and e.lane='synthetic')));
 elsif verb='residual_run_purges' then
  v_limit:=coalesce((c->>'limit')::integer,50);
  if v_limit not between 1 and 200 then raise exception 'erasure command invalid' using errcode='22023';end if;
  select coalesce(jsonb_agg(r.run_id order by r.run_id),'[]') into runs from (
   select i.run_id from runtime.nexloop_run_purge_items i
   where i.tenant_id=t and i.world=p_world and i.state='purged'
    and (c->>'after_run_id' is null or i.run_id>(c->>'after_run_id')::uuid)
    and exists(select 1 from runtime.nexloop_lane_enrollments e
     where e.tenant_id=t and e.world=p_world and e.run_id=i.run_id and e.lane='synthetic')
   order by i.run_id limit v_limit
  ) r;
  return jsonb_build_object('runs',runs);
 end if;

 if coalesce(c->>'run_id','')!~'^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$'
  or outcome is null or outcome not in ('purged','absent','failed') then
  raise exception 'erasure command invalid' using errcode='22023';
 end if;
 select i.* into item from runtime.nexloop_run_purge_items i
  where i.tenant_id=t and i.world=p_world and i.run_id=(c->>'run_id')::uuid for update;
 if not found then raise exception 'erasure purge item unavailable' using errcode='42501';end if;
 select e.lane into recorded_lane from runtime.nexloop_lane_enrollments e
  where e.tenant_id=t and e.world=p_world and e.run_id=item.run_id
  order by (e.lane='synthetic') desc limit 1;
 if v_lane<>coalesce(recorded_lane,'operations') then
  raise exception 'erasure purge lane mismatch' using errcode='42501';
 end if;

 if verb='run_purged' then
  return authz.nexloop_erasure_command_before_purge_v0459(p_digest,p_world,p_text,p_signature,p_payload);
 end if;
 if item.state<>'purged' or outcome='failed' then raise exception 'residual purge not confirmed' using errcode='42501';end if;
 insert into runtime.audit_events(event_id,action,tenant_id,actor_id,trace_id,request_id,payload,created_at)
  values('run-purge-residual:'||outcome||':'||item.run_id,'nexloop.erasure.run_purge_residual_checked',t,actor,'erasure',
   item.request_ref,jsonb_build_object('run_id',item.run_id,'lane',v_lane,'outcome',outcome),clock_timestamp()) on conflict do nothing;
 return jsonb_build_object('run_id',item.run_id,'outcome',outcome);
end $$;
alter function authz.nexloop_erasure_command(text,text,text,text,text) owner to nexloop_owner;
revoke all on function authz.nexloop_erasure_command(text,text,text,text,text) from public;
grant execute on function authz.nexloop_erasure_command(text,text,text,text,text) to nexloop_domain_worker;
