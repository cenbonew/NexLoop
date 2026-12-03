"""NX-022 Goal/KR versions and owner control revisions.

Writes go only through one restricted SQL function behind a published, governed
Action and a current EIOS EXECUTE decision; owner capabilities additionally
require a human subject. Read/check helpers derive tenant and world from the
authenticated session, never from a caller payload. KR values come from an
approved MetricDefinition's fixed aggregation; no caller SQL is executed.
"""
from contextlib import nullcontext
from datetime import UTC,datetime,timedelta
from nexloop_eios.assembly import database_now
from nexloop_eios.signing import SIGNED_COMMAND_TTL
from decimal import Decimal,InvalidOperation
import hmac
import re
import uuid

import psycopg

from eios.actions import models as M
from eios.authz import facts as F
from eios.authz.operations import Operation
from eios.authz.resources import ResourceType,resource_id
from eios.authz.service import AuthorizationDecisionService
from nexloop_eios import consumer_twins
from nexloop_eios.action_definitions import PostgresActionDefinitionReader
from nexloop_eios.action_governor import govern_published_action
from nexloop_eios.assembly import verify_application_role
from nexloop_eios.authorization import PostgresAuthorityProvider
from nexloop_eios.postgres_action_claims import ActionAuthorizationDenied
from nexloop_eios.postgres_artifacts import canonical_payload
from nexloop_eios.worlds import valid_world,world_kind

PROTOCOL='nexloop-goal-governed-v1'
CAPABILITIES={'approve_metric':'goals.metric.approve','publish_goal':'goals.version.publish',
    'propose_agent_goal':'goals.agent.propose','set_control':'goals.control.set','set_budget':'goals.budget.set',
    'release_contact_restriction':'goals.contact.release',
    # NX-026: human-only commitment Actions (SQL refuses services and Agents even with a grant).
    'cancel_commitment':'commitment.cancel','extend_commitment':'commitment.extend','attest_commitment':'commitment.attest',
    'commitment_condition_met':'commitment.condition_met','mark_commitment_communication':'commitment.mark_communication',
    # NX-028 slice 2 (0150 registry): human requests.
    'request_plan_reevaluation':'plan.request_reevaluation','request_effect_query':'service.query_request',
    # NX-028 slice 3 (0152): human takeover and hand-back.
    'take_over_conversation':'conversation.takeover','hand_back_conversation':'conversation.handback',
    # NX-028 ruling B (0153): a staff reply written during the author's own takeover.
    'send_staff_reply':'message.staff_send',
    # NX-027 on the registry (0140): commitment commercial binding and operator-entered costs, human only.
    'bind_commitment_commercial':'commitment.bind_commercial','record_cost':'cost.record',
    # NX-029 slice 2 (0142): erasure and retention holds, human owner only.
    'erase_consumer':'consumer.erase','erase_message':'message.erase','hold_retention':'retention.hold','release_retention_hold':'retention.release_hold',
    # NX-029 slice 3 (0141): export of one Consumer for the requester.
    'export_consumer':'consumer.export',
    # AT-043 (0145): a human-owner incentive issue; the executor admits it at dispatch under the incentive budget.
    'issue_incentive':'incentive.issue',
    # NX-030: the owner silences one alert rule (optionally one selector) for at most 7 days.
    'silence_alert':'alert.silence',
    # NX-035 (0147): the owner opens one tenant/world scope of a restored, verified database.
    'open_restore_scope':'restore.open_scope',
    # NX-037 prerequisite (0153): the owner opens or closes real dispatch for the tenant or one Action of it.
    'set_real_dispatch':'real_dispatch.set',
    # NX-053 (0154): the owner revokes an erased contact key (by key digest or by erasure request), with a reason.
    'revoke_contact_key':'contact_key.revoke',
    # 0210: the owner confirms an unknown effect did not happen (evidence and wait checked in SQL; nothing is sent).
    'confirm_effect_not_delivered':'service.confirm_not_delivered',
    # NX-057 R1 (remediation_intents): the owner resolves an open remediation intent, and pauses or resumes the tenant's remediation.
    'resolve_remediation':'remediation.resolve','switch_remediation':'remediation.switch',
    # NX-057 R2 (remediation_wake): the owner releases a rule the breaker held.
    'release_remediation_rule':'remediation.rule_release',
    # 0220 (ADR-034 first step): persona marking and the erasure of a synthetic Consumer (persona checked in SQL).
    'set_consumer_persona':'consumer.set_persona','erase_synthetic_consumer':'consumer.erase_synthetic',
    'set_synthetic_fault':'synthetic_fault.set',  # ADR-045: the Action exists only where the stage manifest was published
    # 0227 operator persona slice 1 (document, rules and settings checked in SQL).
    'publish_operator_persona':'operator_persona.publish','assign_operator_persona':'operator_persona.assign',
    'publish_persona_rules':'operator_persona.rules_publish','set_ai_disclosure':'ai_disclosure.set',
    # 0228: the owner declines or reinstates a consumer's communication preference (a Claim of the consumer).
    'dismiss_contact_preference':'contact_preference.dismiss',
    # 0232: the owner's tenant outreach controls; switching marketing on confirms the consent mode (O5, checked in SQL).
    'set_outreach_controls':'outreach_controls.set',
    # Outreach slice 3: enable or disable a purpose of the current purpose list (checked in SQL).
    'set_outreach_purpose':'outreach_purposes.set',
    # Outreach slice 4: one proactive message for a listed purpose (accepted here, admitted at dispatch).
    'send_outreach':'outreach.send',
    # Outreach slice 6: approve or reject one pending send (four eyes and the window checked in SQL).
    'decide_outreach_approval':'outreach.approve',
    'decide_approval':'approvals.decide','cancel_approval':'approvals.cancel',  # NX-056 A1
    'erase_consumer_on_request':'consumer.erase_on_request',  # NX-056 A5
    'set_approval_solo_mode':'approvals.solo_mode.set',  # NX-056 A7
    # Outreach slice 7: marketing consent granted / withdrawn, or marketing resumed after an unsubscribe (append-only, with evidence).
    'record_marketing_consent':'marketing_consent.record',
    # ADR-036: the next version of a read-only Object Set (filters and sort on open property groups, checked in SQL).
    'publish_object_set':'object_set.publish',
    # NX-039 V4: publish the next semantic release from one evaluated candidate, or roll back to an earlier version (checked in SQL).
    'publish_semantic_release':'semantic_release.publish','rollback_semantic_release':'semantic_release.rollback',
    # NX-039 V6 (§8.5, D39-8): stop or resume evolution for one dimension, with a reason.
    'set_evolution_stop':'semantic_release.stop',
    # Capability gap P2: the next version of a read-only Object View (sections of the type's properties, Links touching it; checked in SQL).
    'publish_object_view':'object_view.publish',
    # NX-041 S2 (D2, D10): create a simulation or shadow world, or delete one as a whole (checked in SQL).
    'create_sim_world':'sim_world.create','delete_sim_world':'sim_world.delete',
    # NX-041 S3 (D8): synthetic or structural data in a simulation world (checked in SQL).
    'generate_sim_world_data':'sim_world.generate',
    'publish_sim_catalog':'sim_world.publish_catalog',
    # NX-041 S5 (D5): advance, pause, resume or set the rate of a simulation world's clock (forward only, checked in SQL).
    'control_sim_clock':'sim_clock.control',
    # NX-042 T1 (D7): publish or retire a consumer twin version (shape and rules checked in SQL).
    'publish_consumer_twin':'consumer_twin.publish','retire_consumer_twin':'consumer_twin.retire',
    # NX-042 T1 (D5): erase a version's free texts (the hashes stay).
    'erase_consumer_twin_text':'consumer_twin.erase_text',
    # NX-042 T5 (D3, D7): calibrate a twin version over 1-3 windows.
    'calibrate_consumer_twin':'consumer_twin.calibrate',
    # NX-043 X1 (D1, D3): strategy versions and preregistered experiments (levers, registration and start checks in SQL).
    'publish_strategy':'strategy.publish','retire_strategy':'strategy.retire','register_experiment':'experiment.register',
    'start_experiment':'experiment.start','stop_experiment':'experiment.stop',
    # NX-043 X3 (D7): the shadow copy switch (off by default).
    'set_shadow_copy':'shadow_copy.set',
    # NX-043 (X3 review 4.3, X6): the owner's read of the shadow and experiment reports.
    'read_experiment_report':'experiment.report',
    # NX-058 slice B: the owner issues a one-time reset code for an operator or reviewer (owners: issue_owner_reset, with approval).
    'issue_workbench_reset':'workbench_member.issue_reset',
    # NX-058 slice A: the owner invites an operator or reviewer (owners: invite_owner, with approval) and revokes an unused invitation.
    'invite_workbench_member':'workbench_member.invite','revoke_workbench_invitation':'workbench_member.revoke_invitation',
    # NX-058 slice C (no approval; operators and reviewers only - owners through the owner-only Actions once NX-056 is merged).
    'change_workbench_member_role':'workbench_member.change_role','suspend_workbench_member':'workbench_member.suspend',
    'resume_workbench_member':'workbench_member.resume','revoke_workbench_member':'workbench_member.revoke',
    # NX-058 slice D2: owner targets (promote: an operator or reviewer to owner), each with another owner's approval (NX-056).
    'promote_workbench_member':'workbench_member.promote_owner','demote_workbench_owner':'workbench_member.demote_owner',
    'suspend_workbench_owner':'workbench_member.suspend_owner','resume_workbench_owner':'workbench_member.resume_owner',
    'revoke_workbench_owner':'workbench_member.revoke_owner',
    # NX-058 slice D3: an owner's reset code and an owner invitation, each with another owner's approval (NX-056).
    'issue_workbench_owner_reset':'workbench_member.issue_owner_reset','invite_workbench_owner':'workbench_member.invite_owner',
    # NX-058 slice E: the staff offboarding erasure of a revoked member, with another owner's approval (NX-056).
    'erase_workbench_member':'workbench_member.erase_member',
    # NX-058 slice F: the owner links an operator's or reviewer's IdP subject (single sign-on) and removes the link.
    'link_workbench_external':'workbench_member.link_external','unlink_workbench_external':'workbench_member.unlink_external',
    # Extraction dead letters (2026-10-26): requeue or dismiss one dead-lettered claim-extraction job (owner only).
    'resolve_extraction_dead_letter':'claim_extraction.dead_letter_resolve',
    # NX-056 budget approval: loosening a budget, with another owner's approval (Budget.set keeps tightening and the renewal).
    'loosen_budget':'goals.budget.loosen',
    # World-model glossary (0374): the owner corrects or clears one identifier's Chinese gloss (owner only).
    'set_world_glossary':'world_glossary.set',
    # S42 option A (0376): the owner settles pending inbound messages no relay will serve (owner only).
    'settle_relay_backlog':'relay.backlog_settle',
    # Stale action claims (2026-10-31): the owner ends a stale active claim whose result is settled (owner only).
    'settle_action_claim':'action_claim.settle',
    # K4b (human_questions): answer, correct or withdraw the answer to a reevaluation Run's question (owner and operator; kind checked in SQL).
    'answer_human_question':'human_question.answer',
    'object_note_add':'object.add_note',  # NX-062 M5c (0443): an unverified note on a visible object (owner, operator; machine clients via prepare/commit)
    # NX-062 M2b (0435): the machine access lifecycle (owner only; SQL also requires an active owner).
    'register_machine_client':'machine_client.register',
    'deactivate_machine_client':'machine_client.deactivate',
    'activate_machine_client':'machine_client.activate',
    'retire_action_definition':'action_definition.retire',
    'reactivate_action_definition':'action_definition.reactivate',
    'issue_machine_key':'machine_key.issue',
    'rotate_machine_key':'machine_key.rotate',
    'revoke_machine_key':'machine_key.revoke',
    # NX-062 M4a (0440): the machine client grants (owner only).
    'grant_machine_capability':'machine_client.grant','revoke_machine_grant':'machine_client.revoke_grant',
    # NX-067 (migration nx067_oidc_gaps): a provider's IdP group mapping (owner only; groups only narrow the manifest role).
    'set_sso_group_mapping':'workbench_member.set_sso_group_mapping'}
# ADR-039 R3 §8.1-8.4: the execution-time fields of a capability (control.nexloop_approval_capability_settings, 0348; tests compare the two).
# The claim's request digest leaves them out, so a retry of the same request id with a newly drawn HMAC replays the claim (option a).
EXECUTION_FIELDS={'workbench_member.issue_owner_reset':('code_hmac','issuer_source_hmac'),
                  'workbench_member.invite_owner':('token_hmac','issuer_source_hmac')}
_ID=re.compile(r'[a-z0-9][a-z0-9._-]{0,127}')
ACTION_DEFINITION_RESOURCE = re.compile(r'eios:action:[A-Za-z][A-Za-z0-9_.-]{0,159}:[1-9][0-9]{0,8}')
_MACHINE_CLIENT=re.compile(r'[a-z][a-z0-9-]{2,62}')
_MACHINE_SCOPE=re.compile(r'[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+')
_UUID=re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
_KR=re.compile(r'[a-z0-9][a-z0-9._-]{0,63}')
_REF=re.compile(r'[A-Za-z0-9][A-Za-z0-9._:/@-]{0,254}')
_DECIMAL=re.compile(r'-?\d{1,18}(\.\d{1,12})?')

# Stable reasons the dispatch/budget checks report. A stale control is not a
# failure to retry blindly: the queued work must be re-evaluated.
REASONS={'NXC01':'control_paused','NXC02':'control_revision_stale','NXC03':'goal_version_stale',
    'NXC04':'object_revision_stale','NXC05':'contact_restricted','NXB01':'budget_exhausted','NXB02':'budget_consumption_conflict',
    'NXB03':'budget_unconfigured','NXM01':'observation_conflict',
    'NXR01':'restore_unverified',  # NX-035 (0147): restored database not yet opened for this tenant/world
    'NXC07':'real_dispatch_closed'}  # 0153: a layer of the real dispatch switch is closed for this external effect


def goal_version_ref(goal_id,version):
    """Contract `goal_version_ref` (run-command/action-intent/context-manifest)."""
    if not _ID.fullmatch(str(goal_id)) or type(version) is not int or version<1:raise ValueError('goal id/version required')
    return f'goal:{goal_id}@{version}'


def parse_goal_version_ref(ref):
    match=re.fullmatch(r'goal:([a-z0-9][a-z0-9._-]{0,127})@([1-9][0-9]{0,8})',ref) if type(ref) is str else None
    if match is None:raise ValueError('goal version reference required')
    return match.group(1),int(match.group(2))


def _nx022_goal(ref):
    try:return parse_goal_version_ref(ref)
    except ValueError:return None  # not an NX-022 managed goal reference


class ControlDenied(Exception):
    def __init__(self,reason,detail=None):
        super().__init__(reason)
        # detail: the SQL refusal's fixed message text (no data), e.g. which one-reply rule refused (0152).
        self.reason,self.detail=reason,detail


def _utc(value):
    if type(value) is not datetime or value.tzinfo is None or value.utcoffset()!=timedelta(0):
        raise ValueError('aware UTC datetime required')
    return value.astimezone(UTC).isoformat()


def _decimal(value):
    if type(value) is int:value=str(value)
    if type(value) is Decimal:value=format(value,'f')
    if type(value) is not str or not _DECIMAL.fullmatch(value):
        raise ValueError('decimal amount as string/Decimal/int required; binary floats are rejected')
    try:Decimal(value)
    except InvalidOperation:raise ValueError('invalid decimal') from None
    return value


def _key_results(items):
    if type(items) not in (list,tuple) or not 1<=len(items)<=16:raise ValueError('1..16 key results required')
    out=[];seen=set()
    for kr in items:
        if type(kr) is not dict or set(kr)!={'kr_key','metric_id','metric_version','target','direction','window_start','window_end'}:
            raise ValueError('complete key result required')
        if not _KR.fullmatch(str(kr['kr_key'])) or kr['kr_key'] in seen:raise ValueError('unique key result key required')
        if not _ID.fullmatch(str(kr['metric_id'])) or type(kr['metric_version']) is not int or kr['metric_version']<1:
            raise ValueError('approved metric reference required')
        if kr['direction'] not in ('at_least','at_most'):raise ValueError('direction must be at_least or at_most')
        seen.add(kr['kr_key'])
        out.append({'kr_key':kr['kr_key'],'metric_id':kr['metric_id'],'metric_version':kr['metric_version'],'target':_decimal(kr['target']),
            'direction':kr['direction'],'window_start':_utc(kr['window_start']),'window_end':_utc(kr['window_end'])})
    return out


def goal_payload(*,request_id,operation,goal_id,goal_kind,expected_current_version,objective,period_start,period_end,
                 priority,key_results,change_summary,parent=None,budget=None,constraints=(),role_ref=None):
    if operation not in ('publish_goal','propose_agent_goal'):raise ValueError('goal operation required')
    if not _ID.fullmatch(str(goal_id)):raise ValueError('invalid goal id')
    if type(expected_current_version) is not int or expected_current_version<0:raise ValueError('expected version required')
    if type(priority) is not int or not 1<=priority<=5:raise ValueError('priority 1..5 required')
    if type(objective) is not str or not 1<=len(objective)<=4000 or type(change_summary) is not str or not 1<=len(change_summary)<=2000:
        raise ValueError('objective and change summary required')
    if parent is not None and (type(parent) is not dict or set(parent)!={'goal_id','version'} or type(parent['version']) is not int):
        raise ValueError('parent must name goal_id and version')
    budget={} if budget is None else budget
    if type(budget) is not dict or any(type(k) is not str for k in budget):raise ValueError('budget object required')
    budget={k:_decimal(v) for k,v in budget.items()}
    if any(type(c) is not str or not 1<=len(c)<=500 for c in constraints) or len(constraints)>32:raise ValueError('constraints must be short strings')
    if role_ref is not None and not _REF.fullmatch(role_ref):raise ValueError('invalid role reference')
    payload={'request_id':request_id,'operation':operation,'goal_id':goal_id,'goal_kind':goal_kind,
        'expected_current_version':expected_current_version,'parent':parent,'objective':objective,
        'period_start':_utc(period_start),'period_end':_utc(period_end),'priority':priority,'budget':budget,
        'constraints':list(constraints),'change_summary':change_summary,'key_results':_key_results(key_results)}
    if operation=='propose_agent_goal':payload['role_ref']=role_ref
    return payload


class GoalGovernedActions:
    """Submits goal/metric/control/budget changes as governed published Actions."""

    def __init__(self,pool,session,signer):self.pool,self.session,self.signer=pool,session,signer

    def approve_metric(self,*,action_name,action_version,request_id,metric_id,version,name,aggregation,unit,
                       maturity_seconds,refund_rule,cohort_rule,currency=None):
        if not _ID.fullmatch(str(metric_id)) or type(version) is not int or version<1:raise ValueError('metric id/version required')
        if aggregation not in ('count','sum','ratio_of_sums') or refund_rule not in ('net_of_refunds','gross','not_applicable'):
            raise ValueError('aggregation/refund rule must be registered values')
        if type(maturity_seconds) is not int or not 0<=maturity_seconds<=31622400:raise ValueError('maturity window required')
        if currency is not None and not re.fullmatch('[A-Z]{3}',currency):raise ValueError('ISO currency required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'approve_metric','metric_id':metric_id,
            'version':version,'name':name,'aggregation':aggregation,'unit':unit,'currency':currency,
            'maturity_seconds':maturity_seconds,'refund_rule':refund_rule,'cohort_rule':cohort_rule})

    def publish_goal(self,*,action_name,action_version,**fields):
        return self._submit(action_name,action_version,goal_payload(operation='publish_goal',**fields))

    def propose_agent_goal(self,*,action_name,action_version,**fields):
        return self._submit(action_name,action_version,goal_payload(operation='propose_agent_goal',goal_kind='agent',**fields))

    def set_control(self,*,action_name,action_version,request_id,scope_kind,scope_ref,paused,reason):
        if scope_kind not in ('tenant','role','consumer','strategy','action_type') or type(paused) is not bool:
            raise ValueError('control scope and boolean state required')
        if (scope_kind=='tenant')!=(scope_ref=='*') or (scope_ref!='*' and not _REF.fullmatch(str(scope_ref))):
            raise ValueError('invalid control scope reference')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_control','scope_kind':scope_kind,
            'scope_ref':scope_ref,'paused':paused,'reason':reason})

    def set_budget(self,*,action_name,action_version,request_id,budget_kind,unit,limit_amount,period_start,period_end):
        if budget_kind not in ('model','incentive','evolution'):raise ValueError('budget kind required')  # evolution: NX-038 D15
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_budget','budget_kind':budget_kind,
            'unit':unit,'limit_amount':_decimal(limit_amount),'period_start':_utc(period_start),'period_end':_utc(period_end)})

    def loosen_budget(self,*,action_name,action_version,request_id,budget_kind,unit,limit_amount,period_start,period_end,
                      from_unit,from_limit_amount,from_period_start,from_period_end,expected_revision):
        """NX-056 budget approval: the set_budget fields plus the current row the requester saw (every from_* None and expected_revision 0
        for a new budget); SQL refuses a body that does not name the current row (budget_changed), when it opens and when it runs."""
        if budget_kind not in ('model','incentive','evolution'):raise ValueError('budget kind required')
        if type(expected_revision) is not int or expected_revision<0:raise ValueError('expected revision required')
        if from_unit is not None and type(from_unit) is not str:raise ValueError('unit text required')
        # Each as read, None where there is no current budget; SQL refuses a partial or stale view (budget: invalid / budget_changed).
        current={'from_unit':from_unit,'from_limit_amount':None if from_limit_amount is None else _decimal(from_limit_amount),
                 'from_period_start':None if from_period_start is None else _utc(from_period_start),
                 'from_period_end':None if from_period_end is None else _utc(from_period_end)}
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'loosen_budget','budget_kind':budget_kind,
            'unit':unit,'limit_amount':_decimal(limit_amount),'period_start':_utc(period_start),'period_end':_utc(period_end),
            **current,'expected_revision':expected_revision})

    def release_contact_restriction(self,*,action_name,action_version,request_id,consumer_id,reason):
        # ADR-023 §2.4: only a human owner's governed Action releases a contact restriction (SQL enforces human).
        if not re.fullmatch(r'[a-f0-9]{64}',str(consumer_id)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('consumer id and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'release_contact_restriction',
            'consumer_id':consumer_id,'reason':reason})

    def _commitment(self,action_name,action_version,request_id,operation,commitment_id,reason,**extra):
        if not re.fullmatch(r'[0-9a-f]{64}',str(commitment_id)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('commitment id and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':operation,'commitment_id':commitment_id,'reason':reason,**extra})

    # NX-026 (D4, D8): commitment cancel / extend / attest / condition met / communication marking are human Actions only.
    def cancel_commitment(self,*,action_name,action_version,request_id,commitment_id,reason):
        return self._commitment(action_name,action_version,request_id,'cancel_commitment',commitment_id,reason)

    def extend_commitment(self,*,action_name,action_version,request_id,commitment_id,due_at,reason):
        return self._commitment(action_name,action_version,request_id,'extend_commitment',commitment_id,reason,due_at=_utc(due_at))

    def attest_commitment(self,*,action_name,action_version,request_id,commitment_id,occurred_at,reason):
        return self._commitment(action_name,action_version,request_id,'attest_commitment',commitment_id,reason,occurred_at=_utc(occurred_at))

    def commitment_condition_met(self,*,action_name,action_version,request_id,commitment_id,reason):
        return self._commitment(action_name,action_version,request_id,'commitment_condition_met',commitment_id,reason)

    def mark_commitment_communication(self,*,action_name,action_version,request_id,commitment_id,reason):
        return self._commitment(action_name,action_version,request_id,'mark_commitment_communication',commitment_id,reason)

    # NX-028 slice 2: a human asks for one plan reevaluation now, or for the result of an unknown effect (D7: the executor queries).
    def request_plan_reevaluation(self,*,action_name,action_version,request_id,plan_id,reason):
        if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(plan_id)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('plan id and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'request_plan_reevaluation','plan_id':str(plan_id),'reason':reason})

    def request_effect_query(self,*,action_name,action_version,request_id,intent_id,reason):
        if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(intent_id)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('intent id and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'request_effect_query','intent_id':str(intent_id),'reason':reason})

    # NX-028 slice 3 (D3): a person takes over a conversation or a consumer; hand-back ends it (D5).
    def take_over_conversation(self,*,action_name,action_version,request_id,scope_kind,scope_ref,reason,duration_seconds=None):
        if scope_kind not in ('conversation','consumer') or not re.fullmatch(r'[a-f0-9]{64}',str(scope_ref)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('takeover scope and reason required')
        payload={'request_id':request_id,'operation':'take_over_conversation','scope_kind':scope_kind,'scope_ref':scope_ref,'reason':reason}
        if duration_seconds is not None:
            if type(duration_seconds) is not int or duration_seconds<60:raise ValueError('duration_seconds')
            payload['duration_seconds']=duration_seconds
        return self._submit(action_name,action_version,payload)

    def hand_back_conversation(self,*,action_name,action_version,request_id,takeover_id,reason):
        if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(takeover_id)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('takeover id and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'hand_back_conversation','takeover_id':str(takeover_id),'reason':reason})

    # NX-030 (0150): owner-only alert silence; alerts are still evaluated and recorded, only marked as silenced.
    def silence_alert(self,*,action_name,action_version,request_id,rule_id,selector,until,reason):
        if (not re.fullmatch(r'[a-z][a-z0-9_]{0,63}',str(rule_id)) or (selector is not None and not re.fullmatch(r'[A-Za-z0-9_.:-]{1,64}',str(selector)))
                or type(reason) is not str or not 1<=len(reason)<=500):
            raise ValueError('rule, selector and reason required')
        until=until.isoformat() if hasattr(until,'isoformat') else str(until)
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'silence_alert','rule_id':rule_id,'selector':selector,
            'until':until,'reason':reason})

    # NX-035 (0147): owner only; opens real dispatch for this tenant/world once the restored database is verified_readonly.
    def open_restore_scope(self,*,action_name,action_version,request_id,restore_ref):
        if not re.fullmatch(r'[A-Za-z0-9._:-]{1,64}',str(restore_ref)):raise ValueError('restore reference required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'open_restore_scope','restore_ref':restore_ref})

    # 0153: owner only. scope 'tenant' (with the tenant's data mode; only 'real' can be open) or 'action_type' (one resource id).
    def set_real_dispatch(self,*,action_name,action_version,request_id,scope_kind,enabled,reason,action_type=None,data_mode=None):
        if scope_kind not in ('tenant','action_type') or type(enabled) is not bool or type(reason) is not str or not 1<=len(reason)<=2000:
            raise ValueError('scope, state and reason required')
        body={'request_id':request_id,'operation':'set_real_dispatch','scope_kind':scope_kind,'enabled':enabled,'reason':reason}
        # The handler (SQL) decides which of them the scope needs (tenant: data_mode; action_type: action_type) and refuses the rest.
        if data_mode is not None:body['data_mode']=data_mode
        if action_type is not None:body['action_type']=action_type
        return self._submit(action_name,action_version,body)

    # NX-053 (0154): owner only; exactly one of key_digest / erasure_request_id; the handler (SQL) validates and decides.
    def revoke_contact_key(self,*,action_name,action_version,request_id,reason,key_digest=None,erasure_request_id=None):
        if type(reason) is not str or not 1<=len(reason)<=500:raise ValueError('reason required')
        body={'request_id':request_id,'operation':'revoke_contact_key','reason':reason}
        if key_digest is not None:body['key_digest']=key_digest
        if erasure_request_id is not None:body['erasure_request_id']=erasure_request_id
        return self._submit(action_name,action_version,body)

    # 0210 (owner 2026-10-18): owner only; the handler (SQL) checks the not_found evidence, the wait and the reply follow-up.
    def confirm_effect_not_delivered(self,*,action_name,action_version,request_id,intent_id,confirmation_ref,reason,provider_retention_checked,reply_followup='owner_follow_up'):
        if (not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(intent_id)) or type(reason) is not str or not 1<=len(reason)<=500
                or type(confirmation_ref) is not str or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,127}',confirmation_ref)
                or type(provider_retention_checked) is not bool or reply_followup not in ('owner_follow_up','fallback_reply')):
            raise ValueError('intent, confirmation reference, reason, retention confirmation and reply follow-up required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'confirm_effect_not_delivered','intent_id':str(intent_id),
            'confirmation_ref':confirmation_ref,'reason':reason,'provider_retention_checked':provider_retention_checked,'reply_followup':reply_followup})

    # NX-057 R1 (remediation_intents): owner only; the handler (SQL) checks the remediation is still open.
    def resolve_remediation(self,*,action_name,action_version,request_id,remediation_id,outcome,reason):
        if (not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(remediation_id)) or outcome not in ('handled','cancelled','wake')
                or type(reason) is not str or not 1<=len(reason)<=500):
            raise ValueError('remediation, outcome and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'resolve_remediation','remediation_id':str(remediation_id),
            'outcome':outcome,'reason':reason})

    # NX-057 R1 (remediation_intents): owner only; pausing takes effect at once, every change is a new revision.
    def switch_remediation(self,*,action_name,action_version,request_id,paused,reason):
        if type(paused) is not bool or type(reason) is not str or not 1<=len(reason)<=500:raise ValueError('paused and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'switch_remediation','paused':paused,'reason':reason})

    # NX-057 R2 (remediation_wake): owner only; the handler ends the rule's active breaker hold.
    def release_remediation_rule(self,*,action_name,action_version,request_id,rule_id,reason):
        if type(rule_id) is not str or not re.fullmatch(r'[a-z][a-z0-9_]{0,63}',rule_id) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('rule and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'release_remediation_rule','rule_id':rule_id,'reason':reason})

    # Extraction dead letters (0355): owner only; requeue puts the job's feed rows back as pending, dismiss records the reason only.
    def resolve_extraction_dead_letter(self,*,action_name,action_version,request_id,task_id,disposition,reason):
        if (type(task_id) is not str or not 1<=len(task_id)<=200 or disposition not in ('requeue','dismiss')
                or type(reason) is not str or not 1<=len(reason.strip())<=500):
            raise ValueError('task, disposition and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'resolve_extraction_dead_letter','task_id':task_id,
                                                        'disposition':disposition,'reason':reason})

    # World-model glossary (0374): owner only; '' clears by hand (English only); tenant and world are the session's, never the body's.
    def set_world_glossary(self,*,action_name,action_version,request_id,kind,identifier,gloss):
        from nexloop_eios.world_glossary import valid_gloss
        if (kind not in ('section','object_type','property','relation','event_type','function','action') or type(identifier) is not str
                or not 1<=len(identifier)<=200 or not valid_gloss(gloss)):
            raise ValueError('kind, identifier and gloss required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_world_glossary','kind':kind,
                                                        'identifier':identifier,'gloss':gloss})

    # S42 option A (0376): owner only; SQL settles only messages whose Consumer is erased or has no serviceable relay enrollment.
    def settle_relay_backlog(self,*,action_name,action_version,request_id,message_ids,reason):
        if (type(message_ids) is not list or not 1<=len(message_ids)<=50 or len(set(message_ids))!=len(message_ids)
                or any(type(m) is not str or not re.fullmatch(r'[a-f0-9]{64}',m) for m in message_ids)
                or type(reason) is not str or not 1<=len(reason.strip())<=500):
            raise ValueError('message ids and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'settle_relay_backlog','message_ids':message_ids,'reason':reason})

    # Stale action claims (2026-10-31): owner only; SQL ends the claim only when its result is settled (uncommitted or confirmed not delivered).
    def settle_action_claim(self,*,action_name,action_version,request_id,claim_action,intent_id,category,reason):
        if (type(claim_action) is not str or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.]{0,159}',claim_action)
                or type(intent_id) is not str or not 1<=len(intent_id)<=200 or category not in ('uncommitted','confirmed_not_delivered')
                or type(reason) is not str or not 1<=len(reason.strip())<=500):
            raise ValueError('claim action, intent, category and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'settle_action_claim','action_name':claim_action,
                                                        'intent_id':intent_id,'category':category,'reason':reason})

    # K4b (human_questions): the handler (SQL) decides from the question's kind and the member's current role who may answer, never from
    # the Run's audience; an option when the question offered options, else a short text; withdraw carries neither.
    def answer_human_question(self,*,action_name,action_version,request_id,question_id,answer_kind,option_index=None,text=None):
        if (not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(question_id)) or answer_kind not in ('answer','withdraw')
                or not (option_index is None or (type(option_index) is int and 0<=option_index<=3))
                or not (text is None or (type(text) is str and 1<=len(text)<=500))
                or (answer_kind=='withdraw' and (option_index is not None or text is not None))
                or (answer_kind=='answer' and (option_index is None)==(text is None))):
            raise ValueError('question, answer kind and exactly one of option index or text required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'answer_human_question','question_id':str(question_id),
                                                        'answer_kind':answer_kind,'option_index':option_index,'text':text})

    # NX-062 M2b (0435): the machine access lifecycle, owner only. The key never comes here: issue and rotate receive its prefix, HMAC
    # digest and pepper version, drawn by the workbench entry (nexloop_eios.machine_keys); SQL checks everything again.
    # NX-062 M5c (0443): owner or operator; the handler checks the role now, the object's visibility and cleans the text.
    def object_note_add(self,*,action_name,action_version,request_id,type_name,object_id,text):
        if type_name not in ('Commitment','CommercialRecord') or not re.fullmatch(r'[a-f0-9]{64}',str(object_id)) or type(text) is not str or not 1<=len(text)<=2000:
            raise ValueError('object and text required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'object_note_add','type_name':type_name,'object_id':object_id,'text':text})

    def register_machine_client(self,*,action_name,action_version,request_id,client_id,display_name,purpose):
        if (type(client_id) is not str or not _MACHINE_CLIENT.fullmatch(client_id) or type(display_name) is not str or not 1<=len(display_name.strip())<=120
                or type(purpose) is not str or not 1<=len(purpose.strip())<=400):
            raise ValueError('client id, display name and purpose required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'register_machine_client','client_id':client_id,
                                                        'display_name':display_name,'purpose':purpose})

    def _machine_client_status(self,operation,action_name,action_version,request_id,client_id,reason):
        if type(client_id) is not str or not _MACHINE_CLIENT.fullmatch(client_id) or type(reason) is not str or not 1<=len(reason.strip())<=500:
            raise ValueError('client id and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':operation,'client_id':client_id,'reason':reason})

    def deactivate_machine_client(self,*,action_name,action_version,request_id,client_id,reason):
        return self._machine_client_status('deactivate_machine_client',action_name,action_version,request_id,client_id,reason)

    def activate_machine_client(self,*,action_name,action_version,request_id,client_id,reason):
        return self._machine_client_status('activate_machine_client',action_name,action_version,request_id,client_id,reason)

    def _action_definition_status(self, operation, action_name, action_version, request_id, resource_id):
        if not isinstance(resource_id, str) or not ACTION_DEFINITION_RESOURCE.fullmatch(resource_id):
            raise ValueError('exact Action resource required')
        payload = {'request_id': request_id, 'operation': operation, 'resource_id': resource_id}
        # Reservation and execution share one write transaction. Authority reads
        # still check out their own repeatable-read, read-only transactions.
        with self.pool.connection() as connection, connection.transaction():
            return self._submit(action_name, action_version, payload, write_connection=connection)

    def retire_action_definition(self, *, action_name, action_version, request_id, resource_id):
        return self._action_definition_status('retire_action_definition', action_name, action_version, request_id, resource_id)

    def reactivate_action_definition(self, *, action_name, action_version, request_id, resource_id):
        return self._action_definition_status('reactivate_action_definition', action_name, action_version, request_id, resource_id)

    @staticmethod
    def _machine_key_fields(scope,expires_in_days,prefix_id,digest,pepper_version):
        if (type(scope) is not list or not 1<=len(scope)<=64 or len(set(scope))!=len(scope) or not all(type(s) is str and _MACHINE_SCOPE.fullmatch(s) for s in scope)
                or type(expires_in_days) is not int or not 1<=expires_in_days<=90 or type(prefix_id) is not str or not re.fullmatch(r'[a-z2-7]{12}',prefix_id)
                or type(digest) is not str or not re.fullmatch(r'[0-9a-f]{64}',digest) or type(pepper_version) is not int or not 1<=pepper_version<=999999999):
            raise ValueError('scope, 1-90 days and the drawn key fields required')
        return {'scope':scope,'expires_in_days':expires_in_days,'prefix_id':prefix_id,'digest':digest,'pepper_version':pepper_version}

    def issue_machine_key(self,*,action_name,action_version,request_id,client_id,world,scope,expires_in_days,prefix_id,digest,pepper_version):
        if type(client_id) is not str or not _MACHINE_CLIENT.fullmatch(client_id) or world not in ('real','test'):
            raise ValueError('client id and world real or test required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'issue_machine_key','client_id':client_id,'world':world,
                                                        **self._machine_key_fields(scope,expires_in_days,prefix_id,digest,pepper_version)})

    def rotate_machine_key(self,*,action_name,action_version,request_id,previous_key_id,overlap_days,scope,expires_in_days,prefix_id,digest,pepper_version):
        if type(previous_key_id) is not str or not _UUID.fullmatch(previous_key_id) or type(overlap_days) is not int or not 0<=overlap_days<=7:
            raise ValueError('previous key id and 0-7 overlap days required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'rotate_machine_key','previous_key_id':previous_key_id,
                                                        'overlap_days':overlap_days,**self._machine_key_fields(scope,expires_in_days,prefix_id,digest,pepper_version)})

    # NX-062 M4a (0440, ADR-041 A1): the one authority of machine authorization; SQL checks the capability and the types again.
    def grant_machine_capability(self,*,action_name,action_version,request_id,client_id,capability,object_types):
        if (type(client_id) is not str or not _MACHINE_CLIENT.fullmatch(client_id) or type(capability) is not str or not _MACHINE_SCOPE.fullmatch(capability)
                or type(object_types) is not list or not 1<=len(object_types)<=32 or len(set(object_types))!=len(object_types)
                or not all(type(t) is str and re.fullmatch(r'[A-Z][A-Za-z0-9_]{0,63}',t) for t in object_types)):
            raise ValueError('client id, capability and 1-32 object types required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'grant_machine_capability','client_id':client_id,
                                                        'capability':capability,'object_types':object_types})

    def revoke_machine_grant(self,*,action_name,action_version,request_id,client_id,capability,reason):
        if (type(client_id) is not str or not _MACHINE_CLIENT.fullmatch(client_id) or type(capability) is not str or not _MACHINE_SCOPE.fullmatch(capability)
                or type(reason) is not str or not 1<=len(reason.strip())<=500):
            raise ValueError('client id, capability and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'revoke_machine_grant','client_id':client_id,
                                                        'capability':capability,'reason':reason})

    def revoke_machine_key(self,*,action_name,action_version,request_id,key_id,reason):
        if type(key_id) is not str or not _UUID.fullmatch(key_id) or type(reason) is not str or not 1<=len(reason.strip())<=500:
            raise ValueError('key id and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'revoke_machine_key','key_id':key_id,'reason':reason})

    # 0220 (ADR-034 first step): owner only; the handler (SQL) checks the Consumer and records the revision and event.
    def set_consumer_persona(self,*,action_name,action_version,request_id,consumer_id,persona,reason):
        if not re.fullmatch(r'[a-f0-9]{64}',str(consumer_id)) or persona not in ('real','simulated_agent','synthetic') or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('consumer, persona and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_consumer_persona','consumer_id':consumer_id,'persona':persona,'reason':reason})

    # ADR-045 (owner 2026-11-07, stage only): open or close the test-Consumer model fault switch; SQL checks every Consumer's persona.
    def set_synthetic_fault(self,*,action_name,action_version,request_id,state,consumer_ids,remaining,duration_seconds,reason):
        if state not in ('open','closed') or type(consumer_ids) is not list or any(not re.fullmatch(r'[a-f0-9]{64}',str(c)) for c in consumer_ids) \
                or type(remaining) is not int or type(duration_seconds) is not int or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('state, consumer_ids, remaining, duration_seconds and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_synthetic_fault','state':state,'consumer_ids':consumer_ids,
                                                        'remaining':remaining,'duration_seconds':duration_seconds,'reason':reason})

    # 0220: owner only; SQL refuses a Consumer whose persona is real, then runs the NX-029 erasure.
    def erase_synthetic_consumer(self,*,action_name,action_version,request_id,consumer_id,reason):
        if not re.fullmatch(r'[a-f0-9]{64}',str(consumer_id)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('consumer and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'erase_synthetic_consumer','consumer_id':consumer_id,'reason':reason})

    # 0227 operator persona slice 1: owner only; SQL validates the document, rules and settings and keeps versions immutable.
    def publish_operator_persona(self,*,action_name,action_version,request_id,persona_id,version,status,reason,document=None):
        if not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}',str(persona_id)) or type(version) is not int or status not in ('published','retired') \
                or (status=='published')!=(type(document) is dict) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('persona, version, status, document (published only) and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'publish_operator_persona','persona_id':persona_id,'version':version,
            'status':status,'reason':reason,**({'document':document} if document is not None else {})})

    def assign_operator_persona(self,*,action_name,action_version,request_id,consumer_id,persona_id,reason):
        if not re.fullmatch(r'[a-f0-9]{64}',str(consumer_id)) or (persona_id is not None and not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}',str(persona_id))) \
                or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('consumer, persona (or null) and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'assign_operator_persona','consumer_id':consumer_id,'persona_id':persona_id,'reason':reason})

    def publish_persona_rules(self,*,action_name,action_version,request_id,version,default_persona_id,rules,reason):
        if type(version) is not int or type(rules) is not list or (default_persona_id is not None and not re.fullmatch(r'[a-z][a-z0-9_-]{0,63}',str(default_persona_id))) \
                or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('version, default persona (or null), rules and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'publish_persona_rules','version':version,
            'default_persona_id':default_persona_id,'rules':rules,'reason':reason})

    def set_ai_disclosure(self,*,action_name,action_version,request_id,mode,when_asked,block_human_claims,content_label,reason):
        if mode not in ('none','first_contact','always') or when_asked not in ('deflect','handoff') or type(block_human_claims) is not bool \
                or type(content_label) is not bool or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('mode, when_asked, block_human_claims, content_label and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_ai_disclosure','mode':mode,'when_asked':when_asked,
            'block_human_claims':block_human_claims,'content_label':content_label,'reason':reason})

    # 0228: owner only; SQL accepts only a preference Claim the consumer stated.
    def dismiss_contact_preference(self,*,action_name,action_version,request_id,claim_id,dismissed,reason):
        if not re.fullmatch(r'[0-9a-f]{64}',str(claim_id)) or type(dismissed) is not bool or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('claim, dismissed and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'dismiss_contact_preference','claim_id':claim_id,'dismissed':dismissed,'reason':reason})

    # 0232: owner only; SQL validates the settings and requires the consent mode confirmation when marketing is switched on.
    def set_outreach_controls(self,*,action_name,action_version,request_id,settings,reason,confirm_consent_mode=None):
        if type(settings) is not dict or confirm_consent_mode not in (None,'opt_out','opt_in') or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('settings, reason and an optional consent mode confirmation required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_outreach_controls','settings':settings,'reason':reason,
            **({'confirm_consent_mode':confirm_consent_mode} if confirm_consent_mode else {})})

    # Outreach slice 3: owner only; only a purpose of the current list (SQL refuses an unknown one).
    def set_outreach_purpose(self,*,action_name,action_version,request_id,purpose_id,enabled,reason):
        if not re.fullmatch(r'[a-z][a-z0-9_.]{0,63}',str(purpose_id)) or type(enabled) is not bool or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('purpose, enabled and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_outreach_purpose','purpose_id':purpose_id,'enabled':enabled,'reason':reason})

    # Outreach slice 4: owner only; accepted is not sent (the executor admits it at dispatch, every gate rechecked there).
    def send_outreach(self,*,action_name,action_version,request_id,consumer_id,purpose,origin_ref,body,channel='native.webchat',conversation_id=None):
        if (not re.fullmatch(r'[a-f0-9]{64}',str(consumer_id)) or not re.fullmatch(r'[a-z][a-z0-9_.]{0,63}',str(purpose))
            or not re.fullmatch(r'(commitment|intent|plan|owner):[A-Za-z0-9._:-]{1,190}',str(origin_ref)) or type(body) is not str or not 1<=len(body)<=2000
            or channel!='native.webchat' or not (conversation_id is None or re.fullmatch(r'[a-f0-9]{64}',str(conversation_id)))):
            raise ValueError('consumer, purpose, origin, body and the native WebChat channel required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'send_outreach','consumer_id':consumer_id,'purpose':purpose,
            'origin_ref':origin_ref,'body':body,'channel':channel,**({'conversation_id':conversation_id} if conversation_id else {})})

    # Outreach slice 6: approve or reject one send waiting for approval; approved is only accepted (every gate rechecked at dispatch).
    def decide_outreach_approval(self,*,action_name,action_version,request_id,intent_id,decision,reason):
        if not re.fullmatch(r'outreach:[0-9a-f]{64}',str(intent_id)) or decision not in ('approve','reject') or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('intent, decision and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'decide_outreach_approval','intent_id':intent_id,'decision':decision,'reason':reason})

    # NX-056 A1: decide one waiting unified Approval (approver checks in SQL) or withdraw one's own; nothing executes here.
    def decide_approval(self,*,action_name,action_version,request_id,approval_id,decision,reason):
        if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(approval_id)) or decision not in ('approve','reject') \
                or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('approval, decision and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'decide_approval','approval_id':approval_id,'decision':decision,'reason':reason})

    def set_approval_solo_mode(self,*,action_name,action_version,request_id,enabled,reason):
        # NX-056 A7: the owner's single-person mode switch (SQL: current workbench role owner; append-only events).
        if type(enabled) is not bool or type(reason) is not str or not 1<=len(reason.strip())<=500:
            raise ValueError('state and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_approval_solo_mode','enabled':enabled,'reason':reason})

    def cancel_approval(self,*,action_name,action_version,request_id,approval_id,reason):
        if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(approval_id)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('approval and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'cancel_approval','approval_id':approval_id,'reason':reason})

    # Outreach slice 7: owner only; evidence is the consumer's own inbound message or an offline reference (checked in SQL).
    def record_marketing_consent(self,*,action_name,action_version,request_id,consumer_id,kind,source,reason,message_id=None,evidence_ref=None):
        if (not re.fullmatch(r'[a-f0-9]{64}',str(consumer_id)) or kind not in ('consent_granted','consent_withdrawn','marketing_resumed')
            or source not in ('consumer_message','offline') or (source=='consumer_message')!=(message_id is not None) or (source=='offline')!=(evidence_ref is not None)
            or type(reason) is not str or not 1<=len(reason)<=500):
            raise ValueError('consumer, kind, source with its evidence and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'record_marketing_consent','consumer_id':consumer_id,'kind':kind,
            'source':source,'reason':reason,**({'message_id':message_id} if message_id is not None else {}),**({'evidence_ref':evidence_ref} if evidence_ref is not None else {})})

    # ADR-036: owner only; SQL checks the type, the properties, the operators and that filter and sort properties are not restricted.
    # Capability gap P2: owner only; SQL checks the type, every property (each in one section), the title property and each Link.
    def publish_object_view(self,*,action_name,action_version,request_id,stable_name,object_type,sections,reason,relations=(),title_property=None):
        if (not re.fullmatch(r'[a-z][a-z0-9_]{0,31}(\.[a-z][a-z0-9_]{0,31}){0,3}',str(stable_name)) or not re.fullmatch(r'[A-Z][A-Za-z0-9_]{0,63}',str(object_type))
                or type(sections) not in (list,tuple) or type(relations) not in (list,tuple) or type(reason) is not str or not 1<=len(reason)<=500
                or not (title_property is None or type(title_property) is str)):
            raise ValueError('name, object type, sections and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'publish_object_view','stable_name':stable_name,'object_type':object_type,
            'sections':[dict(s) for s in sections],'relations':list(relations),**({'title_property':title_property} if title_property else {}),'reason':reason})

    def publish_object_set(self,*,action_name,action_version,request_id,stable_name,object_type,filters,projection,reason,sort=()):
        if (not re.fullmatch(r'[a-z][a-z0-9_]{0,31}(\.[a-z][a-z0-9_]{0,31}){0,3}',str(stable_name)) or not re.fullmatch(r'[A-Z][A-Za-z0-9_]{0,63}',str(object_type))
                or type(filters) not in (list,tuple) or type(projection) not in (list,tuple) or type(sort) not in (list,tuple)
                or type(reason) is not str or not 1<=len(reason)<=500):
            raise ValueError('name, object type, filters, projection and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'publish_object_set','stable_name':stable_name,'object_type':object_type,
            'filters':[dict(f) for f in filters],'sort':[dict(s) for s in sort],'projection':list(projection),'reason':reason})

    # NX-039 V4 (D39-7/8/14): owner only; the change class comes from the evaluator's report, never from here.
    def publish_semantic_release(self,*,action_name,action_version,request_id,candidate_id,items,reason):
        if (not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(candidate_id)) or type(items) not in (list,tuple)
                or not 1<=len(items)<=20 or type(reason) is not str or not 1<=len(reason)<=500):
            raise ValueError('candidate, items and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'publish_semantic_release','candidate_id':candidate_id,
            'items':[dict(i) for i in items],'reason':reason})

    # NX-039 V4 (D39-9/10): owner only; a new, higher version with the target's items; Claims are reported, never changed.
    def rollback_semantic_release(self,*,action_name,action_version,request_id,target_version,reason):
        if not re.fullmatch(r'[0-9]{1,4}\.[0-9]{1,4}\.[0-9]{1,6}',str(target_version)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('target version and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'rollback_semantic_release','target_version':target_version,'reason':reason})

    # NX-039 V6 (§8.5, D39-8): owner only; opening an evaluation and publishing refuse a stopped dimension.
    # NX-041 S2 (D2, D10): owner only; the world id is derived from the request, so a retry gives the same world.
    # Limits (owner 2026-10-21): expiry at most 30 days (default 30); the database refuses a 21st active world of the tenant.
    def create_sim_world(self,*,action_name,action_version,request_id,kind,purpose,expires_in_days=30):
        if kind not in ('simulation','shadow') or type(purpose) is not str or not 1<=len(purpose.strip())<=500 or type(expires_in_days) is not int or not 1<=expires_in_days<=30:
            raise ValueError('kind, purpose and expiry required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'create_sim_world','kind':kind,'purpose':purpose,'expires_in_days':expires_in_days})

    # NX-041 S2 (D2): a 30-day summary stays; credentials are revoked; repeating continues an interrupted deletion.
    def delete_sim_world(self,*,action_name,action_version,request_id,world,reason):
        if not valid_world(world) or world_kind(world) not in ('simulation','shadow') or type(reason) is not str or not 1<=len(reason.strip())<=500:
            raise ValueError('simulation world and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'delete_sim_world','world':world,'reason':reason})

    # NX-041 S3 (D8): owner only; a simulation world receives synthetic or structural data, reproducible from seed and parameters.
    # NX-041 D10 follow-up: owner only; the real Actions with a stand-in (S4) copied into one active simulation world - definitions only.
    def publish_sim_catalog(self,*,action_name,action_version,request_id,world,reason):
        if not valid_world(world) or world_kind(world) not in ('simulation','shadow') or type(reason) is not str or not 1<=len(reason.strip())<=500:
            raise ValueError('simulation world and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'publish_sim_catalog','world':world,'reason':reason})

    def generate_sim_world_data(self,*,action_name,action_version,request_id,world,kind,seed,consumers,events_per_consumer,segments=None,max_objects=None):
        if not valid_world(world) or world_kind(world)!='simulation' or kind not in ('synthetic','structural') or type(seed) is not str or not seed:
            raise ValueError('simulation world, kind and seed required')
        body={'request_id':request_id,'operation':'generate_sim_world_data','world':world,'kind':kind,'seed':seed,'consumers':consumers,
              'events_per_consumer':events_per_consumer}
        if kind=='synthetic': body['segments']=segments
        else: body['max_objects']=max_objects
        return self._submit(action_name,action_version,body)

    # NX-041 S5 (D5): seconds only with advance, rate only with set_rate; real and test have no clock.
    def control_sim_clock(self,*,action_name,action_version,request_id,world,action,seconds,rate,reason):
        if (not valid_world(world) or world_kind(world) not in ('simulation','shadow') or action not in ('advance','pause','resume','set_rate')
                or (action=='advance')!=(seconds is not None) or (action=='set_rate')!=(rate is not None)
                or (seconds is not None and (type(seconds) is not int or not 1<=seconds<=315360000))
                or (rate is not None and (type(rate) not in (int,float) or not 0<rate<=100000))
                or type(reason) is not str or not 1<=len(reason.strip())<=500):
            raise ValueError('simulation world, clock action and reason required')
        payload={'request_id':request_id,'operation':'control_sim_clock','world':world,'action':action,'reason':reason}
        if seconds is not None:payload['seconds']=seconds
        if rate is not None:payload['rate']=rate
        return self._submit(action_name,action_version,payload)

    # NX-042 T1 (D7): owner only; the server assigns the version, freezes it and records its calibration (uncalibrated until T5).
    def publish_consumer_twin(self,*,action_name,action_version,request_id,definition,calibration_report_ref=None):
        if type(definition) is not dict or definition.get('schema')!='nexloop-consumer-twin/1':raise ValueError('consumer twin definition required')
        if consumer_twins.definition_problems(definition):raise ValueError('consumer twin definition: '+'; '.join(consumer_twins.definition_problems(definition)))
        if calibration_report_ref is not None and (type(calibration_report_ref) is not str or re.fullmatch(r'twin-calibration:[0-9a-f]{64}',calibration_report_ref) is None):
            raise ValueError('calibration report reference')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'publish_consumer_twin','definition':definition,
            'calibration_report_ref':calibration_report_ref})

    def retire_consumer_twin(self,*,action_name,action_version,request_id,twin_id,version,reason):
        if (type(twin_id) is not str or re.fullmatch(r'[a-z][a-z0-9_.-]{0,63}',twin_id) is None or type(version) is not int or version<1
                or type(reason) is not str or not 1<=len(reason.strip())<=500):
            raise ValueError('twin, version and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'retire_consumer_twin','twin_id':twin_id,'version':version,'reason':reason})

    # NX-042 T1 (D5): owner only; the version's description and statements become unreadable, their hashes and the digest stay.
    def erase_consumer_twin_text(self,*,action_name,action_version,request_id,twin_id,version,reason):
        if (type(twin_id) is not str or re.fullmatch(r'[a-z][a-z0-9_.-]{0,63}',twin_id) is None or type(version) is not int or version<1
                or type(reason) is not str or not 1<=len(reason.strip())<=500):
            raise ValueError('twin, version and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'erase_consumer_twin_text','twin_id':twin_id,'version':version,'reason':reason})

    # NX-042 T5 (D3, D7): owner only; a frozen calibration report against real aggregates, and its calibration event when it has a verdict.
    def calibrate_consumer_twin(self,*,action_name,action_version,request_id,twin_id,version,windows):
        from nexloop_eios.workbench_actions_http import _calibration_windows
        if type(twin_id) is not str or re.fullmatch(r'[a-z][a-z0-9_.-]{0,63}',twin_id) is None or type(version) is not int or version<1 or not _calibration_windows(windows):
            raise ValueError('twin, version and 1-3 calibration windows required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'calibrate_consumer_twin','twin_id':twin_id,'version':version,
            'windows':windows})

    # NX-043 X1 (D1, D3): owner only; the levers, the registration and the start checks are SQL's (runtime.nexloop_strategy_problem,
    # runtime.nexloop_experiment_registration_problem); here only the shape of the request.
    def publish_strategy(self,*,action_name,action_version,request_id,definition):
        if type(definition) is not dict or definition.get('schema')!='nexloop-strategy-version/1':raise ValueError('strategy definition required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'publish_strategy','definition':definition})

    def retire_strategy(self,*,action_name,action_version,request_id,strategy_id,version,reason):
        if (type(strategy_id) is not str or re.fullmatch(r'[a-z][a-z0-9_.-]{0,63}',strategy_id) is None or type(version) is not int or version<1
                or type(reason) is not str or not 1<=len(reason.strip())<=500):
            raise ValueError('strategy, version and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'retire_strategy','strategy_id':strategy_id,'version':version,'reason':reason})

    def register_experiment(self,*,action_name,action_version,request_id,registration):
        if type(registration) is not dict or registration.get('schema')!='nexloop-experiment-registration/1':raise ValueError('experiment registration required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'register_experiment','registration':registration})

    def start_experiment(self,*,action_name,action_version,request_id,experiment_id):
        if type(experiment_id) is not str or re.fullmatch(r'[a-z][a-z0-9_.-]{0,63}',experiment_id) is None:raise ValueError('experiment required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'start_experiment','experiment_id':experiment_id})

    def stop_experiment(self,*,action_name,action_version,request_id,experiment_id,reason):
        if (type(experiment_id) is not str or re.fullmatch(r'[a-z][a-z0-9_.-]{0,63}',experiment_id) is None
                or type(reason) is not str or not 1<=len(reason.strip())<=500):
            raise ValueError('experiment and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'stop_experiment','experiment_id':experiment_id,'reason':reason})

    # NX-043 X3 (D7): owner only; turns the redacted copy of real inbound events into a shadow world on or off for the tenant.
    def set_shadow_copy(self,*,action_name,action_version,request_id,world,enabled,reason):
        if (type(world) is not str or re.fullmatch(r'shadow:[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',world) is None or type(enabled) is not bool
                or type(reason) is not str or not 1<=len(reason.strip())<=500):
            raise ValueError('shadow world, enabled and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_shadow_copy','world':world,'enabled':enabled,'reason':reason})

    # NX-043 (X3 review 4.3, X6): owner only; kind shadow (world, strategy_id, strategy_version, since, until on whole UTC days) or
    # kind experiment (experiment_id, as_of on a whole UTC day). The tenant and the actor are the server's.
    def read_experiment_report(self,*,action_name,action_version,request_id,kind,**fields):
        allowed={'shadow':{'world','strategy_id','strategy_version','since','until'},'experiment':{'experiment_id','as_of'},'pooled':{'experiment_ids','as_of'}}
        if kind not in allowed or set(fields)!=allowed[kind]:raise ValueError('report kind and its fields required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'read_experiment_report','kind':kind,**fields})

    # NX-058 slice B: the code itself never comes here - only its HMAC (and the issuer's source digest), drawn by the workbench entry.
    def issue_workbench_reset(self,*,action_name,action_version,request_id,target_principal,code_hmac,issuer_source):
        if (type(target_principal) is not str or not 1<=len(target_principal)<=320 or not re.fullmatch(r'[0-9a-f]{64}',str(code_hmac))
                or not re.fullmatch(r'[0-9a-f]{64}',str(issuer_source))):
            raise ValueError('target principal, code HMAC and issuer source required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'issue_workbench_reset','target_principal':target_principal,
                                                        'code_hmac':code_hmac,'issuer_source':issuer_source})

    # NX-058 slice A: the token never comes here - only its HMAC (and the issuer's source digest), drawn by the workbench entry.
    def invite_workbench_member(self,*,action_name,action_version,request_id,username,role,expires_in_hours,token_hmac,issuer_source,sso_provider=None):
        if (type(username) is not str or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{2,63}',username) or role not in ('operator','reviewer')
                or type(expires_in_hours) is not int or not 1<=expires_in_hours<=72
                or not re.fullmatch(r'[0-9a-f]{64}',str(token_hmac)) or not re.fullmatch(r'[0-9a-f]{64}',str(issuer_source))
                or (sso_provider is not None and not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}',str(sso_provider)))):
            raise ValueError('username, operator or reviewer role, 1-72 hours, token HMAC and issuer source required')
        # NX-058 slice F: sso_provider makes the member SSO only (no password at acceptance; signs in once an owner links its IdP subject).
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'invite_workbench_member','username':username,'role':role,
                                                        'expires_in_hours':expires_in_hours,'token_hmac':token_hmac,'issuer_source':issuer_source,
                                                        **({'sso_provider':sso_provider} if sso_provider is not None else {})})

    # NX-058 slice D3: owners, with another owner's approval; the HMACs are execution-time fields (never in the digest nor the frozen body).
    def issue_workbench_owner_reset(self,*,action_name,action_version,request_id,target_principal,code_hmac,issuer_source_hmac):
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}',str(target_principal)) or not re.fullmatch(r'[0-9a-f]{64}',str(code_hmac))
                or not re.fullmatch(r'[0-9a-f]{64}',str(issuer_source_hmac))):
            raise ValueError('target principal, code HMAC and issuer source HMAC required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'issue_workbench_owner_reset','target_principal':target_principal,
                                                        'code_hmac':code_hmac,'issuer_source_hmac':issuer_source_hmac})

    def invite_workbench_owner(self,*,action_name,action_version,request_id,username,expires_in_hours,token_hmac,issuer_source_hmac):
        if (type(username) is not str or not re.fullmatch(r'[a-z0-9][a-z0-9._-]{2,63}',username) or type(expires_in_hours) is not int
                or not 1<=expires_in_hours<=72 or not re.fullmatch(r'[0-9a-f]{64}',str(token_hmac)) or not re.fullmatch(r'[0-9a-f]{64}',str(issuer_source_hmac))):
            raise ValueError('username, 1-72 hours, token HMAC and issuer source HMAC required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'invite_workbench_owner','username':username,
                                                        'expires_in_hours':expires_in_hours,'token_hmac':token_hmac,'issuer_source_hmac':issuer_source_hmac})

    # NX-058 slice E: the reason is an enumeration (never free text; not audited).
    def erase_workbench_member(self,*,action_name,action_version,request_id,target_principal,reason):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}',str(target_principal)) or reason not in ('offboarding','member_request','other'):
            raise ValueError('target principal and reason offboarding, member_request or other required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'erase_workbench_member','target_principal':target_principal,'reason':reason})

    # NX-058 slice F: the issuer is the configured provider's, filled by the workbench entry (never the body's).
    def link_workbench_external(self,*,action_name,action_version,request_id,target_principal,provider_id,issuer,external_subject,login_mode):
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}',str(target_principal)) or not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}',str(provider_id))
                or type(issuer) is not str or not issuer.startswith('https://') or type(external_subject) is not str
                or not 0<len(external_subject)<=255 or external_subject!=external_subject.strip() or login_mode not in ('sso_only','sso_or_password')):
            raise ValueError('target principal, provider, issuer, external subject and login mode required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'link_workbench_external','target_principal':target_principal,
                                                        'provider_id':provider_id,'issuer':issuer,'external_subject':external_subject,'login_mode':login_mode})

    def unlink_workbench_external(self,*,action_name,action_version,request_id,target_principal):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}',str(target_principal)):raise ValueError('target principal required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'unlink_workbench_external','target_principal':target_principal})

    # NX-067 (migration nx067_oidc_gaps): the owner's IdP group mapping of one configured provider; SQL checks it again (roles operator and reviewer only).
    def set_sso_group_mapping(self,*,action_name,action_version,request_id,provider_id,group_claim,mappings,expected_revision):
        if (not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}',str(provider_id)) or type(group_claim) is not str or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.:/-]{0,127}',group_claim)
                or type(mappings) is not dict or len(mappings)>64
                or not all(type(k) is str and 0<len(k)<=256 and k==k.strip() and v in ('operator','reviewer') for k,v in mappings.items())
                or type(expected_revision) is not int or type(expected_revision) is bool or not 0<=expected_revision<=1000000):
            raise ValueError('provider, group claim, at most 64 group mappings to operator or reviewer and the expected revision required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_sso_group_mapping','provider_id':provider_id,
                                                        'group_claim':group_claim,'mappings':mappings,'expected_revision':expected_revision})

    def revoke_workbench_invitation(self,*,action_name,action_version,request_id,invitation_id):
        if not re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}',str(invitation_id)):raise ValueError('invitation id required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'revoke_workbench_invitation','invitation_id':invitation_id})

    # NX-058 slice C: the target is target_principal only (AA2); its current role and status are rechecked in SQL under the member lock.
    def change_workbench_member_role(self,*,action_name,action_version,request_id,target_principal,new_role):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}',str(target_principal)) or new_role not in ('operator','reviewer'):
            raise ValueError('target principal and operator or reviewer role required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'change_workbench_member_role','target_principal':target_principal,'new_role':new_role})

    def _member_change(self,operation,action_name,action_version,request_id,target_principal,reason):
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}',str(target_principal)) or type(reason) is not str or not 1<=len(reason.strip())<=500:
            raise ValueError('target principal and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':operation,'target_principal':target_principal,'reason':reason})

    def suspend_workbench_member(self,*,action_name,action_version,request_id,target_principal,reason):
        return self._member_change('suspend_workbench_member',action_name,action_version,request_id,target_principal,reason)

    def resume_workbench_member(self,*,action_name,action_version,request_id,target_principal,reason):
        return self._member_change('resume_workbench_member',action_name,action_version,request_id,target_principal,reason)

    def revoke_workbench_member(self,*,action_name,action_version,request_id,target_principal,reason):
        return self._member_change('revoke_workbench_member',action_name,action_version,request_id,target_principal,reason)

    # NX-058 slice D2: the owner-only member Actions (NX-056 approval; the handler rechecks the policy and the approval being executed).
    def promote_workbench_member(self,*,action_name,action_version,request_id,target_principal,reason):
        return self._member_change('promote_workbench_member',action_name,action_version,request_id,target_principal,reason)

    def demote_workbench_owner(self,*,action_name,action_version,request_id,target_principal,new_role,reason):
        if new_role not in ('operator','reviewer'):raise ValueError('operator or reviewer role required')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:@-]{0,319}',str(target_principal)) or type(reason) is not str or not 1<=len(reason.strip())<=500:
            raise ValueError('target principal and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'demote_workbench_owner','target_principal':target_principal,
                                                         'new_role':new_role,'reason':reason})

    def suspend_workbench_owner(self,*,action_name,action_version,request_id,target_principal,reason):
        return self._member_change('suspend_workbench_owner',action_name,action_version,request_id,target_principal,reason)

    def resume_workbench_owner(self,*,action_name,action_version,request_id,target_principal,reason):
        return self._member_change('resume_workbench_owner',action_name,action_version,request_id,target_principal,reason)

    def revoke_workbench_owner(self,*,action_name,action_version,request_id,target_principal,reason):
        return self._member_change('revoke_workbench_owner',action_name,action_version,request_id,target_principal,reason)

    def set_evolution_stop(self,*,action_name,action_version,request_id,dimension,stopped,reason):
        if dimension not in ('semantic_content','semantic_tool','ontology_schema') or type(stopped) is not bool or type(reason) is not str or not 1<=len(reason.strip())<=500:
            raise ValueError('dimension, stopped and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'set_evolution_stop','dimension':dimension,'stopped':stopped,'reason':reason})

    def send_staff_reply(self,*,action_name,action_version,request_id,conversation_id,reply_to,text):
        if not re.fullmatch(r'[a-f0-9]{64}',str(conversation_id)) or not re.fullmatch(r'[a-f0-9]{64}',str(reply_to)) or type(text) is not str or not 1<=len(text)<=8192:
            raise ValueError('conversation, bound inbound message and text required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'send_staff_reply','conversation_id':conversation_id,
            'reply_to':reply_to,'text':text})

    # NX-027 (0121 handler): only verified signed events of this reference become the commitment's commercial evidence.
    def bind_commitment_commercial(self,*,action_name,action_version,request_id,commitment_id,connector_id,record_kind,external_id,statuses=None):
        if (not re.fullmatch(r'[a-f0-9]{64}',str(commitment_id)) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,62}',str(connector_id))
                or record_kind not in ('order','payment','renewal','refund') or type(external_id) is not str or not 1<=len(external_id)<=200):
            raise ValueError('commitment and commercial reference required')
        payload={'request_id':request_id,'operation':'bind_commitment_commercial','commitment_id':commitment_id,'connector_id':connector_id,
            'record_kind':record_kind,'external_id':external_id}
        if statuses is not None:
            if type(statuses) not in (list,tuple) or not statuses or any(type(x) is not str for x in statuses):raise ValueError('statuses')
            payload['statuses']=list(statuses)
        return self._submit(action_name,action_version,payload)

    # NX-027 (0120 handler): a service or labour cost entered by a person; a correction supersedes, never rewrites.
    def record_cost(self,*,action_name,action_version,request_id,cost_kind,amount,currency,amount_unit,occurred_at,units=None,consumer_id=None,
                    corrects_entry_id=None):
        if (cost_kind not in ('service','labour') or not re.fullmatch(r'[0-9]{1,12}(\.[0-9]{1,8})?',str(amount))
                or not re.fullmatch(r'[A-Z]{3}',str(currency)) or amount_unit not in ('major','minor')):
            raise ValueError('cost kind, amount, currency and unit required')
        payload={'request_id':request_id,'operation':'record_cost','cost_kind':cost_kind,'amount':str(amount),'currency':currency,
            'amount_unit':amount_unit,'occurred_at':_utc(occurred_at)}
        if units is not None:payload['units']=str(units)
        if consumer_id is not None:payload['consumer_id']=str(consumer_id)
        if corrects_entry_id is not None:payload['corrects_entry_id']=str(corrects_entry_id)
        return self._submit(action_name,action_version,payload)

    # NX-029 (0142): erase a Consumer (blocking at once, purge by the keeper) or one Message; register or release a hold.
    def erase_consumer_on_request(self,*,action_name,action_version,request_id,consumer_id,reason):
        # NX-056 A5: confirm a Consumer's own erasure request (SQL refuses without one); not held by the policy of erase_consumer.
        if not re.fullmatch(r'[a-f0-9]{64}',str(consumer_id)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('consumer and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'erase_consumer_on_request','consumer_id':consumer_id,'reason':reason})

    def erase_consumer(self,*,action_name,action_version,request_id,consumer_id,reason):
        if not re.fullmatch(r'[a-f0-9]{64}',str(consumer_id)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('consumer and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'erase_consumer','consumer_id':consumer_id,'reason':reason})

    def erase_message(self,*,action_name,action_version,request_id,message_id,reason):
        if not re.fullmatch(r'[a-f0-9]{64}',str(message_id)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('message and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'erase_message','message_id':message_id,'reason':reason})

    def hold_retention(self,*,action_name,action_version,request_id,scope_kind,scope_ref,basis,valid_until=None):
        if scope_kind not in ('consumer','item_class') or type(scope_ref) is not str or type(basis) is not str or not 1<=len(basis)<=1000:
            raise ValueError('hold scope and basis required')
        payload={'request_id':request_id,'operation':'hold_retention','scope_kind':scope_kind,'scope_ref':scope_ref,'basis':basis}
        if valid_until is not None:payload['valid_until']=_utc(valid_until)
        return self._submit(action_name,action_version,payload)

    def release_retention_hold(self,*,action_name,action_version,request_id,hold_id,reason):
        if type(hold_id) is not str or not hold_id or type(reason) is not str or not 1<=len(reason)<=500:raise ValueError('hold and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'release_retention_hold','hold_id':hold_id,'reason':reason})

    def export_consumer(self,*,action_name,action_version,request_id,consumer_id,reason):
        if not re.fullmatch(r'[a-f0-9]{64}',str(consumer_id)) or type(reason) is not str or not 1<=len(reason)<=500:
            raise ValueError('consumer and reason required')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'export_consumer','consumer_id':consumer_id,'reason':reason})

    def issue_incentive(self,*,action_name,action_version,request_id,consumer_id,incentive_offering_id,offering_revision,binding_id,
                        amount_minor,currency,notification_text=''):
        """AT-043: issue a catalog incentive (whole minor units); accepted is not issued - the executor admits it at dispatch."""
        if (not all(re.fullmatch(r'[a-f0-9]{64}',str(v)) for v in (consumer_id,incentive_offering_id,binding_id))
                or type(offering_revision) is not int or offering_revision<1 or not re.fullmatch(r'[1-9][0-9]{0,15}',str(amount_minor))
                or not re.fullmatch(r'[A-Z]{3}',str(currency)) or type(notification_text) is not str or len(notification_text)>2000):
            raise ValueError('incentive issue invalid')
        return self._submit(action_name,action_version,{'request_id':request_id,'operation':'issue_incentive','consumer_id':consumer_id,
            'incentive_offering_id':incentive_offering_id,'offering_revision':offering_revision,'binding_id':binding_id,
            'amount_minor':str(amount_minor),'currency':currency,'notification_text':notification_text})

    def _submit(self,action_name,action_version,payload,*,write_connection=None):
        definition,capability=PostgresActionDefinitionReader(self.pool,self.session,self.signer).get(action_name,action_version)
        if capability.capability_name!=CAPABILITIES[payload['operation']]:
            raise ActionAuthorizationDenied('Action capability does not match goal operation')
        now=database_now(self.pool);ref=definition.reference();intent=payload['request_id']
        # The claim binds the request without its execution-time fields (ADR-039 R3 §8.4 option a); SQL still receives the whole payload.
        claimed={k:v for k,v in payload.items() if k not in EXECUTION_FIELDS.get(capability.capability_name,())}
        command=M.ActionClaimRequest(key=M.ActionReservationKey(tenant_id=self.session.authentication.tenant_id,action_stable_name=action_name,idempotency_key=intent),
          binding=M.ClaimBindingPayload(invocation_id=intent,action_reference=ref,request_digest=M.canonical_request_digest(claimed),
            capability_binding=capability.binding(),adapter_id='nexloop.core',target_system='postgres'),requested_at=now,lease_expires_at=now+timedelta(seconds=20))
        permit=govern_published_action(self.pool,self.session,self.signer,claim_request=command,request=claimed,
                                     write_connection=write_connection)
        if type(permit) is M.TerminalOutcomeReference:
            if permit.status is not M.TerminalOutcomeStatus.SUCCEEDED:raise ActionAuthorizationDenied('Action has a non-success terminal outcome')
            return {'outcome_id':permit.outcome_id,'operation':payload['operation'],'replayed':True}
        target=resource_id(ResourceType.ACTION,action_name,action_version);entries=[]
        query=self.session.query(resource_id=target,resource_type=ResourceType.ACTION,operation=Operation.EXECUTE)
        decision=AuthorizationDecisionService().decide_resolved(F.AuthorizationFactsResolver(PostgresAuthorityProvider(self.pool,self.session,entries)).resolve(query))
        if not decision.allowed or not decision.authoritative or decision.obligations:raise ActionAuthorizationDenied('goal Action authorization denied')
        claims={'protocol':PROTOCOL,'key_id':self.signer.key_id,'tenant_id':self.session.authentication.tenant_id,
          'principal_id':self.session.authentication.subject_principal_id,'credential_id':self.session.authentication.credential_id,
          'directory_hash':self.session.directory_hash,'world':self.session.world,'resource_id':target,'action_resource':target,'operation':'execute',
          'expires_at':min(decision.expires_at,datetime.now(UTC)+SIGNED_COMMAND_TTL).isoformat(),
          'facts':sorted(entries,key=lambda row:(row['kind'],row['key'])),
          'permit':permit.model_dump(mode='json'),'definition':definition.model_dump(mode='json')}
        text=canonical_payload(claims);signature=hmac.new(self.signer.material,(PROTOCOL+':'+text).encode(),'sha256').hexdigest()
        checkout=self.pool.connection() if write_connection is None else nullcontext(write_connection)
        with checkout as c,c.transaction():
            verify_application_role(c)
            return c.execute('select authz.nexloop_goal_governed_action(%s,%s,%s,%s,%s)',
              (self.session.token_digest,self.session.world,text,signature,canonical_payload(payload))).fetchone()[0]


class ControlPlane:
    """Session-bound control reads and dispatch/budget checks.

    `assert_dispatch` and `reserve_budget` accept an optional open connection so
    a dispatcher can run the check inside its own dispatch transaction; the SQL
    share-locks the control head, ordering it against concurrent owner changes.
    """

    def __init__(self,pool,session):self.pool,self.session=pool,session

    def _call(self,sql,args,connection=None):
        def run(c):
            try:return c.execute(sql,(self.session.token_digest,self.session.world,*args)).fetchone()[0]
            except psycopg.Error as error:
                reason=REASONS.get(getattr(error,'sqlstate',None))
                if reason is None:raise
                raise ControlDenied(reason,getattr(error.diag,'message_primary',None)) from None
        if connection is not None:
            verify_application_role(connection)
            return run(connection)
        with self.pool.connection() as c,c.transaction():
            verify_application_role(c)
            return run(c)

    def snapshot(self,*,scopes=(),goals=(),objects=(),budgets=()):
        request={'scopes':[{'kind':k,'ref':r} for k,r in scopes],'goals':list(goals),
            'objects':[{'type_name':t,'object_id':o} for t,o in objects],'budgets':list(budgets)}
        return self._call('select authz.nexloop_control_snapshot(%s,%s,%s::jsonb)',(canonical_payload(request),))

    def assert_dispatch(self,snapshot,*,connection=None):
        return self._call('select authz.nexloop_assert_dispatch_controls(%s,%s,%s::jsonb)',(canonical_payload(snapshot),),connection)

    def reserve_budget(self,*,budget_kind,consumption_id,amount,unit,source_ref,connection=None):
        return self._call('select authz.nexloop_reserve_budget(%s,%s,%s,%s,%s,%s,%s)',
            (budget_kind,consumption_id,_decimal(amount),unit,source_ref),connection)

    def budget_status(self,budget_kind):
        return self._call('select authz.nexloop_budget_status(%s,%s,%s)',(budget_kind,))

    def budget_open(self,budget_kind):
        """0219: configured, and open now (inside its period, not used up)."""
        return self._call('select authz.nexloop_budget_open(%s,%s,%s)',(budget_kind,))

    def record_observation(self,*,metric_id,metric_version,observation_id,numerator,occurred_at,data_mode,source_ref,evidence_refs=(),denominator=None):
        if data_mode not in ('real','test','simulation'):raise ValueError('data mode required')
        body={'metric_id':metric_id,'metric_version':metric_version,'observation_id':observation_id,'numerator':_decimal(numerator),
            'denominator':None if denominator is None else _decimal(denominator),'occurred_at':_utc(occurred_at),'data_mode':data_mode,
            'source_ref':source_ref,'evidence_refs':list(evidence_refs)}
        return self._call('select authz.nexloop_record_metric_observation(%s,%s,%s::jsonb)',(canonical_payload(body),))

    def compute_key_result(self,*,goal_id,goal_version,kr_key,as_of=None):
        return self._call('select authz.nexloop_compute_key_result(%s,%s,%s,%s,%s,%s)',(goal_id,goal_version,kr_key,as_of))

    def bind_run(self,*,run_id,goal_id=None,goal_version=None,goal_ref=None):
        if goal_ref is not None:goal_id,goal_version=parse_goal_version_ref(goal_ref)
        return self._call('select authz.nexloop_bind_run_goal(%s,%s,%s,%s,%s)',(uuid.UUID(str(run_id)),goal_id,goal_version))

    def assert_intent_dispatch(self,intent_id,*,connection=None):
        """Effect admission: the latest submission snapshot of this intent (0097)."""
        return self._call('select authz.nexloop_assert_intent_dispatch_controls(%s,%s,%s)',(uuid.UUID(str(intent_id)),),connection)

    def assert_task_dispatch(self,task_id,*,connection=None):
        """Runtime task dispatch: control head at enqueue + scopes/goal of the stored Run command (0097)."""
        return self._call('select authz.nexloop_assert_task_dispatch_controls(%s,%s,%s)',(str(task_id),),connection)

    def prepare_run_dispatch(self,*,task_id,command):
        """Dispatch-time owner controls for one queued Run (NX-022).

        1. A Run whose goal_version_ref names an NX-022 goal (goal:<id>@<v>) is bound
           to that version (bind_run is idempotent; a superseded version is refused).
        2. The stored task snapshot is asserted (pause, stale goal chain, later
           relevant control events including model budget changes).
        3. When the tenant has a model budget configured, the Run's declared maximum
           cost is reserved once per Run (consumption id run:<run_id>); exhausted or
           unit mismatch refuses dispatch. No configured budget means no budget gate.
        Raises ControlDenied(reason) for control decisions.
        """
        goal=_nx022_goal(command.get('goal_version_ref'))
        if goal is not None:self.bind_run(run_id=command['run_id'],goal_id=goal[0],goal_version=goal[1])
        result=self.assert_task_dispatch(task_id)
        status=self.budget_status('model')
        if status.get('configured'):
            budget=command.get('budget') or {}
            try:
                self.reserve_budget(budget_kind='model',consumption_id='run:'+str(command['run_id']),amount=str(budget.get('maximum_cost')),
                    unit=str(budget.get('currency')),source_ref='run:'+str(command['run_id']))
            except ControlDenied:raise
            except (ValueError,psycopg.Error):raise ControlDenied('budget_unit_mismatch') from None
        return result

    def read_goal(self,goal_id,version=None):
        return self._call('select authz.nexloop_read_goal(%s,%s,%s,%s)',(goal_id,version))
