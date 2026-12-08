-- Record the membership decision against the account revision whose password was verified.
create function control.nexloop_record_membership_refusal(
 p_tenant text, p_application text, p_operator text, p_subject text, p_account text,
 p_revision bigint, p_reason text, p_request text, p_trace text
) returns void language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
begin
 if session_user <> 'nexloop_identity' or p_operator is distinct from session_user
    or p_reason is null or p_reason not in ('no_active_membership','multiple_active_memberships')
    or p_revision is null or p_revision < 1
    or p_request is null or length(p_request) not between 1 and 320
    or p_trace is null or length(p_trace) not between 1 and 320 then
  raise exception 'identity unavailable' using errcode='42501';
 end if;
 perform set_config('eios.tenant_id',p_tenant,true);
 perform 1 from control.nexloop_browser_applications
  where tenant_id=p_tenant and application_id=p_application and active for share;
 if not found then raise exception 'identity unavailable' using errcode='42501'; end if;
 perform 1 from control.nexloop_browser_subjects
  where subject_id=p_subject and payload->>'kind'='human' and payload->>'status'='active' for share;
 if not found then raise exception 'identity unavailable' using errcode='42501'; end if;
 perform 1 from control.nexloop_browser_accounts
  where tenant_id=p_tenant and local_account_id=p_account and subject_id=p_subject and payload->>'status'='active'
    and (payload->>'revision')::bigint >= p_revision for share;
 if not found then raise exception 'identity unavailable' using errcode='42501'; end if;

 insert into control.nexloop_browser_login_events
  (tenant_id,subject_id,event_type,outcome,operator_principal_id,request_id,trace_id,details,created_at)
 values (p_tenant,p_subject,'local_authentication','membership_refused',p_operator,p_request,p_trace,
         jsonb_build_object('reason',p_reason,'account_id',p_account,'account_revision',p_revision),clock_timestamp());
end $$;
alter function control.nexloop_record_membership_refusal(text,text,text,text,text,bigint,text,text,text) owner to nexloop_owner;
revoke all on function control.nexloop_record_membership_refusal(text,text,text,text,text,bigint,text,text,text) from public;
grant execute on function control.nexloop_record_membership_refusal(text,text,text,text,text,bigint,text,text,text) to nexloop_identity;
