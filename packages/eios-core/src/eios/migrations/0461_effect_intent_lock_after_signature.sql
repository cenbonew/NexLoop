-- Review 2026-12-04 of 0085 (nx018_role_policy_dispatch): the outer authz.nexloop_effect_intent_command took the Role Run's
-- transaction lock (pg_advisory_xact_lock on 'nexloop-role-effect:'||run_id) from the claims as sent, before any check of their
-- signature. A caller with the nexloop_api or nexloop_domain_worker role could therefore name any Run in unsigned claims and hold
-- that Run's lock until its own transaction ended, briefly blocking the Run's real effect submissions. The lock is now taken only
-- for claims signed by an active authority key (the HMAC the inner command checks, 'nexloop-effect-intent-v1:'||claims, compared by
-- digest so the comparison time does not depend on how many leading characters match) and not yet expired. Anything else is refused
-- with the inner command's own refusal (42501) before any lock. Signed claims lock exactly as before: same key, same place, before
-- any inner claim or advisory lock.
create or replace function authz.nexloop_effect_intent_command(p_digest text,p_world text,p_text text,p_signature text,p_payload text) returns jsonb
language plpgsql security definer set search_path=pg_catalog,pg_temp set row_security=on as $$
declare result jsonb;c jsonb:=p_text::jsonb;p jsonb:=p_payload::jsonb;policy jsonb;k bytea;
begin
 -- Role Run submissions serialize on their own Run before any inner claim/advisory lock,
 -- so effect_units counting cannot race and lock order is identical for every caller.
 if coalesce(c->'role_envelope','null'::jsonb)<>'null'::jsonb then
  -- Only signed, unexpired claims may take the Run's lock (review 2026-12-04).
  select sk.key_material into k from authz.nexloop_authority_signing_keys sk where sk.key_id=c->>'key_id' and sk.active;
  if k is null or p_signature is null
   or sha256(convert_to(p_signature,'UTF8'))<>sha256(convert_to(encode(extensions.hmac(convert_to('nexloop-effect-intent-v1:'||p_text,'UTF8'),k,'sha256'),'hex'),'UTF8'))
   or c->>'expires_at' is null or (c->>'expires_at')::timestamptz<=clock_timestamp()
  then raise exception 'runtime effect context unavailable' using errcode='42501';end if;
  perform pg_advisory_xact_lock(hashtextextended('nexloop-role-effect:'||((c->'role_envelope'->>'payload')::jsonb->>'run_id'),0));
 end if;
 if true then policy:=authz.nexloop_role_policy_claims_current(p_digest,p_world,c,p,false,true);end if;
 result:=authz.nexloop_effect_intent_command_before_role_policy_v0081(p_digest,p_world,p_text,p_signature,p_payload);
 if true then perform authz.nexloop_role_policy_claims_tail(p_digest,p_world,c,policy,true);end if;
 return result;
end $$;
