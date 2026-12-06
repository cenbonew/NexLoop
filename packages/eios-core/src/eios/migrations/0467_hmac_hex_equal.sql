-- Review 2026-12-04 (follow-up of 0462): many signed commands compare the presented HMAC with the expected one by plain text
-- equality (p_signature is distinct from encode(extensions.hmac(...),'hex')), whose running time can depend on how many leading
-- characters match. authz.nexloop_hmac_hex_equal is the one shared comparison for new code: both sides are hashed with sha256 before
-- they are compared (as 0118 and 0462 do), so the time of the comparison reveals nothing usable about the expected value; a NULL on
-- either side is never equal. Existing functions are unchanged; tests/test_hmac_compare_guard.py lists them and refuses any new
-- function that compares an HMAC inline.
create function authz.nexloop_hmac_hex_equal(p_presented text,p_expected text) returns boolean
 language sql immutable parallel safe set search_path=pg_catalog,pg_temp as $$
 select p_presented is not null and p_expected is not null
   and sha256(convert_to(p_presented,'UTF8'))=sha256(convert_to(p_expected,'UTF8'))
$$;
alter function authz.nexloop_hmac_hex_equal(text,text) owner to nexloop_owner;
revoke all on function authz.nexloop_hmac_hex_equal(text,text) from public;
