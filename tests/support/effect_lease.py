"""Recovery boundaries for a single intent in the disposable effect ledger."""
import time


def wait_for_query_due(admin, intent):
    deadline = time.monotonic() + 10
    while True:
        state, due = admin.execute("""
            select state, available_at <= clock_timestamp()
            from runtime.nexloop_effect_outbox where intent_id = %s
            """, (intent,)).fetchone()
        assert state == 'query_pending'
        if due:
            return
        assert time.monotonic() < deadline, 'accepted observation did not become queryable'
        time.sleep(.05)


def expire_effect_leases(admin, intent):
    with admin.transaction():
        # An accepted observation already released the outbox lease. A killed
        # worker still owns it. Preserve the state, fence and next-query schedule.
        state, = admin.execute("""
            update runtime.nexloop_effect_outbox
            set lease_until = case when lease_until is not null then clock_timestamp() end
            where intent_id = %s and state in ('leased', 'query_pending', 'unknown')
            returning state
            """, (intent,)).fetchone()
        claim = admin.execute("""
            update runtime.nexloop_action_claims c
            set claim = jsonb_set(c.claim, '{lease_expires_at}', to_jsonb(clock_timestamp()))
            from runtime.nexloop_effect_intents i
            where i.intent_id = %s and c.intent_id = i.intent_id::text
              and c.tenant_id = i.tenant_id and c.world = i.world and c.action_name = i.action_name
              and c.claim->>'state' = 'active'
            """, (intent,))
        assert claim.rowcount == 1
    if state == 'query_pending':
        wait_for_query_due(admin, intent)
