-- Review 2026-12-04 on 0437: machine_access.denied_24h summed every refused machine key of the deployment, so each tenant's metrics
-- block (and its machine_key_denials alert) counted the refusals of other tenants' keys. The person decided (2026-12-05) to split it
-- per tenant.
--
-- * runtime.nexloop_machine_call_counts: a denied call may carry a tenant. It is the tenant of the key whose prefix was presented
--   (wrong secret, revoked, expired, deactivated client or a C1 refusal); a prefix that names no key still counts with no tenant.
--   Every other outcome still requires a tenant. Rows written before this migration keep no tenant.
-- * authz.nexloop_machine_admit: on a refused key, counts the denial for the tenant of the presented prefix (if any). The answer to the
--   caller is unchanged ({status: denied}), so the caller learns nothing about whether the prefix exists.
-- * runtime.nexloop_machine_access_snapshot: denied_24h counts only this tenant's denials. Denials of an unknown prefix belong to no
--   tenant and are in no tenant's block; they stay in the table for the deployment's operators.
set local timezone = 'UTC';

alter table runtime.nexloop_machine_call_counts drop constraint nexloop_machine_call_counts_check;
alter table runtime.nexloop_machine_call_counts add constraint nexloop_machine_call_counts_tenant_check check(tenant_id is not null or outcome='denied');

create or replace function authz.nexloop_machine_admit(p_prefix text,p_digest text) returns jsonb
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare ident jsonb;pol control.nexloop_machine_rate_policies;v_tenant text;v_key text;v_now timestamptz:=clock_timestamp();
 v_window timestamptz:=date_trunc('minute',clock_timestamp());k integer;t integer;
begin
 begin
  ident:=authz.nexloop_machine_identity_snapshot(p_prefix,p_digest);
 exception when insufficient_privilege then
  select mk.tenant_id into v_tenant from authz.nexloop_machine_keys mk where p_prefix~'^[a-z2-7]{12}$' and mk.prefix_id=p_prefix;
  perform runtime.nexloop_machine_count(coalesce(v_tenant,''),'denied');
  return jsonb_build_object('status','denied');
 end;
 v_tenant:=ident->'binding'->>'tenant_id';v_key:=ident->'binding'->>'credential_id';
 select * into pol from control.nexloop_machine_rate_policies order by revision desc limit 1;
 if not found then
  perform runtime.nexloop_machine_count(v_tenant,'rate_policy_missing');
  return jsonb_build_object('status','rate_policy_missing');
 end if;
 delete from runtime.nexloop_machine_rate_buckets where window_start<v_now-interval '1 day';
 k:=runtime.nexloop_machine_bucket_step('key',v_key,v_window);
 t:=runtime.nexloop_machine_bucket_step('tenant',v_tenant,v_window);
 if k>pol.per_key_per_minute or t>pol.per_tenant_per_minute then
  perform runtime.nexloop_machine_count(v_tenant,'rate_limited');
  return jsonb_build_object('status','rate_limited','retry_after',greatest(1,ceil(extract(epoch from v_window+interval '1 minute'-v_now))::integer));
 end if;
 perform runtime.nexloop_machine_count(v_tenant,'admitted');
 return jsonb_build_object('status','ok','identity',ident);
end $$;

-- Metrics block (real world): whether a rate policy is in force and the last 24 hours of outcomes, all of this tenant.
create or replace function runtime.nexloop_machine_access_snapshot(p_tenant text) returns jsonb
 language sql stable security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
 select jsonb_build_object(
  'rate_policy_missing',case when exists(select 1 from control.nexloop_machine_rate_policies) then 0 else 1 end,
  'denied_24h',coalesce((select sum(calls) from runtime.nexloop_machine_call_counts where outcome='denied' and tenant_id=p_tenant
     and day>=((clock_timestamp()-interval '1 day') at time zone 'UTC')::date),0),
  'refused_policy_missing_24h',coalesce((select sum(calls) from runtime.nexloop_machine_call_counts where outcome='rate_policy_missing' and tenant_id=p_tenant
     and day>=((clock_timestamp()-interval '1 day') at time zone 'UTC')::date),0),
  'rate_limited_24h',coalesce((select sum(calls) from runtime.nexloop_machine_call_counts where outcome='rate_limited' and tenant_id=p_tenant
     and day>=((clock_timestamp()-interval '1 day') at time zone 'UTC')::date),0),
  'admitted_24h',coalesce((select sum(calls) from runtime.nexloop_machine_call_counts where outcome='admitted' and tenant_id=p_tenant
     and day>=((clock_timestamp()-interval '1 day') at time zone 'UTC')::date),0))
$$;
