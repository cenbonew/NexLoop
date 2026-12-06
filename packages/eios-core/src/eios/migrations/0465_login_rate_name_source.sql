-- Login rate limit by account name (review 2026-12-05, design confirmed by the owner): the per-name bucket alone let anyone lock an
-- account out from many sources. Now the name is limited mainly together with the source address (name_source, half the tenant's
-- local_login maximum, rounded up), plus a looser name-only ceiling (name, five times the maximum) against spraying one account
-- from many sources. Both name buckets use the local_login policy's window and are cleared after a successful login; the source
-- address bucket (control.nexloop_consume_browser_rate_limit, action local_login) is unchanged and never cleared, so logging in
-- to one's own account cannot reopen a source. No new policy row: deployments keep publishing local_login only.
-- Counters live in control.nexloop_browser_rate_counters under the actions local_login:name_source and local_login:name.

create function control.nexloop_consume_browser_login_rate(p_tenant text,p_dimension text,p_digest bytea,p_operator text,p_request text,p_trace text)
 returns table(allowed boolean,retry_after_seconds integer,remaining integer,window_ends_at timestamptz,revision bigint)
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare policy_row control.nexloop_browser_rate_policies;counter_row control.nexloop_browser_rate_counters;now_at timestamptz;
 v_action text;v_maximum integer;
begin
 if session_user<>'nexloop_identity' or p_operator is distinct from session_user or p_dimension is null or p_dimension not in ('name_source','name')
  or p_tenant is null or length(p_tenant) not between 1 and 320
  or p_request is null or length(p_request) not between 1 and 320 or p_trace is null or length(p_trace) not between 1 and 320
  or p_digest is null or octet_length(p_digest)<>32 then raise exception 'identity rate limit unavailable' using errcode='42501';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 select * into policy_row from control.nexloop_browser_rate_policies p
  where p.tenant_id=p_tenant and p.action='local_login' and p.operator_principal_id=p_operator and p.active for share;
 if not found then raise exception 'identity rate limit unavailable' using errcode='42501';end if;
 v_action:='local_login:'||p_dimension;
 v_maximum:=case p_dimension when 'name_source' then (policy_row.maximum_attempts+1)/2 else least(1000000,policy_row.maximum_attempts*5) end;
 now_at:=clock_timestamp();
 insert into control.nexloop_browser_rate_counters values(p_tenant,v_action,p_operator,p_digest,now_at+make_interval(secs=>policy_row.window_seconds),0,1)
 on conflict do nothing;
 select * into counter_row from control.nexloop_browser_rate_counters c where c.tenant_id=p_tenant and c.action=v_action
  and c.operator_principal_id=p_operator and c.client_digest=p_digest for update;
 now_at:=clock_timestamp();
 if counter_row.window_ends_at<=now_at then
  counter_row.window_ends_at:=now_at+make_interval(secs=>policy_row.window_seconds);counter_row.attempts:=0;
 end if;
 allowed:=counter_row.attempts<v_maximum;
 if allowed then counter_row.attempts:=counter_row.attempts+1;end if;
 counter_row.revision:=counter_row.revision+1;
 update control.nexloop_browser_rate_counters c set attempts=counter_row.attempts,window_ends_at=counter_row.window_ends_at,revision=counter_row.revision
 where c.tenant_id=p_tenant and c.action=v_action and c.operator_principal_id=p_operator and c.client_digest=p_digest;
 remaining:=case when allowed then greatest(0,v_maximum-counter_row.attempts) else 0 end;
 retry_after_seconds:=case when allowed then 0 else least(3600,greatest(1,ceil(extract(epoch from counter_row.window_ends_at-now_at))::integer)) end;
 window_ends_at:=counter_row.window_ends_at;revision:=counter_row.revision;return next;
end $$;
alter function control.nexloop_consume_browser_login_rate(text,text,bytea,text,text,text) owner to nexloop_owner;
revoke all on function control.nexloop_consume_browser_login_rate(text,text,bytea,text,text,text) from public;
grant execute on function control.nexloop_consume_browser_login_rate(text,text,bytea,text,text,text) to nexloop_identity;

-- Called by browser_http only after a login succeeded (session issued). Clears the two name buckets only; a source address bucket
-- (action local_login) can never be cleared here.
create function control.nexloop_clear_browser_login_rate(p_tenant text,p_name_source bytea,p_name bytea,p_operator text,p_request text,p_trace text)
 returns integer language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare cleared integer;
begin
 if session_user<>'nexloop_identity' or p_operator is distinct from session_user
  or p_tenant is null or length(p_tenant) not between 1 and 320
  or p_request is null or length(p_request) not between 1 and 320 or p_trace is null or length(p_trace) not between 1 and 320
  or p_name_source is null or octet_length(p_name_source)<>32 or p_name is null or octet_length(p_name)<>32
  then raise exception 'identity rate limit unavailable' using errcode='42501';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 delete from control.nexloop_browser_rate_counters c where c.tenant_id=p_tenant and c.operator_principal_id=p_operator
  and ((c.action='local_login:name_source' and c.client_digest=p_name_source) or (c.action='local_login:name' and c.client_digest=p_name));
 get diagnostics cleared=row_count;
 return cleared;
end $$;
alter function control.nexloop_clear_browser_login_rate(text,bytea,bytea,text,text,text) owner to nexloop_owner;
revoke all on function control.nexloop_clear_browser_login_rate(text,bytea,bytea,text,text,text) from public;
grant execute on function control.nexloop_clear_browser_login_rate(text,bytea,bytea,text,text,text) to nexloop_identity;
