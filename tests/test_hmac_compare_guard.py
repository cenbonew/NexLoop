"""Inline HMAC comparison guard (review 2026-12-04, migration hmac_hex_equal).
A signed command must compare the presented HMAC with the expected one through authz.nexloop_hmac_hex_equal (or sha256 of both
sides, as 0118 and 0462 do), not by plain text equality, whose running time can depend on how many leading characters match.
The functions below did so before the helper existed. They are a known, low-severity limitation (exploiting it needs a database
connection as an application role and a nanosecond-level timing difference under plpgsql and network jitter) and are left as they
are. This list may only shrink: a function not on it that compares an HMAC inline fails, and so does an entry that no longer
exists or no longer compares inline (remove it). A keyed lookup against a table column (x.key_digest=encode(hmac(...))) is not a
comparison with a presented secret and is not counted.
The detection is pure file reading of the definition in force after the last migration; the helper's answers are checked on a
real PostgreSQL at the end.
"""
import re

import psycopg
import pytest

from support.copy_guard import current_definitions, migrations

MAC = r"(?:encode\((?:extensions\.)?hmac\(|authz\.nexloop_sim_host_mac\()"
OP = r" ?(?:is not distinct from|is distinct from|<>|!=|(?<![:<>!])=) ?"
QUALIFIED = re.compile(r"[a-z_][a-z0-9_]*\.[a-z_][a-z0-9_]*$")


def _strip(body: str) -> str:
    """Lower case, comments dropped, whitespace kept only as one space between two words."""
    text = re.sub(r"\s+", " ", re.sub(r"--[^\n]*", "", body)).lower()
    return re.sub(r" ?([^\w ]) ?", r"\1", text).strip()


def _close(text: str, i: int, depth: int = 1) -> int:
    """Index just past the parenthesis that closes `depth` open ones before position i."""
    while i < len(text) and depth:
        depth += text[i] == "("
        depth -= text[i] == ")"
        i += 1
    return i


def compares_inline(body: str) -> bool:
    """True when an HMAC (or a variable assigned one) is an operand of =, <>, != or IS [NOT] DISTINCT FROM against anything but a
    qualified table column."""
    b = _strip(body)
    for m in re.finditer(MAC, b):
        end = _close(b, m.end())
        if m.group(0).startswith("encode"):
            end = _close(b, end)
        before = re.search(OP + r"$", b[:m.start()])
        if before and not QUALIFIED.search(b[:before.start()].rstrip()):
            return True
        after = re.match(OP + r"([a-z_][a-z0-9_.]*)?", b[end:])
        if after and not (after.group(1) and "." in after.group(1)):
            return True
    for var in set(re.findall(r"([a-z_][a-z0-9_]*):=" + MAC, b)):
        if re.search(r"(?<![a-z0-9_.])" + var + OP, b) or re.search(OP + var + r"(?![a-z0-9_(.])", b):
            return True
    return False


# The functions that compared an HMAC inline when the helper arrived (migration hmac_hex_equal); signatures are argument types.
KNOWN = {
    'authz.nexloop_action_claim_command(text,text,text,text,text)',
    'authz.nexloop_assert_claim_match_authority(text,text,text,text,text)',
    'authz.nexloop_assert_derived_consumer_read(text,text,jsonb,text)',
    'authz.nexloop_assert_derived_message_read_actor_body_v0080(text,text,jsonb)',
    'authz.nexloop_assert_derived_message_read_inbound_v0077(text,text,jsonb)',
    'authz.nexloop_assert_knowledge_read(text,text,text,text,text)',
    'authz.nexloop_assert_review_read(text,text,text,text,text)',
    'authz.nexloop_claim_extraction_feed(text,text,text,text,text)',
    'authz.nexloop_commercial_observe(text,text,text,text,text)',
    'authz.nexloop_context_artifact_command_v0052(text,text,text,text,text)',
    'authz.nexloop_context_artifact_command_v0060(text,text,text,text,text)',
    'authz.nexloop_context_artifact_fallback_core(text,text,text,text,text)',
    'authz.nexloop_context_consumer_conversations(text,text,text,text,text)',
    'authz.nexloop_context_manifest_read(text,text,text,text,text)',
    'authz.nexloop_context_message_runtime_command(text,text,text,text,text)',
    'authz.nexloop_context_read_before_semantic_release(text,text,text,text,text)',
    'authz.nexloop_context_strategy_publish(text,text,text,text,text)',
    'authz.nexloop_context_v6_command(text,text,text,text,text)',
    'authz.nexloop_context_v6_fallback_command(text,text,text,text,text)',
    'authz.nexloop_conversation_command_before_contact_keys_v0240(text,text,text,text,text)',
    'authz.nexloop_conversation_effect_receipt_query(text,text,text,text,text)',
    'authz.nexloop_conversation_scope_denial_query(text,text,text,text,text)',
    'authz.nexloop_correct_assessment_action(text,text,text,text,text)',
    'authz.nexloop_create_assessment_action(text,text,text,text,text)',
    'authz.nexloop_create_object_action_before_role_policy_v0077(text,text,text,text,text)',
    'authz.nexloop_create_object_action_v0044(text,text,text,text,text)',
    'authz.nexloop_data_export(text,text,text,text,text)',
    'authz.nexloop_edit_object_action_before_role_policy_v0077(text,text,text,text,text)',
    'authz.nexloop_effect_catalog_hint(text,text,text,text,text)',
    'authz.nexloop_effect_context_command(text,text,text,text,text)',
    'authz.nexloop_effect_execution_command_before_roles_v0062(text,text,text,text,text)',
    'authz.nexloop_effect_execution_command_v0042(text,text,text,text,text)',
    'authz.nexloop_effect_execution_command_v0052(text,text,text,text,text)',
    'authz.nexloop_effect_intent_command_v0040(text,text,text,text,text)',
    'authz.nexloop_effect_intent_command_v0041(text,text,text,text,text)',
    'authz.nexloop_effect_intent_command_v0052(text,text,text,text,text)',
    'authz.nexloop_goal_governed_action_before_machine(text,text,text,text,text)',
    'authz.nexloop_goal_governed_action_before_registry_v0115(text,text,text,text,text)',
    'authz.nexloop_issue_artifact_permit(text,text,text,text)',
    'authz.nexloop_issue_run_credential(text,text,text,text)',
    'authz.nexloop_link_relation_action(text,text,text,text,text)',
    'authz.nexloop_local_delivery_authority(text,text,text,text,text)',
    'authz.nexloop_machine_governed_core(text,text,text,text,text,text)',
    'authz.nexloop_message_run_issuance_command_before_takeover_v0049(text,text,text,text,text)',
    'authz.nexloop_message_runtime_command(text,text,text,text,text)',
    'authz.nexloop_native_client_facts(text,text,text,text,text)',
    'authz.nexloop_native_web_message(text,text,text,text,text)',
    'authz.nexloop_orphan_sweep_command(text,text,text,text,text)',
    'authz.nexloop_outbound_message_command(text,text,text,text,text)',
    'authz.nexloop_plan_port_tenant(text,text,text,text,text,text,text,text[])',
    'authz.nexloop_prepare_browser_identity_link(text,text,text,text)',
    'authz.nexloop_queue_command_before_refusals_v0150(text,text,text,text,text)',
    'authz.nexloop_read_action_definition(text,text,text,text)',
    'authz.nexloop_read_assessment_history(text,text,text,text)',
    'authz.nexloop_read_conversation_claims(text,text,text,text)',
    'authz.nexloop_read_conversation_turns(text,text,text,text)',
    'authz.nexloop_read_object(text,text,text,text)',
    'authz.nexloop_read_object_before_derivation_once_v0420(text,text,text,text)',
    'authz.nexloop_read_review_queue(text,text,text,text,text)',
    'authz.nexloop_receipt_reconcile_command(text,text,text,text,text)',
    'authz.nexloop_record_claim_extraction_v0066(text,text,text,text,text)',
    'authz.nexloop_relationship_context_artifact_command(text,text,text,text,text)',
    'authz.nexloop_relay_handoff_command(text,text,text,text,text)',
    'authz.nexloop_relay_multi_command(text,text,text,text,text)',
    'authz.nexloop_review_decide(text,text,text,text,text)',
    'authz.nexloop_review_decide_v0082(text,text,text,text,text)',
    'authz.nexloop_role_context_command_before_role_ttl_v0063(text,text,text,text,text)',
    'authz.nexloop_role_context_command_core(text,text,text,text,text,text)',
    'authz.nexloop_role_policy_validate(text,text,text,text,text)',
    'authz.nexloop_role_run_validate_before_role_ttl_v0063(text,text,text,text,text)',
    'authz.nexloop_runtime_activation_command_v0037(text,text,text,text,text)',
    'authz.nexloop_schema_migrate_batch(text,text,text,text,text)',
    'authz.nexloop_schema_proposal_publish(text,text,text,text,text)',
    'authz.nexloop_scope_denial_command(text,text,text,text,text)',
    'authz.nexloop_semantic_access_record(text,text,text,text,text)',
    'authz.nexloop_service_catalog_scope(text,text,text,text,text)',
    'authz.nexloop_sim_world_files_confirm(text,text,jsonb)',
    'authz.nexloop_unlink_relation_action(text,text,text,text,text)',
    'authz.nexloop_work_feed(text,text,text,text,text)',
    'authz.nexloop_workbench_audit_read(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_approvals(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_contact_preferences_v0228(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_data_health(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_determination_v0210(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_grants_held(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_k5(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_members(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_object_sets(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_object_views(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_operator_persona_v0227(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_outreach_approvals(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_outreach_candidates_v0231(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_outreach_controls_v0232(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_outreach_evidence(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_outreach_purposes(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_persona_v0220(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_requester_labels(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_semantic_release(text,text,text,text,text)',
    'authz.nexloop_workbench_observe_read_before_semantic_review(text,text,text,text,text)',
    'authz.nexloop_workbench_read(text,text,text,text,text)',
    'authz.nexloop_workbench_read_before_object_fields(text,text,text,text,text)',
    'authz.nexloop_workbench_read_before_relation_neighbors(text,text,text,text,text)',
    'authz.nexloop_workbench_read_before_remediation_evidence(text,text,text,text,text)',
    'authz.nexloop_workbench_read_before_remediations(text,text,text,text,text)',
    'authz.nexloop_workbench_read_before_world_model_v0230(text,text,text,text,text)',
    'authz.nexloop_world_glossary_port(text,text,text,text,text)',
}


def _inline_now() -> set[str]:
    return {f"{name}({args})" for (name, args), d in current_definitions(migrations()).items() if compares_inline(d.body)}


def test_no_new_inline_hmac_comparison():
    new = sorted(_inline_now() - KNOWN)
    assert not new, ("compare a presented HMAC with authz.nexloop_hmac_hex_equal(presented, expected) instead of =, <>, != or "
                     "IS [NOT] DISTINCT FROM: " + ", ".join(new))


def test_known_list_only_shrinks():
    stale = sorted(KNOWN - _inline_now())
    assert not stale, "no longer compares inline or no longer exists; remove from KNOWN: " + ", ".join(stale)


@pytest.mark.parametrize("body,inline", [
    ("if p_signature is distinct from encode(extensions.hmac(convert_to(p_text,'UTF8'),k,'sha256'),'hex') then", True),
    ("if encode(hmac(convert_to(p_text,'UTF8'),k,'sha256'),'hex')<>p_signature then", True),
    ("v_expected := encode(extensions.hmac(convert_to(p_text,'UTF8'),k,'sha256'),'hex'); if p_signature<>v_expected then", True),
    ("if authz.nexloop_sim_host_mac(p_host,v_text) is distinct from p_proof->>'mac' then", True),
    ("if not authz.nexloop_hmac_hex_equal(p_signature,encode(extensions.hmac(convert_to(p_text,'UTF8'),k,'sha256'),'hex')) then", False),
    ("return sha256(convert_to(p_signature,'UTF8'))=sha256(convert_to(encode(extensions.hmac(convert_to(c,'UTF8'),k,'sha256'),'hex'),'UTF8'));", False),
    ("select 1 from t x where x.key_digest=encode(extensions.hmac(convert_to(p_ref,'UTF8'),k,'sha256'),'hex')", False),
    ("v:=encode(extensions.hmac(convert_to(p_ref,'UTF8'),k,'sha256'),'hex'); return v;", False),
])
def test_detection(body, inline):
    assert compares_inline(body) is inline


def test_hmac_hex_equal_answers(admin):
    def equal(a, b):
        return admin.execute("select authz.nexloop_hmac_hex_equal(%s,%s)", (a, b)).fetchone()[0]
    mac = "ab" * 32
    assert equal(mac, mac) is True
    assert equal(mac, "ab" * 31 + "ac") is False
    assert equal(mac, mac[:-1]) is False
    assert equal(None, mac) is False
    assert equal(mac, None) is False
    assert equal(None, None) is False
    row = admin.execute("select pg_get_userbyid(proowner),provolatile,prosecdef,proconfig from pg_proc "
                        "where oid='authz.nexloop_hmac_hex_equal(text,text)'::regprocedure").fetchone()
    assert row == ("nexloop_owner", "i", False, ["search_path=pg_catalog, pg_temp"])
    for role in ("public", "nexloop_api"):
        assert not admin.execute("select has_function_privilege(%s,'authz.nexloop_hmac_hex_equal(text,text)','execute')",
                                 (role,)).fetchone()[0]
