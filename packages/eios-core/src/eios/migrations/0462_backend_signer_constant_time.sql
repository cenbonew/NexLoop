-- Review 2026-12-04 of 0012 (backend_signer_attestation): authz.nexloop_verify_backend_signer compared the presented HMAC with the
-- expected one by plain text equality, whose running time can depend on how many leading characters match. Both sides are now
-- hashed with sha256 before the comparison (as authz.nexloop_commercial_ingest does since 0118), so the time of the comparison
-- reveals nothing usable about the expected value. Inputs, result and grants are unchanged.
create or replace function authz.nexloop_verify_backend_signer(p_key_id text,p_challenge text,p_signature text)
 returns boolean language plpgsql stable security definer
 set search_path=pg_catalog,pg_temp set row_security=on as $$
declare v_key bytea;
begin
 if p_challenge is null or p_challenge !~ '^[a-f0-9]{64}$'
    or p_signature is null or p_signature !~ '^[a-f0-9]{64}$' then
  return false;
 end if;
 select key_material into v_key from authz.nexloop_authority_signing_keys
 where key_id=p_key_id and active;
 if v_key is null then return false;end if;
 return sha256(convert_to(p_signature,'UTF8'))=sha256(convert_to(encode(extensions.hmac(
   convert_to('nexloop-backend-signer-v1:'||p_challenge,'UTF8'),v_key,'sha256'),'hex'),'UTF8'));
end $$;
