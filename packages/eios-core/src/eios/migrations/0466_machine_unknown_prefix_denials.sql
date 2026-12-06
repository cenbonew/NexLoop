-- The real-world machine_access block already carries the deployment-wide rate policy flag.
-- Sum only unattributed denials here. Like denied_24h, the source has UTC day buckets.
set local timezone = 'UTC';

create or replace function runtime.nexloop_machine_access_snapshot(p_tenant text) returns jsonb
 language sql stable security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
 select jsonb_build_object(
  'rate_policy_missing',case when exists(select 1 from control.nexloop_machine_rate_policies) then 0 else 1 end,
  'unknown_prefix_denied_24h',coalesce((select sum(calls) from runtime.nexloop_machine_call_counts where outcome='denied' and tenant_id is null
     and day>=((clock_timestamp()-interval '1 day') at time zone 'UTC')::date),0),
  'denied_24h',coalesce((select sum(calls) from runtime.nexloop_machine_call_counts where outcome='denied' and tenant_id=p_tenant
     and day>=((clock_timestamp()-interval '1 day') at time zone 'UTC')::date),0),
  'refused_policy_missing_24h',coalesce((select sum(calls) from runtime.nexloop_machine_call_counts where outcome='rate_policy_missing' and tenant_id=p_tenant
     and day>=((clock_timestamp()-interval '1 day') at time zone 'UTC')::date),0),
  'rate_limited_24h',coalesce((select sum(calls) from runtime.nexloop_machine_call_counts where outcome='rate_limited' and tenant_id=p_tenant
     and day>=((clock_timestamp()-interval '1 day') at time zone 'UTC')::date),0),
  'admitted_24h',coalesce((select sum(calls) from runtime.nexloop_machine_call_counts where outcome='admitted' and tenant_id=p_tenant
     and day>=((clock_timestamp()-interval '1 day') at time zone 'UTC')::date),0))
$$;
