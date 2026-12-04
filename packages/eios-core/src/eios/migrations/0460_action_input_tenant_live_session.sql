-- Review 2026-12-04 of the input shadow tenant lookup (0431 action_input_shadow, 0438 action_input_tenant_narrow):
-- authz.nexloop_action_input_tenant, once the service identity refused the digest, took the tenant from the bearer-digest locator
-- (authz.nexloop_browser_token_realms) alone. A locator row outlives its session: sign-out, expiry and revocation keep it, a restore
-- deletes the sessions and not their locators, and only member erasure (0352) deletes one. So a role holding the digest of a dead
-- browser session still read that tenant's candidate input schema (authz.nexloop_action_input_candidate) and added to its shadow
-- counts (authz.nexloop_action_input_shadow_record). The browser fallback now asks authz.nexloop_browser_identity_snapshot, the one
-- definition of a live browser session (session row, not revoked, not expired, not restricted, account, membership, application and
-- tenant current; session user nexloop_api, world real): its refusal (42501) is "no tenant", as for the service identity; any other
-- error is raised and counted as a shadow failure (0438). A browser digest held by another role than the API resolves no tenant now.
-- The snapshot sets eios.tenant_id for the transaction; the two callers set it themselves and put the caller's value back.
create or replace function authz.nexloop_action_input_tenant(p_digest text,p_world text) returns text
 language plpgsql stable security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare v text;
begin
 if coalesce(p_digest,'')!~'^[a-f0-9]{64}$' then return null;end if;
 begin
  v:=authz.nexloop_service_identity(p_digest,p_world)->'binding'->>'tenant_id';
 exception when insufficient_privilege then v:=null;
 end;
 if v is null then
  begin
   v:=authz.nexloop_browser_identity_snapshot(p_digest,p_world)->'binding'->>'tenant_id';
  exception when insufficient_privilege then v:=null;
  end;
 end if;
 return v;
end $$;
alter function authz.nexloop_action_input_tenant(text,text) owner to nexloop_owner;
revoke all on function authz.nexloop_action_input_tenant(text,text) from public;
