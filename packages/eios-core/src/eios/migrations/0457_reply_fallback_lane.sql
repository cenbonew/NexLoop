-- ADR-048 batch 4: return the SQL lane of the issued fallback Run before the
-- caller signs its Context and registers the job. The registration guard in
-- 0456 still re-derives the lane and records the enrollment.
alter function authz.nexloop_reply_fallback_command(text,text,text,text,text)
 rename to nexloop_reply_fallback_command_before_lane_v0457;

create function authz.nexloop_reply_fallback_command(p_digest text,p_world text,p_text text,p_signature text,p_payload text)
 returns jsonb language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare
 v_result jsonb;
 v_tenant text;
 v_consumer text;
 v_lane text;
begin
 v_result:=authz.nexloop_reply_fallback_command_before_lane_v0457(p_digest,p_world,p_text,p_signature,p_payload);
 if (p_payload::jsonb)->>'verb' is distinct from 'issue' then return v_result;end if;

 -- The original port has verified the signed tenant and persisted the Run's
 -- assignment within this transaction. Resolve the Consumer from that binding.
 v_tenant:=(p_text::jsonb)->>'tenant_id';
 v_consumer:=authz.nexloop_run_lane_consumer(v_tenant,p_world,(v_result->>'run_id')::uuid);
 if v_consumer is null then
  raise exception 'fallback lane unavailable' using errcode='42501';
 end if;

 -- The general queue hint returns operations in check mode. The fallback
 -- needs the lane itself in both modes to select and sign the right profile.
 select x.lane into v_lane from authz.nexloop_lane_queue(v_tenant,p_world,v_consumer) x;
 return v_result || jsonb_build_object('lane',v_lane);
end $$;
alter function authz.nexloop_reply_fallback_command(text,text,text,text,text) owner to nexloop_owner;
revoke all on function authz.nexloop_reply_fallback_command(text,text,text,text,text) from public;

-- Transfer every existing caller to the wrapper and close the old entry point.
do $$
declare g record;
begin
 for g in select distinct a.grantee::regrole::text grantee
  from pg_proc pr cross join aclexplode(pr.proacl) a
  where pr.oid='authz.nexloop_reply_fallback_command_before_lane_v0457(text,text,text,text,text)'::regprocedure
   and a.privilege_type='EXECUTE' and a.grantee<>0 and a.grantee<>pr.proowner
 loop
  execute format('grant execute on function authz.nexloop_reply_fallback_command(text,text,text,text,text) to %I',g.grantee);
  execute format('revoke execute on function authz.nexloop_reply_fallback_command_before_lane_v0457(text,text,text,text,text) from %I',g.grantee);
 end loop;
end $$;
revoke all on function authz.nexloop_reply_fallback_command_before_lane_v0457(text,text,text,text,text) from public;

-- The simulation intake uses the wrapper even on a fresh install whose 0268 ACL
-- listed only the common ports. The existing signed authorization still applies.
grant execute on function authz.nexloop_reply_fallback_command(text,text,text,text,text) to nexloop_sim_api;
