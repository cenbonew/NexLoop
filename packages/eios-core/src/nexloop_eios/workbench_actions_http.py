"""NX-028 slice 2: the owner workbench's write entry (same-origin, real Human browser session).

``POST /api/v1/workbench/actions/{operation}`` turns one form submission into the governed human Action registered for
that operation (0150 capability registry): pause / resume a scope, release a contact restriction (ADR-023), the five
human commitment Actions (NX-026), a manual plan reevaluation and a query of an unknown effect result (D7). The
browser names an operation, never an Action or a tenant: tenant, world and principal come from the inspected session;
the tenant's Action for the capability is looked up in SQL (0151); the governed entry re-checks EXECUTE, the human
subject, the registry and every fence. Only the workbench login realm is accepted (its own browser application and the
``__Host-nexloop_workbench`` cookie, slice 1); a WebChat customer cookie is never a workbench session (401), and a member
acts only within the grants of their role (an operator calling an owner-only operation is 403). The Idempotency-Key header is the governed request id (replays are answered from
the terminal outcome). Fixed error codes: unauthenticated 401, forbidden 403, not_found 404 (no Action published for it),
invalid_request 422, not_allowed_in_state 409, conflict 409, unavailable 503 (authority or a dependency cannot be verified), internal_error 500 (a defect, not retryable; nexloop_eios.unavailable_log).
"""

import asyncio
from datetime import datetime, timedelta
import json
import re
from typing import Any
import uuid
from urllib.parse import urlsplit

import psycopg
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from eios.actions.governance import ActionGovernanceError
from eios.identity.errors import CredentialInvalid
from eios.identity.ports import TrustedIdentityOperator
from eios.identity.sessions import BrowserSessionService
from nexloop_eios import consumer_twins
from nexloop_eios.browser_http import WORKBENCH_COOKIE
from nexloop_eios.goal_controls import ACTION_DEFINITION_RESOURCE, CAPABILITIES
from nexloop_eios.unavailable_log import DependencyUnavailable, log_failure

_HEX = re.compile(r'[0-9a-f]{64}')
_UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
_KEY = re.compile(r'[A-Za-z0-9._~-]{16,160}')


def _reason(value):
    if type(value) is not str or not 1 <= len(value) <= 500:
        raise ValueError('reason')
    return value


def _utc(value):
    if type(value) is not str:
        raise ValueError('time')
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise ValueError('UTC time required')
    return parsed


def _gloss(value):
    from nexloop_eios.world_glossary import valid_gloss

    if not valid_gloss(value):
        raise ValueError('gloss')
    return value


def _id(pattern):
    def check(value):
        if type(value) is not str or not pattern.fullmatch(value):
            raise ValueError('identifier')
        return value

    return check


def _bool(value):
    if type(value) is not bool:
        raise ValueError('boolean')
    return value


def _scope(value):
    if value not in ('tenant', 'role', 'consumer', 'strategy', 'action_type'):
        raise ValueError('scope')
    return value


_MACHINE_CLIENT = re.compile(r'[a-z][a-z0-9-]{2,62}')
_MACHINE_SCOPE = re.compile(r'[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+')


def _machine_scope(value):
    if (
        type(value) is not list
        or not 1 <= len(value) <= 64
        or len(set(value)) != len(value)
        or not all(type(s) is str and _MACHINE_SCOPE.fullmatch(s) for s in value)
    ):
        raise ValueError('scope')
    return value


def _days(low, high):
    def check(value):
        if type(value) is not int or type(value) is bool or not low <= value <= high:
            raise ValueError('days')
        return value

    return check


def _text(value):
    if type(value) is not str or not 1 <= len(value) <= 255:
        raise ValueError('text')
    return value


# operation → its fields (each with a validator); every operation is a registered human capability (0150).
def _calibration_windows(v):
    """NX-042 T5: 1-3 windows {split_at YYYY-MM-DD, span_days 28|56|84}; overlap and dates are checked in SQL."""
    return (
        type(v) is list
        and 1 <= len(v) <= 3
        and all(
            type(w) is dict
            and set(w) == {'split_at', 'span_days'}
            and type(w['split_at']) is str
            and re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', w['split_at'])
            and type(w['span_days']) is int
            and w['span_days'] in (28, 56, 84)
            for w in v
        )
    )


def _utc_text(value):
    """A UTC instant passed on as the client's text (SQL casts it)."""
    _utc(value)
    return value


def _kind(name):
    return lambda v: v if v == name else (_ for _ in ()).throw(ValueError('kind'))


_EXPERIMENT_ID = re.compile(r'[a-z][a-z0-9_.-]{0,63}')
# NX-043 report kinds and their fields, as control.nexloop_governed_read_experiment_report (0298) accepts them.
_REPORT_KINDS = {
    'shadow': {
        'kind': _kind('shadow'),
        'world': _id(re.compile(r'shadow:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')),
        'strategy_id': _id(_EXPERIMENT_ID),
        'strategy_version': lambda v: v if type(v) is int and 0 <= v <= 999999999 else (_ for _ in ()).throw(ValueError('version')),
        'since': _utc_text,
        'until': _utc_text,
    },
    'experiment': {'kind': _kind('experiment'), 'experiment_id': _id(_EXPERIMENT_ID), 'as_of': _utc_text},
    'pooled': {
        'kind': _kind('pooled'),
        'experiment_ids': lambda v: (
            v
            if type(v) is list and 2 <= len(v) <= 50 and all(type(x) is str and _EXPERIMENT_ID.fullmatch(x) for x in v)
            else (_ for _ in ()).throw(ValueError('experiment ids'))
        ),
        'as_of': _utc_text,
    },
}

OPERATIONS: dict[str, Any] = {
    # NX-038 G1: an owner budget of any kind (evolution included, D15); the currency, amount and period are checked again in SQL.
    'set_budget': {
        'budget_kind': lambda v: v if v in ('model', 'incentive', 'evolution') else (_ for _ in ()).throw(ValueError('budget kind')),
        'unit': _id(re.compile(r'[A-Za-z][A-Za-z0-9_.-]{0,31}')),
        'limit_amount': _id(re.compile(r'[0-9]{1,15}(\.[0-9]{1,6})?')),
        'period_start': _utc,
        'period_end': _utc,
    },
    # NX-056 budget approval: a loosening (another owner approves it) names the current row the requester saw - every from_* null and
    # expected_revision 0 for a new budget; SQL refuses a body that does not name the current row (budget_changed).
    'loosen_budget': {
        'budget_kind': lambda v: v if v in ('model', 'incentive', 'evolution') else (_ for _ in ()).throw(ValueError('budget kind')),
        'unit': _id(re.compile(r'[A-Za-z][A-Za-z0-9_.-]{0,31}')),
        'limit_amount': _id(re.compile(r'[0-9]{1,15}(\.[0-9]{1,6})?')),
        'period_start': _utc,
        'period_end': _utc,
        'from_unit': lambda v: None if v is None else _id(re.compile(r'[A-Za-z][A-Za-z0-9_.-]{0,31}'))(v),
        'from_limit_amount': lambda v: None if v is None else _id(re.compile(r'[0-9]{1,18}(\.[0-9]{1,12})?'))(v),
        'from_period_start': lambda v: None if v is None else _utc(v),
        'from_period_end': lambda v: None if v is None else _utc(v),
        'expected_revision': lambda v: v if type(v) is int and 0 <= v <= 999999999999999999 else (_ for _ in ()).throw(ValueError('revision')),
    },
    'set_control': {'scope_kind': _scope, 'scope_ref': _text, 'paused': _bool, 'reason': _reason},
    'release_contact_restriction': {'consumer_id': _id(_HEX), 'reason': _reason},
    'cancel_commitment': {'commitment_id': _id(_HEX), 'reason': _reason},
    'extend_commitment': {'commitment_id': _id(_HEX), 'due_at': _utc, 'reason': _reason},
    'attest_commitment': {'commitment_id': _id(_HEX), 'occurred_at': _utc, 'reason': _reason},
    'commitment_condition_met': {'commitment_id': _id(_HEX), 'reason': _reason},
    'mark_commitment_communication': {'commitment_id': _id(_HEX), 'reason': _reason},
    'request_plan_reevaluation': {'plan_id': _id(_UUID), 'reason': _reason},
    'request_effect_query': {'intent_id': _id(_UUID), 'reason': _reason},
    # Slice 3 (D3): the duration is optional in the governed Action; the page always sends it (default from policy).
    'take_over_conversation': {
        'scope_kind': lambda v: v if v in ('conversation', 'consumer') else (_ for _ in ()).throw(ValueError('scope')),
        'scope_ref': _id(_HEX),
        'duration_seconds': lambda v: v if type(v) is int and 60 <= v <= 604800 else (_ for _ in ()).throw(ValueError('duration')),
        'reason': _reason,
    },
    'hand_back_conversation': {'takeover_id': _id(_UUID), 'reason': _reason},
    # Ruling B (0153): native WebChat only, bound to one inbound message.
    'send_staff_reply': {
        'conversation_id': _id(_HEX),
        'reply_to': _id(_HEX),
        'text': lambda v: v if type(v) is str and 1 <= len(v) <= 8192 else (_ for _ in ()).throw(ValueError('text')),
    },
    # NX-030 (0150): owner-only; selector null silences every selector of the rule; at most 7 days (SQL).
    'silence_alert': {
        'rule_id': _id(re.compile(r'[a-z][a-z0-9_]{0,63}')),
        'selector': lambda v: (
            v if v is None or (type(v) is str and re.fullmatch(r'[A-Za-z0-9_.:-]{1,64}', v)) else (_ for _ in ()).throw(ValueError('selector'))
        ),
        'until': _utc,
        'reason': _reason,
    },
    # NX-029 (0142): owner-only; erase one Consumer (blocking at once, purge by the keeper), with a reason.
    'erase_consumer': {'consumer_id': _id(_HEX), 'reason': _reason},
    # NX-056 A5: confirm a Consumer's own erasure request (owner; not held by the approval policy of erase_consumer).
    'erase_consumer_on_request': {'consumer_id': _id(_HEX), 'reason': _reason},
    # NX-035 (0147): owner-only; the restore reference names the restore being opened.
    'open_restore_scope': {'restore_ref': _id(re.compile(r'[A-Za-z0-9._:-]{1,64}'))},
    # NX-053 (0154): owner-only; one of the key digest or the erasure request (the other null), with a reason.
    'revoke_contact_key': {
        'key_digest': lambda v: v if v is None or (type(v) is str and re.fullmatch(r'[0-9a-f]{64}', v)) else (_ for _ in ()).throw(ValueError('key')),
        'erasure_request_id': lambda v: (
            v if v is None or (type(v) is str and re.fullmatch(r'[A-Za-z0-9._:-]{1,190}', v)) else (_ for _ in ()).throw(ValueError('request'))
        ),
        'reason': lambda v: v if type(v) is str and 1 <= len(v.strip()) <= 500 else (_ for _ in ()).throw(ValueError('reason')),
    },
    # 0220 (ADR-034 first step): owner-only persona marking, and the erasure of a Consumer whose persona is not real.
    'set_consumer_persona': {
        'consumer_id': _id(_HEX),
        'persona': lambda v: v if v in ('real', 'simulated_agent', 'synthetic') else (_ for _ in ()).throw(ValueError('persona')),
        'reason': _reason,
    },
    'erase_synthetic_consumer': {'consumer_id': _id(_HEX), 'reason': _reason},
    # ADR-045 (stage only): the test-Consumer model fault switch; where the Action is not published (production) the route answers 404.
    'set_synthetic_fault': {
        'state': lambda v: v if v in ('open', 'closed') else (_ for _ in ()).throw(ValueError('state')),
        'consumer_ids': lambda v: (
            v
            if type(v) is list and len(v) <= 8 and all(type(c) is str and re.fullmatch(r'[a-f0-9]{64}', c) for c in v)
            else (_ for _ in ()).throw(ValueError('consumer_ids'))
        ),
        'remaining': lambda v: v if type(v) is int and 0 <= v <= 50 else (_ for _ in ()).throw(ValueError('remaining')),
        'duration_seconds': lambda v: v if type(v) is int and 0 <= v <= 7200 else (_ for _ in ()).throw(ValueError('duration_seconds')),
        'reason': _reason,
    },
    # 0227 operator persona slice 1 (owner only): versions, assignment (persona_id null clears it), rules, AI disclosure.
    'publish_operator_persona': {
        'persona_id': _id(re.compile(r'[a-z][a-z0-9_-]{0,63}')),
        'version': lambda v: v if type(v) is int and 1 <= v <= 999999 else (_ for _ in ()).throw(ValueError('version')),
        'status': lambda v: v if v in ('published', 'retired') else (_ for _ in ()).throw(ValueError('status')),
        'document': lambda v: v if v is None or type(v) is dict else (_ for _ in ()).throw(ValueError('document')),
        'reason': _reason,
    },
    'assign_operator_persona': {
        'consumer_id': _id(_HEX),
        'persona_id': lambda v: (
            v if v is None or (type(v) is str and re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', v)) else (_ for _ in ()).throw(ValueError('persona'))
        ),
        'reason': _reason,
    },
    'publish_persona_rules': {
        'version': lambda v: v if type(v) is int and 1 <= v <= 999999 else (_ for _ in ()).throw(ValueError('version')),
        'default_persona_id': lambda v: (
            v if v is None or (type(v) is str and re.fullmatch(r'[a-z][a-z0-9_-]{0,63}', v)) else (_ for _ in ()).throw(ValueError('persona'))
        ),
        'rules': lambda v: v if type(v) is list and len(v) <= 50 else (_ for _ in ()).throw(ValueError('rules')),
        'reason': _reason,
    },
    'set_ai_disclosure': {
        'mode': lambda v: v if v in ('none', 'first_contact', 'always') else (_ for _ in ()).throw(ValueError('mode')),
        'when_asked': lambda v: v if v in ('deflect', 'handoff') else (_ for _ in ()).throw(ValueError('when_asked')),
        'block_human_claims': _bool,
        'content_label': _bool,
        'reason': _reason,
    },
    # 0228 (owner only): decline or reinstate one of a consumer's communication preferences.
    'dismiss_contact_preference': {'claim_id': _id(re.compile(r'[0-9a-f]{64}')), 'dismissed': _bool, 'reason': _reason},
    # 0232 (owner only): tenant outreach controls; confirm_consent_mode is null unless marketing is being switched on (O5).
    'set_outreach_controls': {
        'settings': lambda v: v if type(v) is dict else (_ for _ in ()).throw(ValueError('settings')),
        'confirm_consent_mode': lambda v: v if v in (None, 'opt_out', 'opt_in') else (_ for _ in ()).throw(ValueError('consent')),
        'reason': _reason,
    },
    # Outreach slice 3 (owner only): enable or disable a purpose of the current purpose list.
    'set_outreach_purpose': {'purpose_id': _id(re.compile(r'[a-z][a-z0-9_.]{0,63}')), 'enabled': _bool, 'reason': _reason},
    # Outreach slice 4 (owner only): one proactive message; accepted here, every gate rechecked at dispatch.
    'send_outreach': {
        'consumer_id': _id(_HEX),
        'purpose': _id(re.compile(r'[a-z][a-z0-9_.]{0,63}')),
        'origin_ref': _id(re.compile(r'(?:commitment|intent|plan|owner):[A-Za-z0-9._:-]{1,190}')),
        'body': lambda v: v if type(v) is str and 1 <= len(v) <= 2000 else (_ for _ in ()).throw(ValueError('body')),
        'channel': lambda v: v if v == 'native.webchat' else (_ for _ in ()).throw(ValueError('channel')),
    },
    # Outreach slice 6: approve or reject one pending send (four eyes and the window checked in SQL).
    'decide_outreach_approval': {
        'intent_id': _id(re.compile(r'outreach:[0-9a-f]{64}')),
        'decision': lambda v: v if v in ('approve', 'reject') else (_ for _ in ()).throw(ValueError('decision')),
        'reason': _reason,
    },
    # NX-056 A1: decide one waiting unified Approval, or withdraw one's own (every approver check in SQL).
    'decide_approval': {
        'approval_id': _id(re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')),
        'decision': lambda v: v if v in ('approve', 'reject') else (_ for _ in ()).throw(ValueError('decision')),
        'reason': _reason,
    },
    # NX-056 A7: the owner's single-person mode switch, with a reason.
    'set_approval_solo_mode': {'enabled': lambda v: v if type(v) is bool else (_ for _ in ()).throw(ValueError('enabled')), 'reason': _reason},
    'cancel_approval': {'approval_id': _id(re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')), 'reason': _reason},
    # Outreach slice 7 (owner only): marketing consent granted / withdrawn, or marketing resumed after an unsubscribe, with evidence.
    'record_marketing_consent': {
        'consumer_id': _id(_HEX),
        'kind': lambda v: v if v in ('consent_granted', 'consent_withdrawn', 'marketing_resumed') else (_ for _ in ()).throw(ValueError('kind')),
        'source': lambda v: v if v in ('consumer_message', 'offline') else (_ for _ in ()).throw(ValueError('source')),
        'message_id': lambda v: v if v is None or (type(v) is str and _HEX.fullmatch(v)) else (_ for _ in ()).throw(ValueError('message')),
        'evidence_ref': lambda v: (
            v if v is None or (type(v) is str and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}', v)) else (_ for _ in ()).throw(ValueError('evidence'))
        ),
        'reason': _reason,
    },
    # NX-039 V4 (owner only): publish a semantic release from one evaluated candidate, or roll back to an earlier version.
    'publish_semantic_release': {
        'candidate_id': _id(_UUID),
        'items': lambda v: v if type(v) is list and 1 <= len(v) <= 20 and all(type(x) is dict for x in v) else (_ for _ in ()).throw(ValueError('items')),
        'reason': _reason,
    },
    'rollback_semantic_release': {'target_version': _id(re.compile(r'[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,6}')), 'reason': _reason},
    # NX-039 V6 (owner only): stop or resume evolution for one dimension.
    # NX-041 S2 (owner only): create a simulation or shadow world, or delete one as a whole.
    'create_sim_world': {
        'kind': lambda v: v if v in ('simulation', 'shadow') else (_ for _ in ()).throw(ValueError('kind')),
        'purpose': _reason,
        'expires_in_days': lambda v: v if type(v) is int and 1 <= v <= 30 else (_ for _ in ()).throw(ValueError('expires_in_days')),
    },
    'delete_sim_world': {'world': _id(re.compile(r'(sim|shadow):[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')), 'reason': _reason},
    # NX-041 S3 (owner only): synthetic (segments) or structural (max_objects) data in a simulation world; the other field is null.
    # NX-041 D10 follow-up (owner only): the simulation world's Action catalog (the stand-in whitelist), definitions only.
    'publish_sim_catalog': {'world': _id(re.compile(r'(sim|shadow):[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')), 'reason': _reason},
    'generate_sim_world_data': {
        'world': _id(re.compile(r'sim:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')),
        'kind': lambda v: v if v in ('synthetic', 'structural') else (_ for _ in ()).throw(ValueError('kind')),
        'seed': _id(re.compile(r'[A-Za-z0-9_.-]{1,64}')),
        'consumers': lambda v: v if type(v) is int and 1 <= v <= 2000 else (_ for _ in ()).throw(ValueError('consumers')),
        'events_per_consumer': lambda v: (
            v
            if type(v) is dict and set(v) == {'min', 'max'} and all(type(x) is int and 0 <= x <= 50 for x in v.values())
            else (_ for _ in ()).throw(ValueError('events'))
        ),
        'segments': lambda v: v if v is None or (type(v) is dict and 1 <= len(v) <= 10) else (_ for _ in ()).throw(ValueError('segments')),
        'max_objects': lambda v: v if v is None or (type(v) is int and 0 <= v <= 10000) else (_ for _ in ()).throw(ValueError('max_objects')),
    },
    # NX-041 S5 (owner only): move a simulation world's clock forward; seconds and rate are null unless their action uses them.
    'control_sim_clock': {
        'world': _id(re.compile(r'(sim|shadow):[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')),
        'action': lambda v: v if v in ('advance', 'pause', 'resume', 'set_rate') else (_ for _ in ()).throw(ValueError('action')),
        'seconds': lambda v: v if v is None or (type(v) is int and 1 <= v <= 315360000) else (_ for _ in ()).throw(ValueError('seconds')),
        'rate': lambda v: v if v is None or (type(v) in (int, float) and 0 < v <= 100000) else (_ for _ in ()).throw(ValueError('rate')),
        'reason': _reason,
    },
    # NX-042 T1 (owner only): a consumer twin version (definition checked in SQL) or its retirement.
    'publish_consumer_twin': {
        'definition': lambda v: (
            v
            if type(v) is dict and v.get('schema') == 'nexloop-consumer-twin/1' and not consumer_twins.definition_problems(v)
            else (_ for _ in ()).throw(ValueError('definition'))
        ),
        'calibration_report_ref': lambda v: (
            v if v is None or (type(v) is str and re.fullmatch(r'twin-calibration:[0-9a-f]{64}', v)) else (_ for _ in ()).throw(ValueError('report'))
        ),
    },
    'retire_consumer_twin': {
        'twin_id': _id(re.compile(r'[a-z][a-z0-9_.-]{0,63}')),
        'version': lambda v: v if type(v) is int and 1 <= v <= 999999999 else (_ for _ in ()).throw(ValueError('version')),
        'reason': _reason,
    },
    'erase_consumer_twin_text': {
        'twin_id': _id(re.compile(r'[a-z][a-z0-9_.-]{0,63}')),
        'version': lambda v: v if type(v) is int and 1 <= v <= 999999999 else (_ for _ in ()).throw(ValueError('version')),
        'reason': _reason,
    },
    # NX-042 T5 (owner only): calibrate a twin version over 1-3 non-overlapping calibration windows [split_at, split_at + span_days) (UTC days).
    'calibrate_consumer_twin': {
        'twin_id': _id(re.compile(r'[a-z][a-z0-9_.-]{0,63}')),
        'version': lambda v: v if type(v) is int and 1 <= v <= 999999999 else (_ for _ in ()).throw(ValueError('version')),
        'windows': lambda v: v if _calibration_windows(v) else (_ for _ in ()).throw(ValueError('windows')),
    },
    # NX-043 X1 (owner only): a strategy version (levers checked in SQL, D1), its retirement, and a preregistered experiment (D3).
    'publish_strategy': {
        'definition': lambda v: v if type(v) is dict and v.get('schema') == 'nexloop-strategy-version/1' else (_ for _ in ()).throw(ValueError('definition'))
    },
    'retire_strategy': {
        'strategy_id': _id(re.compile(r'[a-z][a-z0-9_.-]{0,63}')),
        'version': lambda v: v if type(v) is int and 1 <= v <= 999999999 else (_ for _ in ()).throw(ValueError('version')),
        'reason': _reason,
    },
    'register_experiment': {
        'registration': lambda v: (
            v if type(v) is dict and v.get('schema') == 'nexloop-experiment-registration/1' else (_ for _ in ()).throw(ValueError('registration'))
        )
    },
    'start_experiment': {'experiment_id': _id(re.compile(r'[a-z][a-z0-9_.-]{0,63}'))},
    'stop_experiment': {'experiment_id': _id(re.compile(r'[a-z][a-z0-9_.-]{0,63}')), 'reason': _reason},
    # NX-043 X3 (owner only): the shadow copy switch of the tenant (D7, off by default).
    'set_shadow_copy': {'world': _id(re.compile(r'shadow:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')), 'enabled': _bool, 'reason': _reason},
    # NX-043 (owner only): the frozen aggregate reports (shapes checked in SQL; the tenant and the actor are the server's).
    # The fields depend on the kind (0298): the spec is chosen by the body's kind, then its key set must match exactly as for any operation.
    # NX-058 slice B (owner only): a one-time reset code for an operator or reviewer; the entry draws the code (below), never the body.
    'issue_workbench_reset': {'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}'))},
    # NX-058 slice A (owner only): invite an operator or reviewer; the entry draws the token (below). Revoke an unused invitation.
    # An invitation may name the member SSO only (a configured provider, checked below; owners never: invite_owner has no such field).
    'invite_workbench_member': lambda body: {
        'username': _id(re.compile(r'(?!erased-)[a-z0-9][a-z0-9._-]{2,63}')),
        'role': lambda v: v if v in ('operator', 'reviewer') else (_ for _ in ()).throw(ValueError('role')),
        'expires_in_hours': lambda v: v if type(v) is int and 1 <= v <= 72 else (_ for _ in ()).throw(ValueError('hours')),
        **({'sso_provider': _id(re.compile(r'[a-z][a-z0-9_-]{0,31}'))} if 'sso_provider' in body else {}),
    },
    'revoke_workbench_invitation': {'invitation_id': _id(_UUID)},
    # NX-058 slice D3 (owner only, NX-056 approval): the entry draws the code or token at every submission (below).
    'issue_workbench_owner_reset': {'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}'))},
    # NX-058 slice E (owner only, NX-056 approval): erase a revoked member; the reason is an enumeration.
    'erase_workbench_member': {
        'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}')),
        'reason': lambda v: v if v in ('offboarding', 'member_request', 'other') else (_ for _ in ()).throw(ValueError('reason')),
    },
    'invite_workbench_owner': {
        'username': _id(re.compile(r'(?!erased-)[a-z0-9][a-z0-9._-]{2,63}')),
        'expires_in_hours': lambda v: v if type(v) is int and 1 <= v <= 72 else (_ for _ in ()).throw(ValueError('hours')),
    },
    # NX-058 slice C (owner only): member changes of operators and reviewers; the target is target_principal only (AA2).
    'change_workbench_member_role': {
        'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}')),
        'new_role': lambda v: v if v in ('operator', 'reviewer') else (_ for _ in ()).throw(ValueError('role')),
    },
    'suspend_workbench_member': {'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}')), 'reason': _reason},
    'resume_workbench_member': {'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}')), 'reason': _reason},
    'revoke_workbench_member': {'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}')), 'reason': _reason},
    # NX-058 slice F (owner only): link an operator's or reviewer's IdP subject (a configured provider only; the entry adds its issuer) or
    # remove the link. The subject is the IdP's sub claim as the owner reads it in the IdP's console.
    'link_workbench_external': {
        'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}')),
        'provider_id': _id(re.compile(r'[a-z][a-z0-9_-]{0,31}')),
        'external_subject': lambda v: (
            v if type(v) is str and 0 < len(v) <= 255 and v == v.strip() and v.isprintable() else (_ for _ in ()).throw(ValueError('subject'))
        ),
        'login_mode': lambda v: v if v in ('sso_only', 'sso_or_password') else (_ for _ in ()).throw(ValueError('mode')),
    },
    'unlink_workbench_external': {'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}'))},
    # NX-067 (owner only): a configured provider's IdP group mapping {group: operator|reviewer}; {} clears it. expected_revision is the
    # current revision (0 before the first), so two owners never overwrite each other.
    'set_sso_group_mapping': {
        'provider_id': _id(re.compile(r'[a-z][a-z0-9_-]{0,31}')),
        'group_claim': _id(re.compile(r'[A-Za-z][A-Za-z0-9_.:/-]{0,127}')),
        'mappings': lambda v: (
            v
            if type(v) is dict
            and len(v) <= 64
            and all(type(k) is str and 0 < len(k) <= 256 and k == k.strip() and k.isprintable() and x in ('operator', 'reviewer') for k, x in v.items())
            else (_ for _ in ()).throw(ValueError('mappings'))
        ),
        'expected_revision': lambda v: v if type(v) is int and type(v) is not bool and 0 <= v <= 1000000 else (_ for _ in ()).throw(ValueError('revision')),
    },
    # NX-058 slice D2 (owner only, NX-056 approval): owner targets; demote's new role is operator or reviewer (S2, SQL checks it again).
    'promote_workbench_member': {'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}')), 'reason': _reason},
    'demote_workbench_owner': {
        'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}')),
        'reason': _reason,
        'new_role': lambda v: v if v in ('operator', 'reviewer') else (_ for _ in ()).throw(ValueError('role')),
    },
    'suspend_workbench_owner': {'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}')), 'reason': _reason},
    'resume_workbench_owner': {'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}')), 'reason': _reason},
    'revoke_workbench_owner': {'target_principal': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}')), 'reason': _reason},
    # A kind that is not a string looks up None, which is never a key: the KeyError refuses the body (LookupError, see validate).
    'read_experiment_report': lambda body: _REPORT_KINDS[body.get('kind') if type(body.get('kind')) is str else None],  # ty: ignore[invalid-argument-type]
    'set_evolution_stop': {
        'dimension': lambda v: v if v in ('semantic_content', 'semantic_tool', 'ontology_schema') else (_ for _ in ()).throw(ValueError('dimension')),
        'stopped': _bool,
        'reason': _reason,
    },
    # ADR-036 (owner only): the next version of a read-only Object Set; shapes and properties are checked in SQL.
    # Capability gap P2 (owner only): the next version of a read-only Object View; sections, properties and Links are checked in SQL.
    'publish_object_view': {
        'stable_name': _id(re.compile(r'[a-z][a-z0-9_]{0,31}(\.[a-z][a-z0-9_]{0,31}){0,3}')),
        'object_type': _id(re.compile(r'[A-Z][A-Za-z0-9_]{0,63}')),
        'sections': lambda v: v if type(v) is list and 1 <= len(v) <= 8 and all(type(x) is dict for x in v) else (_ for _ in ()).throw(ValueError('sections')),
        'relations': lambda v: v if type(v) is list and len(v) <= 8 and all(type(x) is str for x in v) else (_ for _ in ()).throw(ValueError('relations')),
        'title_property': lambda v: (
            v if v is None or (type(v) is str and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', v)) else (_ for _ in ()).throw(ValueError('title'))
        ),
        'reason': _reason,
    },
    'publish_object_set': {
        'stable_name': _id(re.compile(r'[a-z][a-z0-9_]{0,31}(\.[a-z][a-z0-9_]{0,31}){0,3}')),
        'object_type': _id(re.compile(r'[A-Z][A-Za-z0-9_]{0,63}')),
        'filters': lambda v: v if type(v) is list and len(v) <= 8 and all(type(x) is dict for x in v) else (_ for _ in ()).throw(ValueError('filters')),
        'sort': lambda v: v if type(v) is list and len(v) <= 3 and all(type(x) is dict for x in v) else (_ for _ in ()).throw(ValueError('sort')),
        'projection': lambda v: (
            v if type(v) is list and 1 <= len(v) <= 12 and all(type(x) is str for x in v) else (_ for _ in ()).throw(ValueError('projection'))
        ),
        'reason': _reason,
    },
    # 0210: owner-only; the owner confirms an unknown effect did not happen (evidence and wait checked in SQL).
    'confirm_effect_not_delivered': {
        'intent_id': _id(_UUID),
        'confirmation_ref': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}')),
        'reason': _reason,
        'provider_retention_checked': _bool,
        'reply_followup': lambda v: v if v in ('owner_follow_up', 'fallback_reply') else (_ for _ in ()).throw(ValueError('follow-up')),
    },
    # NX-057 R1 (remediation_intents): owner-only; an open remediation is marked handled or cancelled, and the tenant's remediation paused or resumed.
    'resolve_remediation': {
        'remediation_id': _id(_UUID),
        'outcome': lambda v: v if v in ('handled', 'cancelled', 'wake') else (_ for _ in ()).throw(ValueError('outcome')),
        'reason': _reason,
    },
    'switch_remediation': {'paused': _bool, 'reason': _reason},
    # NX-057 R2: owner-only; a rule the breaker held is released (it generates again from the next failure).
    'release_remediation_rule': {'rule_id': _id(re.compile(r'[a-z][a-z0-9_]{0,63}')), 'reason': _reason},
    # World-model glossary (0374, owner only): exactly kind, identifier and gloss ('' = English only); tenant and world from the session.
    'set_world_glossary': {
        'kind': lambda v: (
            v if v in ('section', 'object_type', 'property', 'relation', 'event_type', 'function', 'action') else (_ for _ in ()).throw(ValueError('kind'))
        ),
        'identifier': _id(re.compile(r'[A-Za-z][A-Za-z0-9_. -]{0,199}')),
        'gloss': _gloss,
    },
    # S42 option A (0376, owner only): settle 1-50 pending inbound messages no relay will serve, with a rationale.
    'settle_relay_backlog': {
        'message_ids': lambda v: (
            v
            if type(v) is list and 1 <= len(v) <= 50 and len(set(v)) == len(v) and all(type(x) is str and _HEX.fullmatch(x) for x in v)
            else (_ for _ in ()).throw(ValueError('message ids'))
        ),
        'reason': _reason,
    },
    # Stale action claims (2026-10-31, owner only): end one stale active claim whose result is settled.
    'settle_action_claim': {
        'claim_action': _id(re.compile(r'[A-Za-z][A-Za-z0-9_.]{0,159}')),
        'intent_id': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,199}')),
        'category': lambda v: v if v in ('uncommitted', 'confirmed_not_delivered') else (_ for _ in ()).throw(ValueError('category')),
        'reason': _reason,
    },
    # K4b (owner and operator; the handler checks the question kind against the member's role): answer, correct or withdraw.
    'answer_human_question': {
        'question_id': _id(_UUID),
        'answer_kind': lambda v: v if v in ('answer', 'withdraw') else (_ for _ in ()).throw(ValueError('answer kind')),
        'option_index': lambda v: v if v is None or (type(v) is int and 0 <= v <= 3) else (_ for _ in ()).throw(ValueError('option index')),
        'text': lambda v: v if v is None or (type(v) is str and 1 <= len(v) <= 500) else (_ for _ in ()).throw(ValueError('text')),
    },
    # NX-062 M5c (0443, owner and operator): one unverified note on a visible Commitment or CommercialRecord (plain text, no personal data).
    'object_note_add': {
        'type_name': lambda v: v if v in ('Commitment', 'CommercialRecord') else (_ for _ in ()).throw(ValueError('type')),
        'object_id': _id(re.compile(r'[a-f0-9]{64}')),
        'text': lambda v: v if type(v) is str and 1 <= len(v) <= 2000 else (_ for _ in ()).throw(ValueError('text')),
    },
    # NX-062 M2b (0435, owner only): the machine access lifecycle. issue and rotate take no key fields from the body: the entry draws the key
    # (nexloop_eios.machine_keys) and passes only its prefix, digest and pepper version on; the key is shown once, in a response that executed.
    'register_machine_client': {'client_id': _id(_MACHINE_CLIENT), 'display_name': _text, 'purpose': _reason},
    'deactivate_machine_client': {'client_id': _id(_MACHINE_CLIENT), 'reason': _reason},
    'activate_machine_client': {'client_id': _id(_MACHINE_CLIENT), 'reason': _reason},
    'retire_action_definition': {'resource_id': _id(ACTION_DEFINITION_RESOURCE)},
    'reactivate_action_definition': {'resource_id': _id(ACTION_DEFINITION_RESOURCE)},
    'issue_machine_key': {
        'client_id': _id(_MACHINE_CLIENT),
        'world': lambda v: v if v in ('real', 'test') else (_ for _ in ()).throw(ValueError('world')),
        'scope': _machine_scope,
        'expires_in_days': _days(1, 90),
    },
    'rotate_machine_key': {'previous_key_id': _id(_UUID), 'overlap_days': _days(0, 7), 'scope': _machine_scope, 'expires_in_days': _days(1, 90)},
    'revoke_machine_key': {'key_id': _id(_UUID), 'reason': _reason},
    # NX-062 M4a (0440, owner only): grant or revoke one machine read capability (ADR-041 A1).
    'grant_machine_capability': {
        'client_id': _id(_MACHINE_CLIENT),
        'capability': _id(_MACHINE_SCOPE),
        'object_types': lambda v: (
            v
            if type(v) is list
            and 1 <= len(v) <= 32
            and len(set(v)) == len(v)
            and all(type(t) is str and re.fullmatch(r'[A-Z][A-Za-z0-9_]{0,63}', t) for t in v)
            else (_ for _ in ()).throw(ValueError('object types'))
        ),
    },
    'revoke_machine_grant': {'client_id': _id(_MACHINE_CLIENT), 'capability': _id(_MACHINE_SCOPE), 'reason': _reason},
    # Extraction dead letters (0355, owner only): requeue or dismiss one dead-lettered claim-extraction job.
    'resolve_extraction_dead_letter': {
        'task_id': _id(re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,199}')),
        'disposition': lambda v: v if v in ('requeue', 'dismiss') else (_ for _ in ()).throw(ValueError('disposition')),
        'reason': _reason,
    },
    # 0220: owner-only real dispatch switch; the tenant scope names its data mode, the action scope one resource id.
    'set_real_dispatch': {
        'scope_kind': lambda v: v if v in ('tenant', 'action_type') else (_ for _ in ()).throw(ValueError('scope')),
        'enabled': lambda v: v if type(v) is bool else (_ for _ in ()).throw(ValueError('enabled')),
        'reason': _reason,
        'action_type': lambda v: (
            v
            if v is None or (type(v) is str and re.fullmatch(r'eios:action:[A-Za-z][A-Za-z0-9_.]{0,159}:[1-9][0-9]{0,8}', v))
            else (_ for _ in ()).throw(ValueError('action type'))
        ),
        'data_mode': lambda v: v if v in (None, 'real', 'test') else (_ for _ in ()).throw(ValueError('data mode')),
    },
    # AT-043 (0145): owner-only; a catalog incentive for one Consumer, whole minor units; accepted is not issued (the
    # executor admits it at dispatch under the catalog, the per-Consumer limit and the tenant budget).
    'issue_incentive': {
        'consumer_id': _id(_HEX),
        'incentive_offering_id': _id(_HEX),
        'offering_revision': lambda v: v if type(v) is int and 1 <= v <= 9007199254740991 else (_ for _ in ()).throw(ValueError('revision')),
        'binding_id': _id(_HEX),
        'amount_minor': _id(re.compile(r'[1-9][0-9]{0,15}')),
        'currency': _id(re.compile(r'[A-Z]{3}')),
        'notification_text': lambda v: v if type(v) is str and len(v) <= 2000 else (_ for _ in ()).throw(ValueError('notification')),
    },
}


def validate(operation, body):
    """The request body of an operation → its checked fields (ValueError/TypeError/LookupError when refused): the key set equals the
    operation's spec exactly and every field passes its check. A spec may be chosen by the body (read_experiment_report: by its kind)."""
    spec = OPERATIONS[operation]
    if type(body) is not dict:
        raise ValueError('body')
    if callable(spec):
        spec = spec(body)
    if set(body) != set(spec):
        raise ValueError('fields')
    return {name: check(body[name]) for name, check in spec.items()}


class WorkbenchActions:
    """Governed human writes for one inspected workbench session (re-authenticated on every call)."""

    def __init__(self, backend, inspected_session):
        self.backend, self.inspected_session = backend, inspected_session

    def run(self, operation, request_id, fields):
        from nexloop_eios.authorization import authority_request_scope
        from nexloop_eios.browser_authorization import authenticate_browser_business
        from nexloop_eios.goal_controls import GoalGovernedActions
        from nexloop_eios.request_connection import request_connection_scope

        pool = self.backend._pool
        # Bound requests that need an authority snapshot while holding a write connection.
        with self.backend._lock, authority_request_scope(), request_connection_scope(pool):
            self.backend.authenticate_workbench(self.inspected_session)
            human = authenticate_browser_business(pool, self.inspected_session, world='real')
            with pool.connection() as db:
                action = db.execute(
                    'select authz.nexloop_workbench_action_for(%s,%s,%s)', (human.token_digest, human.world, CAPABILITIES[operation])
                ).fetchone()[0]
            if action is None:
                raise LookupError('Action not published')
            if action.get('granted') is not True:
                raise PermissionError('no grant on the Action')
            if operation == 'invite_workbench_owner':  # ADR-039 §6.4: a username the tenant holds never reaches an approval
                with pool.connection() as db:
                    db.execute('select authz.nexloop_workbench_invitee_free(%s,%s,%s)', (human.token_digest, human.world, fields['username']))
            method = getattr(GoalGovernedActions(pool, human, self.backend._signer), operation)
            return method(action_name=action['stable_name'], action_version=action['version'], request_id=request_id, **fields)


def router(config, *, ports_for_browser):
    """config: the workbench BrowserConfiguration; ports_for_browser(request, inspected_session) → WorkbenchActions."""
    if not callable(ports_for_browser):
        raise ValueError('governed browser ports required')
    routes = APIRouter(prefix='/api/v1/workbench/actions')
    origin = urlsplit(config.origin)

    def error(code, status, details=None):
        return JSONResponse(
            {'code': code, 'message': '请求未完成', 'trace_id': str(uuid.uuid4()), 'retryable': status == 503, 'details': details or {}},
            status_code=status,
            headers={'Cache-Control': 'no-store'},
        )

    def bound(request):
        if request.headers.get('host') != origin.netloc or request.headers.get('origin') != config.origin:
            raise PermissionError()
        store = getattr(request.app.state, 'workbench_store', None)
        if store is None:
            raise DependencyUnavailable()
        op = TrustedIdentityOperator(operator_principal_id='nexloop_identity', request_id=str(uuid.uuid4()), trace_id=str(uuid.uuid4()))
        sessions = BrowserSessionService(store, store, application_id=config.application_id, operator=op)
        session = sessions.inspect(request.cookies.get(WORKBENCH_COOKIE, ''))
        sessions.verify_csrf(session, request.headers.get('x-csrf-token', ''))
        if session.restricted:
            raise PermissionError()
        return ports_for_browser(request, session)

    @routes.post('/{operation}')
    async def act(operation: str, request: Request):
        try:
            if operation not in OPERATIONS or request.headers.get('content-type', '').split(';')[0] != 'application/json':
                raise ValueError()
            key = request.headers.get('idempotency-key', '')
            if not _KEY.fullmatch(key):
                raise ValueError()
            data = b''
            async with asyncio.timeout(5):
                async for part in request.stream():
                    data += part
                    if len(data) > 8192:
                        raise ValueError()

            def pairs(items):
                result = {}
                for name, value in items:
                    if name in result:
                        raise ValueError()
                    result[name] = value
                return result

            body = json.loads(data, object_pairs_hook=pairs)
            fields = validate(operation, body)
        except TimeoutError:
            return error('request_timeout', 408)
        except (ValueError, UnicodeError, TypeError, KeyError):
            return error('invalid_request', 422)
        try:
            code = None
            if operation == 'invite_workbench_member':
                # The token is drawn here and shown once in this response; the handler stores its HMAC only (design §1).
                from nexloop_eios import workbench_member_secrets as W
                from nexloop_eios.browser_http import client_ip_resolver

                try:
                    secret_key = W.load_key(config.identity_token_key_file)
                except Exception as failure:
                    if log_failure('nexloop.workbench', 'member secret key', failure) == 500:
                        return error('internal_error', 500)
                    return error('unavailable', 503)
                code = W.new_token()
                fields = {
                    **fields,
                    'token_hmac': W.digest(secret_key, W.INVITE, config.tenant_id, code),
                    'issuer_source': W.source_digest(secret_key, config.tenant_id, client_ip_resolver(config).resolve(request)),
                }
            if operation == 'issue_workbench_reset':
                # The code is drawn here and shown once in this response; the handler stores its HMAC only (design §2, I2).
                from nexloop_eios import workbench_member_secrets as W
                from nexloop_eios.browser_http import client_ip_resolver

                try:
                    secret_key = W.load_key(config.identity_token_key_file)
                except Exception as failure:
                    if log_failure('nexloop.workbench', 'member secret key', failure) == 500:
                        return error('internal_error', 500)
                    return error('unavailable', 503)
                code = W.new_code()
                fields = {
                    **fields,
                    'code_hmac': W.digest(secret_key, W.RESET, config.tenant_id, code),
                    'issuer_source': W.source_digest(secret_key, config.tenant_id, client_ip_resolver(config).resolve(request)),
                }
            if operation in ('issue_workbench_owner_reset', 'invite_workbench_owner'):
                # NX-058 slice D3 (ADR-039 R3 §8.1): drawn at every submission as execution-time fields (*_hmac), never in the digest or the
                # frozen body; shown only when this submission executed the approved request (a waiting one's code is discarded, I6).
                from nexloop_eios import workbench_member_secrets as W
                from nexloop_eios.browser_http import client_ip_resolver

                try:
                    secret_key = W.load_key(config.identity_token_key_file)
                except Exception as failure:
                    if log_failure('nexloop.workbench', 'member secret key', failure) == 500:
                        return error('internal_error', 500)
                    return error('unavailable', 503)
                invite = operation == 'invite_workbench_owner'
                code = W.new_token() if invite else W.new_code()
                fields = {
                    **fields,
                    ('token_hmac' if invite else 'code_hmac'): W.digest(secret_key, W.INVITE if invite else W.RESET, config.tenant_id, code),
                    'issuer_source_hmac': W.source_digest(secret_key, config.tenant_id, client_ip_resolver(config).resolve(request)),
                }
            if operation in ('issue_machine_key', 'rotate_machine_key'):
                # NX-062 M2b: the key is drawn here and shown once in this response; SQL stores its HMAC digest under the current pepper only.
                from nexloop_eios import machine_keys as MK

                try:
                    peppers = MK.load_peppers(config.machine_key_peppers_file) if config.machine_key_peppers_file is not None else None
                except MK.MachineKeyInvalid:
                    peppers = None
                if peppers is None:
                    return error('unavailable', 503)
                drawn = MK.generate()
                code = drawn.token
                fields = {**fields, 'prefix_id': drawn.prefix_id, 'digest': MK.digest(drawn, peppers, peppers.current).hex(), 'pepper_version': peppers.current}
            if operation in ('link_workbench_external', 'set_sso_group_mapping') or (operation == 'invite_workbench_member' and 'sso_provider' in fields):
                # Only a configured provider (the same file the login uses); its issuer, never the body's.
                from nexloop_eios.workbench_oidc import OidcClient, load_providers

                try:
                    client = getattr(request.app.state, 'workbench_oidc', None)
                    if client is None and config.oidc_providers_file is not None:
                        client = OidcClient(load_providers(config.oidc_providers_file))
                        request.app.state.workbench_oidc = client
                except Exception as failure:
                    if log_failure('nexloop.workbench', 'sso providers', failure) == 500:
                        return error('internal_error', 500)
                    return error('unavailable', 503)
                provider = None if client is None else client.providers.get(fields.get('provider_id', fields.get('sso_provider')))
                if provider is None:
                    return error('not_allowed_in_state', 409, {'reason': 'provider_unknown'})
                if operation == 'link_workbench_external':
                    fields = {**fields, 'issuer': provider.issuer}
            result = await run_in_threadpool(lambda: bound(request).run(operation, 'workbench-' + key, fields))
            if operation in ('issue_workbench_owner_reset', 'invite_workbench_owner'):
                if isinstance(result, dict) and result.get('approval') == 'consumed' and result.get('status') is None and result.get('replayed') is False:
                    result = {**result, ('token' if operation == 'invite_workbench_owner' else 'code'): code}
                elif isinstance(result, dict) and result.get('replayed') is True:
                    # ADR-039 R3 §8.4: a replay never shows the code or token again; the client revokes it and requests anew (new request id).
                    result = {**result, 'secret': 'not_shown_again', 'next': 'revoke_and_request_again'}
            elif code is not None and isinstance(result, dict) and result.get('replayed') is False:
                result = {
                    **result,
                    (
                        'key' if operation in ('issue_machine_key', 'rotate_machine_key') else 'token' if operation == 'invite_workbench_member' else 'code'
                    ): code,
                }
            return JSONResponse(json.loads(json.dumps(result, default=str)), headers={'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})
        except CredentialInvalid:
            return error('unauthenticated', 401)
        except LookupError:
            return error('not_found', 404)
        except psycopg.errors.NoDataFound:
            return error('not_found', 404)  # NX-062 M5c: a handler's not_found (e.g. a note on an object the member cannot see)
        except psycopg.errors.InvalidParameterValue as refused:
            # 0210: a determination refusal names its fixed code (never a value); other handlers stay without details.
            code = re.fullmatch(
                r'(?:effect determination|remediation|shadow copy|experiment report|consumer twin|strategy|experiment|consumer erasure|operator persona|contact preference|outreach controls|outreach purposes|outreach send|outreach approval|marketing consent|object sets|semantic release|evolution stop|object views|sim world|sim generation|sim clock|workbench member|extraction dead letter|approval|budget|relay backlog|action claim settle|human question|machine access|object note|action definition): ([a-z_]{1,40})',
                refused.diag.message_primary or '',
            )
            if code and code.group(1) == 'rate_limited':
                # L6 B-1/A-10: an issuing limit answers like the browser limiter (429 with Retry-After: the 15-minute window).
                limited = error('rate_limited', 429, {'reason': 'rate_limited'})
                limited.headers['Retry-After'] = '900'
                return limited
            return error('not_allowed_in_state', 409, {'reason': code.group(1)} if code else None)  # the handler refused this transition
        except psycopg.errors.SerializationFailure:
            return error('conflict', 409)
        except psycopg.errors.InsufficientPrivilege as refused:
            # NX-056: an approval refusal names its fixed code (approver_unauthorized, not_requester, requester_unavailable); the status
            # stays 403 and nothing else of the message is passed on.
            code = re.fullmatch(r'(?:approval|human question): ([a-z_]{1,40})', refused.diag.message_primary or '')
            return error('forbidden', 403, {'reason': code.group(1)} if code else None)
        except PermissionError:
            return error('forbidden', 403)
        except Exception as failure:
            if type(failure).__name__ in ('ActionAuthorizationDenied', 'AuthorizationFactDenied'):
                return error('forbidden', 403)
            # ADR-039 R3 §8.4: either a different binding or a still-active reservation for this request.
            if isinstance(failure, ActionGovernanceError) and failure.code in ('action_governance_conflict', 'action_governance_in_progress'):
                return error('conflict', 409)
            # AuthorizationUnavailable and dependencies: cannot be verified now (same label as NX-046), never a silent success.
            constraints = ('nexloop_action_claims_pkey',)
            status = log_failure('nexloop.workbench', 'workbench action', failure, intent_constraints=constraints)
            if status == 409:
                return error('conflict', 409)
            if status == 500:
                return error('internal_error', 500)
            return error('unavailable', 503)

    return routes
