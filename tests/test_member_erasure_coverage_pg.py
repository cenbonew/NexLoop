"""NX-058 slice E (design §3): every table with a column that may name a workbench member (principal, subject, username, source digest) is
written by the staff erasure (or its replay) or listed below with the reason it needs none. A new such table fails here until it does one
or the other. Real PostgreSQL on a clean catalog."""
import re

import pytest

from eios.adapters.postgres.migrations import apply_migrations
from nexloop_eios.bootstrap import bootstrap, catalog

STAFF_COLUMNS = ('principal_id', 'subject_id', 'issued_by_principal', 'issued_by_subject', 'target_principal', 'target_subject', 'accepting_subject',
                 'accepted_principal', 'username', 'issuer_source', 'acceptor_source', 'completer_source', 'requester_principal', 'requester_subject',
                 'actor_principal', 'actor_subject', 'consumed_by_principal', 'consumed_by_subject', 'erased_by_principal', 'operator_principal_id', 'source_digest')
STAFF_ERASURE_BODIES = """select string_agg(p.prosrc,' ') from pg_proc p join pg_namespace n on n.oid=p.pronamespace
    where n.nspname='control' and p.proname in ('nexloop_workbench_member_erase','nexloop_governed_erase_workbench_member',
    'nexloop_workbench_member_login_clear','nexloop_member_erase_account_lockouts')"""
_ACT = 'who did what: the principal of a staff or service action, kept for audit traceability (design §2.7); no username or digest'
_CUSTOMER = 'a customer principal (NX-029 Consumer erasure), never a workbench member'
_SERVICE = 'a service or runtime principal, never a workbench member'
STAFF_KEPT = {
    # The source is a service credential, unrelated to a browser login address.
    **{table: _SERVICE for table in (
        'authz.nexloop_run_credentials', 'authz.nexloop_role_run_bindings', 'runtime.nexloop_context_artifact_bindings',
        'runtime.nexloop_fallback_context_bindings', 'runtime.nexloop_role_trigger_events', 'runtime.nexloop_role_context_artifacts',
    )},
    'control.nexloop_action_definition_revisions': _ACT + ' (NX-066: durable Action lifecycle decisions by the owner)',
    'control.nexloop_alert_silences': _ACT, 'control.nexloop_approval_consumptions': _ACT, 'control.nexloop_approval_decisions': _ACT,
    'control.nexloop_world_glossary_revisions': _ACT,  # world-model glossary (0374): who corrected a gloss
    'runtime.nexloop_relay_backlog_settlements': _ACT,  # S42 (0376): who settled a message no relay would serve
    'runtime.nexloop_action_claim_settlements': _ACT,
    'runtime.nexloop_human_answers': _ACT + ' (K4b: who answered a reevaluation question; the answer text follows the Consumer erasure)',  # stale action claims (0385): who ended a stale claim
    'control.nexloop_budget_consumption': _ACT, 'control.nexloop_control_events': _ACT, 'control.nexloop_remediation_switches': _ACT,
    'control.nexloop_synthetic_fault_switches': _ACT + ' (ADR-045: the owner who opened the fault switch)',
    'runtime.nexloop_synthetic_fault_events': _ACT + ' (ADR-045: the owner who opened or closed the fault switch)',
    'control.nexloop_run_goal_bindings': _ACT, 'control.nexloop_sim_clock_events': _ACT, 'runtime.nexloop_commitment_events': _ACT,
    'runtime.nexloop_effect_query_admissions': _ACT, 'runtime.nexloop_effect_submissions': 'action principal kept for audit; source_digest names the service credential', 'runtime.nexloop_human_requests': _ACT,
    'runtime.nexloop_incentive_issues': _ACT, 'runtime.nexloop_outreach_sends': _ACT, 'runtime.nexloop_workbench_read_audit': _ACT + ' (the member who read)',
    'runtime.nexloop_action_claims': _ACT + ' (claims bind a request digest, never the body)',
    'control.nexloop_consumer_identity_link_receipts': _CUSTOMER, 'control.nexloop_consumer_owners': _CUSTOMER, 'runtime.nexloop_conversations': _CUSTOMER,
    'runtime.nexloop_native_web_events': _CUSTOMER, 'runtime.nexloop_native_web_transports': _CUSTOMER,
    # NX-062 M2a (0434): the machine client's principal is an enterprise program (a service principal, never a member);
    # issued_by_principal is the owner who registered the client or issued the key, kept for audit like the other staff actions.
    'authz.nexloop_machine_clients': _ACT + ' (machine principal: a service; issued_by_principal: the registering owner)',
    'control.nexloop_queue_claimants': _ACT + ' (principal_id: a service principal allowed to lease a queue; registered_by: the configurator session, no member)',
    'authz.nexloop_machine_keys': _ACT + ' (issued_by_principal: the issuing owner; the key itself is never stored)',
    'authz.nexloop_machine_client_grants': _ACT + ' (NX-062 M4a, 0440: issued_by_principal is the owner who granted or revoked; kept like the client and key rows)',
    'authz.nexloop_evo_principals': _SERVICE, 'runtime.nexloop_local_artifacts': _SERVICE, 'runtime.nexloop_message_relay_leases': _SERVICE,
    'runtime.nexloop_orphan_sweeps': _SERVICE,
    'control.nexloop_browser_rate_policies': 'the identity operator (a service) per limiter; no member',
    'control.nexloop_browser_rate_counters': 'client digests in short rate windows (minutes); no username',
    'control.nexloop_browser_memberships': 'the revoked membership rows stay: principal and subject kept for audit (design §2.7)',
    'control.nexloop_workbench_grant_instances': 'grant audit (principal and digests only); revoked members hold none current - staff erasure: NX-058 slice E (E5)',
    'control.nexloop_workbench_role_history': 'vote eligibility and audit (principal only); its stop is written at revocation - staff erasure: NX-058 slice E (E5)',
    'control.nexloop_workbench_external_identities': 'single sign-on links (NX-058 slice F): a trigger deletes the link when the membership is revoked, so a revoked member - the only kind erased - has none left',
    'control.nexloop_workbench_sso_pending': 'SSO-only invitees awaiting their link (NX-058 slice F; subject_id is the internal subject id, not the IdP sub): a trigger deletes the row when the membership is revoked, so a revoked member has none left',
    'control.nexloop_workbench_external_identity_events': _ACT + ' (link history: principals, provider and mode; never the IdP subject)',
    'control.nexloop_workbench_role_ceiling_events': _ACT + ' (NX-067, nx067_oidc_gaps: role ceiling changes of an SSO link - principal, provider, roles, reason, mapping revision; never group names or the IdP subject)',
    # S81 / ADR-043 (0392): the trigger nexloop_entry_ticket_member_erase on the member erasure ledger pseudonymizes the issuing member
    # and clears the client digest (tested in test_entry_tickets_pg, T14); the target is a synthetic test customer, erased with its Consumer.
    'control.nexloop_entry_tickets': 'pseudonymized by the trigger on control.nexloop_workbench_member_erasures (0392, T14)',
    'control.nexloop_entry_ticket_events': 'pseudonymized by the trigger on control.nexloop_workbench_member_erasures (0392, T14)',
}


@pytest.fixture
def db(admin):
    bootstrap(admin)
    return admin


def tables(db):
    return sorted(t for (t,) in db.execute("""select distinct c.oid::regclass::text from pg_class c join pg_namespace n on n.oid=c.relnamespace
        join pg_attribute a on a.attrelid=c.oid and not a.attisdropped and a.attname=any(%s)
        where c.relkind in ('r','p') and c.relpersistence<>'t' and n.nspname in ('control','runtime','authz')""", (list(STAFF_COLUMNS),)).fetchall())


def written(bodies):
    return {m.group(1).lower() for m in re.finditer(r'(?:update|delete\s+from|insert\s+into)\s+(?:only\s+)?([a-z_]+\.[a-z_0-9]+)', bodies, re.I)}


def test_every_staff_identity_table_is_erased_or_has_a_reason(db):
    reached = written(db.execute(STAFF_ERASURE_BODIES).fetchone()[0])
    missing = [t for t in tables(db) if t not in reached and t not in STAFF_KEPT]
    assert missing == [], '\n'.join(missing)
    assert all(STAFF_KEPT.values()) and set(STAFF_KEPT) <= set(tables(db))
    # A reason for a table the staff erasure now writes is stale.
    assert sorted(t for t in STAFF_KEPT if t in reached) == []
    # What the erasure writes (design §2): the account, the subject, sessions and token realms, invitations, reset codes, invite_owner
    # bodies and its own ledger.
    assert {'control.nexloop_browser_accounts', 'control.nexloop_browser_subjects', 'control.nexloop_browser_sessions', 'control.nexloop_workbench_invitations',
            'control.nexloop_workbench_reset_codes', 'control.nexloop_approval_requests', 'control.nexloop_workbench_member_erasures',
            'control.nexloop_initial_identity_receipts', 'control.nexloop_browser_login_events',
            'control.nexloop_browser_account_source_lockouts', 'control.nexloop_browser_account_failure_windows'} <= reached  # login events: the 90-day clearing  # the receipt's password fingerprint is overwritten

# Scope of both erasure policies for each new persistent column. Both tables are login state
# deleted per account by member erasure. Consumer erasure leaves credential lifecycle to
# the identity layer (same decision as nexloop_browser_memberships in the Consumer guard).
ACCOUNT_STATE_COLUMNS = {
    'control.nexloop_browser_account_source_lockouts': (
        'tenant_id', 'local_account_id', 'source_digest', 'session_epoch',
        'failed_attempts', 'lockout_level', 'locked_until', 'updated_at',
    ),
    'control.nexloop_browser_account_failure_windows': ('tenant_id', 'local_account_id', 'window_started', 'failures'),
}


@pytest.mark.pg_empty
def test_every_new_column_has_an_erasure_disposition(admin):
    # Compare to the existing catalog just before the source-lockout change. Future additions
    # to ANY persistent table need a disposition, including new names on already reviewed tables.
    from test_erasure_whole_database_pg import COLUMNS

    def columns():
        return {(f'{schema}.{table}', column) for schema, table, column, _ in admin.execute(COLUMNS)}

    migrations = catalog()
    start = next(i for i, migration in enumerate(migrations) if migration.name == 'browser_account_source_lockout')
    apply_migrations(admin, migrations=migrations[:start])
    before = columns()
    bootstrap(admin)
    reviewed = {(table, column) for table, names in ACCOUNT_STATE_COLUMNS.items() for column in names}
    assert columns() - before == reviewed
