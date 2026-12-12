-- Review 2026-12-06 (owner decision, follow-up to 0465): the local account lockout is kept per account AND source address.
-- Before: 5 wrong passwords from ANY source locked the account for 15/30/60 minutes and the right password was refused too, so
-- anyone who knew a username could lock its owner out. Now:
-- * per source: 5 failures of one account from one source (the HMAC digest the API derives from the client address; never the
--   address itself) lock only that source for that account, 15/30/60 minutes escalating per source; the owner can still sign in
--   from another address. A successful login from that source deletes its row. A row whose session_epoch is older than the
--   account's (password reset or change) no longer locks.
-- * global ceiling: 50 counted failures of the account within 15 minutes, from any sources, lock the account itself (payload
--   locked_until, lockout_level 15/30/60 escalating, as before), which every existing check of locked_until keeps refusing.
--   Failures refused because their source is already locked are not counted (one source adds at most 5 per lock period).
-- * payload failed_attempts now shows the consecutive failures (0..4) of the source that failed last, no longer an account-wide
--   counter; revision + 1 and the receipt event per failure stay as in 0023, so control.nexloop_verify_browser_account_failure is
--   unchanged, and a success still saves the account back to 0 when it shows failures.
-- The 7-argument recorder is dropped; the 8-argument one takes the source digest (null = no source known, its own bucket).
create table control.nexloop_browser_account_source_lockouts (
 tenant_id text not null,local_account_id text not null,source_digest bytea not null check(length(source_digest) in (0,32)),
 session_epoch bigint not null check(session_epoch>0),failed_attempts integer not null check(failed_attempts between 0 and 4),
 lockout_level integer not null check(lockout_level between 0 and 3),locked_until timestamptz,updated_at timestamptz not null,
 primary key(tenant_id,local_account_id,source_digest),
 foreign key(tenant_id,local_account_id) references control.nexloop_browser_accounts(tenant_id,local_account_id) on delete cascade
);
alter table control.nexloop_browser_account_source_lockouts owner to nexloop_owner;
alter table control.nexloop_browser_account_source_lockouts enable row level security;
alter table control.nexloop_browser_account_source_lockouts force row level security;
create policy browser_account_source_lockout_tenant on control.nexloop_browser_account_source_lockouts to nexloop_owner
 using(tenant_id=current_setting('eios.tenant_id',true)) with check(tenant_id=current_setting('eios.tenant_id',true));
revoke all on control.nexloop_browser_account_source_lockouts from public;

create table control.nexloop_browser_account_failure_windows (
 tenant_id text not null,local_account_id text not null,window_started timestamptz not null,failures integer not null check(failures between 1 and 49),
 primary key(tenant_id,local_account_id),
 foreign key(tenant_id,local_account_id) references control.nexloop_browser_accounts(tenant_id,local_account_id) on delete cascade
);
alter table control.nexloop_browser_account_failure_windows owner to nexloop_owner;
alter table control.nexloop_browser_account_failure_windows enable row level security;
alter table control.nexloop_browser_account_failure_windows force row level security;
create policy browser_account_failure_window_tenant on control.nexloop_browser_account_failure_windows to nexloop_owner
 using(tenant_id=current_setting('eios.tenant_id',true)) with check(tenant_id=current_setting('eios.tenant_id',true));
revoke all on control.nexloop_browser_account_failure_windows from public;

drop function control.nexloop_record_browser_account_failure(text,text,text,text,timestamptz,text,text);

create function control.nexloop_record_browser_account_failure(p_tenant text,p_application text,p_operator text,p_account text,p_source bytea,p_failed_at timestamptz,p_request text,p_trace text)
 returns jsonb language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare account_row control.nexloop_browser_accounts;subject_key text;subject_body jsonb;now_at timestamptz;level integer;locked_until timestamptz;body jsonb;
 source_key bytea:=coalesce(p_source,'\x'::bytea);epoch bigint;src control.nexloop_browser_account_source_lockouts;source_locked boolean:=false;
 window_row control.nexloop_browser_account_failure_windows;window_failures integer:=0;
begin
 if session_user<>'nexloop_identity' or p_operator is distinct from session_user or p_failed_at is null or length(source_key) not in (0,32)
  or p_request is null or length(p_request) not between 1 and 320 or p_trace is null or length(p_trace) not between 1 and 320 then
  raise exception 'identity unavailable' using errcode='42501';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 perform 1 from control.nexloop_browser_applications a where a.tenant_id=p_tenant and a.application_id=p_application and a.active for share;
 if not found then raise exception 'identity unavailable' using errcode='42501';end if;
 select a.subject_id into subject_key from control.nexloop_browser_accounts a where a.tenant_id=p_tenant and a.local_account_id=p_account;
 if not found then raise exception 'identity unavailable' using errcode='42501';end if;
 select s.payload into subject_body from control.nexloop_browser_subjects s where s.subject_id=subject_key for share;
 if not found or subject_body->>'kind' is distinct from 'human' or subject_body->>'status' is distinct from 'active' then
  raise exception 'identity unavailable' using errcode='42501';end if;
 select * into account_row from control.nexloop_browser_accounts a where a.tenant_id=p_tenant and a.local_account_id=p_account for update;
 if not found or account_row.subject_id is distinct from subject_key or account_row.payload->>'status' is distinct from 'active' then
  raise exception 'identity unavailable' using errcode='42501';end if;
 now_at:=clock_timestamp();
 if p_failed_at>now_at or p_failed_at<(account_row.payload->>'created_at')::timestamptz then
  raise exception 'identity unavailable' using errcode='42501';end if;
 locked_until:=(account_row.payload->>'locked_until')::timestamptz;
 if locked_until is not null and now_at<locked_until then
  return account_row.payload || jsonb_build_object('password_hash',account_row.password_hash,'password_history',account_row.password_history);
 end if;
 level:=(account_row.payload->>'lockout_level')::integer;locked_until:=null;epoch:=(account_row.payload->>'session_epoch')::bigint;
 select * into src from control.nexloop_browser_account_source_lockouts l
  where l.tenant_id=p_tenant and l.local_account_id=p_account and l.source_digest=source_key for update;
 if not found or src.session_epoch is distinct from epoch then
  src:=row(p_tenant,p_account,source_key,epoch,0,0,null,now_at)::control.nexloop_browser_account_source_lockouts;
 end if;
 source_locked:=src.locked_until is not null and now_at<src.locked_until;
 -- A failure from a source that is already locked (a race with the pre-check) is still receipted, but counts nowhere.
 if not source_locked then
  src.failed_attempts:=src.failed_attempts+1;src.locked_until:=null;src.updated_at:=now_at;
  if src.failed_attempts>=5 then
   src.failed_attempts:=0;src.lockout_level:=least(src.lockout_level+1,3);
   src.locked_until:=now_at+(case src.lockout_level when 1 then interval '15 minutes' when 2 then interval '30 minutes' else interval '60 minutes' end);
  end if;
  insert into control.nexloop_browser_account_source_lockouts as l values(src.*)
   on conflict(tenant_id,local_account_id,source_digest) do update set session_epoch=excluded.session_epoch,failed_attempts=excluded.failed_attempts,
    lockout_level=excluded.lockout_level,locked_until=excluded.locked_until,updated_at=excluded.updated_at;
  select * into window_row from control.nexloop_browser_account_failure_windows w where w.tenant_id=p_tenant and w.local_account_id=p_account for update;
  if not found or window_row.window_started<=now_at-interval '15 minutes' then window_failures:=1;
  else window_failures:=window_row.failures+1;end if;
  if window_failures>=50 then
   level:=least(level+1,3);locked_until:=now_at+(case level when 1 then interval '15 minutes' when 2 then interval '30 minutes' else interval '60 minutes' end);
   delete from control.nexloop_browser_account_failure_windows w where w.tenant_id=p_tenant and w.local_account_id=p_account;
  else
   insert into control.nexloop_browser_account_failure_windows as w
    values(p_tenant,p_account,case when window_failures=1 then now_at else window_row.window_started end,window_failures)
    on conflict(tenant_id,local_account_id) do update set window_started=excluded.window_started,failures=excluded.failures;
  end if;
 end if;
 body:=account_row.payload || jsonb_build_object('failed_attempts',src.failed_attempts,'lockout_level',level,'locked_until',locked_until,
  'updated_at',greatest((account_row.payload->>'updated_at')::timestamptz,now_at),'revision',(account_row.payload->>'revision')::integer+1);
 update control.nexloop_browser_accounts a set payload=body where a.tenant_id=p_tenant and a.local_account_id=p_account;
 insert into control.nexloop_browser_login_events(tenant_id,subject_id,event_type,outcome,operator_principal_id,request_id,trace_id,details,created_at)
  values(p_tenant,subject_key,'local_authentication','failure',p_operator,p_request,p_trace,
   jsonb_build_object('failed_attempts',src.failed_attempts,'lockout_level',level,'account_id',p_account,'account_revision',(body->>'revision')::integer,'result_snapshot',body,
    'source_known',length(source_key)=32,'source_failed_attempts',src.failed_attempts,'source_lockout_level',src.lockout_level,
    'source_locked',src.locked_until is not null and now_at<src.locked_until,'window_failures',window_failures),p_failed_at);
 return body || jsonb_build_object('password_hash',account_row.password_hash,'password_history',account_row.password_history);
end $$;
alter function control.nexloop_record_browser_account_failure(text,text,text,text,bytea,timestamptz,text,text) owner to nexloop_owner;
revoke all on function control.nexloop_record_browser_account_failure(text,text,text,text,bytea,timestamptz,text,text) from public;
grant execute on function control.nexloop_record_browser_account_failure(text,text,text,text,bytea,timestamptz,text,text) to nexloop_identity;

-- Read before the password is verified: is this source locked for this account? False for an unknown account (the caller has
-- already read the account; this never tells a name apart).
create function control.nexloop_browser_account_source_locked(p_tenant text,p_application text,p_operator text,p_account text,p_source bytea)
 returns boolean language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare source_key bytea:=coalesce(p_source,'\x'::bytea);
begin
 if session_user<>'nexloop_identity' or p_operator is distinct from session_user or length(source_key) not in (0,32) then
  raise exception 'identity unavailable' using errcode='42501';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 perform 1 from control.nexloop_browser_applications a where a.tenant_id=p_tenant and a.application_id=p_application and a.active;
 if not found then raise exception 'identity unavailable' using errcode='42501';end if;
 return exists(select 1 from control.nexloop_browser_account_source_lockouts l join control.nexloop_browser_accounts a
   on a.tenant_id=l.tenant_id and a.local_account_id=l.local_account_id
  where l.tenant_id=p_tenant and l.local_account_id=p_account and l.source_digest=source_key
   and l.session_epoch=(a.payload->>'session_epoch')::bigint and l.locked_until>clock_timestamp());
end $$;
alter function control.nexloop_browser_account_source_locked(text,text,text,text,bytea) owner to nexloop_owner;
revoke all on function control.nexloop_browser_account_source_locked(text,text,text,text,bytea) from public;
grant execute on function control.nexloop_browser_account_source_locked(text,text,text,text,bytea) to nexloop_identity;

-- After a verified password (and membership) from this source: its failure row goes. The global window is not cleared.
create function control.nexloop_clear_browser_account_source_lockout(p_tenant text,p_application text,p_operator text,p_account text,p_source bytea)
 returns void language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare source_key bytea:=coalesce(p_source,'\x'::bytea);
begin
 if session_user<>'nexloop_identity' or p_operator is distinct from session_user or length(source_key) not in (0,32) then
  raise exception 'identity unavailable' using errcode='42501';end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 perform 1 from control.nexloop_browser_applications a where a.tenant_id=p_tenant and a.application_id=p_application and a.active for share;
 if not found then raise exception 'identity unavailable' using errcode='42501';end if;
 delete from control.nexloop_browser_account_source_lockouts l
  where l.tenant_id=p_tenant and l.local_account_id=p_account and l.source_digest=source_key;
end $$;
alter function control.nexloop_clear_browser_account_source_lockout(text,text,text,text,bytea) owner to nexloop_owner;
revoke all on function control.nexloop_clear_browser_account_source_lockout(text,text,text,text,bytea) from public;
grant execute on function control.nexloop_clear_browser_account_source_lockout(text,text,text,text,bytea) to nexloop_identity;

-- Member erasure keeps the account for audit. Its ledger is inserted by both erasure and restore replay.
create function control.nexloop_member_erase_account_lockouts() returns trigger
 language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
begin
 perform set_config('eios.tenant_id',new.tenant_id,true);
 delete from control.nexloop_browser_account_source_lockouts l using control.nexloop_browser_accounts a
  where a.tenant_id=new.tenant_id and a.subject_id=new.subject_id
    and l.tenant_id=a.tenant_id and l.local_account_id=a.local_account_id;
 delete from control.nexloop_browser_account_failure_windows w using control.nexloop_browser_accounts a
  where a.tenant_id=new.tenant_id and a.subject_id=new.subject_id
    and w.tenant_id=a.tenant_id and w.local_account_id=a.local_account_id;
 return null;
end $$;
alter function control.nexloop_member_erase_account_lockouts() owner to nexloop_owner;
revoke all on function control.nexloop_member_erase_account_lockouts() from public;
create trigger nexloop_member_erase_account_lockouts after insert on control.nexloop_workbench_member_erasures
 for each row execute function control.nexloop_member_erase_account_lockouts();
