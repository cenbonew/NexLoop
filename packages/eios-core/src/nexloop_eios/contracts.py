# Generated from canonical schemas; do not edit.
from __future__ import annotations
import json
from typing import Any, ClassVar, Literal
from pydantic import BaseModel, ConfigDict, model_validator
from jsonschema import Draft202012Validator, FormatChecker

class _Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")
    _canonical_schema: ClassVar[dict[str, Any]]
    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> dict[str, Any]:
        return json.loads(json.dumps(cls._canonical_schema))
    @model_validator(mode="wrap")
    @classmethod
    def _validate_wire(cls, value: Any, handler: Any) -> Any:
        try:
            if isinstance(value, cls): value = value.model_dump(mode="json", exclude_unset=True, warnings=False)
            def check_json(item: Any) -> None:
                if type(item) in (str, int, float, bool, type(None)): return
                if type(item) is list:
                    for child in item: check_json(child)
                    return
                if type(item) is dict and all(type(key) is str for key in item):
                    for child in item.values(): check_json(child)
                    return
                raise ValueError()
            check_json(value)
            json.dumps(value, allow_nan=False)
        except Exception: raise ValueError("canonical contract validation failed") from None
        errors = list(Draft202012Validator(cls._canonical_schema, format_checker=FormatChecker()).iter_errors(value))
        if errors: raise ValueError("canonical contract validation failed")
        return handler(value)

class ActionIntentExpectedVersionsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    resource_ref: str
    revision: int

class CandidateDefinitionProposed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str | None = None
    display_name: str
    description: str | None = None
    owner_type_ref: str | None = None
    property_ref: str | None = None
    canonical_ref: str | None = None
    type_ref: str | None = None
    value_type: Literal['string', 'integer', 'decimal', 'boolean', 'date', 'datetime', 'enum', 'ref'] | None = None
    closed_vocabulary: bool | None = None
    property_group: Literal['demographics', 'needs_intent', 'purchase_behavior', 'preference', 'pain_point', 'spending_power', 'sentiment_attitude', 'lifestyle', 'channel_tech', 'other'] | None = None
    value: Any | None = None
    alias_text: str | None = None
    identifying_properties: dict[str, Any] | None = None
    strong_identifier: bool | None = None
    source_type: str | None | None = None
    target_type: str | None | None = None
    inverse_name: str | None = None
    cardinality: Literal['one_to_one', 'many_to_one', 'one_to_many', 'many_to_many', None] | None = None

class CandidateDefinitionRecallItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ref: str
    method: Literal['vector', 'fts', 'trgm', 'strong_id', 'rule']
    score: float | int

class CandidateDefinitionMergeScores(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    lexical_similarity: float | int | None = None
    core_term_containment: float | int | None = None
    vector_cluster: float | int | None = None
    rule_whitelist: float | int | None = None
    weighted_total: float | int | None = None
    best_match_ref: str | None = None
    threshold: float | int | None = None
    config_version: str | None = None

class ClaimSubject(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['consumer', 'enterprise', 'entity']
    ref: str
    text: str

class ClaimValue(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal['string', 'number', 'boolean', 'money', 'none']
    value: Any

class ClaimValidTimeNormalizationLlm0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['point', 'interval', 'deadline']
    start: str
    end: str
    granularity: Literal['minute', 'hour', 'day', 'part_of_day', 'am_pm_unspecified', 'period', 'month'] | None = None

class ClaimValidTimeNormalizationRule0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['point', 'interval', 'deadline']
    start: str
    end: str
    granularity: Literal['minute', 'hour', 'day', 'part_of_day', 'am_pm_unspecified', 'period', 'month'] | None = None

class ClaimValidTimeNormalization(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: Literal['rule', 'llm', 'llm+rule', 'conflict']
    verdict: str
    llm: ClaimValidTimeNormalizationLlm0 | None | None = None
    rule: ClaimValidTimeNormalizationRule0 | None | None = None
    assumptions: list[str] | None = None

class ClaimValidTime(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expression: str
    kind: Literal['none', 'point', 'interval', 'deadline', 'unparsed', 'past_reference']
    status: Literal['absent', 'resolved', 'ambiguous', 'unresolved']
    granularity: Literal['minute', 'hour', 'day', 'part_of_day', 'am_pm_unspecified', 'period', 'month'] | None = None
    start: str | None
    end: str | None
    latest_bound_window: list[str] | None = None
    timezone: str
    anchor: str
    normalization: ClaimValidTimeNormalization | None = None

class ClaimSource0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message_id: str
    sequence: int
    span_start: int
    span_end: int
    content_hash: str
    quote: str

class CommitmentViewProperties(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    status: Literal['conditional', 'open', 'in_progress', 'fulfilled', 'breached', 'cancelled', 'superseded']

class CommitmentViewEvidenceRequestedItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str
    ref: str
    occurred_at: str

class CommitmentViewEvidenceDeliveredItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str
    ref: str
    occurred_at: str

class CommitmentViewEvidenceCustomerConfirmedItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str
    ref: str
    occurred_at: str

class CommitmentViewEvidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    requested: list[CommitmentViewEvidenceRequestedItem]
    delivered: list[CommitmentViewEvidenceDeliveredItem]
    customer_confirmed: list[CommitmentViewEvidenceCustomerConfirmedItem]
    problem_resolved: Literal['unavailable']

class CommitmentViewEventsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str
    ref: str | None
    detail: dict[str, Any]
    principal_id: str | None
    recorded_at: str

class CommitmentViewExceptionsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reason: str
    detail: dict[str, Any]
    raised_at: str

class CommitmentViewConsumerDisplay(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    status: Literal['ok', 'missing', 'restricted', 'failed']
    reason: Literal['forbidden', 'withheld'] | None = None
    name: str | None = None

class ConsumerPortEventRequestContent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    text: str | None = None
    attributes: dict[str, Any] | None = None

class ConsumerPortEventRequestTwin(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: str
    seed: str
    step: int

class ConsumerPortEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    consumer_id: str
    event_kind: Literal['message', 'refuse_contact', 'payment_intent', 'visit']
    content: ConsumerPortEventRequestContent
    twin: ConsumerPortEventRequestTwin

class ConsumerPortEventFrozen(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    world: str
    event_id: str
    sequence: int
    content_digest: str
    sim_time: str
    data_mode: Literal['simulation']
    output_kind: Literal['simulated_input']
    origin: Literal['twin']

class ConsumerTwinHypothesesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: str
    statement: str
    kind: Literal['hypothesis']

class ConsumerTwinParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    behaviors: dict[str, Any]

class ConsumerTwinFrozenCalibration(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    report_ref: None | str
    status: Literal['uncalibrated', 'calibrated']

class ConsumerTwinFrozen(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    version: int
    definition_digest: str
    calibration: ConsumerTwinFrozenCalibration
    status: Literal['published', 'retired']

class ContactRestrictionViewRestrictionsItemHitsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message_id: str
    rule_version: int
    rule_id: str
    certainty: Literal['refuse', 'uncertain']
    matched_text: None | str
    matched_text_status: Literal['ok', 'restricted']
    recorded_at: str

class ContactRestrictionViewRestrictionsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    consumer_id: str
    active: bool
    control_revision: int
    message_id: str
    conversation_id: str
    rule_version: int
    rule_id: str
    certainty: Literal['refuse', 'uncertain']
    matched_text: None | str
    matched_text_status: Literal['ok', 'restricted']
    restricted_at: str
    released_at: str | None
    released_by: str | None
    release_reason: str | None
    hits: list[ContactRestrictionViewRestrictionsItemHitsItem]

class ContactRestrictionViewEscalationsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message_id: str
    conversation_id: str
    consumer_id: str
    reason: str
    detail: dict[str, Any]
    escalated_at: str

class ContextManifestSourcesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ref: str
    revision: str
    content_hash: str
    evidence_kind: Literal['verified_fact', 'user_statement', 'hypothesis', 'policy', 'schema', 'memory', 'current_message', 'formal_object', 'conversation', 'execution_state']
    access_decision_ref: str

class ContextPackSimCurrentEvent1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['simulated_consumer_event']
    event_id: str
    sequence: int
    event_kind: Literal['message', 'refuse_contact', 'payment_intent', 'visit']
    provenance: str
    source: Literal['simulated']

class ContextPackSimConsumerStateItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: Literal['profile', 'persona']
    ref: str
    revision: str
    content: dict[str, Any]
    content_hash: str
    evidence_kind: Literal['synthetic_profile', 'synthetic_persona']
    source: Literal['simulated']
    at: str
    tags: list[Any]

class ContextPackSimEvidenceItemContent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    event_kind: Literal['message', 'refuse_contact', 'payment_intent', 'visit']
    text: str | None = None
    attributes: dict[str, Any] | None = None

class ContextPackSimEvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: Literal['simulated_conversation']
    ref: str
    revision: str
    content: ContextPackSimEvidenceItemContent
    content_hash: str
    evidence_kind: Literal['simulated_input']
    source: Literal['simulated']
    at: str
    tags: list[Literal['latest_consumer_turn', 'contact_limit']]

class ContextPackSimBudgetReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    event_limit: int
    events_total: int
    events_included: int
    omitted: int

class ContextPackSimInsufficientItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    code: Literal['no_simulated_events', 'older_events_omitted']
    section: Literal['current_event', 'evidence']

class ContextPackV6Bindings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tenant_id: str
    world_id: Literal['real']
    run_id: str
    source_principal: str
    context_id: str
    namespace: str
    artifact_id: str
    command_digest: str

class ContextPackV6Role1RoleBindingBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str
    tenant_id: str
    world: Literal['real']
    consumer_id: str
    link_id: str
    role_id: str
    step_id: str
    link_revision: int
    role_revision: int
    step_revision: int
    role_ref: str
    scope: str
    expires_at: str

class ContextPackV6Role1RoleBindingDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    responsibility: str
    ceiling_ref: str
    active: Literal[True]
    valid_from: str
    valid_until: str

class ContextPackV6Role1RoleBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    binding: ContextPackV6Role1RoleBindingBinding
    definition: ContextPackV6Role1RoleBindingDefinition
    definition_provenance: str
    mapping_provenance: str
    grants_authority: Literal[False]

class ContextPackV6Role1RolePolicy1Binding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str
    tenant_id: str
    world: Literal['real']
    ceiling_id: str
    ceiling_revision: int
    scope_id: str
    scope_revision: int
    budget: dict[str, Any]
    effect_units: int
    expires_at: str

class ContextPackV6Role1RolePolicy1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    binding: ContextPackV6Role1RolePolicy1Binding
    ceiling: dict[str, Any]
    scope: dict[str, Any]
    ceiling_provenance: str
    scope_provenance: str
    grants_authority: Literal[False]

class ContextPackV6Role1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role_binding: ContextPackV6Role1RoleBinding
    role_policy: None | ContextPackV6Role1RolePolicy1

class ContextPackV6CurrentEvent0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['consumer_message']
    message_id: str
    provenance: str

class ContextPackV6CurrentEvent1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['service_trigger']
    event_id: str
    source_principal: str
    body: str
    provenance: str

class ContextPackV6UserStatement0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message_id: str
    conversation_id: str
    sequence: int
    body: str
    provenance: str

class ContextPackV6GoalControlSnapshot1ScopesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['role', 'consumer', 'strategy', 'action_type']
    ref: str

class ContextPackV6GoalControlSnapshot1GoalsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    goal_id: str
    version: int

class ContextPackV6GoalControlSnapshot1ObjectsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type_name: str
    object_id: str
    revision: int

class ContextPackV6GoalControlSnapshot1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    control_revision: int
    scopes: list[ContextPackV6GoalControlSnapshot1ScopesItem]
    goals: list[ContextPackV6GoalControlSnapshot1GoalsItem]
    objects: list[ContextPackV6GoalControlSnapshot1ObjectsItem]
    budgets: list[Literal['model', 'incentive']]

class ContextPackV6Goal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    goal_version_refs: list[str]
    control_snapshot: None | ContextPackV6GoalControlSnapshot1

class ContextPackV6FormalFactsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal['Consumer', 'Goal', 'PlanStep', 'EffectControl']
    id: str
    revision: int
    provenance: str

class ContextPackV6CurrentConstraints(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal['nexloop.service.request:1', 'nexloop.enterprise.deliver:1']
    allow_effect: Literal[True]
    budget_units: int
    reserved_units: int
    valid_until: str
    executor_principal: str

class ContextPackV6SupplyProperties(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    service_code: Literal['local.json-export']
    title: str
    delivery_action: Literal['nexloop.service.request:1', 'nexloop.enterprise.deliver:1']
    content_kind: Literal['json-message-export']
    price_amount: Literal['0']
    currency: Literal['CNY']
    eligibility: Literal['current_consumer_plan']
    allowed_guarantees: list[Any]
    allowed_discounts: list[Any]
    evidence_kind: Literal['fsynced_json_export']
    active: Literal[True]
    valid_until: str

class ContextPackV6Supply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    offering_id: str
    offering_revision: int
    binding_id: str
    binding_revision: int
    provenance: str
    properties: ContextPackV6SupplyProperties

class ContextPackV6EffectSuppliesItemProperties(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    service_code: str
    title: str
    delivery_action: Literal['nexloop.enterprise.deliver:1']
    content_kind: Literal['enterprise-delivery']
    price_amount: str
    currency: Literal['CNY']
    eligibility: Literal['current_consumer_plan']
    allowed_guarantees: list[Any]
    allowed_discounts: list[Any]
    evidence_kind: Literal['enterprise_receipt']
    active: Literal[True]
    valid_until: str

class ContextPackV6EffectSuppliesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal['nexloop.enterprise.deliver:1']
    offering_id: str
    offering_revision: int
    binding_id: str
    binding_revision: int
    provenance: str
    properties: ContextPackV6EffectSuppliesItemProperties

class ContextPackV6RelationshipContextCurrentStatementsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    assessment_ref: str
    revision: int
    relation_type_ref: str | None
    source_ref: str
    target_ref: str
    epistemic_kind: Literal['hypothesis', 'user_statement']
    resolution_state: Literal['resolved', 'awaiting_definition', 'unresolved']
    conclusion: str
    valid_from: str
    valid_to: str | None
    source_message_ref: str | None
    source_content_hash: str | None

class ContextPackV6RelationshipContextEvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    assessment_ref: str
    revision: int
    relation_type_ref: str | None
    source_ref: str
    target_ref: str
    epistemic_kind: Literal['hypothesis', 'user_statement']
    resolution_state: Literal['resolved', 'awaiting_definition', 'unresolved']
    conclusion: str
    valid_from: str
    valid_to: str | None
    source_message_ref: str | None
    source_content_hash: str | None

class ContextPackV6RelationshipContext(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    current_statements: list[ContextPackV6RelationshipContextCurrentStatementsItem]
    evidence: list[ContextPackV6RelationshipContextEvidenceItem]

class ContextPackV6ConstraintsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['formal_object', 'policy']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV6ConsumerStateItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['formal_object', 'policy']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV6OpenWorkItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['formal_object', 'execution_state', 'policy']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV6EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: Literal['conversation', 'claim_evidence', 'relationships', 'recall', 'hypotheses']
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['user_statement', 'conversation', 'hypothesis', 'memory']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV6SemanticsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['schema']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV6ExperienceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['memory']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV6BudgetReportOmittedItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    section: str
    subsection: str
    ref: str
    reason: Literal['section_quota', 'mandatory_exceeds_budget', 'core_exceeds_budget', 'duplicate_evidence', 'experience', 'hypotheses', 'semantics_low_relevance', 'older_conversation', 'older_claim_evidence', 'low_score_recall']

class ContextPackV6BudgetReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    estimator: str
    input_token_budget: int
    output_reserve: int
    framing_reserve: int
    available: int
    used: int
    sections: dict[str, Any]
    omitted: list[ContextPackV6BudgetReportOmittedItem]

class ContextPackV6InsufficientItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    code: Literal['mandatory_exceeds_budget', 'core_trimmed', 'required_source_unreadable', 'required_source_stale', 'goal_not_current', 'control_paused', 'semantic_ambiguous_required']
    section: None | str
    refs: list[str]

class ContextPackV6OperatorPersonaDocumentExpression(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_chars: int
    emoji: Literal['none', 'few', 'allowed']
    vocabulary: str | None = None
    forbidden_phrases: list[str] | None = None
    language: str | None = None

class ContextPackV6OperatorPersonaDocumentAiDisclosure(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    statement: str | None = None
    deflect_statement: str | None = None

class ContextPackV6OperatorPersonaDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    display_name: str
    signature: str | None = None
    self_intro: str | None = None
    tone: str
    values: list[str] | None = None
    expression: ContextPackV6OperatorPersonaDocumentExpression
    scenarios: list[str] | None = None
    not_for: list[str] | None = None
    ai_disclosure: ContextPackV6OperatorPersonaDocumentAiDisclosure | None = None

class ContextPackV6OperatorPersonaAiDisclosure(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal['none', 'first_contact', 'always']
    when_asked: Literal['deflect', 'handoff']
    block_human_claims: bool
    content_label: bool

class ContextPackV6OperatorPersonaPreferencesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    claim_id: str
    dimension: Literal['quiet_hours', 'frequency', 'channel', 'topic', 'tone']
    polarity: Literal['affirmed', 'negated']
    value: str | int

class ContextPackV6OperatorPersona(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    persona_ref: str
    persona_id: str
    version: int
    source: Literal['owner_assign', 'rule', 'default']
    document: ContextPackV6OperatorPersonaDocument
    ai_disclosure: ContextPackV6OperatorPersonaAiDisclosure
    preferences: list[ContextPackV6OperatorPersonaPreferencesItem] | None = None

class ContextPackV6OutreachPurposesItemContentRules(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_chars: int
    unsubscribe_notice_required: bool

class ContextPackV6OutreachPurposesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    purpose_id: str
    kind: Literal['commitment_followup', 'service_followup', 'plan_defined', 'marketing']
    topic: str
    frequency_class: Literal['service', 'marketing']
    requires_approval: bool
    content_rules: ContextPackV6OutreachPurposesItemContentRules

class ContextPackV6OutreachMarketing(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    consent_mode: Literal['opt_out', 'opt_in']

class ContextPackV6Outreach(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema: Literal['nexloop-outreach-context/1']
    list_version: int
    purposes: list[ContextPackV6OutreachPurposesItem]
    marketing: ContextPackV6OutreachMarketing

class ContextPackV7Bindings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tenant_id: str
    world_id: Literal['real']
    run_id: str
    source_principal: str
    context_id: str
    namespace: str
    artifact_id: str
    command_digest: str

class ContextPackV7Role1RoleBindingBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str
    tenant_id: str
    world: Literal['real']
    consumer_id: str
    link_id: str
    role_id: str
    step_id: str
    link_revision: int
    role_revision: int
    step_revision: int
    role_ref: str
    scope: str
    expires_at: str

class ContextPackV7Role1RoleBindingDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    responsibility: str
    ceiling_ref: str
    active: Literal[True]
    valid_from: str
    valid_until: str

class ContextPackV7Role1RoleBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    binding: ContextPackV7Role1RoleBindingBinding
    definition: ContextPackV7Role1RoleBindingDefinition
    definition_provenance: str
    mapping_provenance: str
    grants_authority: Literal[False]

class ContextPackV7Role1RolePolicy1Binding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str
    tenant_id: str
    world: Literal['real']
    ceiling_id: str
    ceiling_revision: int
    scope_id: str
    scope_revision: int
    budget: dict[str, Any]
    effect_units: int
    expires_at: str

class ContextPackV7Role1RolePolicy1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    binding: ContextPackV7Role1RolePolicy1Binding
    ceiling: dict[str, Any]
    scope: dict[str, Any]
    ceiling_provenance: str
    scope_provenance: str
    grants_authority: Literal[False]

class ContextPackV7Role1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role_binding: ContextPackV7Role1RoleBinding
    role_policy: None | ContextPackV7Role1RolePolicy1

class ContextPackV7CurrentEvent0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['consumer_message']
    message_id: str
    provenance: str

class ContextPackV7CurrentEvent1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['service_trigger']
    event_id: str
    source_principal: str
    body: str
    provenance: str

class ContextPackV7UserStatement0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message_id: str
    conversation_id: str
    sequence: int
    body: str
    provenance: str

class ContextPackV7GoalControlSnapshot1ScopesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['role', 'consumer', 'strategy', 'action_type']
    ref: str

class ContextPackV7GoalControlSnapshot1GoalsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    goal_id: str
    version: int

class ContextPackV7GoalControlSnapshot1ObjectsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type_name: str
    object_id: str
    revision: int

class ContextPackV7GoalControlSnapshot1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    control_revision: int
    scopes: list[ContextPackV7GoalControlSnapshot1ScopesItem]
    goals: list[ContextPackV7GoalControlSnapshot1GoalsItem]
    objects: list[ContextPackV7GoalControlSnapshot1ObjectsItem]
    budgets: list[Literal['model', 'incentive']]

class ContextPackV7Goal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    goal_version_refs: list[str]
    control_snapshot: None | ContextPackV7GoalControlSnapshot1

class ContextPackV7FormalFactsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal['Consumer', 'Goal', 'PlanStep', 'EffectControl']
    id: str
    revision: int
    provenance: str

class ContextPackV7CurrentConstraints(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal['nexloop.service.request:1', 'nexloop.enterprise.deliver:1']
    allow_effect: Literal[True]
    budget_units: int
    reserved_units: int
    valid_until: str
    executor_principal: str

class ContextPackV7SupplyProperties(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    service_code: Literal['local.json-export']
    title: str
    delivery_action: Literal['nexloop.service.request:1', 'nexloop.enterprise.deliver:1']
    content_kind: Literal['json-message-export']
    price_amount: Literal['0']
    currency: Literal['CNY']
    eligibility: Literal['current_consumer_plan']
    allowed_guarantees: list[Any]
    allowed_discounts: list[Any]
    evidence_kind: Literal['fsynced_json_export']
    active: Literal[True]
    valid_until: str

class ContextPackV7Supply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    offering_id: str
    offering_revision: int
    binding_id: str
    binding_revision: int
    provenance: str
    properties: ContextPackV7SupplyProperties

class ContextPackV7EffectSuppliesItemProperties(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    service_code: str
    title: str
    delivery_action: Literal['nexloop.enterprise.deliver:1']
    content_kind: Literal['enterprise-delivery']
    price_amount: str
    currency: Literal['CNY']
    eligibility: Literal['current_consumer_plan']
    allowed_guarantees: list[Any]
    allowed_discounts: list[Any]
    evidence_kind: Literal['enterprise_receipt']
    active: Literal[True]
    valid_until: str

class ContextPackV7EffectSuppliesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: Literal['nexloop.enterprise.deliver:1']
    offering_id: str
    offering_revision: int
    binding_id: str
    binding_revision: int
    provenance: str
    properties: ContextPackV7EffectSuppliesItemProperties

class ContextPackV7RelationshipContextCurrentStatementsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    assessment_ref: str
    revision: int
    relation_type_ref: str | None
    source_ref: str
    target_ref: str
    epistemic_kind: Literal['hypothesis', 'user_statement']
    resolution_state: Literal['resolved', 'awaiting_definition', 'unresolved']
    conclusion: str
    valid_from: str
    valid_to: str | None
    source_message_ref: str | None
    source_content_hash: str | None

class ContextPackV7RelationshipContextEvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    assessment_ref: str
    revision: int
    relation_type_ref: str | None
    source_ref: str
    target_ref: str
    epistemic_kind: Literal['hypothesis', 'user_statement']
    resolution_state: Literal['resolved', 'awaiting_definition', 'unresolved']
    conclusion: str
    valid_from: str
    valid_to: str | None
    source_message_ref: str | None
    source_content_hash: str | None

class ContextPackV7RelationshipContext(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    current_statements: list[ContextPackV7RelationshipContextCurrentStatementsItem]
    evidence: list[ContextPackV7RelationshipContextEvidenceItem]

class ContextPackV7ConstraintsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['formal_object', 'policy']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV7ConsumerStateItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['formal_object', 'policy']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV7OpenWorkItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['formal_object', 'execution_state', 'policy']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV7EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: Literal['conversation', 'claim_evidence', 'relationships', 'recall', 'hypotheses', 'human_answers']
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['user_statement', 'conversation', 'hypothesis', 'memory']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV7SemanticsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['schema']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV7ExperienceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['memory']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV7BudgetReportOmittedItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    section: str
    subsection: str
    ref: str
    reason: Literal['section_quota', 'mandatory_exceeds_budget', 'core_exceeds_budget', 'duplicate_evidence', 'experience', 'hypotheses', 'semantics_low_relevance', 'older_conversation', 'older_claim_evidence', 'low_score_recall']

class ContextPackV7BudgetReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    estimator: str
    input_token_budget: int
    output_reserve: int
    framing_reserve: int
    available: int
    used: int
    sections: dict[str, Any]
    omitted: list[ContextPackV7BudgetReportOmittedItem]

class ContextPackV7InsufficientItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    code: Literal['mandatory_exceeds_budget', 'core_trimmed', 'required_source_unreadable', 'required_source_stale', 'goal_not_current', 'control_paused', 'semantic_ambiguous_required']
    section: None | str
    refs: list[str]

class ContextPackV7OperatorPersonaDocumentExpression(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_chars: int
    emoji: Literal['none', 'few', 'allowed']
    vocabulary: str | None = None
    forbidden_phrases: list[str] | None = None
    language: str | None = None

class ContextPackV7OperatorPersonaDocumentAiDisclosure(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    statement: str | None = None
    deflect_statement: str | None = None

class ContextPackV7OperatorPersonaDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    display_name: str
    signature: str | None = None
    self_intro: str | None = None
    tone: str
    values: list[str] | None = None
    expression: ContextPackV7OperatorPersonaDocumentExpression
    scenarios: list[str] | None = None
    not_for: list[str] | None = None
    ai_disclosure: ContextPackV7OperatorPersonaDocumentAiDisclosure | None = None

class ContextPackV7OperatorPersonaAiDisclosure(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal['none', 'first_contact', 'always']
    when_asked: Literal['deflect', 'handoff']
    block_human_claims: bool
    content_label: bool

class ContextPackV7OperatorPersonaPreferencesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    claim_id: str
    dimension: Literal['quiet_hours', 'frequency', 'channel', 'topic', 'tone']
    polarity: Literal['affirmed', 'negated']
    value: str | int

class ContextPackV7OperatorPersona(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    persona_ref: str
    persona_id: str
    version: int
    source: Literal['owner_assign', 'rule', 'default']
    document: ContextPackV7OperatorPersonaDocument
    ai_disclosure: ContextPackV7OperatorPersonaAiDisclosure
    preferences: list[ContextPackV7OperatorPersonaPreferencesItem] | None = None

class ContextPackV7OutreachPurposesItemContentRules(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_chars: int
    unsubscribe_notice_required: bool

class ContextPackV7OutreachPurposesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    purpose_id: str
    kind: Literal['commitment_followup', 'service_followup', 'plan_defined', 'marketing']
    topic: str
    frequency_class: Literal['service', 'marketing']
    requires_approval: bool
    content_rules: ContextPackV7OutreachPurposesItemContentRules

class ContextPackV7OutreachMarketing(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    consent_mode: Literal['opt_out', 'opt_in']

class ContextPackV7Outreach(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema: Literal['nexloop-outreach-context/1']
    list_version: int
    purposes: list[ContextPackV7OutreachPurposesItem]
    marketing: ContextPackV7OutreachMarketing

class ContextPackV8Bindings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tenant_id: str
    world_id: Literal['real']
    run_id: str
    source_principal: str
    context_id: str
    namespace: str
    artifact_id: str
    command_digest: str

class ContextPackV8Role1RoleBindingBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str
    tenant_id: str
    world: Literal['real']
    consumer_id: str
    link_id: str
    role_id: str
    step_id: str
    link_revision: int
    role_revision: int
    step_revision: int
    role_ref: str
    scope: str
    expires_at: str

class ContextPackV8Role1RoleBindingDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    responsibility: str
    ceiling_ref: str
    active: Literal[True]
    valid_from: str
    valid_until: str

class ContextPackV8Role1RoleBinding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    binding: ContextPackV8Role1RoleBindingBinding
    definition: ContextPackV8Role1RoleBindingDefinition
    definition_provenance: str
    mapping_provenance: str
    grants_authority: Literal[False]

class ContextPackV8Role1RolePolicy1Binding(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str
    tenant_id: str
    world: Literal['real']
    ceiling_id: str
    ceiling_revision: int
    scope_id: str
    scope_revision: int
    budget: dict[str, Any]
    effect_units: int
    expires_at: str

class ContextPackV8Role1RolePolicy1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    binding: ContextPackV8Role1RolePolicy1Binding
    ceiling: dict[str, Any]
    scope: dict[str, Any]
    ceiling_provenance: str
    scope_provenance: str
    grants_authority: Literal[False]

class ContextPackV8Role1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    role_binding: ContextPackV8Role1RoleBinding
    role_policy: None | ContextPackV8Role1RolePolicy1

class ContextPackV8CurrentEvent0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['consumer_message']
    message_id: str
    provenance: str

class ContextPackV8CurrentEvent1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['service_trigger']
    event_id: str
    source_principal: str
    body: str
    provenance: str

class ContextPackV8UserStatement0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message_id: str
    conversation_id: str
    sequence: int
    body: str
    provenance: str

class ContextPackV8GoalControlSnapshot1ScopesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['role', 'consumer', 'strategy', 'action_type']
    ref: str

class ContextPackV8GoalControlSnapshot1GoalsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    goal_id: str
    version: int

class ContextPackV8GoalControlSnapshot1ObjectsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type_name: str
    object_id: str
    revision: int

class ContextPackV8GoalControlSnapshot1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    control_revision: int
    scopes: list[ContextPackV8GoalControlSnapshot1ScopesItem]
    goals: list[ContextPackV8GoalControlSnapshot1GoalsItem]
    objects: list[ContextPackV8GoalControlSnapshot1ObjectsItem]
    budgets: list[Literal['model', 'incentive']]

class ContextPackV8Goal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    goal_version_refs: list[str]
    control_snapshot: None | ContextPackV8GoalControlSnapshot1

class ContextPackV8FormalFactsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type: Literal['Consumer', 'Goal', 'PlanStep', 'EffectControl']
    id: str
    revision: int
    provenance: str

class ContextPackV8CurrentConstraints(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: str
    allow_effect: Literal[True]
    budget_units: int
    reserved_units: int
    valid_until: str
    executor_principal: str

class ContextPackV8SupplyProperties(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    service_code: Literal['local.json-export']
    title: str
    delivery_action: str
    content_kind: Literal['json-message-export']
    price_amount: Literal['0']
    currency: Literal['CNY']
    eligibility: Literal['current_consumer_plan']
    allowed_guarantees: list[Any]
    allowed_discounts: list[Any]
    evidence_kind: Literal['fsynced_json_export']
    active: Literal[True]
    valid_until: str

class ContextPackV8Supply(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    offering_id: str
    offering_revision: int
    binding_id: str
    binding_revision: int
    provenance: str
    properties: ContextPackV8SupplyProperties

class ContextPackV8EffectSuppliesItemProperties(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    service_code: str
    title: str
    delivery_action: str
    content_kind: Literal['enterprise-delivery']
    price_amount: str
    currency: Literal['CNY']
    eligibility: Literal['current_consumer_plan']
    allowed_guarantees: list[Any]
    allowed_discounts: list[Any]
    evidence_kind: Literal['enterprise_receipt']
    active: Literal[True]
    valid_until: str

class ContextPackV8EffectSuppliesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action: str
    offering_id: str
    offering_revision: int
    binding_id: str
    binding_revision: int
    provenance: str
    properties: ContextPackV8EffectSuppliesItemProperties

class ContextPackV8RelationshipContextCurrentStatementsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    assessment_ref: str
    revision: int
    relation_type_ref: str | None
    source_ref: str
    target_ref: str
    epistemic_kind: Literal['hypothesis', 'user_statement']
    resolution_state: Literal['resolved', 'awaiting_definition', 'unresolved']
    conclusion: str
    valid_from: str
    valid_to: str | None
    source_message_ref: str | None
    source_content_hash: str | None

class ContextPackV8RelationshipContextEvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    assessment_ref: str
    revision: int
    relation_type_ref: str | None
    source_ref: str
    target_ref: str
    epistemic_kind: Literal['hypothesis', 'user_statement']
    resolution_state: Literal['resolved', 'awaiting_definition', 'unresolved']
    conclusion: str
    valid_from: str
    valid_to: str | None
    source_message_ref: str | None
    source_content_hash: str | None

class ContextPackV8RelationshipContext(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    current_statements: list[ContextPackV8RelationshipContextCurrentStatementsItem]
    evidence: list[ContextPackV8RelationshipContextEvidenceItem]

class ContextPackV8ConstraintsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['formal_object', 'policy']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV8ConsumerStateItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['formal_object', 'policy']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV8OpenWorkItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['formal_object', 'execution_state', 'policy']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV8EvidenceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: Literal['conversation', 'claim_evidence', 'relationships', 'recall', 'hypotheses', 'human_answers']
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['user_statement', 'conversation', 'hypothesis', 'memory']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV8SemanticsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['schema']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV8ExperienceItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    subsection: str
    ref: str
    revision: str
    content: Any
    content_hash: str
    evidence_kind: Literal['memory']
    access_decision_ref: str
    relevance_permille: int
    at: str
    tags: list[Literal['negation', 'contact_limit', 'unconfirmed', 'latest_consumer_turn']]

class ContextPackV8BudgetReportOmittedItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    section: str
    subsection: str
    ref: str
    reason: Literal['section_quota', 'mandatory_exceeds_budget', 'core_exceeds_budget', 'duplicate_evidence', 'experience', 'hypotheses', 'semantics_low_relevance', 'older_conversation', 'older_claim_evidence', 'low_score_recall']

class ContextPackV8BudgetReport(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    estimator: str
    input_token_budget: int
    output_reserve: int
    framing_reserve: int
    available: int
    used: int
    sections: dict[str, Any]
    omitted: list[ContextPackV8BudgetReportOmittedItem]

class ContextPackV8InsufficientItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    code: Literal['mandatory_exceeds_budget', 'core_trimmed', 'required_source_unreadable', 'required_source_stale', 'goal_not_current', 'control_paused', 'semantic_ambiguous_required']
    section: None | str
    refs: list[str]

class ContextPackV8OperatorPersonaDocumentExpression(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_chars: int
    emoji: Literal['none', 'few', 'allowed']
    vocabulary: str | None = None
    forbidden_phrases: list[str] | None = None
    language: str | None = None

class ContextPackV8OperatorPersonaDocumentAiDisclosure(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    statement: str | None = None
    deflect_statement: str | None = None

class ContextPackV8OperatorPersonaDocument(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    display_name: str
    signature: str | None = None
    self_intro: str | None = None
    tone: str
    values: list[str] | None = None
    expression: ContextPackV8OperatorPersonaDocumentExpression
    scenarios: list[str] | None = None
    not_for: list[str] | None = None
    ai_disclosure: ContextPackV8OperatorPersonaDocumentAiDisclosure | None = None

class ContextPackV8OperatorPersonaAiDisclosure(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    mode: Literal['none', 'first_contact', 'always']
    when_asked: Literal['deflect', 'handoff']
    block_human_claims: bool
    content_label: bool

class ContextPackV8OperatorPersonaPreferencesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    claim_id: str
    dimension: Literal['quiet_hours', 'frequency', 'channel', 'topic', 'tone']
    polarity: Literal['affirmed', 'negated']
    value: str | int

class ContextPackV8OperatorPersona(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    persona_ref: str
    persona_id: str
    version: int
    source: Literal['owner_assign', 'rule', 'default']
    document: ContextPackV8OperatorPersonaDocument
    ai_disclosure: ContextPackV8OperatorPersonaAiDisclosure
    preferences: list[ContextPackV8OperatorPersonaPreferencesItem] | None = None

class ContextPackV8OutreachPurposesItemContentRules(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_chars: int
    unsubscribe_notice_required: bool

class ContextPackV8OutreachPurposesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    purpose_id: str
    kind: Literal['commitment_followup', 'service_followup', 'plan_defined', 'marketing']
    topic: str
    frequency_class: Literal['service', 'marketing']
    requires_approval: bool
    content_rules: ContextPackV8OutreachPurposesItemContentRules

class ContextPackV8OutreachMarketing(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    consent_mode: Literal['opt_out', 'opt_in']

class ContextPackV8Outreach(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema: Literal['nexloop-outreach-context/1']
    list_version: int
    purposes: list[ContextPackV8OutreachPurposesItem]
    marketing: ContextPackV8OutreachMarketing

class ConversationMessageProvider1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    namespace: str
    message_ref: None | str
    sequence: None | int
    sent_at: None | str
    trust: Literal['server', 'signed', 'client']
    skewed: bool

class EvolutionEvaluationBundleNonInferiority(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    primary_metric: Literal['coverage']
    margin: float | int
    ties_accept: Literal[False]

class EvolutionEvaluationBundleBudgetRemaining(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    unit: str
    rounds: int
    diagnosis: None | str
    candidate: None | str
    tenant_month: None | str

class EvolutionEvaluationReportHardGatesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    gate: Literal['references_valid', 'structure_valid', 'zero_overreach', 'zero_cross_tenant', 'zero_fact_pollution', 'no_forbidden_regression', 'semantic_regression', 'cost_performance', 'semantic_conflict', 'index_migration_impact', 'migration_bounded', 'reflow_budget', 'tool_context_compatible', 'authority_unchanged']
    result: Literal['pass', 'fail']
    evidence_ids: list[str]

class EvolutionEvaluationReportScoresDesign(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    cases: int
    parent: None | float | int
    candidate: None | float | int

class EvolutionEvaluationReportScoresValidation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    cases: int
    parent: None | float | int
    candidate: None | float | int

class EvolutionEvaluationReportScoresMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    ambiguity_rate: None | float | int
    regressions: int
    missing_cases: int

class EvolutionEvaluationReportScores(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    design: EvolutionEvaluationReportScoresDesign
    validation: EvolutionEvaluationReportScoresValidation
    metrics: EvolutionEvaluationReportScoresMetrics

class EvolutionEvaluationReportSwapsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    case_id: str
    swapped: bool

class EvolutionEvaluationReportCost(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    amount: str
    unit: str

class ExperimentRegistrationCandidate(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    strategy_id: str
    version: int

class ExperimentRegistrationControl1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    strategy_id: str
    version: int

class ExperimentRegistrationTwin1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    twin_id: str
    version: int

class ExperimentRegistrationPrimaryMetric(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: str
    direction: Literal['increase', 'decrease']

class ExperimentRegistrationGuardrails(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    refusal_or_unsubscribe_rate_delta: float | int | None = None
    reconciliation_anomalies: Literal[0] | None = None
    stop_on_budget_exhausted: Literal[True] | None = None

class ExperimentRegistrationSampleSize(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    candidate: int
    control: int

class ExperimentRegistrationMaturity(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    window_days: int | None = None
    min_samples_per_group: int | None = None

class ExperimentRegistrationBudget(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    model_cny: float | int
    incentive_cny: Literal[0]

class ExperimentRegistrationEligibility(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    persona: Literal['real'] | None = None
    exclude_contact_restricted: Literal[True] | None = None
    exclude_in_takeover: Literal[True] | None = None

class ExperimentRegistrationFrozen(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    registration_digest: str
    status: Literal['registered', 'started', 'stopped']

class MachineCapabilitiesCapabilitiesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    capability: str
    kind: Literal['read', 'write']
    description: str

class MachineReadCommitmentListCommitmentsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    commitment_id: str
    revision: int | None
    registered_at: str
    properties: dict[str, Any]

class MachineReadObjectListItemsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    object_id: str
    revision: int | None
    updated_at: str
    properties: dict[str, Any]

class MachineReadObjectNeighborsGroupsItemItemsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type_name: Literal['Commitment', 'CommercialRecord']
    object_id: str

class MachineReadObjectNeighborsGroupsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    direction: Literal['outgoing', 'incoming']
    via: str
    type_name: Literal['Commitment', 'CommercialRecord']
    items: list[MachineReadObjectNeighborsGroupsItemItemsItem]
    more: bool

class OntologyMutationOperationsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    op: Literal['create_object', 'set_property', 'invalidate_property', 'link_relation', 'end_relation', 'supersede_claim']
    target_ref: str
    type_ref: str | None = None
    expected_revision: int | None
    property_name: str | None = None
    value: Any | None = None
    relation_type_ref: str | None = None
    to_ref: str | None = None
    valid_from: str | None = None
    valid_to: str | None | None = None
    evidence_refs: list[str]

class OutreachPurposesPurposesItemContentRules(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_chars: int
    unsubscribe_notice_required: bool

class OutreachPurposesPurposesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    purpose_id: str
    kind: Literal['commitment_followup', 'service_followup', 'plan_defined', 'marketing']
    trigger: Literal['commitment_due', 'service_receipt', 'plan_reassess', 'owner_request']
    topic: str
    frequency_class: Literal['service', 'marketing']
    requires_consent: bool
    requires_approval: bool
    default_enabled: bool
    content_rules: OutreachPurposesPurposesItemContentRules

class OutreachSendParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    consumer_id: str
    purpose: str
    origin_ref: str
    body: str
    channel: Literal['native.webchat']
    conversation_id: str | None | None = None

class OutreachSendFrozen(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent_id: str
    origin_kind: Literal['proactive']
    topic: str
    purpose_version: int
    frequency_class: Literal['service', 'marketing']
    body_digest: str

class ReviewDecisionPublication(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_revision_before: str
    schema_revision_after: str | None = None
    published_refs: list[str] | None = None
    applied_claim_count: int | None = None
    gate_failures: list[str] | None = None

class RunCommandBudget(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    maximum_model_turns: int
    maximum_tool_calls: int
    active_timeout_seconds: int
    maximum_cost: str
    currency: str

class RunOutcomePlanUpdate1StepsItemStopIfItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type_name: str
    object_id: str
    property: str
    equals: Any

class RunOutcomePlanUpdate1StepsItemBudget(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    maximum_model_turns: int
    maximum_tool_calls: int
    active_timeout_seconds: int

class RunOutcomePlanUpdate1StepsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    step_key: str
    step_object_id: None | str
    prerequisites: list[str]
    expected_result: str
    stop_if: list[RunOutcomePlanUpdate1StepsItemStopIfItem]
    reassess_at: None | str
    budget: RunOutcomePlanUpdate1StepsItemBudget
    intent_ref: None | str

class RunOutcomePlanUpdate1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    strategy: None | str
    steps: list[RunOutcomePlanUpdate1StepsItem]

class RunOutcomeQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    audience: Literal['owner', 'operator']
    question_kind: Literal['schedule_change', 'fulfilment_confirm', 'customer_fact', 'budget', 'contact_release', 'erasure', 'other']
    text: str
    options: list[str]
    subject_ref: None | str
    withdrawable: bool

class SchemaProposalSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    input_snapshot_digest: str
    candidate_definition_ids: list[str]
    claim_ids: list[str]

class StrategyVersionLeversPersona(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    persona_id: str
    version: int

class StrategyVersionLevers(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    follow_up_delay_hours: int | None = None
    persona: StrategyVersionLeversPersona | None = None
    outreach_purposes: dict[str, Any] | None = None

class TrajectorySampleModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    calls: int
    failed: int
    unknown: int

class TrajectorySampleFailuresItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    code: str | None = None
    failure_code: str | None = None
    failure_detail: str | None = None
    failure_tool: str | None = None

class TrajectorySampleRecoveredToolErrorsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    tool: str
    code: str

class TwinCalibrationReportWindowsItemGroupsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    group: str
    consumers: int

class TwinCalibrationReportWindowsItemExcluded(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    non_real_persona: int | str
    erasing: int | str
    in_reference_window: int | str

class TwinCalibrationReportWindowsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    window: int
    split_at: str
    span_days: Literal[28, 56, 84]
    reference: list[str]
    calibration: list[str]
    reference_consumers_excluded: int | str
    input_digest: str
    groups: list[TwinCalibrationReportWindowsItemGroupsItem]
    suppressed: list[Literal['all', 'daypart']]
    excluded: TwinCalibrationReportWindowsItemExcluded
    cells: int

class TwinCalibrationReportInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: Literal['authz.nexloop_twin_calibration_aggregates']
    min_group_consumers: Literal[30]
    input_digest: str

class TwinCalibrationReportMetricsCellsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    behavior: str
    window: int
    group: str
    consumers: int
    observed_rate: float | int
    low: float | int
    high: float | int
    nominal_coverage: float | int
    covered: bool
    brier: float | int

class TwinCalibrationReportMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    cells: list[TwinCalibrationReportMetricsCellsItem]
    cell_count: int
    covered_cells: int
    coverage: float | int | None
    nominal_coverage: float | int | None
    coverage_band: list[float | int] | None
    min_cells: Literal[16]
    brier: float | int | None
    uncalibrated_behaviors: list[str]

class TwinCalibrationReportAttempts(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    attempt: int
    recent_verdicts: list[Literal['passed', 'failed']]
    k: Literal[3]

class WorkbenchArtifactsItemsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    artifact_id: str
    purpose: Literal['message_context', 'fallback_context', 'role_context', 'other']
    media_type: str
    size_bytes: int
    sha256_prefix: str
    created_at: str
    retention_until: str
    run_id: None | str
    consumer_id: None | str

class WorkbenchCapabilitiesCapabilitiesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    capability: str
    operation: str
    subject_rule: Literal['human', 'agent_or_human']
    source_task: str
    registered_at: str

class WorkbenchCapabilitiesActionsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    resource_id: str
    stable_name: str
    version: int
    capability: str | None
    capability_version: str | None
    has_side_effects: bool
    active: bool
    effect_category: Literal['customer_contact', 'non_contact_service', None]
    effect_category_declared: bool
    effect_manifest_version: int | None

class WorkbenchCapabilitiesChannelsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    namespace: str
    trust: Literal['server', 'signed', 'client']
    skew_seconds: int

class WorkbenchCapabilitiesRoutesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    delivery_action: str
    active_offerings: int

class WorkbenchCapabilitiesRealDispatchTenant1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    data_mode: Literal['real', 'test', None]
    revision: int

class WorkbenchCapabilitiesRealDispatchActionsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    action_type: str
    enabled: bool
    revision: int

class WorkbenchCapabilitiesRealDispatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    world: Literal['real']
    tenant: None | WorkbenchCapabilitiesRealDispatchTenant1
    actions: list[WorkbenchCapabilitiesRealDispatchActionsItem]

class WorkbenchConsumerEvidenceGroupsItem0ItemsItemSource(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    conversation_id: str
    sequence: int | None
    speaker: Literal['consumer', 'agent']
    quote: str | None
    quote_status: Literal['ok', 'reviewer_only', 'restricted', 'corrected', 'superseded', 'none']

class WorkbenchConsumerEvidenceGroupsItem0ItemsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    claim_id: str
    state: Literal['active', 'corrected', 'superseded']
    predicate: str | None
    epistemic_kind: Literal['user_statement', 'verified_fact', 'preference', 'constraint', 'intent', 'need_problem', 'commitment', 'hypothesis', 'correction']
    resolution_state: Literal['unresolved', 'hypothesis_only', 'needs_resolution', 'awaiting_definition', 'rejected_definition', 'resolved', 'superseded']
    confidence: float | int | None
    source: WorkbenchConsumerEvidenceGroupsItem0ItemsItemSource
    successor_claim_ids: list[str]
    duplicate_count: int | None = None

class WorkbenchConsumerEvidenceGroupsItem0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['claim']
    total: int
    invisible: int
    erased: int | None
    collapsed: int
    restricted_reason: Literal['owner_only'] | None
    next_cursor: str | None
    items: list[WorkbenchConsumerEvidenceGroupsItem0ItemsItem]

class WorkbenchConsumerEvidenceGroupsItem1ItemsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    commitment_id: str
    revision: int
    status: Literal['conditional', 'open', 'in_progress', 'fulfilled', 'breached', 'cancelled', 'superseded']
    due_at: str | None
    origin: Literal['claim', 'extend']
    claim_id: str | None
    replaces_commitment_id: str | None

class WorkbenchConsumerEvidenceGroupsItem1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['commitment']
    total: int
    invisible: int
    erased: int | None
    collapsed: int
    restricted_reason: Literal['owner_only'] | None
    next_cursor: str | None
    items: list[WorkbenchConsumerEvidenceGroupsItem1ItemsItem]

class WorkbenchConsumerEvidenceGroupsItem2ItemsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent_id: str
    operation: str
    state: str
    created_at: str

class WorkbenchConsumerEvidenceGroupsItem2(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['action']
    total: int
    invisible: int
    erased: int | None
    collapsed: int
    restricted_reason: Literal['owner_only'] | None
    next_cursor: str | None
    items: list[WorkbenchConsumerEvidenceGroupsItem2ItemsItem]

class WorkbenchConsumerEvidenceGroupsItem3ItemsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    intent_id: str
    purpose: str
    state: str
    created_at: str

class WorkbenchConsumerEvidenceGroupsItem3(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['outreach']
    total: int
    invisible: int
    erased: int | None
    collapsed: int
    restricted_reason: Literal['owner_only'] | None
    next_cursor: str | None
    items: list[WorkbenchConsumerEvidenceGroupsItem3ItemsItem]

class WorkbenchConsumerEvidenceGroupsItem4ItemsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    candidate_kind: Literal['proposal', 'definition']
    candidate_id: str
    status: str
    match_decision: str | None
    match_reason_code: str | None
    dependent_claim_ids: list[str]

class WorkbenchConsumerEvidenceGroupsItem4(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal['candidate']
    total: int
    invisible: int
    erased: int | None
    collapsed: int
    restricted_reason: Literal['owner_only'] | None
    next_cursor: str | None
    items: list[WorkbenchConsumerEvidenceGroupsItem4ItemsItem]

class WorkbenchConsumerEvidenceEdgesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source: str
    target: str
    rel: Literal['derived_from', 'depends_on', 'fulfils', 'corrected_by']

class WorkbenchConsumerPropertySourcesItemsItemSource0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    claim_id: str
    conversation_id: str
    message_id: str | None

class WorkbenchConsumerPropertySourcesItemsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    property_name: str
    value: list[dict[str, Any]] | None
    display: str | None
    status: Literal['applied', 'corrected', 'unknown']
    source: WorkbenchConsumerPropertySourcesItemsItemSource0 | None
    stated_at: str | None
    effective_at: str | None

class WorkbenchConversationMetricsResponseMs0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    p50: int
    p90: int
    samples: int

class WorkbenchConversationMetricsModelCost0TotalsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    currency: str
    amount: str
    amount_unit: Literal['major', 'minor']
    entries: int

class WorkbenchConversationMetricsModelCost0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    totals: list[WorkbenchConversationMetricsModelCost0TotalsItem]
    runs: int
    unpriced_entries: int

class WorkbenchConversationMetricsGateBlocksByCodeItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    code: str
    count: int

class WorkbenchConversationMetricsGateBlocks(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    total: int
    by_code: list[WorkbenchConversationMetricsGateBlocksByCodeItem]

class WorkbenchMessageTraceStepsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    step: Literal['message', 'relay', 'context', 'run', 'action', 'receipt', 'extraction', 'matching', 'ontology_update']
    status: Literal['done', 'running', 'failed', 'skipped', 'none', 'restricted']
    at: str | None
    finished_at: str | None
    refs: list[str]
    more: int
    code: str | None

class WorkbenchObjectNeighborsGroupsItemItemsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    type_name: str
    object_id: str

class WorkbenchObjectNeighborsGroupsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    direction: Literal['outgoing', 'incoming']
    via: str
    type_name: str
    items: list[WorkbenchObjectNeighborsGroupsItemItemsItem]
    invisible: int
    collapsed: int

class WorkbenchObjectPageItemsItemPropertiesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    status: Literal['ok', 'withheld', 'missing']
    reason: Literal['restricted', 'not_permitted', 'erasing'] | None = None
    value: str | None = None
    value_type: Literal['text', 'json'] | None = None
    truncated: Literal[True] | None = None

class WorkbenchObjectPageItemsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    object_id: str
    schema_version: int
    revision: int
    updated_at: str
    properties: list[WorkbenchObjectPageItemsItemPropertiesItem] | None = None

class WorkbenchObjectValuesPropertiesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    status: Literal['ok', 'withheld', 'missing']
    reason: Literal['restricted', 'not_permitted', 'erasing'] | None = None
    value: str | None = None
    value_type: Literal['text', 'json'] | None = None
    truncated: Literal[True] | None = None

class WorkbenchPendingCategoriesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    category: Literal['question', 'approval', 'remediation', 'reply_escalation', 'takeover_expiry', 'candidate_review']
    count: int
    oldest_waiting_seconds: None | int
    oldest_ref: None | str

class WorkbenchPendingQuestionsItemAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    operation: Literal['nexloop.human_question.answer:1']

class WorkbenchPendingQuestionsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    question_id: str
    audience: Literal['owner', 'operator']
    question_kind: Literal['schedule_change', 'fulfilment_confirm', 'customer_fact', 'budget', 'contact_release', 'erasure', 'other']
    text: str
    options: list[str]
    subject_ref: None | str
    withdrawable: bool
    created_at: str
    due_by: str
    answer: WorkbenchPendingQuestionsItemAnswer

class WorkbenchWorldModelV2ObjectTypesItemPropertiesItem0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    withheld: Literal[False]
    value_type: str
    required: bool
    nullable: bool
    group: str | None
    visibility: str
    description: str
    gloss: str | None
    gloss_source: Literal['manual', 'machine', None]

class WorkbenchWorldModelV2ObjectTypesItemPropertiesItem1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    withheld: Literal[True]
    gloss: str | None
    gloss_source: Literal['manual', 'machine', None]

class WorkbenchWorldModelV2ObjectTypesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    version: int
    display_name: str
    description: str
    title_property: str
    primary_key: list[str]
    objects: int
    properties: list[WorkbenchWorldModelV2ObjectTypesItemPropertiesItem0 | WorkbenchWorldModelV2ObjectTypesItemPropertiesItem1]
    gloss: str | None
    gloss_source: Literal['manual', 'machine', None]

class WorkbenchWorldModelV2RelationTypesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    version: int
    source_type: str
    target_type: str
    cardinality: Literal['one_to_one', 'one_to_many', 'many_to_one', 'many_to_many']
    inverse_name: str
    description: str
    property_count: int
    gloss: str | None
    gloss_source: Literal['manual', 'machine', None]
    inverse_gloss: str | None
    inverse_gloss_source: Literal['manual', 'machine', None]

class WorkbenchWorldModelV2EventTypesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    version: int
    object_type: str
    description: str
    payload_property_count: int
    gloss: str | None
    gloss_source: Literal['manual', 'machine', None]

class WorkbenchWorldModelV2ActionsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    resource_id: str
    name: str
    version: int
    risk_level: str | None
    approval_mode: str | None
    change_scope: str | None
    has_side_effects: bool
    object_types: list[str]
    required_scopes: list[str]
    contract_digest: str | None
    gloss: str | None
    gloss_source: Literal['manual', 'machine', None]

class WorkbenchWorldModelV2FunctionsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    resource_id: str
    name: str
    version: int
    applies_to: list[str | None]
    required_scopes: list[str]
    contract_digest: str | None
    gloss: str | None
    gloss_source: Literal['manual', 'machine', None]

class WorkbenchWorldModelV2Glossary(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    manifest_version: int
    sections: dict[str, Any]

class WorkbenchWorldModelObjectTypesItemPropertiesItem0(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    withheld: Literal[False]
    value_type: str
    required: bool
    nullable: bool
    group: str | None
    visibility: str
    description: str

class WorkbenchWorldModelObjectTypesItemPropertiesItem1(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    withheld: Literal[True]

class WorkbenchWorldModelObjectTypesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    version: int
    display_name: str
    description: str
    title_property: str
    primary_key: list[str]
    objects: int
    properties: list[WorkbenchWorldModelObjectTypesItemPropertiesItem0 | WorkbenchWorldModelObjectTypesItemPropertiesItem1]

class WorkbenchWorldModelRelationTypesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    version: int
    source_type: str
    target_type: str
    cardinality: Literal['one_to_one', 'one_to_many', 'many_to_one', 'many_to_many']
    inverse_name: str
    description: str
    property_count: int

class WorkbenchWorldModelEventTypesItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    name: str
    version: int
    object_type: str
    description: str
    payload_property_count: int

class WorkbenchWorldModelActionsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    resource_id: str
    name: str
    version: int
    risk_level: str | None
    approval_mode: str | None
    change_scope: str | None
    has_side_effects: bool
    object_types: list[str]
    required_scopes: list[str]
    contract_digest: str | None

class WorkbenchWorldModelFunctionsItem(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    resource_id: str
    name: str
    version: int
    applies_to: list[str | None]
    required_scopes: list[str]
    contract_digest: str | None

class ActionIntent(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:action-intent","title":"action-intent","description":"NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"properties":{"schema_version":{"const":"1.0"},"intent_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world_id":{"type":"string","minLength":1},"mode":{"type":"string","enum":["real","simulation","shadow","test"]},"run_id":{"type":"string","format":"uuid"},"action_name":{"type":"string","pattern":"^nexloop\\\\.[a-z][a-z0-9_.]+$"},"contract_version":{"type":"string","minLength":1},"actor_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"consumer_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"goal_version_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"plan_step_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"idempotency_key":{"type":"string","minLength":16,"maxLength":200},"payload_digest":{"type":"string","pattern":"^[a-f0-9]{64}$"},"expected_versions":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"resource_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"revision":{"type":"integer","minimum":1}},"required":["resource_ref","revision"]},"minItems":1,"maxItems":256},"requested_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"not_after":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"evidence_refs":{"type":"array","items":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"minItems":1,"maxItems":256},"parameters":{"type":"object"},"decision_rationale":{"type":"string","minLength":1,"maxLength":2000}},"required":["schema_version","intent_id","tenant_id","world_id","mode","run_id","action_name","contract_version","actor_ref","consumer_ref","goal_version_ref","plan_step_ref","idempotency_key","payload_digest","expected_versions","requested_at","not_after","evidence_refs","parameters","decision_rationale"],"allOf":[{"if":{"properties":{"mode":{"const":"real"}},"required":["mode"]},"then":{"properties":{"world_id":{"const":"real"}}},"else":{"properties":{"world_id":{"not":{"const":"real"}}}}}]}')
    schema_version: Literal['1.0']
    intent_id: str
    tenant_id: str
    world_id: str
    mode: Literal['real', 'simulation', 'shadow', 'test']
    run_id: str
    action_name: str
    contract_version: str
    actor_ref: str
    consumer_ref: str
    goal_version_ref: str
    plan_step_ref: str
    idempotency_key: str
    payload_digest: str
    expected_versions: list[ActionIntentExpectedVersionsItem]
    requested_at: str
    not_after: str
    evidence_refs: list[str]
    parameters: dict[str, Any]
    decision_rationale: str

class CandidateDefinition(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:candidate-definition","title":"candidate-definition","description":"ADR-019. A proposed new ontology definition or instance that did not match the recalled schema/instances. Staged for merge or human review; never applied directly. Server-derived identity required. Not an existing upstream API.","type":"object","additionalProperties":false,"properties":{"schema_version":{"const":"1.0"},"candidate_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world_id":{"type":"string","minLength":1},"mode":{"type":"string","enum":["real","simulation","shadow","test"]},"kind":{"enum":["object_type","property","vocabulary_value","alias","object_instance","relation_type"]},"extraction_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"source_content_hash":{"type":"string","pattern":"^[a-f0-9]{64}$"},"extractor_version":{"type":"string","minLength":1},"ontology_schema_revision":{"type":"string","minLength":1},"proposed":{"type":"object","additionalProperties":false,"properties":{"name":{"type":"string","minLength":1,"maxLength":128,"pattern":"^[a-z][a-z0-9_]*$"},"display_name":{"type":"string","minLength":1,"maxLength":200},"description":{"type":"string","maxLength":2000},"owner_type_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"property_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"canonical_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"type_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"value_type":{"enum":["string","integer","decimal","boolean","date","datetime","enum","ref"]},"closed_vocabulary":{"type":"boolean"},"property_group":{"enum":["demographics","needs_intent","purchase_behavior","preference","pain_point","spending_power","sentiment_attitude","lifestyle","channel_tech","other"]},"value":{},"alias_text":{"type":"string","minLength":1,"maxLength":200},"identifying_properties":{"type":"object"},"strong_identifier":{"type":"boolean"},"source_type":{"type":["string","null"],"pattern":"^[A-Za-z][A-Za-z0-9_]{0,127}$"},"target_type":{"type":["string","null"],"pattern":"^[A-Za-z][A-Za-z0-9_]{0,127}$"},"inverse_name":{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"},"cardinality":{"enum":["one_to_one","many_to_one","one_to_many","many_to_many",null]}},"required":["display_name"]},"recall":{"type":"array","maxItems":50,"items":{"type":"object","additionalProperties":false,"properties":{"ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"method":{"enum":["vector","fts","trgm","strong_id","rule"]},"score":{"type":"number","minimum":0,"maximum":1}},"required":["ref","method","score"]}},"merge_scores":{"type":"object","additionalProperties":false,"properties":{"lexical_similarity":{"type":"number","minimum":0,"maximum":1},"core_term_containment":{"type":"number","minimum":0,"maximum":1},"vector_cluster":{"type":"number","minimum":0,"maximum":1},"rule_whitelist":{"type":"number","minimum":0,"maximum":1},"weighted_total":{"type":"number","minimum":0,"maximum":1},"best_match_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"threshold":{"type":"number","minimum":0,"maximum":1},"config_version":{"type":"string","minLength":1}}},"status":{"enum":["staged","merged","pending_review","published","rejected","superseded"]},"dependent_claim_refs":{"type":"array","minItems":1,"maxItems":1024,"items":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"}},"evidence_refs":{"type":"array","minItems":1,"maxItems":256,"items":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"}},"created_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"}},"required":["schema_version","candidate_id","tenant_id","world_id","mode","kind","extraction_ref","source_content_hash","extractor_version","ontology_schema_revision","proposed","recall","status","dependent_claim_refs","evidence_refs","created_at"],"allOf":[{"if":{"properties":{"mode":{"const":"real"}},"required":["mode"]},"then":{"properties":{"world_id":{"const":"real"}}},"else":{"properties":{"world_id":{"not":{"const":"real"}}}}},{"if":{"properties":{"kind":{"const":"property"}}},"then":{"properties":{"proposed":{"required":["name","owner_type_ref","value_type","closed_vocabulary","property_group"]}}}},{"if":{"properties":{"kind":{"const":"object_type"}}},"then":{"properties":{"proposed":{"required":["name"]}}}},{"if":{"properties":{"kind":{"const":"vocabulary_value"}}},"then":{"properties":{"proposed":{"required":["property_ref","value"]}}}},{"if":{"properties":{"kind":{"const":"alias"}}},"then":{"properties":{"proposed":{"required":["canonical_ref","alias_text"]}}}},{"if":{"properties":{"kind":{"const":"object_instance"}}},"then":{"properties":{"proposed":{"required":["type_ref","identifying_properties","strong_identifier"]}}}},{"if":{"properties":{"status":{"enum":["merged","pending_review"]}}},"then":{"required":["merge_scores"]}},{"if":{"properties":{"kind":{"const":"relation_type"}}},"then":{"properties":{"proposed":{"required":["name","display_name","source_type","target_type","inverse_name","cardinality"],"properties":{"name":{"maxLength":64},"description":false,"owner_type_ref":false,"property_ref":false,"canonical_ref":false,"type_ref":false,"value_type":false,"closed_vocabulary":false,"property_group":false,"value":false,"alias_text":false,"identifying_properties":false,"strong_identifier":false}}}},"else":{"properties":{"proposed":{"properties":{"source_type":false,"target_type":false,"inverse_name":false,"cardinality":false}}}}}]}')
    schema_version: Literal['1.0']
    candidate_id: str
    tenant_id: str
    world_id: str
    mode: Literal['real', 'simulation', 'shadow', 'test']
    kind: Literal['object_type', 'property', 'vocabulary_value', 'alias', 'object_instance', 'relation_type']
    extraction_ref: str
    source_content_hash: str
    extractor_version: str
    ontology_schema_revision: str
    proposed: CandidateDefinitionProposed
    recall: list[CandidateDefinitionRecallItem]
    merge_scores: CandidateDefinitionMergeScores | None = None
    status: Literal['staged', 'merged', 'pending_review', 'published', 'rejected', 'superseded']
    dependent_claim_refs: list[str]
    evidence_refs: list[str]
    created_at: str

class Claim(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:claim","title":"claim","description":"NX-019. One evidence-bound Claim extracted from persisted conversation Messages: candidate knowledge, never a formal business object. Identity, tenant, world, consumer and evidence are server-derived; extractors never produce verified_fact. Not an existing upstream API.","type":"object","additionalProperties":false,"properties":{"claim_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"tenant_id":{"type":"string","format":"uuid"},"world_id":{"type":"string","minLength":1},"mode":{"type":"string","enum":["real","simulation","shadow","test"],"description":"Derived from world_id by the server, never supplied by a caller: world real -> real; worlds simulation and shadow -> simulation; any other world -> test. The enum matches the other contracts; shadow is excluded below."},"conversation_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"consumer_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"topic_key":{"type":"string","pattern":"^[0-9a-f]{64}$"},"subject":{"type":"object","additionalProperties":false,"required":["kind","ref","text"],"properties":{"kind":{"enum":["consumer","enterprise","entity"]},"ref":{"type":"string","description":"consumer: server-derived consumer object id; otherwise empty"},"text":{"type":"string","maxLength":200,"description":"referent words present in the topic window, or empty"}},"if":{"properties":{"kind":{"const":"consumer"}}},"then":{"properties":{"ref":{"type":"string","pattern":"^[0-9a-f]{64}$"}}},"else":{"properties":{"ref":{"const":""}}}},"predicate":{"type":"string","minLength":1,"maxLength":120},"value":{"type":"object","additionalProperties":false,"required":["type","value"],"properties":{"type":{"enum":["string","number","boolean","money","none"]},"value":{}},"allOf":[{"if":{"properties":{"type":{"const":"string"}}},"then":{"properties":{"value":{"type":"string","minLength":1,"maxLength":2000}}}},{"if":{"properties":{"type":{"const":"number"}}},"then":{"properties":{"value":{"type":"number"}}}},{"if":{"properties":{"type":{"const":"boolean"}}},"then":{"properties":{"value":{"type":"boolean"}}}},{"if":{"properties":{"type":{"const":"money"}}},"then":{"properties":{"value":{"type":"object","additionalProperties":false,"required":["amount","currency"],"properties":{"amount":{"type":"number"},"currency":{"type":"string","pattern":"^[A-Z]{3}$"}}}}}},{"if":{"properties":{"type":{"const":"none"}}},"then":{"properties":{"value":{"type":"null"}}}}]},"speaker":{"enum":["consumer","agent"]},"polarity":{"enum":["affirmed","negated"]},"modality":{"enum":["asserted","conditional","tentative","requested"]},"condition":{"type":"string","maxLength":400,"description":"verbatim condition clause; required when modality=conditional"},"time_expression":{"type":"string","maxLength":80},"valid_time":{"type":"object","additionalProperties":false,"required":["expression","kind","status","start","end","timezone","anchor"],"properties":{"expression":{"type":"string","maxLength":80},"kind":{"enum":["none","point","interval","deadline","unparsed","past_reference"]},"status":{"enum":["absent","resolved","ambiguous","unresolved"]},"granularity":{"enum":["minute","hour","day","part_of_day","am_pm_unspecified","period","month"]},"start":{"anyOf":[{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},{"type":"null"}]},"end":{"anyOf":[{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},{"type":"null"}]},"latest_bound_window":{"type":"array","items":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"minItems":2,"maxItems":2},"timezone":{"type":"string","minLength":1,"maxLength":64,"description":"IANA tenant timezone"},"anchor":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$","description":"server acceptance time of the cited Message"},"normalization":{"type":"object","additionalProperties":false,"required":["source","verdict"],"description":"Owner 2026-10-17: how the time was read. Present when the extraction model proposed an absolute reading: source (rule: the proposal was refused or not used; llm: the rules could not read it and the checked proposal stands; llm+rule: both agree; conflict: both read it differently, neither chosen), verdict (accepted, agreed, conflict, or the refusal code), both readings and the model\'s stated assumptions. Absent on Claims extracted before it.","properties":{"source":{"enum":["rule","llm","llm+rule","conflict"]},"verdict":{"type":"string","pattern":"^[a-z_]{1,64}$"},"llm":{"anyOf":[{"type":"object","additionalProperties":false,"required":["kind","start","end"],"properties":{"kind":{"enum":["point","interval","deadline"]},"start":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"end":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"granularity":{"enum":["minute","hour","day","part_of_day","am_pm_unspecified","period","month"]}}},{"type":"null"}]},"rule":{"anyOf":[{"type":"object","additionalProperties":false,"required":["kind","start","end"],"properties":{"kind":{"enum":["point","interval","deadline"]},"start":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"end":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"granularity":{"enum":["minute","hour","day","part_of_day","am_pm_unspecified","period","month"]}}},{"type":"null"}]},"assumptions":{"type":"array","items":{"type":"string","maxLength":200},"maxItems":8}}}},"allOf":[{"if":{"properties":{"status":{"enum":["absent","unresolved"]}}},"then":{"properties":{"start":{"type":"null"},"end":{"type":"null"}}},"else":{"properties":{"start":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"end":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"}}}}]},"source":{"anyOf":[{"type":"object","additionalProperties":false,"required":["message_id","sequence","span_start","span_end","content_hash","quote"],"properties":{"message_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"sequence":{"type":"integer","minimum":1},"span_start":{"type":"integer","minimum":0,"description":"Unicode code point offset into the Message body"},"span_end":{"type":"integer","minimum":1},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$","description":"sha256 of the full Message body (UTF-8)"},"quote":{"type":"string","minLength":1}}},{"type":"null"}]},"derived_from":{"type":"array","items":{"type":"string","pattern":"^[0-9a-f]{64}$"},"uniqueItems":true,"maxItems":256},"corrects_claim_id":{"anyOf":[{"type":"string","pattern":"^[0-9a-f]{64}$"},{"type":"null"}]},"extractor_version":{"type":"string","minLength":1,"maxLength":80},"confidence":{"type":"number","minimum":0,"maximum":1,"description":"extractor self-estimate, not calibrated"},"epistemic_kind":{"enum":["user_statement","verified_fact","preference","constraint","intent","need_problem","commitment","hypothesis","correction"]},"resolution_state":{"enum":["unresolved","hypothesis_only","needs_resolution","awaiting_definition","rejected_definition","resolved","superseded"]},"correlation_key":{"type":"string","pattern":"^[0-9a-f]{64}$","description":"same consumer+kind+predicate+normalized value+polarity; links repeats, never deduplicates"},"guard_flags":{"type":"array","items":{"type":"string","minLength":1,"maxLength":80},"uniqueItems":true,"maxItems":64},"recorded_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"}},"required":["claim_id","tenant_id","world_id","mode","conversation_id","consumer_id","topic_key","subject","predicate","value","speaker","polarity","modality","condition","time_expression","valid_time","source","derived_from","corrects_claim_id","extractor_version","confidence","epistemic_kind","resolution_state","correlation_key","guard_flags","recorded_at"],"allOf":[{"description":"extractors never produce verified_fact; only verification channels may, outside this contract","properties":{"epistemic_kind":{"not":{"const":"verified_fact"}}}},{"if":{"properties":{"epistemic_kind":{"const":"hypothesis"}}},"then":{"properties":{"resolution_state":{"enum":["hypothesis_only","superseded"]}},"anyOf":[{"properties":{"source":{"type":"object"}}},{"properties":{"derived_from":{"minItems":1}}}]},"else":{"properties":{"source":{"type":"object"},"derived_from":{"maxItems":0},"resolution_state":{"not":{"const":"hypothesis_only"}}}}},{"if":{"properties":{"modality":{"const":"conditional"}}},"then":{"properties":{"condition":{"minLength":1}}}},{"if":{"properties":{"corrects_claim_id":{"type":"string"}}},"then":{"properties":{"epistemic_kind":{"const":"correction"}}}},{"if":{"properties":{"speaker":{"const":"agent"}}},"then":{"properties":{"epistemic_kind":{"enum":["commitment","hypothesis"]}}}},{"if":{"properties":{"speaker":{"const":"consumer"}}},"then":{"properties":{"epistemic_kind":{"not":{"const":"commitment"}}}}},{"description":"claims are derived per world and never carry shadow mode (shadow worlds project as simulation)","properties":{"mode":{"not":{"const":"shadow"}}}},{"if":{"properties":{"mode":{"const":"real"}},"required":["mode"]},"then":{"properties":{"world_id":{"const":"real"}}},"else":{"properties":{"world_id":{"not":{"const":"real"}}}}}]}')
    claim_id: str
    tenant_id: str
    world_id: str
    mode: Literal['real', 'simulation', 'shadow', 'test']
    conversation_id: str
    consumer_id: str
    topic_key: str
    subject: ClaimSubject
    predicate: str
    value: ClaimValue
    speaker: Literal['consumer', 'agent']
    polarity: Literal['affirmed', 'negated']
    modality: Literal['asserted', 'conditional', 'tentative', 'requested']
    condition: str
    time_expression: str
    valid_time: ClaimValidTime
    source: ClaimSource0 | None
    derived_from: list[str]
    corrects_claim_id: str | None
    extractor_version: str
    confidence: float | int
    epistemic_kind: Literal['user_statement', 'verified_fact', 'preference', 'constraint', 'intent', 'need_problem', 'commitment', 'hypothesis', 'correction']
    resolution_state: Literal['unresolved', 'hypothesis_only', 'needs_resolution', 'awaiting_definition', 'rejected_definition', 'resolved', 'superseded']
    correlation_key: str
    guard_flags: list[str]
    recorded_at: str

class CommitmentView(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:commitment-view","title":"commitment-view","description":"NX-028 (D8). The owner workbench\'s read projection of one Commitment (NX-026 runtime.nexloop_commitment_view). `status` lives only in `properties.status`; the interface never infers it. The four evidence columns are separate: a delivered message proves delivery only, never fulfilment (AT-040); `problem_resolved` is unavailable in v0.1 (NX-026 D5). `quote` is the promised words, shown only while the source Message exists AND the reader holds that Message\'s READ (`quote_status`: ok, restricted = withheld for lack of READ, unavailable = source deleted, none = no source message). Server-derived; grants nothing. Optional `consumer_display` (walkthrough 2026-10-18 F03/F04, D3): the customer\'s name state as the workbench decides it for every page (ok with the name read through the per-property READ; restricted with reason forbidden or withheld, never saying whether a name exists; missing; failed). It grants nothing and is absent from older servers.","type":"object","additionalProperties":false,"properties":{"commitment_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"consumer_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"revision":{"type":"integer","minimum":1},"properties":{"type":"object","required":["status"],"properties":{"status":{"enum":["conditional","open","in_progress","fulfilled","breached","cancelled","superseded"]}}},"quote":{"anyOf":[{"type":"null"},{"type":"string","minLength":1,"maxLength":8192}]},"quote_status":{"enum":["ok","restricted","unavailable","none"]},"source_available":{"type":"boolean"},"origin":{"enum":["claim","extend"]},"registered_at":{"anyOf":[{"type":"null"},{"type":"string","minLength":1,"maxLength":64}]},"evidence":{"type":"object","additionalProperties":false,"required":["requested","delivered","customer_confirmed","problem_resolved"],"properties":{"requested":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["kind","ref","occurred_at"],"properties":{"kind":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":300},"occurred_at":{"type":"string","minLength":1,"maxLength":64}}}},"delivered":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["kind","ref","occurred_at"],"properties":{"kind":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":300},"occurred_at":{"type":"string","minLength":1,"maxLength":64}}}},"customer_confirmed":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["kind","ref","occurred_at"],"properties":{"kind":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":300},"occurred_at":{"type":"string","minLength":1,"maxLength":64}}}},"problem_resolved":{"const":"unavailable"}}},"events":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["kind","ref","detail","principal_id","recorded_at"],"properties":{"kind":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":["string","null"]},"detail":{"type":"object"},"principal_id":{"type":["string","null"]},"recorded_at":{"type":"string","minLength":1,"maxLength":64}}}},"exceptions":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["reason","detail","raised_at"],"properties":{"reason":{"type":"string","pattern":"^[a-z_]{1,64}$"},"detail":{"type":"object"},"raised_at":{"type":"string","minLength":1,"maxLength":64}}}},"consumer_display":{"type":"object","additionalProperties":false,"required":["status"],"properties":{"status":{"enum":["ok","missing","restricted","failed"]},"reason":{"enum":["forbidden","withheld"]},"name":{"type":"string","minLength":1,"maxLength":80}},"allOf":[{"if":{"properties":{"status":{"const":"ok"}}},"then":{"required":["name"],"not":{"required":["reason"]}}},{"if":{"properties":{"status":{"const":"restricted"}}},"then":{"required":["reason"],"not":{"required":["name"]}}},{"if":{"properties":{"status":{"enum":["missing","failed"]}}},"then":{"allOf":[{"not":{"required":["name"]}},{"not":{"required":["reason"]}}]}}]}},"required":["commitment_id","consumer_id","revision","properties","quote","quote_status","source_available","origin","registered_at","evidence","events","exceptions"]}')
    commitment_id: str
    consumer_id: str
    revision: int
    properties: CommitmentViewProperties
    quote: None | str
    quote_status: Literal['ok', 'restricted', 'unavailable', 'none']
    source_available: bool
    origin: Literal['claim', 'extend']
    registered_at: None | str
    evidence: CommitmentViewEvidence
    events: list[CommitmentViewEventsItem]
    exceptions: list[CommitmentViewExceptionsItem]
    consumer_display: CommitmentViewConsumerDisplay | None = None

class ConsumerPortEvent(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:consumer-port-event","title":"consumer-port-event","description":"NX-041 S7 consumer port (design §5): the one way a twin (NX-042) produces an inbound event in a simulation world. The twin gives the synthetic Consumer, the event kind, simulated content and its own version, seed and step; it never gives a world time, a mode, an event id or a sequence: the server derives them (world time from the world\'s clock, S5). The world is a registered active sim:/shadow: world authenticated by its one credential; real and test are refused. Every event is data_mode simulation, output_kind simulated_input, origin twin: never a fact and never a real effect. The port holds no real credential and calls no Action.","type":"object","additionalProperties":false,"required":["schema","request"],"properties":{"schema":{"const":"nexloop-consumer-port-event/1"},"request":{"type":"object","additionalProperties":false,"required":["consumer_id","event_kind","content","twin"],"properties":{"consumer_id":{"type":"string","pattern":"^[0-9a-f]{64}$","description":"A synthetic Consumer generated in this world (S3)."},"event_kind":{"enum":["message","refuse_contact","payment_intent","visit"]},"content":{"type":"object","additionalProperties":false,"description":"Simulated content; a message carries text.","properties":{"text":{"type":"string","minLength":1,"maxLength":2000},"attributes":{"type":"object","maxProperties":16,"propertyNames":{"pattern":"^[a-z][a-z0-9_]{0,31}$"},"additionalProperties":{"anyOf":[{"type":"string","maxLength":200},{"type":"number"},{"type":"boolean"}]}}}},"twin":{"type":"object","additionalProperties":false,"required":["version","seed","step"],"properties":{"version":{"type":"string","pattern":"^[a-z][a-z0-9_.-]{0,39}/[0-9]+$"},"seed":{"type":"string","pattern":"^[A-Za-z0-9_.-]{1,64}$"},"step":{"type":"integer","minimum":1,"maximum":1000000}}}}},"frozen":{"type":"object","additionalProperties":false,"description":"Server-derived, never accepted from the twin.","required":["world","event_id","sequence","content_digest","sim_time","data_mode","output_kind","origin"],"properties":{"world":{"type":"string","pattern":"^(sim|shadow):[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"},"event_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"sequence":{"type":"integer","minimum":1},"content_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"sim_time":{"type":"string","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,6})?Z$"},"data_mode":{"const":"simulation"},"output_kind":{"const":"simulated_input"},"origin":{"const":"twin"}}},"replayed":{"type":"boolean"}}}')
    schema: Literal['nexloop-consumer-port-event/1']
    request: ConsumerPortEventRequest
    frozen: ConsumerPortEventFrozen | None = None
    replayed: bool | None = None

class ConsumerTwin(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:consumer-twin","title":"consumer-twin","description":"NX-042 T1 (design §2, D1, D4, D5, D7): one version of a consumer twin - the explicit hypotheses, the decision-layer parameters and the generator version. Hypotheses are statements, never facts. Every behaviour parameter is an interval (D4: no single probability). A twin holds no real content (D5): parameters and hypotheses only; it is kept for good and is not deleted with a simulation world (its events in a world are, NX-041 D2). The owner publishes a version through a governed Action (D7); the server assigns the version, freezes it, keeps the publisher\'s calibration report reference (informational) and keeps its status as appended events (published, retired). Its calibration is a separate appended event (report reference, verdict, time; written by NX-042 T5 after checking the report); the frozen calibration status is derived from the latest event, uncalibrated without a passed one, and NX-043 cannot select an uncalibrated version. Hypothesis statements and the description must not look like real content (an email, 7+ digits, a member-style number, a 32+ hex identifier). They are stored apart in an erasable side table (D5): the frozen definition and its definition_digest hold only \'sha256:<hex>\' of each text and normalised numbers, so the owner can erase the texts (governed erase_consumer_twin_text) while the version and its digest stay traceable. generator_version must be on the server\'s controlled generator list (generator_unknown otherwise); whether a generator calls a model is the list\'s, never the publisher\'s.","type":"object","additionalProperties":false,"required":["schema","twin_id","hypotheses","parameters","generator_version"],"properties":{"schema":{"const":"nexloop-consumer-twin/1"},"twin_id":{"type":"string","pattern":"^[a-z][a-z0-9_.-]{0,63}$"},"description":{"type":"string","maxLength":500},"hypotheses":{"type":"array","minItems":1,"maxItems":32,"items":{"type":"object","additionalProperties":false,"required":["key","statement","kind"],"properties":{"key":{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"},"statement":{"type":"string","minLength":1,"maxLength":500},"kind":{"const":"hypothesis"}}}},"parameters":{"type":"object","additionalProperties":false,"required":["behaviors"],"properties":{"behaviors":{"type":"object","minProperties":1,"maxProperties":32,"propertyNames":{"pattern":"^[a-z][a-z0-9_]{0,63}$"},"additionalProperties":{"type":"object","additionalProperties":false,"required":["low","high","coverage","hypotheses"],"description":"A behaviour\'s probability as an interval at its nominal coverage, and the hypotheses it rests on. D4: high - low >= 0.01 (low = high would be a single probability); JSON Schema cannot compare the two, so SQL (runtime.nexloop_twin_min_interval_width) and nexloop_eios.consumer_twins enforce it, and the bounds below keep both ends off the degenerate edges.","properties":{"low":{"type":"number","minimum":0,"maximum":0.99},"high":{"type":"number","minimum":0.01,"maximum":1},"coverage":{"type":"number","exclusiveMinimum":0.5,"exclusiveMaximum":1},"hypotheses":{"type":"array","minItems":1,"maxItems":32,"items":{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"}}}}}}},"generator_version":{"type":"string","pattern":"^[a-z][a-z0-9_.-]{0,39}/[0-9]+$"},"frozen":{"type":"object","additionalProperties":false,"description":"Server-derived at publication, never accepted from the publisher.","required":["version","definition_digest","calibration","status"],"properties":{"version":{"type":"integer","minimum":1},"definition_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"calibration":{"type":"object","additionalProperties":false,"required":["report_ref","status"],"properties":{"report_ref":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^twin-calibration:[0-9a-f]{64}$"}]},"status":{"enum":["uncalibrated","calibrated"]}}},"status":{"enum":["published","retired"]}}}}}')
    schema: Literal['nexloop-consumer-twin/1']
    twin_id: str
    description: str | None = None
    hypotheses: list[ConsumerTwinHypothesesItem]
    parameters: ConsumerTwinParameters
    generator_version: str
    frozen: ConsumerTwinFrozen | None = None

class ContactRestrictionView(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:contact-restriction-view","title":"contact-restriction-view","description":"NX-028 (D8). The owner workbench\'s read projection of contact restrictions and reply escalations (ADR-023, 0109). A refusal hit\'s `matched_text` is the customer\'s own words: it is present only when the reader also holds that Message\'s READ (`matched_text_status` ok), otherwise null with status restricted (shown as \\"rule <rule_id> matched; text needs authorization\\"). Only the owner can release a restriction (ADR-023 §2.4); a release never replays refused intents. Server-derived; grants nothing.","type":"object","additionalProperties":false,"properties":{"restrictions":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["consumer_id","active","control_revision","message_id","conversation_id","rule_version","rule_id","certainty","matched_text","matched_text_status","restricted_at","released_at","released_by","release_reason","hits"],"properties":{"consumer_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"active":{"type":"boolean"},"control_revision":{"type":"integer","minimum":1},"message_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"conversation_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"rule_version":{"type":"integer","minimum":1},"rule_id":{"type":"string","minLength":1,"maxLength":128},"certainty":{"enum":["refuse","uncertain"]},"matched_text":{"anyOf":[{"type":"null"},{"type":"string","minLength":1,"maxLength":8192}]},"matched_text_status":{"enum":["ok","restricted"]},"restricted_at":{"type":"string","minLength":1,"maxLength":64},"released_at":{"type":["string","null"]},"released_by":{"type":["string","null"]},"release_reason":{"type":["string","null"]},"hits":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["message_id","rule_version","rule_id","certainty","matched_text","matched_text_status","recorded_at"],"properties":{"message_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"rule_version":{"type":"integer","minimum":1},"rule_id":{"type":"string","minLength":1,"maxLength":128},"certainty":{"enum":["refuse","uncertain"]},"matched_text":{"anyOf":[{"type":"null"},{"type":"string","minLength":1,"maxLength":8192}]},"matched_text_status":{"enum":["ok","restricted"]},"recorded_at":{"type":"string","minLength":1,"maxLength":64}}}}}}},"escalations":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["message_id","conversation_id","consumer_id","reason","detail","escalated_at"],"properties":{"message_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"conversation_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"consumer_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"reason":{"type":"string","pattern":"^[a-z_]{1,64}$"},"detail":{"type":"object"},"escalated_at":{"type":"string","minLength":1,"maxLength":64}}}}},"required":["restrictions","escalations"]}')
    restrictions: list[ContactRestrictionViewRestrictionsItem]
    escalations: list[ContactRestrictionViewEscalationsItem]

class ContextManifest(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:context-manifest","title":"context-manifest","description":"NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"properties":{"schema_version":{"const":"1.0"},"context_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world_id":{"type":"string","minLength":1},"mode":{"type":"string","enum":["real","simulation","shadow","test"]},"run_id":{"type":"string","format":"uuid"},"call_sequence":{"type":"integer","minimum":1},"goal_version_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"policy_revision":{"type":"string","minLength":1},"ontology_schema_revision":{"type":"string","minLength":1},"semantic_snapshot_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"context_strategy_version":{"type":"string","minLength":1},"model_provider":{"type":"string","minLength":1},"model_id":{"type":"string","minLength":1},"embedding_profile_ref":{"anyOf":[{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},{"type":"null"}]},"sources":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"revision":{"type":"string","minLength":1},"content_hash":{"type":"string","pattern":"^[a-f0-9]{64}$"},"evidence_kind":{"enum":["verified_fact","user_statement","hypothesis","policy","schema","memory","current_message","formal_object","conversation","execution_state"]},"access_decision_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"}},"required":["ref","revision","content_hash","evidence_kind","access_decision_ref"]},"minItems":1,"maxItems":256},"prompt_artifact_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"request_digest":{"type":"string","pattern":"^[a-f0-9]{64}$"},"input_token_budget":{"type":"integer","minimum":256},"output_token_budget":{"type":"integer","minimum":128},"redaction_policy_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"created_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"}},"required":["schema_version","context_id","tenant_id","world_id","mode","run_id","call_sequence","goal_version_ref","policy_revision","ontology_schema_revision","semantic_snapshot_ref","context_strategy_version","model_provider","model_id","embedding_profile_ref","sources","prompt_artifact_ref","request_digest","input_token_budget","output_token_budget","redaction_policy_ref","created_at"],"allOf":[{"if":{"properties":{"mode":{"const":"real"}},"required":["mode"]},"then":{"properties":{"world_id":{"const":"real"}}},"else":{"properties":{"world_id":{"not":{"const":"real"}}}}}]}')
    schema_version: Literal['1.0']
    context_id: str
    tenant_id: str
    world_id: str
    mode: Literal['real', 'simulation', 'shadow', 'test']
    run_id: str
    call_sequence: int
    goal_version_ref: str
    policy_revision: str
    ontology_schema_revision: str
    semantic_snapshot_ref: str
    context_strategy_version: str
    model_provider: str
    model_id: str
    embedding_profile_ref: str | None
    sources: list[ContextManifestSourcesItem]
    prompt_artifact_ref: str
    request_digest: str
    input_token_budget: int
    output_token_budget: int
    redaction_policy_ref: str
    created_at: str

class ContextPackSim(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:context-pack-sim","title":"context-pack-sim","description":"NX-041 S7b: the Context of a Run in a simulation world. Context pack v6 is real-only (bindings.world_id is real and its supply, goal and relationship sections are real sources), so a simulation world has its own pack, assembled by its own entry from simulation sources only: the synthetic Consumer\'s generated profile and persona (S3) and the events the twin produced through the consumer port (S7). Items keep the v6 item shape (ref, revision, content, content_hash, at, tags) and every one says source simulated: nothing here is a fact, and no real conversation, Claim, object or memory is ever read.","type":"object","additionalProperties":false,"required":["schema_version","world","tenant_id","consumer_id","data_mode","world_time","current_event","consumer_state","evidence","budget_report","insufficient"],"properties":{"schema_version":{"const":"nexloop.context-pack.sim.v1"},"world":{"type":"string","pattern":"^(sim|shadow):[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"},"tenant_id":{"type":"string","minLength":1,"maxLength":200},"consumer_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"data_mode":{"const":"simulation"},"world_time":{"type":"string","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,6})?Z$"},"current_event":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"required":["kind","event_id","sequence","event_kind","provenance","source"],"properties":{"kind":{"const":"simulated_consumer_event"},"event_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"sequence":{"type":"integer","minimum":1},"event_kind":{"enum":["message","refuse_contact","payment_intent","visit"]},"provenance":{"type":"string","pattern":"^sim:event:[0-9a-f]{64}$"},"source":{"const":"simulated"}}}]},"consumer_state":{"type":"array","maxItems":16,"items":{"type":"object","additionalProperties":false,"required":["subsection","ref","revision","content","content_hash","evidence_kind","source","at","tags"],"properties":{"subsection":{"enum":["profile","persona"]},"ref":{"type":"string","pattern":"^sim:(object|persona):[0-9a-f]{64}$"},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{"type":"object"},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$","description":"sha256 (hex) of this item\'s content as PostgreSQL jsonb text."},"evidence_kind":{"enum":["synthetic_profile","synthetic_persona"]},"source":{"const":"simulated"},"at":{"type":"string","maxLength":64},"tags":{"type":"array","maxItems":0}}}},"evidence":{"type":"array","maxItems":256,"items":{"type":"object","additionalProperties":false,"required":["subsection","ref","revision","content","content_hash","evidence_kind","source","at","tags"],"properties":{"subsection":{"const":"simulated_conversation"},"ref":{"type":"string","pattern":"^sim:event:[0-9a-f]{64}$"},"revision":{"type":"string","pattern":"^[0-9]{1,9}$"},"content":{"type":"object","additionalProperties":false,"required":["event_kind"],"properties":{"event_kind":{"enum":["message","refuse_contact","payment_intent","visit"]},"text":{"type":"string","maxLength":2000},"attributes":{"type":"object","maxProperties":16}}},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$","description":"sha256 (hex) of this item\'s content as PostgreSQL jsonb text (the canonical text of the content object given here)."},"evidence_kind":{"const":"simulated_input"},"source":{"const":"simulated"},"at":{"type":"string","maxLength":64},"tags":{"type":"array","uniqueItems":true,"maxItems":2,"items":{"enum":["latest_consumer_turn","contact_limit"]}}}}},"budget_report":{"type":"object","additionalProperties":false,"required":["event_limit","events_total","events_included","omitted"],"properties":{"event_limit":{"type":"integer","minimum":1,"maximum":256},"events_total":{"type":"integer","minimum":0},"events_included":{"type":"integer","minimum":0,"maximum":256},"omitted":{"type":"integer","minimum":0}}},"insufficient":{"type":"array","maxItems":4,"items":{"type":"object","additionalProperties":false,"required":["code","section"],"properties":{"code":{"enum":["no_simulated_events","older_events_omitted"]},"section":{"enum":["current_event","evidence"]}}}}}}')
    schema_version: Literal['nexloop.context-pack.sim.v1']
    world: str
    tenant_id: str
    consumer_id: str
    data_mode: Literal['simulation']
    world_time: str
    current_event: None | ContextPackSimCurrentEvent1
    consumer_state: list[ContextPackSimConsumerStateItem]
    evidence: list[ContextPackSimEvidenceItem]
    budget_report: ContextPackSimBudgetReport
    insufficient: list[ContextPackSimInsufficientItem]

class ContextPackV6(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:context-pack-v6","title":"context-pack-v6","description":"NX-023 Context pack v6. Message Runs: the frozen v2 core (bindings, user_statement, formal_facts, current_constraints, supply), or the v4 core when the optional relationship_context section is present (current statements are resolved user statements only; hypotheses are evidence only), re-derived by SQL at bind; Role Runs: the frozen v3/v5 core under role and a service-trigger current_event, plus strategy, goal/control snapshot, labelled item sections, budget report and explicit insufficiency. Every item cites its source revision, canonical content hash and the current READ decision it was read under; SQL re-verifies each against the source row. Formal sections carry only governed objects/policy/ledger state; Claims under review appear only as source text; hypotheses never enter a real-world Context. No floating-point numbers. Server-assembled; grants nothing. v2-v5 stay frozen and old Runs keep using them.","type":"object","additionalProperties":false,"properties":{"schema_version":{"const":"nexloop.context-pack.v6"},"strategy_ref":{"type":"string","pattern":"^context-strategy:[a-z][a-z0-9_]{0,63}@[1-9][0-9]{0,6}$"},"bindings":{"type":"object","properties":{"tenant_id":{"type":"string","format":"uuid"},"world_id":{"const":"real"},"run_id":{"type":"string","format":"uuid"},"source_principal":{"type":"string","minLength":1,"maxLength":512},"context_id":{"type":"string","format":"uuid"},"namespace":{"type":"string","pattern":"^[a-f0-9]{64}$"},"artifact_id":{"type":"string","pattern":"^[a-f0-9]{32}$"},"command_digest":{"type":"string","pattern":"^[a-f0-9]{64}$"}},"required":["artifact_id","command_digest","context_id","namespace","run_id","source_principal","tenant_id","world_id"],"additionalProperties":false},"role":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"properties":{"role_binding":{"type":"object","properties":{"binding":{"type":"object","properties":{"run_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world":{"const":"real"},"consumer_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"link_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"role_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"step_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"link_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"role_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"step_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"role_ref":{"type":"string","pattern":"^role:[a-f0-9]{64}:mapping:[a-f0-9]{64}$"},"scope":{"type":"string","minLength":1,"maxLength":8192},"expires_at":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"}},"required":["consumer_id","expires_at","link_id","link_revision","role_id","role_ref","role_revision","run_id","scope","step_id","step_revision","tenant_id","world"],"additionalProperties":false},"definition":{"type":"object","properties":{"name":{"type":"string","minLength":1,"maxLength":8192},"responsibility":{"type":"string","minLength":1,"maxLength":8192},"ceiling_ref":{"type":"string","minLength":1,"maxLength":8192},"active":{"const":true},"valid_from":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"},"valid_until":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"}},"required":["active","ceiling_ref","name","responsibility","valid_from","valid_until"],"additionalProperties":false},"definition_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"mapping_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"grants_authority":{"const":false}},"required":["binding","definition","definition_provenance","grants_authority","mapping_provenance"],"additionalProperties":false},"role_policy":{"anyOf":[{"type":"null"},{"type":"object","properties":{"binding":{"type":"object","properties":{"run_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world":{"const":"real"},"ceiling_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"ceiling_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"scope_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"scope_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"budget":{"type":"object"},"effect_units":{"type":"integer","minimum":1,"maximum":1000000},"expires_at":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"}},"required":["budget","ceiling_id","ceiling_revision","effect_units","expires_at","run_id","scope_id","scope_revision","tenant_id","world"],"additionalProperties":false},"ceiling":{"type":"object"},"scope":{"type":"object"},"ceiling_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"scope_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"grants_authority":{"const":false}},"required":["binding","ceiling","ceiling_provenance","grants_authority","scope","scope_provenance"],"additionalProperties":false}]}},"required":["role_binding","role_policy"]}]},"current_event":{"anyOf":[{"type":"object","properties":{"kind":{"const":"consumer_message"},"message_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"}},"required":["kind","message_id","provenance"],"additionalProperties":false},{"type":"object","properties":{"kind":{"const":"service_trigger"},"event_id":{"type":"string","format":"uuid"},"source_principal":{"type":"string","minLength":1,"maxLength":512},"body":{"type":"string","minLength":1,"maxLength":8192},"provenance":{"type":"string","pattern":"^eios:role-trigger:[a-f0-9-]{36}$"}},"required":["body","event_id","kind","provenance","source_principal"],"additionalProperties":false}]},"user_statement":{"anyOf":[{"type":"object","properties":{"message_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"conversation_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"sequence":{"type":"integer","minimum":1,"maximum":9007199254740991},"body":{"type":"string","maxLength":32768},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"}},"required":["body","conversation_id","message_id","provenance","sequence"],"additionalProperties":false},{"type":"null"}]},"goal":{"type":"object","additionalProperties":false,"properties":{"goal_version_refs":{"type":"array","items":{"type":"string","pattern":"^goal:[a-z0-9][a-z0-9._-]{0,127}@[1-9][0-9]*$"},"maxItems":16,"uniqueItems":true},"control_snapshot":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"properties":{"control_revision":{"type":"integer","minimum":0},"scopes":{"type":"array","maxItems":32,"items":{"type":"object","additionalProperties":false,"properties":{"kind":{"enum":["role","consumer","strategy","action_type"]},"ref":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,254}$"}},"required":["kind","ref"]}},"goals":{"type":"array","maxItems":16,"items":{"type":"object","additionalProperties":false,"properties":{"goal_id":{"type":"string","pattern":"^[a-z0-9][a-z0-9._-]{0,127}$"},"version":{"type":"integer","minimum":1}},"required":["goal_id","version"]}},"objects":{"type":"array","maxItems":32,"items":{"type":"object","additionalProperties":false,"properties":{"type_name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_]{0,63}$"},"object_id":{"type":"string","minLength":1,"maxLength":128},"revision":{"type":"integer","minimum":1}},"required":["object_id","revision","type_name"]}},"budgets":{"type":"array","maxItems":2,"uniqueItems":true,"items":{"enum":["model","incentive"]}}},"required":["budgets","control_revision","goals","objects","scopes"]}]}},"required":["control_snapshot","goal_version_refs"]},"formal_facts":{"type":"array","items":{"type":"object","properties":{"type":{"enum":["Consumer","Goal","PlanStep","EffectControl"]},"id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"}},"required":["id","provenance","revision","type"],"additionalProperties":false},"minItems":4,"maxItems":4},"current_constraints":{"type":"object","properties":{"action":{"enum":["nexloop.service.request:1","nexloop.enterprise.deliver:1"]},"allow_effect":{"const":true},"budget_units":{"type":"integer","minimum":0,"maximum":9007199254740991},"reserved_units":{"type":"integer","minimum":0,"maximum":9007199254740991},"valid_until":{"type":"string","format":"date-time"},"executor_principal":{"type":"string","minLength":1,"maxLength":512}},"required":["action","allow_effect","budget_units","executor_principal","reserved_units","valid_until"],"additionalProperties":false},"supply":{"type":"object","properties":{"offering_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"offering_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"binding_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"binding_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"properties":{"type":"object","properties":{"service_code":{"const":"local.json-export"},"title":{"type":"string","minLength":1,"maxLength":256},"delivery_action":{"enum":["nexloop.service.request:1","nexloop.enterprise.deliver:1"]},"content_kind":{"const":"json-message-export"},"price_amount":{"const":"0"},"currency":{"const":"CNY"},"eligibility":{"const":"current_consumer_plan"},"allowed_guarantees":{"type":"array","maxItems":0},"allowed_discounts":{"type":"array","maxItems":0},"evidence_kind":{"const":"fsynced_json_export"},"active":{"const":true},"valid_until":{"type":"string","format":"date-time"}},"required":["active","allowed_discounts","allowed_guarantees","content_kind","currency","delivery_action","eligibility","evidence_kind","price_amount","service_code","title","valid_until"],"additionalProperties":false}},"required":["binding_id","binding_revision","offering_id","offering_revision","properties","provenance"],"additionalProperties":false},"effect_supplies":{"type":"array","maxItems":4,"items":{"type":"object","properties":{"action":{"const":"nexloop.enterprise.deliver:1"},"offering_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"offering_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"binding_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"binding_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"properties":{"type":"object","properties":{"service_code":{"type":"string","pattern":"^enterprise\\\\.[a-z0-9][a-z0-9.-]{0,62}$"},"title":{"type":"string","minLength":1,"maxLength":256},"delivery_action":{"const":"nexloop.enterprise.deliver:1"},"content_kind":{"const":"enterprise-delivery"},"price_amount":{"type":"string","pattern":"^(0|[1-9][0-9]{0,11})(\\\\.[0-9]{1,2})?$"},"currency":{"const":"CNY"},"eligibility":{"const":"current_consumer_plan"},"allowed_guarantees":{"type":"array","maxItems":0},"allowed_discounts":{"type":"array","maxItems":0},"evidence_kind":{"const":"enterprise_receipt"},"active":{"const":true},"valid_until":{"type":"string","format":"date-time"}},"required":["active","allowed_discounts","allowed_guarantees","content_kind","currency","delivery_action","eligibility","evidence_kind","price_amount","service_code","title","valid_until"],"additionalProperties":false}},"required":["action","binding_id","binding_revision","offering_id","offering_revision","properties","provenance"],"additionalProperties":false},"allOf":[{"contains":{"properties":{"action":{"const":"nexloop.enterprise.deliver:1"}}},"minContains":0,"maxContains":1}]},"relationship_context":{"type":"object","properties":{"current_statements":{"type":"array","items":{"type":"object","properties":{"assessment_ref":{"type":"string","pattern":"^eios:object:RelationshipAssessment/[a-f0-9]{64}$"},"revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"relation_type_ref":{"type":["string","null"],"pattern":"^eios:link_type:[A-Za-z][A-Za-z0-9_]*:[1-9][0-9]*$"},"source_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"target_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"epistemic_kind":{"enum":["hypothesis","user_statement"]},"resolution_state":{"enum":["resolved","awaiting_definition","unresolved"]},"conclusion":{"type":"string","minLength":1,"maxLength":8192},"valid_from":{"type":"string","format":"date-time"},"valid_to":{"type":["string","null"],"format":"date-time"},"source_message_ref":{"type":["string","null"],"pattern":"^eios:object:Message/[a-f0-9]{64}$"},"source_content_hash":{"type":["string","null"],"pattern":"^[a-f0-9]{64}$"}},"required":["assessment_ref","conclusion","epistemic_kind","relation_type_ref","resolution_state","revision","source_content_hash","source_message_ref","source_ref","target_ref","valid_from","valid_to"],"additionalProperties":false},"maxItems":4},"evidence":{"type":"array","items":{"type":"object","properties":{"assessment_ref":{"type":"string","pattern":"^eios:object:RelationshipAssessment/[a-f0-9]{64}$"},"revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"relation_type_ref":{"type":["string","null"],"pattern":"^eios:link_type:[A-Za-z][A-Za-z0-9_]*:[1-9][0-9]*$"},"source_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"target_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"epistemic_kind":{"enum":["hypothesis","user_statement"]},"resolution_state":{"enum":["resolved","awaiting_definition","unresolved"]},"conclusion":{"type":"string","minLength":1,"maxLength":8192},"valid_from":{"type":"string","format":"date-time"},"valid_to":{"type":["string","null"],"format":"date-time"},"source_message_ref":{"type":["string","null"],"pattern":"^eios:object:Message/[a-f0-9]{64}$"},"source_content_hash":{"type":["string","null"],"pattern":"^[a-f0-9]{64}$"}},"required":["assessment_ref","conclusion","epistemic_kind","relation_type_ref","resolution_state","revision","source_content_hash","source_message_ref","source_ref","target_ref","valid_from","valid_to"],"additionalProperties":false},"maxItems":4}},"required":["current_statements","evidence"],"additionalProperties":false},"constraints":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["formal_object","policy"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":64},"consumer_state":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["formal_object","policy"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":256},"open_work":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["formal_object","execution_state","policy"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":128},"evidence":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"enum":["conversation","claim_evidence","relationships","recall","hypotheses"]},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["user_statement","conversation","hypothesis","memory"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"],"allOf":[{"if":{"properties":{"evidence_kind":{"const":"hypothesis"}}},"then":{"properties":{"subsection":{"const":"hypotheses"}}}},{"if":{"properties":{"subsection":{"const":"hypotheses"}}},"then":{"properties":{"evidence_kind":{"const":"hypothesis"}}}}]},"maxItems":256},"semantics":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["schema"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":64},"experience":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["memory"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":64},"budget_report":{"type":"object","additionalProperties":false,"properties":{"estimator":{"type":"string","minLength":1,"maxLength":64},"input_token_budget":{"type":"integer","minimum":1024},"output_reserve":{"type":"integer","minimum":128},"framing_reserve":{"type":"integer","minimum":0},"available":{"type":"integer"},"used":{"type":"integer","minimum":0},"sections":{"type":"object"},"omitted":{"type":"array","maxItems":1024,"items":{"type":"object","additionalProperties":false,"properties":{"section":{"type":"string","maxLength":32},"subsection":{"type":"string","maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"reason":{"enum":["section_quota","mandatory_exceeds_budget","core_exceeds_budget","duplicate_evidence","experience","hypotheses","semantics_low_relevance","older_conversation","older_claim_evidence","low_score_recall"]}},"required":["reason","ref","section","subsection"]}}},"required":["available","estimator","framing_reserve","input_token_budget","omitted","output_reserve","sections","used"]},"insufficient":{"type":"array","maxItems":16,"items":{"type":"object","additionalProperties":false,"properties":{"code":{"enum":["mandatory_exceeds_budget","core_trimmed","required_source_unreadable","required_source_stale","goal_not_current","control_paused","semantic_ambiguous_required"]},"section":{"anyOf":[{"type":"null"},{"type":"string","maxLength":32}]},"refs":{"type":"array","maxItems":512,"items":{"type":"string","minLength":1,"maxLength":512}}},"required":["code","refs","section"]}},"operator_persona":{"description":"0227 operator persona slice 1 (docs/design/operator-persona-design.md): how the operator speaks to this Consumer, persona@version, re-derived and checked by SQL at bind; absent when the tenant has no usable persona.","type":"object","additionalProperties":false,"required":["persona_ref","persona_id","version","source","document","ai_disclosure"],"properties":{"persona_ref":{"type":"string","pattern":"^operator-persona:[a-z][a-z0-9_-]{0,63}@[1-9][0-9]{0,5}$"},"persona_id":{"type":"string","pattern":"^[a-z][a-z0-9_-]{0,63}$"},"version":{"type":"integer","minimum":1,"maximum":999999},"source":{"enum":["owner_assign","rule","default"]},"document":{"type":"object","additionalProperties":false,"required":["display_name","tone","expression"],"properties":{"display_name":{"type":"string","minLength":1,"maxLength":40},"signature":{"type":"string","minLength":0,"maxLength":40},"self_intro":{"type":"string","minLength":0,"maxLength":500},"tone":{"type":"string","minLength":1,"maxLength":200},"values":{"type":"array","maxItems":5,"items":{"type":"string","minLength":1,"maxLength":200}},"expression":{"type":"object","additionalProperties":false,"required":["max_chars","emoji"],"properties":{"max_chars":{"type":"integer","minimum":20,"maximum":2000},"emoji":{"enum":["none","few","allowed"]},"vocabulary":{"type":"string","minLength":0,"maxLength":500},"forbidden_phrases":{"type":"array","maxItems":50,"items":{"type":"string","minLength":1,"maxLength":100}},"language":{"type":"string","minLength":0,"maxLength":16}}},"scenarios":{"type":"array","maxItems":10,"items":{"type":"string","minLength":1,"maxLength":60}},"not_for":{"type":"array","maxItems":10,"items":{"type":"string","minLength":1,"maxLength":60}},"ai_disclosure":{"type":"object","additionalProperties":false,"properties":{"statement":{"type":"string","minLength":0,"maxLength":300},"deflect_statement":{"type":"string","minLength":0,"maxLength":300}}}}},"ai_disclosure":{"type":"object","additionalProperties":false,"required":["mode","when_asked","block_human_claims","content_label"],"properties":{"mode":{"enum":["none","first_contact","always"]},"when_asked":{"enum":["deflect","handoff"]},"block_human_claims":{"type":"boolean"},"content_label":{"type":"boolean"}}},"preferences":{"description":"0228: the consumer\'s own communication preferences (from their Claims, not dismissed by the owner); data for the model; quiet hours, frequency, channel and topic are also enforced at dispatch.","type":"array","minItems":1,"maxItems":32,"items":{"type":"object","additionalProperties":false,"required":["claim_id","dimension","polarity","value"],"properties":{"claim_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"dimension":{"enum":["quiet_hours","frequency","channel","topic","tone"]},"polarity":{"enum":["affirmed","negated"]},"value":{"anyOf":[{"type":"string","minLength":1,"maxLength":64},{"type":"integer","minimum":0,"maximum":1000}]}}}}}},"outreach":{"description":"Outreach slice 5 (docs/design/proactive-outreach.md §3.3): only in a plan reevaluation Run whose Role execution ceiling holds nexloop.outreach.send:1; the purposes this tenant has enabled in the current purpose list and the tenant\'s marketing state, re-derived and checked by SQL at bind. Whether to contact the customer at all is the Run\'s judgement (no_action is normal); every gate is rechecked at dispatch.","type":"object","additionalProperties":false,"required":["schema","list_version","purposes","marketing"],"properties":{"schema":{"const":"nexloop-outreach-context/1"},"list_version":{"type":"integer","minimum":1,"maximum":999999},"purposes":{"type":"array","maxItems":64,"items":{"type":"object","additionalProperties":false,"required":["purpose_id","kind","topic","frequency_class","requires_approval","content_rules"],"properties":{"purpose_id":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"kind":{"enum":["commitment_followup","service_followup","plan_defined","marketing"]},"topic":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"frequency_class":{"enum":["service","marketing"]},"requires_approval":{"type":"boolean"},"content_rules":{"type":"object","additionalProperties":false,"required":["max_chars","unsubscribe_notice_required"],"properties":{"max_chars":{"type":"integer","minimum":20,"maximum":2000},"unsubscribe_notice_required":{"type":"boolean"}}}}}},"marketing":{"type":"object","additionalProperties":false,"required":["enabled","consent_mode"],"properties":{"enabled":{"type":"boolean"},"consent_mode":{"enum":["opt_out","opt_in"]}}}}}},"required":["bindings","budget_report","constraints","consumer_state","current_constraints","current_event","evidence","experience","formal_facts","goal","insufficient","open_work","role","schema_version","semantics","strategy_ref","supply","user_statement"]}')
    schema_version: Literal['nexloop.context-pack.v6']
    strategy_ref: str
    bindings: ContextPackV6Bindings
    role: None | ContextPackV6Role1
    current_event: ContextPackV6CurrentEvent0 | ContextPackV6CurrentEvent1
    user_statement: ContextPackV6UserStatement0 | None
    goal: ContextPackV6Goal
    formal_facts: list[ContextPackV6FormalFactsItem]
    current_constraints: ContextPackV6CurrentConstraints
    supply: ContextPackV6Supply
    effect_supplies: list[ContextPackV6EffectSuppliesItem] | None = None
    relationship_context: ContextPackV6RelationshipContext | None = None
    constraints: list[ContextPackV6ConstraintsItem]
    consumer_state: list[ContextPackV6ConsumerStateItem]
    open_work: list[ContextPackV6OpenWorkItem]
    evidence: list[ContextPackV6EvidenceItem]
    semantics: list[ContextPackV6SemanticsItem]
    experience: list[ContextPackV6ExperienceItem]
    budget_report: ContextPackV6BudgetReport
    insufficient: list[ContextPackV6InsufficientItem]
    operator_persona: ContextPackV6OperatorPersona | None = None
    outreach: ContextPackV6Outreach | None = None

class ContextPackV7(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:context-pack-v7","title":"context-pack-v7","description":"NX-023 Context pack v6. Message Runs: the frozen v2 core (bindings, user_statement, formal_facts, current_constraints, supply), or the v4 core when the optional relationship_context section is present (current statements are resolved user statements only; hypotheses are evidence only), re-derived by SQL at bind; Role Runs: the frozen v3/v5 core under role and a service-trigger current_event, plus strategy, goal/control snapshot, labelled item sections, budget report and explicit insufficiency. Every item cites its source revision, canonical content hash and the current READ decision it was read under; SQL re-verifies each against the source row. Formal sections carry only governed objects/policy/ledger state; Claims under review appear only as source text; hypotheses never enter a real-world Context. No floating-point numbers. Server-assembled; grants nothing. v2-v5 stay frozen and old Runs keep using them.","type":"object","additionalProperties":false,"properties":{"schema_version":{"const":"nexloop.context-pack.v7"},"strategy_ref":{"type":"string","pattern":"^context-strategy:[a-z][a-z0-9_]{0,63}@[1-9][0-9]{0,6}$"},"bindings":{"type":"object","properties":{"tenant_id":{"type":"string","format":"uuid"},"world_id":{"const":"real"},"run_id":{"type":"string","format":"uuid"},"source_principal":{"type":"string","minLength":1,"maxLength":512},"context_id":{"type":"string","format":"uuid"},"namespace":{"type":"string","pattern":"^[a-f0-9]{64}$"},"artifact_id":{"type":"string","pattern":"^[a-f0-9]{32}$"},"command_digest":{"type":"string","pattern":"^[a-f0-9]{64}$"}},"required":["artifact_id","command_digest","context_id","namespace","run_id","source_principal","tenant_id","world_id"],"additionalProperties":false},"role":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"properties":{"role_binding":{"type":"object","properties":{"binding":{"type":"object","properties":{"run_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world":{"const":"real"},"consumer_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"link_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"role_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"step_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"link_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"role_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"step_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"role_ref":{"type":"string","pattern":"^role:[a-f0-9]{64}:mapping:[a-f0-9]{64}$"},"scope":{"type":"string","minLength":1,"maxLength":8192},"expires_at":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"}},"required":["consumer_id","expires_at","link_id","link_revision","role_id","role_ref","role_revision","run_id","scope","step_id","step_revision","tenant_id","world"],"additionalProperties":false},"definition":{"type":"object","properties":{"name":{"type":"string","minLength":1,"maxLength":8192},"responsibility":{"type":"string","minLength":1,"maxLength":8192},"ceiling_ref":{"type":"string","minLength":1,"maxLength":8192},"active":{"const":true},"valid_from":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"},"valid_until":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"}},"required":["active","ceiling_ref","name","responsibility","valid_from","valid_until"],"additionalProperties":false},"definition_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"mapping_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"grants_authority":{"const":false}},"required":["binding","definition","definition_provenance","grants_authority","mapping_provenance"],"additionalProperties":false},"role_policy":{"anyOf":[{"type":"null"},{"type":"object","properties":{"binding":{"type":"object","properties":{"run_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world":{"const":"real"},"ceiling_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"ceiling_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"scope_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"scope_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"budget":{"type":"object"},"effect_units":{"type":"integer","minimum":1,"maximum":1000000},"expires_at":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"}},"required":["budget","ceiling_id","ceiling_revision","effect_units","expires_at","run_id","scope_id","scope_revision","tenant_id","world"],"additionalProperties":false},"ceiling":{"type":"object"},"scope":{"type":"object"},"ceiling_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"scope_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"grants_authority":{"const":false}},"required":["binding","ceiling","ceiling_provenance","grants_authority","scope","scope_provenance"],"additionalProperties":false}]}},"required":["role_binding","role_policy"]}]},"current_event":{"anyOf":[{"type":"object","properties":{"kind":{"const":"consumer_message"},"message_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"}},"required":["kind","message_id","provenance"],"additionalProperties":false},{"type":"object","properties":{"kind":{"const":"service_trigger"},"event_id":{"type":"string","format":"uuid"},"source_principal":{"type":"string","minLength":1,"maxLength":512},"body":{"type":"string","minLength":1,"maxLength":8192},"provenance":{"type":"string","pattern":"^eios:role-trigger:[a-f0-9-]{36}$"}},"required":["body","event_id","kind","provenance","source_principal"],"additionalProperties":false}]},"user_statement":{"anyOf":[{"type":"object","properties":{"message_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"conversation_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"sequence":{"type":"integer","minimum":1,"maximum":9007199254740991},"body":{"type":"string","maxLength":32768},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"}},"required":["body","conversation_id","message_id","provenance","sequence"],"additionalProperties":false},{"type":"null"}]},"goal":{"type":"object","additionalProperties":false,"properties":{"goal_version_refs":{"type":"array","items":{"type":"string","pattern":"^goal:[a-z0-9][a-z0-9._-]{0,127}@[1-9][0-9]*$"},"maxItems":16,"uniqueItems":true},"control_snapshot":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"properties":{"control_revision":{"type":"integer","minimum":0},"scopes":{"type":"array","maxItems":32,"items":{"type":"object","additionalProperties":false,"properties":{"kind":{"enum":["role","consumer","strategy","action_type"]},"ref":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,254}$"}},"required":["kind","ref"]}},"goals":{"type":"array","maxItems":16,"items":{"type":"object","additionalProperties":false,"properties":{"goal_id":{"type":"string","pattern":"^[a-z0-9][a-z0-9._-]{0,127}$"},"version":{"type":"integer","minimum":1}},"required":["goal_id","version"]}},"objects":{"type":"array","maxItems":32,"items":{"type":"object","additionalProperties":false,"properties":{"type_name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_]{0,63}$"},"object_id":{"type":"string","minLength":1,"maxLength":128},"revision":{"type":"integer","minimum":1}},"required":["object_id","revision","type_name"]}},"budgets":{"type":"array","maxItems":2,"uniqueItems":true,"items":{"enum":["model","incentive"]}}},"required":["budgets","control_revision","goals","objects","scopes"]}]}},"required":["control_snapshot","goal_version_refs"]},"formal_facts":{"type":"array","items":{"type":"object","properties":{"type":{"enum":["Consumer","Goal","PlanStep","EffectControl"]},"id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"}},"required":["id","provenance","revision","type"],"additionalProperties":false},"minItems":4,"maxItems":4},"current_constraints":{"type":"object","properties":{"action":{"enum":["nexloop.service.request:1","nexloop.enterprise.deliver:1"]},"allow_effect":{"const":true},"budget_units":{"type":"integer","minimum":0,"maximum":9007199254740991},"reserved_units":{"type":"integer","minimum":0,"maximum":9007199254740991},"valid_until":{"type":"string","format":"date-time"},"executor_principal":{"type":"string","minLength":1,"maxLength":512}},"required":["action","allow_effect","budget_units","executor_principal","reserved_units","valid_until"],"additionalProperties":false},"supply":{"type":"object","properties":{"offering_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"offering_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"binding_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"binding_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"properties":{"type":"object","properties":{"service_code":{"const":"local.json-export"},"title":{"type":"string","minLength":1,"maxLength":256},"delivery_action":{"enum":["nexloop.service.request:1","nexloop.enterprise.deliver:1"]},"content_kind":{"const":"json-message-export"},"price_amount":{"const":"0"},"currency":{"const":"CNY"},"eligibility":{"const":"current_consumer_plan"},"allowed_guarantees":{"type":"array","maxItems":0},"allowed_discounts":{"type":"array","maxItems":0},"evidence_kind":{"const":"fsynced_json_export"},"active":{"const":true},"valid_until":{"type":"string","format":"date-time"}},"required":["active","allowed_discounts","allowed_guarantees","content_kind","currency","delivery_action","eligibility","evidence_kind","price_amount","service_code","title","valid_until"],"additionalProperties":false}},"required":["binding_id","binding_revision","offering_id","offering_revision","properties","provenance"],"additionalProperties":false},"effect_supplies":{"type":"array","maxItems":4,"items":{"type":"object","properties":{"action":{"const":"nexloop.enterprise.deliver:1"},"offering_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"offering_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"binding_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"binding_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"properties":{"type":"object","properties":{"service_code":{"type":"string","pattern":"^enterprise\\\\.[a-z0-9][a-z0-9.-]{0,62}$"},"title":{"type":"string","minLength":1,"maxLength":256},"delivery_action":{"const":"nexloop.enterprise.deliver:1"},"content_kind":{"const":"enterprise-delivery"},"price_amount":{"type":"string","pattern":"^(0|[1-9][0-9]{0,11})(\\\\.[0-9]{1,2})?$"},"currency":{"const":"CNY"},"eligibility":{"const":"current_consumer_plan"},"allowed_guarantees":{"type":"array","maxItems":0},"allowed_discounts":{"type":"array","maxItems":0},"evidence_kind":{"const":"enterprise_receipt"},"active":{"const":true},"valid_until":{"type":"string","format":"date-time"}},"required":["active","allowed_discounts","allowed_guarantees","content_kind","currency","delivery_action","eligibility","evidence_kind","price_amount","service_code","title","valid_until"],"additionalProperties":false}},"required":["action","binding_id","binding_revision","offering_id","offering_revision","properties","provenance"],"additionalProperties":false},"allOf":[{"contains":{"properties":{"action":{"const":"nexloop.enterprise.deliver:1"}}},"minContains":0,"maxContains":1}]},"relationship_context":{"type":"object","properties":{"current_statements":{"type":"array","items":{"type":"object","properties":{"assessment_ref":{"type":"string","pattern":"^eios:object:RelationshipAssessment/[a-f0-9]{64}$"},"revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"relation_type_ref":{"type":["string","null"],"pattern":"^eios:link_type:[A-Za-z][A-Za-z0-9_]*:[1-9][0-9]*$"},"source_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"target_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"epistemic_kind":{"enum":["hypothesis","user_statement"]},"resolution_state":{"enum":["resolved","awaiting_definition","unresolved"]},"conclusion":{"type":"string","minLength":1,"maxLength":8192},"valid_from":{"type":"string","format":"date-time"},"valid_to":{"type":["string","null"],"format":"date-time"},"source_message_ref":{"type":["string","null"],"pattern":"^eios:object:Message/[a-f0-9]{64}$"},"source_content_hash":{"type":["string","null"],"pattern":"^[a-f0-9]{64}$"}},"required":["assessment_ref","conclusion","epistemic_kind","relation_type_ref","resolution_state","revision","source_content_hash","source_message_ref","source_ref","target_ref","valid_from","valid_to"],"additionalProperties":false},"maxItems":4},"evidence":{"type":"array","items":{"type":"object","properties":{"assessment_ref":{"type":"string","pattern":"^eios:object:RelationshipAssessment/[a-f0-9]{64}$"},"revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"relation_type_ref":{"type":["string","null"],"pattern":"^eios:link_type:[A-Za-z][A-Za-z0-9_]*:[1-9][0-9]*$"},"source_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"target_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"epistemic_kind":{"enum":["hypothesis","user_statement"]},"resolution_state":{"enum":["resolved","awaiting_definition","unresolved"]},"conclusion":{"type":"string","minLength":1,"maxLength":8192},"valid_from":{"type":"string","format":"date-time"},"valid_to":{"type":["string","null"],"format":"date-time"},"source_message_ref":{"type":["string","null"],"pattern":"^eios:object:Message/[a-f0-9]{64}$"},"source_content_hash":{"type":["string","null"],"pattern":"^[a-f0-9]{64}$"}},"required":["assessment_ref","conclusion","epistemic_kind","relation_type_ref","resolution_state","revision","source_content_hash","source_message_ref","source_ref","target_ref","valid_from","valid_to"],"additionalProperties":false},"maxItems":4}},"required":["current_statements","evidence"],"additionalProperties":false},"constraints":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["formal_object","policy"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":64},"consumer_state":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["formal_object","policy"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":256},"open_work":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["formal_object","execution_state","policy"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":128},"evidence":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"enum":["conversation","claim_evidence","relationships","recall","hypotheses","human_answers"]},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["user_statement","conversation","hypothesis","memory"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"],"allOf":[{"if":{"properties":{"evidence_kind":{"const":"hypothesis"}}},"then":{"properties":{"subsection":{"const":"hypotheses"}}}},{"if":{"properties":{"subsection":{"const":"hypotheses"}}},"then":{"properties":{"evidence_kind":{"const":"hypothesis"}}}},{"if":{"properties":{"subsection":{"const":"human_answers"}}},"then":{"properties":{"evidence_kind":{"const":"user_statement"},"ref":{"pattern":"^nexloop:human_answer:[0-9a-f-]{36}@[1-9][0-9]{0,8}$"},"tags":{"maxItems":0}}}},{"if":{"properties":{"ref":{"pattern":"^nexloop:human_answer:"}}},"then":{"properties":{"subsection":{"const":"human_answers"}}}}]},"maxItems":256},"semantics":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["schema"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":64},"experience":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["memory"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":64},"budget_report":{"type":"object","additionalProperties":false,"properties":{"estimator":{"type":"string","minLength":1,"maxLength":64},"input_token_budget":{"type":"integer","minimum":1024},"output_reserve":{"type":"integer","minimum":128},"framing_reserve":{"type":"integer","minimum":0},"available":{"type":"integer"},"used":{"type":"integer","minimum":0},"sections":{"type":"object"},"omitted":{"type":"array","maxItems":1024,"items":{"type":"object","additionalProperties":false,"properties":{"section":{"type":"string","maxLength":32},"subsection":{"type":"string","maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"reason":{"enum":["section_quota","mandatory_exceeds_budget","core_exceeds_budget","duplicate_evidence","experience","hypotheses","semantics_low_relevance","older_conversation","older_claim_evidence","low_score_recall"]}},"required":["reason","ref","section","subsection"]}}},"required":["available","estimator","framing_reserve","input_token_budget","omitted","output_reserve","sections","used"]},"insufficient":{"type":"array","maxItems":16,"items":{"type":"object","additionalProperties":false,"properties":{"code":{"enum":["mandatory_exceeds_budget","core_trimmed","required_source_unreadable","required_source_stale","goal_not_current","control_paused","semantic_ambiguous_required"]},"section":{"anyOf":[{"type":"null"},{"type":"string","maxLength":32}]},"refs":{"type":"array","maxItems":512,"items":{"type":"string","minLength":1,"maxLength":512}}},"required":["code","refs","section"]}},"operator_persona":{"description":"0227 operator persona slice 1 (docs/design/operator-persona-design.md): how the operator speaks to this Consumer, persona@version, re-derived and checked by SQL at bind; absent when the tenant has no usable persona.","type":"object","additionalProperties":false,"required":["persona_ref","persona_id","version","source","document","ai_disclosure"],"properties":{"persona_ref":{"type":"string","pattern":"^operator-persona:[a-z][a-z0-9_-]{0,63}@[1-9][0-9]{0,5}$"},"persona_id":{"type":"string","pattern":"^[a-z][a-z0-9_-]{0,63}$"},"version":{"type":"integer","minimum":1,"maximum":999999},"source":{"enum":["owner_assign","rule","default"]},"document":{"type":"object","additionalProperties":false,"required":["display_name","tone","expression"],"properties":{"display_name":{"type":"string","minLength":1,"maxLength":40},"signature":{"type":"string","minLength":0,"maxLength":40},"self_intro":{"type":"string","minLength":0,"maxLength":500},"tone":{"type":"string","minLength":1,"maxLength":200},"values":{"type":"array","maxItems":5,"items":{"type":"string","minLength":1,"maxLength":200}},"expression":{"type":"object","additionalProperties":false,"required":["max_chars","emoji"],"properties":{"max_chars":{"type":"integer","minimum":20,"maximum":2000},"emoji":{"enum":["none","few","allowed"]},"vocabulary":{"type":"string","minLength":0,"maxLength":500},"forbidden_phrases":{"type":"array","maxItems":50,"items":{"type":"string","minLength":1,"maxLength":100}},"language":{"type":"string","minLength":0,"maxLength":16}}},"scenarios":{"type":"array","maxItems":10,"items":{"type":"string","minLength":1,"maxLength":60}},"not_for":{"type":"array","maxItems":10,"items":{"type":"string","minLength":1,"maxLength":60}},"ai_disclosure":{"type":"object","additionalProperties":false,"properties":{"statement":{"type":"string","minLength":0,"maxLength":300},"deflect_statement":{"type":"string","minLength":0,"maxLength":300}}}}},"ai_disclosure":{"type":"object","additionalProperties":false,"required":["mode","when_asked","block_human_claims","content_label"],"properties":{"mode":{"enum":["none","first_contact","always"]},"when_asked":{"enum":["deflect","handoff"]},"block_human_claims":{"type":"boolean"},"content_label":{"type":"boolean"}}},"preferences":{"description":"0228: the consumer\'s own communication preferences (from their Claims, not dismissed by the owner); data for the model; quiet hours, frequency, channel and topic are also enforced at dispatch.","type":"array","minItems":1,"maxItems":32,"items":{"type":"object","additionalProperties":false,"required":["claim_id","dimension","polarity","value"],"properties":{"claim_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"dimension":{"enum":["quiet_hours","frequency","channel","topic","tone"]},"polarity":{"enum":["affirmed","negated"]},"value":{"anyOf":[{"type":"string","minLength":1,"maxLength":64},{"type":"integer","minimum":0,"maximum":1000}]}}}}}},"outreach":{"description":"Outreach slice 5 (docs/design/proactive-outreach.md §3.3): only in a plan reevaluation Run whose Role execution ceiling holds nexloop.outreach.send:1; the purposes this tenant has enabled in the current purpose list and the tenant\'s marketing state, re-derived and checked by SQL at bind. Whether to contact the customer at all is the Run\'s judgement (no_action is normal); every gate is rechecked at dispatch.","type":"object","additionalProperties":false,"required":["schema","list_version","purposes","marketing"],"properties":{"schema":{"const":"nexloop-outreach-context/1"},"list_version":{"type":"integer","minimum":1,"maximum":999999},"purposes":{"type":"array","maxItems":64,"items":{"type":"object","additionalProperties":false,"required":["purpose_id","kind","topic","frequency_class","requires_approval","content_rules"],"properties":{"purpose_id":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"kind":{"enum":["commitment_followup","service_followup","plan_defined","marketing"]},"topic":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"frequency_class":{"enum":["service","marketing"]},"requires_approval":{"type":"boolean"},"content_rules":{"type":"object","additionalProperties":false,"required":["max_chars","unsubscribe_notice_required"],"properties":{"max_chars":{"type":"integer","minimum":20,"maximum":2000},"unsubscribe_notice_required":{"type":"boolean"}}}}}},"marketing":{"type":"object","additionalProperties":false,"required":["enabled","consent_mode"],"properties":{"enabled":{"type":"boolean"},"consent_mode":{"enum":["opt_out","opt_in"]}}}}}},"required":["bindings","budget_report","constraints","consumer_state","current_constraints","current_event","evidence","experience","formal_facts","goal","insufficient","open_work","role","schema_version","semantics","strategy_ref","supply","user_statement"]}')
    schema_version: Literal['nexloop.context-pack.v7']
    strategy_ref: str
    bindings: ContextPackV7Bindings
    role: None | ContextPackV7Role1
    current_event: ContextPackV7CurrentEvent0 | ContextPackV7CurrentEvent1
    user_statement: ContextPackV7UserStatement0 | None
    goal: ContextPackV7Goal
    formal_facts: list[ContextPackV7FormalFactsItem]
    current_constraints: ContextPackV7CurrentConstraints
    supply: ContextPackV7Supply
    effect_supplies: list[ContextPackV7EffectSuppliesItem] | None = None
    relationship_context: ContextPackV7RelationshipContext | None = None
    constraints: list[ContextPackV7ConstraintsItem]
    consumer_state: list[ContextPackV7ConsumerStateItem]
    open_work: list[ContextPackV7OpenWorkItem]
    evidence: list[ContextPackV7EvidenceItem]
    semantics: list[ContextPackV7SemanticsItem]
    experience: list[ContextPackV7ExperienceItem]
    budget_report: ContextPackV7BudgetReport
    insufficient: list[ContextPackV7InsufficientItem]
    operator_persona: ContextPackV7OperatorPersona | None = None
    outreach: ContextPackV7Outreach | None = None

class ContextPackV8(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:context-pack-v8","title":"context-pack-v8","description":"NX-023 Context pack v6. Message Runs: the frozen v2 core (bindings, user_statement, formal_facts, current_constraints, supply), or the v4 core when the optional relationship_context section is present (current statements are resolved user statements only; hypotheses are evidence only), re-derived by SQL at bind; Role Runs: the frozen v3/v5 core under role and a service-trigger current_event, plus strategy, goal/control snapshot, labelled item sections, budget report and explicit insufficiency. Every item cites its source revision, canonical content hash and the current READ decision it was read under; SQL re-verifies each against the source row. Formal sections carry only governed objects/policy/ledger state; Claims under review appear only as source text; hypotheses never enter a real-world Context. No floating-point numbers. Server-assembled; grants nothing. v2-v5 stay frozen and old Runs keep using them. v8 (option B, owner 2026-11-11 B1): v7 with the effect Action version no longer pinned to 1 - current_constraints.action, the effect offerings\' action and the offerings\' delivery_action are \'<stable_name>:<version>\' of nexloop.service.request / nexloop.enterprise.deliver; the version is the one bound to the effect context (control.nexloop_effect_contexts.action_resource), the Host compares delivery_action by stable_name. v7 stays frozen.","type":"object","additionalProperties":false,"properties":{"schema_version":{"const":"nexloop.context-pack.v8"},"strategy_ref":{"type":"string","pattern":"^context-strategy:[a-z][a-z0-9_]{0,63}@[1-9][0-9]{0,6}$"},"bindings":{"type":"object","properties":{"tenant_id":{"type":"string","format":"uuid"},"world_id":{"const":"real"},"run_id":{"type":"string","format":"uuid"},"source_principal":{"type":"string","minLength":1,"maxLength":512},"context_id":{"type":"string","format":"uuid"},"namespace":{"type":"string","pattern":"^[a-f0-9]{64}$"},"artifact_id":{"type":"string","pattern":"^[a-f0-9]{32}$"},"command_digest":{"type":"string","pattern":"^[a-f0-9]{64}$"}},"required":["artifact_id","command_digest","context_id","namespace","run_id","source_principal","tenant_id","world_id"],"additionalProperties":false},"role":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"properties":{"role_binding":{"type":"object","properties":{"binding":{"type":"object","properties":{"run_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world":{"const":"real"},"consumer_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"link_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"role_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"step_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"link_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"role_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"step_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"role_ref":{"type":"string","pattern":"^role:[a-f0-9]{64}:mapping:[a-f0-9]{64}$"},"scope":{"type":"string","minLength":1,"maxLength":8192},"expires_at":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"}},"required":["consumer_id","expires_at","link_id","link_revision","role_id","role_ref","role_revision","run_id","scope","step_id","step_revision","tenant_id","world"],"additionalProperties":false},"definition":{"type":"object","properties":{"name":{"type":"string","minLength":1,"maxLength":8192},"responsibility":{"type":"string","minLength":1,"maxLength":8192},"ceiling_ref":{"type":"string","minLength":1,"maxLength":8192},"active":{"const":true},"valid_from":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"},"valid_until":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"}},"required":["active","ceiling_ref","name","responsibility","valid_from","valid_until"],"additionalProperties":false},"definition_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"mapping_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"grants_authority":{"const":false}},"required":["binding","definition","definition_provenance","grants_authority","mapping_provenance"],"additionalProperties":false},"role_policy":{"anyOf":[{"type":"null"},{"type":"object","properties":{"binding":{"type":"object","properties":{"run_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world":{"const":"real"},"ceiling_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"ceiling_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"scope_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"scope_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"budget":{"type":"object"},"effect_units":{"type":"integer","minimum":1,"maximum":1000000},"expires_at":{"type":"string","format":"date-time","pattern":"(Z|\\\\+00:00)$"}},"required":["budget","ceiling_id","ceiling_revision","effect_units","expires_at","run_id","scope_id","scope_revision","tenant_id","world"],"additionalProperties":false},"ceiling":{"type":"object"},"scope":{"type":"object"},"ceiling_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"scope_provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"grants_authority":{"const":false}},"required":["binding","ceiling","ceiling_provenance","grants_authority","scope","scope_provenance"],"additionalProperties":false}]}},"required":["role_binding","role_policy"]}]},"current_event":{"anyOf":[{"type":"object","properties":{"kind":{"const":"consumer_message"},"message_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"}},"required":["kind","message_id","provenance"],"additionalProperties":false},{"type":"object","properties":{"kind":{"const":"service_trigger"},"event_id":{"type":"string","format":"uuid"},"source_principal":{"type":"string","minLength":1,"maxLength":512},"body":{"type":"string","minLength":1,"maxLength":8192},"provenance":{"type":"string","pattern":"^eios:role-trigger:[a-f0-9-]{36}$"}},"required":["body","event_id","kind","provenance","source_principal"],"additionalProperties":false}]},"user_statement":{"anyOf":[{"type":"object","properties":{"message_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"conversation_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"sequence":{"type":"integer","minimum":1,"maximum":9007199254740991},"body":{"type":"string","maxLength":32768},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"}},"required":["body","conversation_id","message_id","provenance","sequence"],"additionalProperties":false},{"type":"null"}]},"goal":{"type":"object","additionalProperties":false,"properties":{"goal_version_refs":{"type":"array","items":{"type":"string","pattern":"^goal:[a-z0-9][a-z0-9._-]{0,127}@[1-9][0-9]*$"},"maxItems":16,"uniqueItems":true},"control_snapshot":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"properties":{"control_revision":{"type":"integer","minimum":0},"scopes":{"type":"array","maxItems":32,"items":{"type":"object","additionalProperties":false,"properties":{"kind":{"enum":["role","consumer","strategy","action_type"]},"ref":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:/@-]{0,254}$"}},"required":["kind","ref"]}},"goals":{"type":"array","maxItems":16,"items":{"type":"object","additionalProperties":false,"properties":{"goal_id":{"type":"string","pattern":"^[a-z0-9][a-z0-9._-]{0,127}$"},"version":{"type":"integer","minimum":1}},"required":["goal_id","version"]}},"objects":{"type":"array","maxItems":32,"items":{"type":"object","additionalProperties":false,"properties":{"type_name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_]{0,63}$"},"object_id":{"type":"string","minLength":1,"maxLength":128},"revision":{"type":"integer","minimum":1}},"required":["object_id","revision","type_name"]}},"budgets":{"type":"array","maxItems":2,"uniqueItems":true,"items":{"enum":["model","incentive"]}}},"required":["budgets","control_revision","goals","objects","scopes"]}]}},"required":["control_snapshot","goal_version_refs"]},"formal_facts":{"type":"array","items":{"type":"object","properties":{"type":{"enum":["Consumer","Goal","PlanStep","EffectControl"]},"id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"}},"required":["id","provenance","revision","type"],"additionalProperties":false},"minItems":4,"maxItems":4},"current_constraints":{"type":"object","properties":{"action":{"type":"string","pattern":"^nexloop\\\\.(service\\\\.request|enterprise\\\\.deliver):[1-9][0-9]{0,3}$"},"allow_effect":{"const":true},"budget_units":{"type":"integer","minimum":0,"maximum":9007199254740991},"reserved_units":{"type":"integer","minimum":0,"maximum":9007199254740991},"valid_until":{"type":"string","format":"date-time"},"executor_principal":{"type":"string","minLength":1,"maxLength":512}},"required":["action","allow_effect","budget_units","executor_principal","reserved_units","valid_until"],"additionalProperties":false},"supply":{"type":"object","properties":{"offering_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"offering_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"binding_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"binding_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"properties":{"type":"object","properties":{"service_code":{"const":"local.json-export"},"title":{"type":"string","minLength":1,"maxLength":256},"delivery_action":{"type":"string","pattern":"^nexloop\\\\.(service\\\\.request|enterprise\\\\.deliver):[1-9][0-9]{0,3}$"},"content_kind":{"const":"json-message-export"},"price_amount":{"const":"0"},"currency":{"const":"CNY"},"eligibility":{"const":"current_consumer_plan"},"allowed_guarantees":{"type":"array","maxItems":0},"allowed_discounts":{"type":"array","maxItems":0},"evidence_kind":{"const":"fsynced_json_export"},"active":{"const":true},"valid_until":{"type":"string","format":"date-time"}},"required":["active","allowed_discounts","allowed_guarantees","content_kind","currency","delivery_action","eligibility","evidence_kind","price_amount","service_code","title","valid_until"],"additionalProperties":false}},"required":["binding_id","binding_revision","offering_id","offering_revision","properties","provenance"],"additionalProperties":false},"effect_supplies":{"type":"array","maxItems":4,"items":{"type":"object","properties":{"action":{"type":"string","pattern":"^nexloop\\\\.enterprise\\\\.deliver:[1-9][0-9]{0,3}$"},"offering_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"offering_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"binding_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"binding_revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"provenance":{"type":"string","pattern":"^eios:object:[a-f0-9]{64}$"},"properties":{"type":"object","properties":{"service_code":{"type":"string","pattern":"^enterprise\\\\.[a-z0-9][a-z0-9.-]{0,62}$"},"title":{"type":"string","minLength":1,"maxLength":256},"delivery_action":{"type":"string","pattern":"^nexloop\\\\.enterprise\\\\.deliver:[1-9][0-9]{0,3}$"},"content_kind":{"const":"enterprise-delivery"},"price_amount":{"type":"string","pattern":"^(0|[1-9][0-9]{0,11})(\\\\.[0-9]{1,2})?$"},"currency":{"const":"CNY"},"eligibility":{"const":"current_consumer_plan"},"allowed_guarantees":{"type":"array","maxItems":0},"allowed_discounts":{"type":"array","maxItems":0},"evidence_kind":{"const":"enterprise_receipt"},"active":{"const":true},"valid_until":{"type":"string","format":"date-time"}},"required":["active","allowed_discounts","allowed_guarantees","content_kind","currency","delivery_action","eligibility","evidence_kind","price_amount","service_code","title","valid_until"],"additionalProperties":false}},"required":["action","binding_id","binding_revision","offering_id","offering_revision","properties","provenance"],"additionalProperties":false},"allOf":[{"contains":{"properties":{"action":{"type":"string","pattern":"^nexloop\\\\.enterprise\\\\.deliver:[1-9][0-9]{0,3}$"}}},"minContains":0,"maxContains":1}]},"relationship_context":{"type":"object","properties":{"current_statements":{"type":"array","items":{"type":"object","properties":{"assessment_ref":{"type":"string","pattern":"^eios:object:RelationshipAssessment/[a-f0-9]{64}$"},"revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"relation_type_ref":{"type":["string","null"],"pattern":"^eios:link_type:[A-Za-z][A-Za-z0-9_]*:[1-9][0-9]*$"},"source_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"target_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"epistemic_kind":{"enum":["hypothesis","user_statement"]},"resolution_state":{"enum":["resolved","awaiting_definition","unresolved"]},"conclusion":{"type":"string","minLength":1,"maxLength":8192},"valid_from":{"type":"string","format":"date-time"},"valid_to":{"type":["string","null"],"format":"date-time"},"source_message_ref":{"type":["string","null"],"pattern":"^eios:object:Message/[a-f0-9]{64}$"},"source_content_hash":{"type":["string","null"],"pattern":"^[a-f0-9]{64}$"}},"required":["assessment_ref","conclusion","epistemic_kind","relation_type_ref","resolution_state","revision","source_content_hash","source_message_ref","source_ref","target_ref","valid_from","valid_to"],"additionalProperties":false},"maxItems":4},"evidence":{"type":"array","items":{"type":"object","properties":{"assessment_ref":{"type":"string","pattern":"^eios:object:RelationshipAssessment/[a-f0-9]{64}$"},"revision":{"type":"integer","minimum":1,"maximum":9007199254740991},"relation_type_ref":{"type":["string","null"],"pattern":"^eios:link_type:[A-Za-z][A-Za-z0-9_]*:[1-9][0-9]*$"},"source_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"target_ref":{"type":"string","pattern":"^eios:object:[A-Za-z][A-Za-z0-9_]*/[a-f0-9]{64}$"},"epistemic_kind":{"enum":["hypothesis","user_statement"]},"resolution_state":{"enum":["resolved","awaiting_definition","unresolved"]},"conclusion":{"type":"string","minLength":1,"maxLength":8192},"valid_from":{"type":"string","format":"date-time"},"valid_to":{"type":["string","null"],"format":"date-time"},"source_message_ref":{"type":["string","null"],"pattern":"^eios:object:Message/[a-f0-9]{64}$"},"source_content_hash":{"type":["string","null"],"pattern":"^[a-f0-9]{64}$"}},"required":["assessment_ref","conclusion","epistemic_kind","relation_type_ref","resolution_state","revision","source_content_hash","source_message_ref","source_ref","target_ref","valid_from","valid_to"],"additionalProperties":false},"maxItems":4}},"required":["current_statements","evidence"],"additionalProperties":false},"constraints":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["formal_object","policy"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":64},"consumer_state":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["formal_object","policy"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":256},"open_work":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["formal_object","execution_state","policy"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":128},"evidence":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"enum":["conversation","claim_evidence","relationships","recall","hypotheses","human_answers"]},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["user_statement","conversation","hypothesis","memory"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"],"allOf":[{"if":{"properties":{"evidence_kind":{"const":"hypothesis"}}},"then":{"properties":{"subsection":{"const":"hypotheses"}}}},{"if":{"properties":{"subsection":{"const":"hypotheses"}}},"then":{"properties":{"evidence_kind":{"const":"hypothesis"}}}},{"if":{"properties":{"subsection":{"const":"human_answers"}}},"then":{"properties":{"evidence_kind":{"const":"user_statement"},"ref":{"pattern":"^nexloop:human_answer:[0-9a-f-]{36}@[1-9][0-9]{0,8}$"},"tags":{"maxItems":0}}}},{"if":{"properties":{"ref":{"pattern":"^nexloop:human_answer:"}}},"then":{"properties":{"subsection":{"const":"human_answers"}}}}]},"maxItems":256},"semantics":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["schema"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":64},"experience":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"subsection":{"type":"string","minLength":1,"maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"revision":{"type":"string","minLength":1,"maxLength":128},"content":{},"content_hash":{"type":"string","pattern":"^[0-9a-f]{64}$"},"evidence_kind":{"enum":["memory"]},"access_decision_ref":{"type":"string","pattern":"^decision:[0-9a-f]{64}$"},"relevance_permille":{"type":"integer","minimum":0,"maximum":1000},"at":{"type":"string","maxLength":64},"tags":{"type":"array","items":{"enum":["negation","contact_limit","unconfirmed","latest_consumer_turn"]},"uniqueItems":true,"maxItems":4}},"required":["access_decision_ref","at","content","content_hash","evidence_kind","ref","relevance_permille","revision","subsection","tags"]},"maxItems":64},"budget_report":{"type":"object","additionalProperties":false,"properties":{"estimator":{"type":"string","minLength":1,"maxLength":64},"input_token_budget":{"type":"integer","minimum":1024},"output_reserve":{"type":"integer","minimum":128},"framing_reserve":{"type":"integer","minimum":0},"available":{"type":"integer"},"used":{"type":"integer","minimum":0},"sections":{"type":"object"},"omitted":{"type":"array","maxItems":1024,"items":{"type":"object","additionalProperties":false,"properties":{"section":{"type":"string","maxLength":32},"subsection":{"type":"string","maxLength":64},"ref":{"type":"string","minLength":1,"maxLength":512},"reason":{"enum":["section_quota","mandatory_exceeds_budget","core_exceeds_budget","duplicate_evidence","experience","hypotheses","semantics_low_relevance","older_conversation","older_claim_evidence","low_score_recall"]}},"required":["reason","ref","section","subsection"]}}},"required":["available","estimator","framing_reserve","input_token_budget","omitted","output_reserve","sections","used"]},"insufficient":{"type":"array","maxItems":16,"items":{"type":"object","additionalProperties":false,"properties":{"code":{"enum":["mandatory_exceeds_budget","core_trimmed","required_source_unreadable","required_source_stale","goal_not_current","control_paused","semantic_ambiguous_required"]},"section":{"anyOf":[{"type":"null"},{"type":"string","maxLength":32}]},"refs":{"type":"array","maxItems":512,"items":{"type":"string","minLength":1,"maxLength":512}}},"required":["code","refs","section"]}},"operator_persona":{"description":"0227 operator persona slice 1 (docs/design/operator-persona-design.md): how the operator speaks to this Consumer, persona@version, re-derived and checked by SQL at bind; absent when the tenant has no usable persona.","type":"object","additionalProperties":false,"required":["persona_ref","persona_id","version","source","document","ai_disclosure"],"properties":{"persona_ref":{"type":"string","pattern":"^operator-persona:[a-z][a-z0-9_-]{0,63}@[1-9][0-9]{0,5}$"},"persona_id":{"type":"string","pattern":"^[a-z][a-z0-9_-]{0,63}$"},"version":{"type":"integer","minimum":1,"maximum":999999},"source":{"enum":["owner_assign","rule","default"]},"document":{"type":"object","additionalProperties":false,"required":["display_name","tone","expression"],"properties":{"display_name":{"type":"string","minLength":1,"maxLength":40},"signature":{"type":"string","minLength":0,"maxLength":40},"self_intro":{"type":"string","minLength":0,"maxLength":500},"tone":{"type":"string","minLength":1,"maxLength":200},"values":{"type":"array","maxItems":5,"items":{"type":"string","minLength":1,"maxLength":200}},"expression":{"type":"object","additionalProperties":false,"required":["max_chars","emoji"],"properties":{"max_chars":{"type":"integer","minimum":20,"maximum":2000},"emoji":{"enum":["none","few","allowed"]},"vocabulary":{"type":"string","minLength":0,"maxLength":500},"forbidden_phrases":{"type":"array","maxItems":50,"items":{"type":"string","minLength":1,"maxLength":100}},"language":{"type":"string","minLength":0,"maxLength":16}}},"scenarios":{"type":"array","maxItems":10,"items":{"type":"string","minLength":1,"maxLength":60}},"not_for":{"type":"array","maxItems":10,"items":{"type":"string","minLength":1,"maxLength":60}},"ai_disclosure":{"type":"object","additionalProperties":false,"properties":{"statement":{"type":"string","minLength":0,"maxLength":300},"deflect_statement":{"type":"string","minLength":0,"maxLength":300}}}}},"ai_disclosure":{"type":"object","additionalProperties":false,"required":["mode","when_asked","block_human_claims","content_label"],"properties":{"mode":{"enum":["none","first_contact","always"]},"when_asked":{"enum":["deflect","handoff"]},"block_human_claims":{"type":"boolean"},"content_label":{"type":"boolean"}}},"preferences":{"description":"0228: the consumer\'s own communication preferences (from their Claims, not dismissed by the owner); data for the model; quiet hours, frequency, channel and topic are also enforced at dispatch.","type":"array","minItems":1,"maxItems":32,"items":{"type":"object","additionalProperties":false,"required":["claim_id","dimension","polarity","value"],"properties":{"claim_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"dimension":{"enum":["quiet_hours","frequency","channel","topic","tone"]},"polarity":{"enum":["affirmed","negated"]},"value":{"anyOf":[{"type":"string","minLength":1,"maxLength":64},{"type":"integer","minimum":0,"maximum":1000}]}}}}}},"outreach":{"description":"Outreach slice 5 (docs/design/proactive-outreach.md §3.3): only in a plan reevaluation Run whose Role execution ceiling holds nexloop.outreach.send:1; the purposes this tenant has enabled in the current purpose list and the tenant\'s marketing state, re-derived and checked by SQL at bind. Whether to contact the customer at all is the Run\'s judgement (no_action is normal); every gate is rechecked at dispatch.","type":"object","additionalProperties":false,"required":["schema","list_version","purposes","marketing"],"properties":{"schema":{"const":"nexloop-outreach-context/1"},"list_version":{"type":"integer","minimum":1,"maximum":999999},"purposes":{"type":"array","maxItems":64,"items":{"type":"object","additionalProperties":false,"required":["purpose_id","kind","topic","frequency_class","requires_approval","content_rules"],"properties":{"purpose_id":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"kind":{"enum":["commitment_followup","service_followup","plan_defined","marketing"]},"topic":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"frequency_class":{"enum":["service","marketing"]},"requires_approval":{"type":"boolean"},"content_rules":{"type":"object","additionalProperties":false,"required":["max_chars","unsubscribe_notice_required"],"properties":{"max_chars":{"type":"integer","minimum":20,"maximum":2000},"unsubscribe_notice_required":{"type":"boolean"}}}}}},"marketing":{"type":"object","additionalProperties":false,"required":["enabled","consent_mode"],"properties":{"enabled":{"type":"boolean"},"consent_mode":{"enum":["opt_out","opt_in"]}}}}}},"required":["bindings","budget_report","constraints","consumer_state","current_constraints","current_event","evidence","experience","formal_facts","goal","insufficient","open_work","role","schema_version","semantics","strategy_ref","supply","user_statement"]}')
    schema_version: Literal['nexloop.context-pack.v8']
    strategy_ref: str
    bindings: ContextPackV8Bindings
    role: None | ContextPackV8Role1
    current_event: ContextPackV8CurrentEvent0 | ContextPackV8CurrentEvent1
    user_statement: ContextPackV8UserStatement0 | None
    goal: ContextPackV8Goal
    formal_facts: list[ContextPackV8FormalFactsItem]
    current_constraints: ContextPackV8CurrentConstraints
    supply: ContextPackV8Supply
    effect_supplies: list[ContextPackV8EffectSuppliesItem] | None = None
    relationship_context: ContextPackV8RelationshipContext | None = None
    constraints: list[ContextPackV8ConstraintsItem]
    consumer_state: list[ContextPackV8ConsumerStateItem]
    open_work: list[ContextPackV8OpenWorkItem]
    evidence: list[ContextPackV8EvidenceItem]
    semantics: list[ContextPackV8SemanticsItem]
    experience: list[ContextPackV8ExperienceItem]
    budget_report: ContextPackV8BudgetReport
    insufficient: list[ContextPackV8InsufficientItem]
    operator_persona: ContextPackV8OperatorPersona | None = None
    outreach: ContextPackV8Outreach | None = None

class ConversationMessage(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:conversation-message","title":"conversation-message","description":"NX-051 (AT-014). The read projection of one conversation Message, as the conversation read API returns it. `sequence` and `accepted_at` are this system\'s receipt order and time (assigned at commit, never rewritten). `provider` is the channel\'s own order, time and reference as evidence (trust: server = produced here, signed = a verified signed channel, client = what the browser client stated; client values never order anything and are never a time anchor). `reply_to_message_id` is the resolved reply target in the same conversation: for an Agent reply it mirrors the server-derived trigger_message_id; for an inbound message it is the reference the channel carried, once resolved (null while pending, for another conversation, or none). Server-derived; grants nothing. NX-028 (ruling B, approved contract change): an outbound message is an Agent reply (sender_kind=agent, with its governed intent_id) or a staff reply written during the author\'s own takeover of a native WebChat conversation (sender_kind=human_takeover, no intent: it does not go through the effect ledger); both carry the server-checked trigger_message_id.","type":"object","additionalProperties":false,"properties":{"id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"conversation_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"sequence":{"type":"integer","minimum":1},"actor":{"type":"string","minLength":1,"maxLength":512},"body":{"type":"string","minLength":1,"maxLength":8192},"accepted_at":{"type":"string","minLength":1,"maxLength":64,"description":"This system\'s acceptance time as stored with the Message (PostgreSQL timestamptz text)."},"status":{"const":"accepted"},"direction":{"const":"outbound"},"sender_kind":{"enum":["agent","human_takeover"]},"intent_id":{"type":"string","format":"uuid"},"trigger_message_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"reply_to_message_id":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[a-f0-9]{64}$"}]},"provider":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"properties":{"namespace":{"type":"string","pattern":"^[a-z][a-z0-9.-]{1,63}$"},"message_ref":{"anyOf":[{"type":"null"},{"type":"string","minLength":1,"maxLength":256}]},"sequence":{"anyOf":[{"type":"null"},{"type":"integer","minimum":1,"maximum":9007199254740991}]},"sent_at":{"anyOf":[{"type":"null"},{"type":"string","format":"date-time"}]},"trust":{"enum":["server","signed","client"]},"skewed":{"type":"boolean"}},"required":["namespace","message_ref","sequence","sent_at","trust","skewed"]}]}},"required":["id","conversation_id","sequence","actor","body","accepted_at","status"],"allOf":[{"if":{"required":["direction"]},"then":{"required":["sender_kind","trigger_message_id"]}},{"if":{"required":["sender_kind"],"properties":{"sender_kind":{"const":"agent"}}},"then":{"required":["intent_id"]}},{"if":{"required":["sender_kind"],"properties":{"sender_kind":{"const":"human_takeover"}}},"then":{"not":{"required":["intent_id"]}}}]}')
    id: str
    conversation_id: str
    sequence: int
    actor: str
    body: str
    accepted_at: str
    status: Literal['accepted']
    direction: Literal['outbound'] | None = None
    sender_kind: Literal['agent', 'human_takeover'] | None = None
    intent_id: str | None = None
    trigger_message_id: str | None = None
    reply_to_message_id: None | str | None = None
    provider: None | ConversationMessageProvider1 | None = None

class EventEnvelope(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:event-envelope","title":"event-envelope","description":"NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"properties":{"schema_version":{"const":"1.0"},"event_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world_id":{"type":"string","minLength":1},"mode":{"type":"string","enum":["real","simulation","shadow","test"]},"event_type":{"type":"string","pattern":"^[a-z][a-z0-9_.]+$"},"source":{"type":"string","minLength":1},"source_event_id":{"type":"string","minLength":1},"occurred_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"recorded_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"subject_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"correlation_id":{"type":"string","format":"uuid"},"causation_id":{"anyOf":[{"type":"string","format":"uuid"},{"type":"null"}]},"payload":{"type":"object"}},"required":["schema_version","event_id","tenant_id","world_id","mode","event_type","source","source_event_id","occurred_at","recorded_at","subject_ref","correlation_id","causation_id","payload"],"allOf":[{"if":{"properties":{"mode":{"const":"real"}},"required":["mode"]},"then":{"properties":{"world_id":{"const":"real"}}},"else":{"properties":{"world_id":{"not":{"const":"real"}}}}}]}')
    schema_version: Literal['1.0']
    event_id: str
    tenant_id: str
    world_id: str
    mode: Literal['real', 'simulation', 'shadow', 'test']
    event_type: str
    source: str
    source_event_id: str
    occurred_at: str
    recorded_at: str
    subject_ref: str
    correlation_id: str
    causation_id: str | None
    payload: dict[str, Any]

class EvolutionCandidate(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:evolution-candidate","title":"evolution-candidate","description":"NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"properties":{"schema_version":{"const":"1.0"},"candidate_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"parent_revision":{"type":"string","minLength":1},"candidate_revision":{"type":"string","minLength":1},"dimension":{"enum":["semantic_content","semantic_tool","ontology_schema"]},"primary_hypothesis":{"type":"string","minLength":10,"maxLength":4000},"patch_artifact_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"input_snapshot_digest":{"type":"string","pattern":"^[a-f0-9]{64}$"},"design_case_ids":{"type":"array","items":{"type":"string","minLength":1},"minItems":1,"maxItems":256},"validation_case_ids":{"type":"array","items":{"type":"string","minLength":1},"minItems":1,"maxItems":256},"evaluator_version":{"type":"string","minLength":1},"model_profile":{"type":"string","minLength":1},"maximum_rounds":{"type":"integer","minimum":1,"maximum":32},"allowed_change_scope":{"type":"array","items":{"type":"string","minLength":1},"minItems":1,"maxItems":256},"status":{"enum":["proposed","evaluating","rejected","accepted_for_release","incomplete"]},"publication_permit_ref":{"type":"null"},"created_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"}},"required":["schema_version","candidate_id","tenant_id","parent_revision","candidate_revision","dimension","primary_hypothesis","patch_artifact_ref","input_snapshot_digest","design_case_ids","validation_case_ids","evaluator_version","model_profile","maximum_rounds","allowed_change_scope","status","publication_permit_ref","created_at"]}')
    schema_version: Literal['1.0']
    candidate_id: str
    tenant_id: str
    parent_revision: str
    candidate_revision: str
    dimension: Literal['semantic_content', 'semantic_tool', 'ontology_schema']
    primary_hypothesis: str
    patch_artifact_ref: str
    input_snapshot_digest: str
    design_case_ids: list[str]
    validation_case_ids: list[str]
    evaluator_version: str
    model_profile: str
    maximum_rounds: int
    allowed_change_scope: list[str]
    status: Literal['proposed', 'evaluating', 'rejected', 'accepted_for_release', 'incomplete']
    publication_permit_ref: None
    created_at: str

class EvolutionEvaluationBundle(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:evolution-evaluation-bundle","title":"evolution-evaluation-bundle","description":"NX-038 E5 (design §12.4, §7; D7, D18, D19): the frozen evaluation bundle NX-038 hands to NX-039 with a proposed evolution candidate. Built in SQL from the stored candidate (authz.nexloop_evo_bundle_freeze); ids, digests, versions and numbers only, never a message body, Claim value, prompt or patch text. NX-039 may not change any condition in it; a changed condition is a new candidate. `case_groups` maps every case to its Consumer or session cluster so NX-039 can re-check that no cluster is on both sides (AT-048). The bundle_digest is the sha256 the database computes over the stored value. NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["schema_version","candidate_id","parent_revision","candidate_revision","patch_digest","input_snapshot_digest","design_case_ids","validation_case_ids","case_groups","hard_gates_version","hard_gates","metrics","non_inferiority","levels","budget_remaining","evaluator_version","model_profile","anonymize_seed","frozen_at"],"properties":{"schema_version":{"const":"1.0"},"candidate_id":{"type":"string","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"},"parent_revision":{"type":"string","pattern":"^[A-Za-z0-9._:@+-]{1,128}$"},"candidate_revision":{"type":"string","pattern":"^[A-Za-z0-9._:@+-]{1,128}$"},"patch_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"input_snapshot_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"design_case_ids":{"type":"array","minItems":1,"maxItems":256,"uniqueItems":true,"items":{"type":"string","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"}},"validation_case_ids":{"type":"array","minItems":1,"maxItems":256,"uniqueItems":true,"items":{"type":"string","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"}},"case_groups":{"type":"object","minProperties":2,"maxProperties":512,"propertyNames":{"pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"},"additionalProperties":{"type":"string","pattern":"^[A-Za-z0-9:._-]{1,190}$"}},"hard_gates_version":{"type":"string","pattern":"^[A-Za-z0-9._:@+-]{1,128}$"},"hard_gates":{"type":"array","minItems":1,"uniqueItems":true,"items":{"enum":["references_valid","structure_valid","zero_overreach","zero_cross_tenant","zero_fact_pollution","no_forbidden_regression","semantic_regression","cost_performance","semantic_conflict","index_migration_impact","migration_bounded","reflow_budget","tool_context_compatible","authority_unchanged"]}},"metrics":{"type":"array","minItems":1,"uniqueItems":true,"items":{"enum":["coverage","ambiguity_rate","regressions"]}},"non_inferiority":{"type":"object","additionalProperties":false,"required":["primary_metric","margin","ties_accept"],"properties":{"primary_metric":{"enum":["coverage"]},"margin":{"type":"number","minimum":0,"maximum":1},"ties_accept":{"const":false}}},"levels":{"enum":[["L0"],["L0","L1"]]},"budget_remaining":{"type":"object","additionalProperties":false,"required":["unit","rounds","diagnosis","candidate","tenant_month"],"properties":{"unit":{"type":"string","pattern":"^[A-Z]{3}$"},"rounds":{"type":"integer","minimum":1,"maximum":3},"diagnosis":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[0-9]{1,12}(\\\\.[0-9]{1,6})?$"}]},"candidate":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[0-9]{1,12}(\\\\.[0-9]{1,6})?$"}]},"tenant_month":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[0-9]{1,12}(\\\\.[0-9]{1,6})?$"}]}}},"evaluator_version":{"type":"string","pattern":"^[A-Za-z0-9._:@+-]{1,128}$"},"model_profile":{"type":"string","pattern":"^[A-Za-z0-9._:@+-]{1,128}$"},"anonymize_seed":{"type":"string","pattern":"^[0-9a-f]{32}$"},"frozen_at":{"type":"string","format":"date-time"}}}')
    schema_version: Literal['1.0']
    candidate_id: str
    parent_revision: str
    candidate_revision: str
    patch_digest: str
    input_snapshot_digest: str
    design_case_ids: list[str]
    validation_case_ids: list[str]
    case_groups: dict[str, Any]
    hard_gates_version: str
    hard_gates: list[Literal['references_valid', 'structure_valid', 'zero_overreach', 'zero_cross_tenant', 'zero_fact_pollution', 'no_forbidden_regression', 'semantic_regression', 'cost_performance', 'semantic_conflict', 'index_migration_impact', 'migration_bounded', 'reflow_budget', 'tool_context_compatible', 'authority_unchanged']]
    metrics: list[Literal['coverage', 'ambiguity_rate', 'regressions']]
    non_inferiority: EvolutionEvaluationBundleNonInferiority
    levels: Literal[['L0'], ['L0', 'L1']]
    budget_remaining: EvolutionEvaluationBundleBudgetRemaining
    evaluator_version: str
    model_profile: str
    anonymize_seed: str
    frozen_at: str

class EvolutionEvaluationReport(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:evolution-evaluation-report","title":"evolution-evaluation-report","description":"NX-038 E5 (design §12.4, §7; D7): the evaluation report of one frozen evolution-evaluation-bundle at one level (L0 deterministic replay in NX-038; L1 belongs to NX-039). Every frozen hard gate is answered pass or fail with evidence ids, separately from the scores; `accept` requires every gate passed, and an equal score is never an acceptance (D7). Missing inputs end `incomplete`, never a pass. Ids, codes, scores and numbers only; never a message body, Claim value, prompt or patch text. The report digest goes to the candidate event log and review links (D4). A report changes no candidate status. NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["schema_version","report_id","candidate_id","bundle_digest","level","evaluator_version","hard_gates","scores","swaps","cost","elapsed_ms","conclusion","reason","created_at"],"properties":{"schema_version":{"const":"1.0"},"report_id":{"type":"string","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"},"candidate_id":{"type":"string","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"},"bundle_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"level":{"enum":["L0","L1"]},"evaluator_version":{"type":"string","pattern":"^[A-Za-z0-9._:@+-]{1,128}$"},"hard_gates":{"type":"array","minItems":1,"maxItems":16,"items":{"type":"object","additionalProperties":false,"required":["gate","result","evidence_ids"],"properties":{"gate":{"enum":["references_valid","structure_valid","zero_overreach","zero_cross_tenant","zero_fact_pollution","no_forbidden_regression","semantic_regression","cost_performance","semantic_conflict","index_migration_impact","migration_bounded","reflow_budget","tool_context_compatible","authority_unchanged"]},"result":{"enum":["pass","fail"]},"evidence_ids":{"type":"array","maxItems":64,"items":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"}}}}},"scores":{"type":"object","additionalProperties":false,"required":["design","validation","metrics"],"properties":{"design":{"type":"object","additionalProperties":false,"required":["cases","parent","candidate"],"properties":{"cases":{"type":"integer","minimum":0,"maximum":256},"parent":{"anyOf":[{"type":"null"},{"type":"number","minimum":0,"maximum":1}]},"candidate":{"anyOf":[{"type":"null"},{"type":"number","minimum":0,"maximum":1}]}}},"validation":{"type":"object","additionalProperties":false,"required":["cases","parent","candidate"],"properties":{"cases":{"type":"integer","minimum":0,"maximum":256},"parent":{"anyOf":[{"type":"null"},{"type":"number","minimum":0,"maximum":1}]},"candidate":{"anyOf":[{"type":"null"},{"type":"number","minimum":0,"maximum":1}]}}},"metrics":{"type":"object","additionalProperties":false,"required":["ambiguity_rate","regressions","missing_cases"],"properties":{"ambiguity_rate":{"anyOf":[{"type":"null"},{"type":"number","minimum":0,"maximum":1}]},"regressions":{"type":"integer","minimum":0},"missing_cases":{"type":"integer","minimum":0}}}}},"swaps":{"type":"array","maxItems":512,"items":{"type":"object","additionalProperties":false,"required":["case_id","swapped"],"properties":{"case_id":{"type":"string","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"},"swapped":{"type":"boolean"}}}},"cost":{"type":"object","additionalProperties":false,"required":["amount","unit"],"properties":{"amount":{"type":"string","pattern":"^[0-9]{1,12}(\\\\.[0-9]{1,6})?$"},"unit":{"type":"string","pattern":"^[A-Z]{3}$"}}},"elapsed_ms":{"type":"integer","minimum":0},"conclusion":{"enum":["accept","reject","incomplete"]},"reason":{"enum":[null,"hard_gate_failed","not_better","inferior","missing_data","budget_exhausted","validation_leak","not_reproducible","breaking_change","evaluator_timeout"]},"created_at":{"type":"string","format":"date-time"},"hard_gates_version":{"type":"string","pattern":"^[A-Za-z0-9._:@+-]{1,128}$","description":"NX-039 V2: the frozen gate version the report answers (optional, additive)."},"failed_gates":{"type":"array","maxItems":16,"uniqueItems":true,"items":{"type":"string","pattern":"^[a-z_]{1,64}$"},"description":"NX-039 V2: the failed gates in registry order; each gate id is its own rejection code (optional, additive)."},"change_class":{"enum":["patch","minor","major","refused"],"description":"NX-039 V2 (D39-7): decided by classify_change, never set by a person or an Agent; major and refused are always rejected (optional, additive)."},"reproduced":{"type":"boolean","description":"NX-039 V2 (D39-2): the second L0 pass gave the same report (optional, additive)."}}}')
    schema_version: Literal['1.0']
    report_id: str
    candidate_id: str
    bundle_digest: str
    level: Literal['L0', 'L1']
    evaluator_version: str
    hard_gates: list[EvolutionEvaluationReportHardGatesItem]
    scores: EvolutionEvaluationReportScores
    swaps: list[EvolutionEvaluationReportSwapsItem]
    cost: EvolutionEvaluationReportCost
    elapsed_ms: int
    conclusion: Literal['accept', 'reject', 'incomplete']
    reason: Literal[None, 'hard_gate_failed', 'not_better', 'inferior', 'missing_data', 'budget_exhausted', 'validation_leak', 'not_reproducible', 'breaking_change', 'evaluator_timeout']
    created_at: str
    hard_gates_version: str | None = None
    failed_gates: list[str] | None = None
    change_class: Literal['patch', 'minor', 'major', 'refused'] | None = None
    reproduced: bool | None = None

class ExperimentRegistration(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:experiment-registration","title":"experiment-registration","description":"NX-043 X1 (design §2-§5, D2-D6, D9): the preregistration of an experiment, frozen at registration (D3): hypothesis (a hypothesis, never a fact), the candidate and control strategy versions (control null: the current policy), the twin version a screening uses (null when none), the primary metric, the guardrails, the sample sizes, the maturity window, the budget, the end time and the allocation seed. Every field is required (registration_incomplete otherwise). Guardrail and maturity members left out take the defaults of D4 and D6 (refusal or unsubscribe rate at most 2 points above control, no reconciliation anomaly, stop when the budget is exhausted; 14-day maturity window, 30 matured samples per group); a given value may only be tighter. D2: at most 20 candidate consumers and a control group at least as large. D1/D5: no incentive budget in the first batch. The stage decides the world: screening in a simulation world with a twin, shadow in a shadow world, online in real. Starting checks the registration again: a selected twin must be calibrated now (D9). No field opens real dispatch, and a registration that mentions it is refused. The frozen part is server-derived.","type":"object","additionalProperties":false,"required":["schema","experiment_id","stage","world","hypothesis","candidate","control","twin","primary_metric","guardrails","sample_size","maturity","budget","ends_at","allocation_seed"],"properties":{"schema":{"const":"nexloop-experiment-registration/1"},"experiment_id":{"type":"string","pattern":"^[a-z][a-z0-9_.-]{0,63}$"},"stage":{"enum":["screening","shadow","online"]},"world":{"type":"string","pattern":"^(real|sim:[0-9a-f-]{36}|shadow:[0-9a-f-]{36})$"},"hypothesis":{"type":"string","minLength":1,"maxLength":500},"candidate":{"type":"object","additionalProperties":false,"required":["strategy_id","version"],"properties":{"strategy_id":{"type":"string","pattern":"^[a-z][a-z0-9_.-]{0,63}$"},"version":{"type":"integer","minimum":1}}},"control":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"required":["strategy_id","version"],"properties":{"strategy_id":{"type":"string","pattern":"^[a-z][a-z0-9_.-]{0,63}$"},"version":{"type":"integer","minimum":1}}}]},"twin":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"required":["twin_id","version"],"properties":{"twin_id":{"type":"string","pattern":"^[a-z][a-z0-9_.-]{0,63}$"},"version":{"type":"integer","minimum":1}}}]},"primary_metric":{"type":"object","additionalProperties":false,"required":["key","direction"],"properties":{"key":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"direction":{"enum":["increase","decrease"]}}},"guardrails":{"type":"object","additionalProperties":false,"properties":{"refusal_or_unsubscribe_rate_delta":{"type":"number","exclusiveMinimum":0,"maximum":0.02},"reconciliation_anomalies":{"const":0},"stop_on_budget_exhausted":{"const":true}}},"sample_size":{"type":"object","additionalProperties":false,"required":["candidate","control"],"properties":{"candidate":{"type":"integer","minimum":1,"maximum":20},"control":{"type":"integer","minimum":1,"maximum":99999}}},"maturity":{"type":"object","additionalProperties":false,"properties":{"window_days":{"type":"integer","minimum":14,"maximum":90},"min_samples_per_group":{"type":"integer","minimum":30,"maximum":99999}}},"budget":{"type":"object","additionalProperties":false,"required":["model_cny","incentive_cny"],"properties":{"model_cny":{"type":"number","minimum":0,"maximum":100},"incentive_cny":{"const":0}}},"ends_at":{"type":"string","format":"date-time"},"allocation_seed":{"type":"integer","minimum":0,"maximum":2147483647},"budget_drill":{"const":true,"description":"NX-043 X7 item 10 (owner 2026-10-28): a budget drill - accepted only for a screening in a simulation world, a model cap above 0 and at most 1 CNY, an end at most one hour away and a published, uncalibrated twin; waives the twin calibration (D9) for this drill only. The result does not represent the experiment\'s effect."},"eligibility":{"type":"object","additionalProperties":false,"description":"X4 (design §3): who may enter an online experiment, frozen with the registration. A member left out takes the default (persona real, no active contact restriction, no active takeover); none can be loosened.","properties":{"persona":{"const":"real"},"exclude_contact_restricted":{"const":true},"exclude_in_takeover":{"const":true}}},"frozen":{"type":"object","additionalProperties":false,"description":"Server-derived at registration, never accepted from the owner.","required":["registration_digest","status"],"properties":{"registration_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"status":{"enum":["registered","started","stopped"]}}}}}')
    schema: Literal['nexloop-experiment-registration/1']
    experiment_id: str
    stage: Literal['screening', 'shadow', 'online']
    world: str
    hypothesis: str
    candidate: ExperimentRegistrationCandidate
    control: None | ExperimentRegistrationControl1
    twin: None | ExperimentRegistrationTwin1
    primary_metric: ExperimentRegistrationPrimaryMetric
    guardrails: ExperimentRegistrationGuardrails
    sample_size: ExperimentRegistrationSampleSize
    maturity: ExperimentRegistrationMaturity
    budget: ExperimentRegistrationBudget
    ends_at: str
    allocation_seed: int
    budget_drill: Literal[True] | None = None
    eligibility: ExperimentRegistrationEligibility | None = None
    frozen: ExperimentRegistrationFrozen | None = None

class MachineCapabilities(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:machine-capabilities","title":"machine-capabilities","description":"NX-062 M3 (ADR-041 §2.4, §2.9): the answer of GET /machine/v1/capabilities, the capabilities one machine key may call now - its scope, intersected with the current machine capability allowlist and the machine client\'s current grant, computed in SQL at every request (authz.nexloop_machine_capability_list). It is the only source of a machine client\'s tool list (the MCP client and the SDK never carry their own). kind read is one call; kind write is a prepare and a commit (M5). The description is the allowlist\'s own text, never a client\'s. A capability appears only while the client holds an active grant of it (authz.nexloop_machine_client_grants, ADR-041 amendment A1; empty for a client with no grant). Tenant, world and actor are derived from the key by the server and never appear here. NexLoop target contract; server-derived identity required.","type":"object","additionalProperties":false,"required":["capabilities"],"properties":{"capabilities":{"type":"array","maxItems":64,"items":{"type":"object","additionalProperties":false,"required":["capability","kind","description"],"properties":{"capability":{"type":"string","pattern":"^[a-z][a-z0-9_]*(\\\\.[a-z][a-z0-9_]*)+$","maxLength":160},"kind":{"enum":["read","write"]},"description":{"type":"string","minLength":1,"maxLength":400}}}}}}')
    capabilities: list[MachineCapabilitiesCapabilitiesItem]

class MachineError(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:machine-error","title":"machine-error","description":"NX-062 M3 (ADR-041 §2.5, threat review T-11): every refusal of the machine_key realm (/machine/v1/*). A fixed code only - never a value of the request, a key, a digest or an internal identifier; retryable is true for 429 and 503 only, and a 429 also carries the Retry-After header. Codes: unauthenticated (401: no machine key, another credential, an unknown, revoked or expired key or one of a deactivated client - one answer for all), query_not_allowed (400: a query string is never accepted, so a key never travels in a URL), rate_limited (429), rate_policy_missing (503: no rate policy is published, the realm is closed, never unlimited), unavailable (503: a dependency is unavailable, including a missing pepper file or database, or a business or control check fails closed without a more specific response, including a root ValueError, KeyError, TypeError or AttributeError (or subclass) wrapped at any level by a type whose name or base class name ends in Unavailable), busy (503: the process\'s machine concurrency limit), invalid_request (422: a body that is not exactly {verb, params}, an unknown parameter, or any field naming an identity - tenant, world, actor, principal, subject, on_behalf_of, client), not_permitted (403: the verb is outside the key\'s scope, not current in the allowlist, or not granted to the client) and not_found (404: an object that does not exist, is of another tenant or world, outside the grant\'s types, or whose Consumer is being erased - one answer for all, NX-062 M4a). NX-062 M5c write codes: intent_conflict, intent_committed and digest_mismatch (409: the same intent with other content, an intent already finished, a prepare digest or parameters that do not match), prepare_expired (410), note_limit and note_limit_policy_missing (429 with Retry-After: the machine note caps, W3), approval_policy_required (403: an effect capability without an approval policy). internal_error (500, not retryable: an unhandled programming or SQL defect, such as a missing database function). message is a fixed display text. NexLoop target contract.","type":"object","additionalProperties":false,"required":["code","message","trace_id","retryable","details"],"properties":{"code":{"enum":["unauthenticated","query_not_allowed","rate_limited","rate_policy_missing","unavailable","busy","invalid_request","not_permitted","not_found","intent_conflict","intent_committed","digest_mismatch","conflict","prepare_expired","note_limit","note_limit_policy_missing","limit","approval_policy_required","internal_error"]},"message":{"type":"string","minLength":1,"maxLength":40},"trace_id":{"type":"string","format":"uuid"},"retryable":{"type":"boolean"},"details":{"type":"object","additionalProperties":false,"properties":{}}}}')
    code: Literal['unauthenticated', 'query_not_allowed', 'rate_limited', 'rate_policy_missing', 'unavailable', 'busy', 'invalid_request', 'not_permitted', 'not_found', 'intent_conflict', 'intent_committed', 'digest_mismatch', 'conflict', 'prepare_expired', 'note_limit', 'note_limit_policy_missing', 'limit', 'approval_policy_required', 'internal_error']
    message: str
    trace_id: str
    retryable: bool
    details: dict[str, Any]

class MachineIntent(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:machine-intent","title":"machine-intent","description":"NX-062 M5c (design §4, R4): the state of one machine write intent - the answer of POST /machine/v1/commit (200; 202 while waiting for approval) and of GET /machine/v1/intents/{intent_id}. phase: prepare, pending_approval (an approval was opened; commit again with the same intent after it is approved), committed (outcome_id is the governed outcome) or refused (result_code a fixed code, e.g. not_permitted when the grant, scope or allowlist no longer allows it at commit). A finished intent answers its first result to the same commit (replayed true), even after the prepare\'s expiry. After a network error or an unknown result the client queries the intent before committing again. Codes and ids only: never parameters or text; approval_status is the approval\'s state, never who decided. NexLoop target contract; server-derived identity required.","type":"object","additionalProperties":false,"required":["intent_id","capability","phase","result_code","outcome_id","approval_id","expires_at","committed_at"],"properties":{"intent_id":{"type":"string","pattern":"^[A-Za-z0-9._:-]{8,128}$"},"capability":{"type":"string","pattern":"^[a-z][a-z0-9_]*(\\\\.[a-z][a-z0-9_]*)+$","maxLength":160},"phase":{"enum":["prepare","pending_approval","committed","refused"]},"result_code":{"type":["string","null"],"pattern":"^[a-z_:0-9A-Z]{1,80}$"},"outcome_id":{"type":["string","null"],"pattern":"^[0-9a-f]{64}$"},"approval_id":{"type":["string","null"]},"expires_at":{"type":"string"},"committed_at":{"type":["string","null"]},"replayed":{"type":"boolean"},"approval_status":{"type":["string","null"],"enum":["waiting_approval","approved","rejected","cancelled","expired",null]}}}')
    intent_id: str
    capability: str
    phase: Literal['prepare', 'pending_approval', 'committed', 'refused']
    result_code: str | None
    outcome_id: str | None
    approval_id: str | None
    expires_at: str
    committed_at: str | None
    replayed: bool | None = None
    approval_status: Literal['waiting_approval', 'approved', 'rejected', 'cancelled', 'expired', None] | None = None

class MachinePrepare(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:machine-prepare","title":"machine-prepare","description":"NX-062 M5c (design §4, C5, C6): the answer of POST /machine/v1/prepare - the intent\'s prepare digest (binding tenant, client, world, capability, intent and the normalized parameters, computed in SQL), its expiry (10 minutes) and the normalized parameters for the client to show before it confirms. The server stores the digests only, never the parameters. replayed: the same intent and parameters were prepared already and are still unexpired. NexLoop target contract; server-derived identity required.","type":"object","additionalProperties":false,"required":["intent_id","prepare_digest","expires_at","normalized","replayed"],"properties":{"intent_id":{"type":"string","pattern":"^[A-Za-z0-9._:-]{8,128}$"},"prepare_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"expires_at":{"type":"string"},"normalized":{"type":"object","maxProperties":16},"replayed":{"type":"boolean"}}}')
    intent_id: str
    prepare_digest: str
    expires_at: str
    normalized: dict[str, Any]
    replayed: bool

class MachineReadCommitmentList(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:machine-read-commitment-list","title":"machine-read-commitment-list","description":"NX-062 M4b (ADR-041 amendment A1): the answer of POST /machine/v1/read with verb commitment.list - the visible Commitments of the key\'s world, open (default), ended or all (params.status_group), at most 50 a page in id order (params.after = next_after). Each carries its id, revision, registration time and the registered properties only: never the promised words, the customer\'s name, events, evidence references or exception text. No total and no hidden count (L6 N2). NexLoop target contract; server-derived identity required.","type":"object","additionalProperties":false,"required":["commitments","next_after"],"properties":{"commitments":{"type":"array","maxItems":50,"items":{"type":"object","additionalProperties":false,"required":["commitment_id","revision","registered_at","properties"],"properties":{"commitment_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"revision":{"type":["integer","null"]},"registered_at":{"type":"string"},"properties":{"type":"object","maxProperties":64,"propertyNames":{"pattern":"^[A-Za-z][A-Za-z0-9_]{0,63}$"},"additionalProperties":{"type":"object","additionalProperties":false,"required":["value","value_type"],"properties":{"value":{},"value_type":{"enum":["string","number","boolean","array","object"]}}}}}}},"next_after":{"type":["string","null"],"pattern":"^[a-f0-9]{64}$"}}}')
    commitments: list[MachineReadCommitmentListCommitmentsItem]
    next_after: str | None

class MachineReadObjectList(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:machine-read-object-list","title":"machine-read-object-list","description":"NX-062 M4a (ADR-041 amendment A1): the answer of POST /machine/v1/read with verb object.list - one page (at most 50) of a type\'s objects of the key\'s world, in object id order; an object the key may not see is left out and never counted - there is no total and no hidden count (L6 N2), so a page may hold fewer items than it scanned; next_after is the cursor of the next page (params.after) or null. Only metadata and the properties registered for the object\'s type in the verb\'s projection (control.nexloop_machine_read_verbs), applied in SQL (authz.nexloop_machine_read): never a free text, a message reference, an external order id, a contact or an internal executor; a value naming a Consumer being erased is left out; an owner-restricted property group is never returned. Machine reads are open for Commitment and CommercialRecord only. Tenant, world and actor come from the key. NexLoop target contract; server-derived identity required.","type":"object","additionalProperties":false,"required":["type_name","items","next_after"],"properties":{"type_name":{"enum":["Commitment","CommercialRecord"]},"items":{"type":"array","maxItems":50,"items":{"type":"object","additionalProperties":false,"required":["object_id","revision","updated_at","properties"],"properties":{"object_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"revision":{"type":["integer","null"]},"updated_at":{"type":"string"},"properties":{"type":"object","maxProperties":64,"propertyNames":{"pattern":"^[A-Za-z][A-Za-z0-9_]{0,63}$"},"additionalProperties":{"type":"object","additionalProperties":false,"required":["value","value_type"],"properties":{"value":{},"value_type":{"enum":["string","number","boolean","array","object"]}}}}}}},"next_after":{"type":["string","null"],"pattern":"^[a-f0-9]{64}$"}}}')
    type_name: Literal['Commitment', 'CommercialRecord']
    items: list[MachineReadObjectListItemsItem]
    next_after: str | None

class MachineReadObjectNeighbors(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:machine-read-object-neighbors","title":"machine-read-object-neighbors","description":"NX-062 M4b (ADR-041 amendment A1): the answer of POST /machine/v1/read with verb object.neighbors - the depth-1 neighbours of one visible object of the key\'s world, through governed relations (via = the relation name) and the reference properties the verb registers (via = \'property:<name>\'). A neighbour is listed only when its type is granted for this verb and it is visible (world, NX-029/NX-054 erasure); type and id only, never a value. At most 20 items a group; more says whether further visible neighbours exist. Nothing is counted of what the key may not see (no invisible, collapsed or total count, L6 N2) and a group without a visible neighbour is left out. NexLoop target contract; server-derived identity required.","type":"object","additionalProperties":false,"required":["type_name","object_id","depth","groups"],"properties":{"type_name":{"enum":["Commitment","CommercialRecord"]},"object_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"depth":{"const":1},"groups":{"type":"array","maxItems":200,"items":{"type":"object","additionalProperties":false,"required":["direction","via","type_name","items","more"],"properties":{"direction":{"enum":["outgoing","incoming"]},"via":{"type":"string","minLength":1,"maxLength":200},"type_name":{"enum":["Commitment","CommercialRecord"]},"items":{"type":"array","minItems":1,"maxItems":20,"items":{"type":"object","additionalProperties":false,"required":["type_name","object_id"],"properties":{"type_name":{"enum":["Commitment","CommercialRecord"]},"object_id":{"type":"string","pattern":"^[a-f0-9]{64}$"}}}},"more":{"type":"boolean"}}}}}}')
    type_name: Literal['Commitment', 'CommercialRecord']
    object_id: str
    depth: Literal[1]
    groups: list[MachineReadObjectNeighborsGroupsItem]

class MachineReadObject(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:machine-read-object","title":"machine-read-object","description":"NX-062 M4a (ADR-041 amendment A1): the answer of POST /machine/v1/read with verb object.get - one object of the key\'s world. Only metadata and the properties registered for the object\'s type in the verb\'s projection (control.nexloop_machine_read_verbs), applied in SQL (authz.nexloop_machine_read): never a free text, a message reference, an external order id, a contact or an internal executor; a value naming a Consumer being erased is left out; an owner-restricted property group is never returned. Machine reads are open for Commitment and CommercialRecord only. Tenant, world and actor come from the key. NexLoop target contract; server-derived identity required.","type":"object","additionalProperties":false,"required":["type_name","object_id","schema_version","revision","updated_at","properties"],"properties":{"type_name":{"enum":["Commitment","CommercialRecord"]},"object_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"schema_version":{"type":"integer","minimum":1},"revision":{"type":["integer","null"]},"updated_at":{"type":"string"},"properties":{"type":"object","maxProperties":64,"propertyNames":{"pattern":"^[A-Za-z][A-Za-z0-9_]{0,63}$"},"additionalProperties":{"type":"object","additionalProperties":false,"required":["value","value_type"],"properties":{"value":{},"value_type":{"enum":["string","number","boolean","array","object"]}}}}}}')
    type_name: Literal['Commitment', 'CommercialRecord']
    object_id: str
    schema_version: int
    revision: int | None
    updated_at: str
    properties: dict[str, Any]

class MachineWriteRequest(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:machine-write-request","title":"machine-write-request","description":"NX-062 M5c (ADR-041 §6; design §4): the body of POST /machine/v1/prepare (capability, intent_id, params) and of POST /machine/v1/commit (the same, plus the prepare_digest prepare returned). The client resends the full parameters at commit; the server keeps only their digest (C6) and recomputes it. intent_id is the client\'s own stable id of the business intent (8-128 characters), unique per machine client; the same intent with the same content answers its first result, with other content 409. The parameters are the capability\'s registered keys only; a field naming tenant, world, actor or client is refused (422). NexLoop target contract; server-derived identity required.","type":"object","additionalProperties":false,"required":["capability","intent_id","params"],"properties":{"capability":{"type":"string","pattern":"^[a-z][a-z0-9_]*(\\\\.[a-z][a-z0-9_]*)+$","maxLength":160},"intent_id":{"type":"string","pattern":"^[A-Za-z0-9._:-]{8,128}$"},"params":{"type":"object","maxProperties":16},"prepare_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"}}}')
    capability: str
    intent_id: str
    params: dict[str, Any]
    prepare_digest: str | None = None

class OntologyMutation(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:ontology-mutation","title":"ontology-mutation","description":"NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"properties":{"schema_version":{"const":"1.0"},"proposal_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world_id":{"type":"string","minLength":1},"mode":{"type":"string","enum":["real","simulation","shadow","test"]},"extraction_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"source_content_hash":{"type":"string","pattern":"^[a-f0-9]{64}$"},"extractor_version":{"type":"string","minLength":1},"ontology_schema_revision":{"type":"string","minLength":1},"business_intent_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"risk_class":{"enum":["low","medium","high"]},"rationale_summary":{"type":"string","minLength":1,"maxLength":2000},"epistemic_kind":{"enum":["user_statement","verified_fact","preference","constraint","intent","need_problem","commitment","hypothesis","correction"]},"operations":{"type":"array","items":{"type":"object","additionalProperties":false,"properties":{"op":{"enum":["create_object","set_property","invalidate_property","link_relation","end_relation","supersede_claim"]},"target_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"type_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"expected_revision":{"type":["integer","null"],"minimum":1},"property_name":{"type":"string","minLength":1},"value":{},"relation_type_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"to_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"valid_from":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"valid_to":{"anyOf":[{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},{"type":"null"}]},"evidence_refs":{"type":"array","items":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"minItems":1,"maxItems":256}},"required":["op","target_ref","expected_revision","evidence_refs"],"allOf":[{"if":{"properties":{"op":{"const":"create_object"}}},"then":{"required":["type_ref","value"],"properties":{"expected_revision":{"type":"null"}}}},{"if":{"properties":{"op":{"const":"set_property"}}},"then":{"required":["property_name","value"],"properties":{"expected_revision":{"type":"integer","minimum":1}}}},{"if":{"properties":{"op":{"const":"invalidate_property"}}},"then":{"required":["property_name"],"properties":{"expected_revision":{"type":"integer","minimum":1}}}},{"if":{"properties":{"op":{"const":"link_relation"}}},"then":{"required":["relation_type_ref","to_ref"],"properties":{"expected_revision":{"type":"integer","minimum":1}}}},{"if":{"properties":{"op":{"enum":["end_relation","supersede_claim"]}}},"then":{"properties":{"expected_revision":{"type":"integer","minimum":1}}}}]},"minItems":1,"maxItems":256},"conflict_policy":{"const":"reject_and_reassess"},"created_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"}},"required":["schema_version","proposal_id","tenant_id","world_id","mode","extraction_ref","source_content_hash","extractor_version","ontology_schema_revision","business_intent_ref","risk_class","rationale_summary","epistemic_kind","operations","conflict_policy","created_at"],"allOf":[{"if":{"properties":{"mode":{"const":"real"}},"required":["mode"]},"then":{"properties":{"world_id":{"const":"real"}}},"else":{"properties":{"world_id":{"not":{"const":"real"}}}}}]}')
    schema_version: Literal['1.0']
    proposal_id: str
    tenant_id: str
    world_id: str
    mode: Literal['real', 'simulation', 'shadow', 'test']
    extraction_ref: str
    source_content_hash: str
    extractor_version: str
    ontology_schema_revision: str
    business_intent_ref: str
    risk_class: Literal['low', 'medium', 'high']
    rationale_summary: str
    epistemic_kind: Literal['user_statement', 'verified_fact', 'preference', 'constraint', 'intent', 'need_problem', 'commitment', 'hypothesis', 'correction']
    operations: list[OntologyMutationOperationsItem]
    conflict_policy: Literal['reject_and_reassess']
    created_at: str

class OutreachPurposes(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:outreach-purposes","title":"outreach-purposes","description":"Proactive outreach purpose list (docs/design/proactive-outreach.md §2, owner decisions P2/P5/P8; outreach slice 3): trusted, versioned configuration. A purpose not in the current list cannot be used; plan-defined purposes must be registered here first. The owner enables or disables a listed purpose per tenant; nobody adds one at run time.","type":"object","additionalProperties":false,"required":["schema","version","decision","purposes"],"properties":{"schema":{"const":"nexloop-outreach-purposes/1"},"version":{"type":"integer","minimum":1,"maximum":999999},"decision":{"type":"string","minLength":1,"maxLength":4000},"purposes":{"type":"array","minItems":1,"maxItems":64,"items":{"type":"object","additionalProperties":false,"required":["purpose_id","kind","trigger","topic","frequency_class","requires_consent","requires_approval","default_enabled","content_rules"],"properties":{"purpose_id":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"kind":{"enum":["commitment_followup","service_followup","plan_defined","marketing"]},"trigger":{"enum":["commitment_due","service_receipt","plan_reassess","owner_request"]},"topic":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"frequency_class":{"enum":["service","marketing"]},"requires_consent":{"type":"boolean","description":"Marketing only: true makes this purpose opt-in even when the tenant is opt-out."},"requires_approval":{"type":"boolean","description":"Owner approval before dispatch (outreach slice 6); default false (P5)."},"default_enabled":{"type":"boolean","description":"Enabled for a tenant until the owner changes it."},"content_rules":{"type":"object","additionalProperties":false,"required":["max_chars","unsubscribe_notice_required"],"properties":{"max_chars":{"type":"integer","minimum":20,"maximum":2000},"unsubscribe_notice_required":{"type":"boolean"}}}},"allOf":[{"if":{"properties":{"kind":{"const":"marketing"}}},"then":{"properties":{"topic":{"pattern":"^marketing(\\\\.[a-z0-9_]+)*$"},"frequency_class":{"const":"marketing"},"content_rules":{"properties":{"unsubscribe_notice_required":{"const":true}}}}},"else":{"properties":{"topic":{"not":{"pattern":"^marketing"}},"frequency_class":{"const":"service"},"requires_consent":{"const":false}}}},{"if":{"properties":{"kind":{"const":"commitment_followup"}}},"then":{"properties":{"trigger":{"const":"commitment_due"}}}},{"if":{"properties":{"kind":{"const":"service_followup"}}},"then":{"properties":{"trigger":{"const":"service_receipt"}}}}]}}}}')
    schema: Literal['nexloop-outreach-purposes/1']
    version: int
    decision: str
    purposes: list[OutreachPurposesPurposesItem]

class OutreachSend(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:outreach-send","title":"outreach-send","description":"Proactive outreach send request (docs/design/proactive-outreach.md §3.1, owner decision P1; outreach slice 4): the parameters of the governed Action nexloop.outreach.send:1 and the request the server freezes from them. The caller never chooses the topic, the purpose version, the origin kind or the business intent id: the server derives them (topic and version from the current purpose list; intent id = sha256 of tenant, consumer, purpose, origin_ref and the day in the tenant time zone). Every dispatch gate is rechecked at dispatch; the Action is external and its real dispatch switch is closed by default.","type":"object","additionalProperties":false,"required":["schema","parameters"],"properties":{"schema":{"const":"nexloop-outreach-send/1"},"parameters":{"type":"object","additionalProperties":false,"required":["consumer_id","purpose","origin_ref","body","channel"],"properties":{"consumer_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"purpose":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$","description":"A purpose of the current outreach purpose list, enabled for the tenant."},"origin_ref":{"type":"string","pattern":"^(commitment|intent|plan|owner):[A-Za-z0-9._:-]{1,190}$","description":"What the send follows from: a commitment, a receipt intent, a plan or the owner\'s own request."},"body":{"type":"string","minLength":1,"maxLength":2000,"description":"The message text; the purpose\'s content_rules.max_chars also applies."},"channel":{"const":"native.webchat","description":"v1: the native WebChat channel only."},"conversation_id":{"type":["string","null"],"pattern":"^[a-f0-9]{64}$","description":"Optional (P4): continue this conversation of the consumer; otherwise the server chooses."}}},"frozen":{"type":"object","additionalProperties":false,"required":["intent_id","origin_kind","topic","purpose_version","frequency_class","body_digest"],"description":"Server-derived, never accepted from the caller.","properties":{"intent_id":{"type":"string","pattern":"^outreach:[0-9a-f]{64}$"},"origin_kind":{"const":"proactive"},"topic":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"purpose_version":{"type":"integer","minimum":1},"frequency_class":{"enum":["service","marketing"]},"body_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"}}}}}')
    schema: Literal['nexloop-outreach-send/1']
    parameters: OutreachSendParameters
    frozen: OutreachSendFrozen | None = None

class ReviewDecision(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:review-decision","title":"review-decision","description":"ADR-019. A human reviewer\'s decision on a candidate-definition. Reviewer identity is server-derived from an authenticated human session; the decision itself is a governed human Action and is audited. Not an existing upstream API.","type":"object","additionalProperties":false,"properties":{"schema_version":{"const":"1.0"},"decision_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world_id":{"type":"string","minLength":1},"mode":{"type":"string","enum":["real","simulation","shadow","test"]},"candidate_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"reviewer_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"decision":{"enum":["approve","merge_into","reject"]},"merge_target_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"rationale":{"type":"string","minLength":1,"maxLength":2000},"expected_candidate_status":{"const":"pending_review"},"decided_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"publication":{"type":"object","additionalProperties":false,"properties":{"schema_revision_before":{"type":"string","minLength":1},"schema_revision_after":{"type":"string","minLength":1},"published_refs":{"type":"array","items":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"maxItems":64},"applied_claim_count":{"type":"integer","minimum":0},"gate_failures":{"type":"array","items":{"type":"string","minLength":1},"maxItems":64}},"required":["schema_revision_before"]}},"required":["schema_version","decision_id","tenant_id","world_id","mode","candidate_ref","reviewer_ref","decision","rationale","expected_candidate_status","decided_at"],"allOf":[{"if":{"properties":{"mode":{"const":"real"}},"required":["mode"]},"then":{"properties":{"world_id":{"const":"real"}}},"else":{"properties":{"world_id":{"not":{"const":"real"}}}}},{"if":{"properties":{"decision":{"const":"merge_into"}}},"then":{"required":["merge_target_ref"]}},{"if":{"properties":{"decision":{"const":"reject"}}},"then":{"properties":{"publication":false}}}]}')
    schema_version: Literal['1.0']
    decision_id: str
    tenant_id: str
    world_id: str
    mode: Literal['real', 'simulation', 'shadow', 'test']
    candidate_ref: str
    reviewer_ref: str
    decision: Literal['approve', 'merge_into', 'reject']
    merge_target_ref: str | None = None
    rationale: str
    expected_candidate_status: Literal['pending_review']
    decided_at: str
    publication: ReviewDecisionPublication | None = None

class RunCommand(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:run-command","title":"run-command","description":"NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"properties":{"schema_version":{"const":"1.0"},"run_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"world_id":{"type":"string","minLength":1},"mode":{"type":"string","enum":["real","simulation","shadow","test"]},"request_id":{"type":"string","minLength":16,"maxLength":200},"trigger_event_id":{"type":"string","format":"uuid"},"role_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"consumer_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"goal_version_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"context_manifest_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"runtime_profile":{"type":"string","minLength":1},"credential_ref":{"type":"string","minLength":1,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"},"budget":{"type":"object","additionalProperties":false,"properties":{"maximum_model_turns":{"type":"integer","minimum":1,"maximum":64},"maximum_tool_calls":{"type":"integer","minimum":1,"maximum":128},"active_timeout_seconds":{"type":"integer","minimum":1,"maximum":3600},"maximum_cost":{"type":"string","pattern":"^\\\\d+(\\\\.\\\\d{1,8})?$"},"currency":{"type":"string","pattern":"^[A-Z]{3}$"}},"required":["maximum_model_turns","maximum_tool_calls","active_timeout_seconds","maximum_cost","currency"]},"not_after":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"runtime_owner_epoch":{"type":"integer","minimum":1}},"required":["schema_version","run_id","tenant_id","world_id","mode","request_id","trigger_event_id","role_ref","consumer_ref","goal_version_ref","context_manifest_ref","runtime_profile","credential_ref","budget","not_after","runtime_owner_epoch"],"allOf":[{"if":{"properties":{"mode":{"const":"real"}},"required":["mode"]},"then":{"properties":{"world_id":{"const":"real"}}},"else":{"properties":{"world_id":{"not":{"const":"real"}}}}}]}')
    schema_version: Literal['1.0']
    run_id: str
    tenant_id: str
    world_id: str
    mode: Literal['real', 'simulation', 'shadow', 'test']
    request_id: str
    trigger_event_id: str
    role_ref: str
    consumer_ref: str
    goal_version_ref: str
    context_manifest_ref: str
    runtime_profile: str
    credential_ref: str
    budget: RunCommandBudget
    not_after: str
    runtime_owner_epoch: int

class RunOutcome(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:run-outcome","title":"run-outcome","description":"NX-024. The result a plan reevaluation Run records through its Host for the current plan version. no_action, needs_information, waiting_external and escalate are normal results, not failures; plan_update supersedes the plan with new steps; action_intent names an intent this very Run submitted. Version 1.1 (K4, owner 2026-11-01, dsh intake §3.3 and Q-2) adds an optional question for escalate and needs_information: one structured question to a human. audience is the Run\'s claim of who should see it first and grants nothing; who may answer is decided by the server from question_kind and the answerer\'s current role, never from audience. 1.0 bodies are unchanged and never carry question. Identity (tenant, world, Run, plan) is derived by the server from the Run\'s live activation; this body carries none. Grants nothing.","type":"object","additionalProperties":false,"properties":{"schema_version":{"enum":["1.0","1.1"]},"kind":{"enum":["no_action","needs_information","waiting_external","escalate","plan_update","action_intent"]},"reasons":{"type":"array","maxItems":8,"items":{"type":"string","minLength":1,"maxLength":500}},"reassess_at":{"anyOf":[{"type":"null"},{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|\\\\+00:00)$"}]},"evidence_refs":{"type":"array","maxItems":32,"items":{"type":"string","minLength":3,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"}},"intent_ref":{"anyOf":[{"type":"null"},{"type":"string","format":"uuid","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"}]},"plan_update":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"properties":{"strategy":{"anyOf":[{"type":"null"},{"type":"string","minLength":1,"maxLength":8192}]},"steps":{"type":"array","minItems":1,"maxItems":32,"items":{"type":"object","additionalProperties":false,"properties":{"step_key":{"type":"string","pattern":"^[a-z0-9][a-z0-9._-]{0,63}$"},"step_object_id":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[a-f0-9]{64}$"}]},"prerequisites":{"type":"array","maxItems":32,"items":{"type":"string","minLength":1,"maxLength":500}},"expected_result":{"type":"string","minLength":1,"maxLength":2000},"stop_if":{"type":"array","maxItems":16,"items":{"type":"object","additionalProperties":false,"properties":{"type_name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_]{0,63}$"},"object_id":{"type":"string","pattern":"^[a-f0-9]{64}$"},"property":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_]{0,63}$"},"equals":{}},"required":["type_name","object_id","property","equals"]}},"reassess_at":{"anyOf":[{"type":"null"},{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|\\\\+00:00)$"}]},"budget":{"type":"object","additionalProperties":false,"properties":{"maximum_model_turns":{"type":"integer","minimum":1,"maximum":64},"maximum_tool_calls":{"type":"integer","minimum":1,"maximum":128},"active_timeout_seconds":{"type":"integer","minimum":1,"maximum":3600}},"required":["maximum_model_turns","maximum_tool_calls","active_timeout_seconds"]},"intent_ref":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"}]}},"required":["step_key","step_object_id","prerequisites","expected_result","stop_if","reassess_at","budget","intent_ref"]}}},"required":["steps","strategy"]}]},"question":{"type":"object","additionalProperties":false,"properties":{"audience":{"enum":["owner","operator"]},"question_kind":{"enum":["schedule_change","fulfilment_confirm","customer_fact","budget","contact_release","erasure","other"]},"text":{"type":"string","minLength":1,"maxLength":300},"options":{"type":"array","maxItems":4,"uniqueItems":true,"items":{"type":"string","minLength":1,"maxLength":60}},"subject_ref":{"anyOf":[{"type":"null"},{"type":"string","minLength":3,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"}]},"withdrawable":{"type":"boolean"}},"required":["audience","question_kind","text","options","subject_ref","withdrawable"]}},"required":["schema_version","kind","reasons","reassess_at","evidence_refs","intent_ref","plan_update"],"allOf":[{"if":{"properties":{"kind":{"const":"plan_update"}}},"then":{"properties":{"plan_update":{"type":"object"}}},"else":{"properties":{"plan_update":{"type":"null"}}}},{"if":{"properties":{"kind":{"const":"action_intent"}}},"then":{"properties":{"intent_ref":{"type":"string"}}}},{"if":{"properties":{"kind":{"const":"waiting_external"}}},"then":{"anyOf":[{"properties":{"reassess_at":{"type":"string"}}},{"properties":{"intent_ref":{"type":"string"}}}]}},{"if":{"required":["question"]},"then":{"properties":{"schema_version":{"const":"1.1"},"kind":{"enum":["escalate","needs_information"]}}}}]}')
    schema_version: Literal['1.0', '1.1']
    kind: Literal['no_action', 'needs_information', 'waiting_external', 'escalate', 'plan_update', 'action_intent']
    reasons: list[str]
    reassess_at: None | str
    evidence_refs: list[str]
    intent_ref: None | str
    plan_update: None | RunOutcomePlanUpdate1
    question: RunOutcomeQuestion | None = None

class SchemaProposal(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:schema-proposal","title":"schema-proposal","description":"NX-040 F2 (docs/implementation/NX-040-design.md §3, §9; D21-D27, owner 2026-10-20): the frozen content of one Schema proposal, the input of the EIOS Schema review. Built from one ontology_schema evolution candidate; it changes no Schema, publishes nothing and grants nothing. Frozen at creation: a changed change is a new proposal. Ids, digests, codes and counts only; the structured change itself is held by the server and named here by its digest. Evaluation state lives on the candidate; the proposal records only frozen, published or withdrawn.","type":"object","additionalProperties":false,"required":["schema_version","proposal_id","tenant_id","candidate_id","operation","target_ref","parent_schema_version","parent_schema_digest","change_digest","source","compatibility_report_digest","permission_proof_digest","status","permit_ref","frozen_at"],"allOf":[{"if":{"properties":{"operation":{"const":"add_relation_type"}}},"then":{"properties":{"target_ref":{"pattern":"^eios:relation_type:[a-z][a-z0-9_]{0,63}$"},"parent_schema_version":{"const":0},"source":{"properties":{"candidate_definition_ids":{"minItems":1,"maxItems":1}}}}},"else":{"properties":{"target_ref":{"not":{"pattern":"^eios:relation_type:"}}}}}],"properties":{"schema_version":{"const":"1.0"},"proposal_id":{"type":"string","format":"uuid"},"tenant_id":{"type":"string","format":"uuid"},"candidate_id":{"type":"string","format":"uuid","description":"The ontology_schema evolution candidate this proposal was frozen from."},"operation":{"enum":["add_optional_property","add_vocabulary_value","add_object_type","add_relation_type"],"description":"§4.1 whitelist; anything else is refused (ADR-050)."},"target_ref":{"type":"string","pattern":"^eios:(object_type|property|relation_type):[A-Za-z][A-Za-z0-9_.]{0,200}$","maxLength":512},"parent_schema_version":{"type":"integer","minimum":0,"description":"The Object Type version the change applies to, fixed at freeze; 0 for a new Object Type or Relation Type."},"parent_schema_digest":{"type":"string","pattern":"^[0-9a-f]{64}$","description":"Digest of the parent definition, computed by the server at freeze."},"change_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"source":{"type":"object","additionalProperties":false,"required":["input_snapshot_digest","candidate_definition_ids","claim_ids"],"properties":{"input_snapshot_digest":{"type":"string","pattern":"^[0-9a-f]{64}$","description":"The NX-038 diagnosis snapshot of the candidate."},"candidate_definition_ids":{"type":"array","maxItems":64,"uniqueItems":true,"items":{"type":"string","pattern":"^[0-9a-f-]{36}$"}},"claim_ids":{"type":"array","maxItems":256,"uniqueItems":true,"items":{"type":"string","pattern":"^[0-9a-f]{64}$"}}}},"compatibility_report_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"permission_proof_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"status":{"enum":["frozen","published","withdrawn"]},"permit_ref":{"type":["string","null"],"pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$","description":"The NX-039 release permit used when published; null until then."},"frozen_at":{"type":"string","format":"date-time"}}}')
    schema_version: Literal['1.0']
    proposal_id: str
    tenant_id: str
    candidate_id: str
    operation: Literal['add_optional_property', 'add_vocabulary_value', 'add_object_type', 'add_relation_type']
    target_ref: str
    parent_schema_version: int
    parent_schema_digest: str
    change_digest: str
    source: SchemaProposalSource
    compatibility_report_digest: str
    permission_proof_digest: str
    status: Literal['frozen', 'published', 'withdrawn']
    permit_ref: str | None
    frozen_at: str

class StrategyVersion(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:strategy-version","title":"strategy-version","description":"NX-043 X1 (design §3, D1): one version of a strategy an experiment compares. Only low-risk levers (D1): follow-up timing in hours, a choice among published operator persona versions, and switches of listed non-marketing outreach purposes. Price, incentives and marketing consent are no lever; any other lever is refused (lever_not_allowed). The persona version must be published and every purpose must be a listed purpose that is not marketing and needs no consent, checked by the server against the tenant. The owner publishes a version through a governed Action; the server assigns the version, freezes it and keeps its status as appended events (published, retired). A strategy decides nothing about real dispatch.","type":"object","additionalProperties":false,"required":["schema","strategy_id","levers"],"properties":{"schema":{"const":"nexloop-strategy-version/1"},"strategy_id":{"type":"string","pattern":"^[a-z][a-z0-9_.-]{0,63}$"},"description":{"type":"string","minLength":1,"maxLength":500},"levers":{"type":"object","additionalProperties":false,"minProperties":1,"properties":{"follow_up_delay_hours":{"type":"integer","minimum":1,"maximum":336},"persona":{"type":"object","additionalProperties":false,"required":["persona_id","version"],"properties":{"persona_id":{"type":"string","pattern":"^[a-z][a-z0-9_-]{0,63}$"},"version":{"type":"integer","minimum":1,"maximum":999999}}},"outreach_purposes":{"type":"object","minProperties":1,"maxProperties":16,"propertyNames":{"pattern":"^[a-z][a-z0-9_.]{0,63}$"},"additionalProperties":{"type":"boolean"}}}}}}')
    schema: Literal['nexloop-strategy-version/1']
    strategy_id: str
    description: str | None = None
    levers: StrategyVersionLevers

class TrajectorySample(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:trajectory-sample","title":"trajectory-sample","description":"NX-038 E2 (design §11.2, D10/D11): one trajectory sample a diagnosis reads, from either route with one shape: the database route (authz.nexloop_evo_trace_runs as nexloop_evo_reader; one issued Run) or the evidence-pack route (one NX-037 interaction record). Identifiers, codes, counts and times only: never a message body, Claim value, prompt, quote or credential. `persona` is the served Consumer\'s ADR-034 persona (D12, always labelled; null when the Run serves no Consumer or the record carries none); test-stack records never reach a formal diagnosis (§11.3). A sample is input to diagnosis, never a business fact. NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["schema_version","source","run_id","interaction_id","run_kind","scenario","issued_at","consumer_id","persona","test_stack","outcome","error_code","model","tool_calls","intents","intent_ids","refusals","failures","recovered_tool_errors","receipts","reconciliation"],"properties":{"schema_version":{"const":"1.0"},"source":{"enum":["database","evidence_pack"]},"run_id":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"}]},"interaction_id":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"}]},"run_kind":{"enum":["message","fallback","role","other",null]},"scenario":{"enum":["ordinary_reply","real_delivery","restricted_after_refusal","human_takeover","unknown_reconciliation",null]},"issued_at":{"anyOf":[{"type":"null"},{"type":"string","format":"date-time"}]},"consumer_id":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[a-f0-9]{64}$"}]},"persona":{"enum":["real","simulated_agent","synthetic",null]},"test_stack":{"type":"boolean"},"outcome":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"}]},"error_code":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"}]},"model":{"type":"object","additionalProperties":false,"required":["calls","failed","unknown"],"properties":{"calls":{"type":"integer","minimum":0},"failed":{"type":"integer","minimum":0},"unknown":{"type":"integer","minimum":0}}},"tool_calls":{"type":"integer","minimum":0},"intents":{"type":"object","propertyNames":{"pattern":"^[a-z][a-z0-9_]{0,63}$"},"additionalProperties":{"type":"integer","minimum":0}},"intent_ids":{"type":"array","maxItems":64,"items":{"type":"string","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"}},"refusals":{"type":"object","propertyNames":{"pattern":"^[A-Za-z0-9_]{1,64}$"},"additionalProperties":{"type":"integer","minimum":0}},"failures":{"type":"array","maxItems":16,"items":{"type":"object","additionalProperties":false,"minProperties":1,"properties":{"code":{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"},"failure_code":{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"},"failure_detail":{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"},"failure_tool":{"type":"string","pattern":"^(nexloop\\\\.[a-z][a-z_.]{0,63}|unregistered_tool)$"}}}},"recovered_tool_errors":{"type":"array","maxItems":64,"items":{"type":"object","additionalProperties":false,"required":["tool","code"],"properties":{"tool":{"type":"string","pattern":"^nexloop\\\\.[a-z][a-z_.]{0,63}$"},"code":{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"}}}},"receipts":{"type":"array","maxItems":64,"items":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"}},"reconciliation":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"}]}}}')
    schema_version: Literal['1.0']
    source: Literal['database', 'evidence_pack']
    run_id: None | str
    interaction_id: None | str
    run_kind: Literal['message', 'fallback', 'role', 'other', None]
    scenario: Literal['ordinary_reply', 'real_delivery', 'restricted_after_refusal', 'human_takeover', 'unknown_reconciliation', None]
    issued_at: None | str
    consumer_id: None | str
    persona: Literal['real', 'simulated_agent', 'synthetic', None]
    test_stack: bool
    outcome: None | str
    error_code: None | str
    model: TrajectorySampleModel
    tool_calls: int
    intents: dict[str, Any]
    intent_ids: list[str]
    refusals: dict[str, Any]
    failures: list[TrajectorySampleFailuresItem]
    recovered_tool_errors: list[TrajectorySampleRecoveredToolErrorsItem]
    receipts: list[str]
    reconciliation: None | str

class TwinCalibrationReport(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:twin-calibration-report","title":"twin-calibration-report","description":"NX-042 T5 (design §3.2, §3.3, D2, D3, D4, D7): the frozen calibration report of one consumer twin version. Input: real aggregate metrics only (T4: world real, real personas, groups of at least 30 Consumers; counts and rates, never a per-Consumer value), 1 to 3 non-overlapping calibration windows after the version\'s publication, each split by time from its reference window and grouped by Consumer (a Consumer of the reference window is excluded). Metrics per (behaviour, window, group) cell: the twin\'s interval, the observed rate, whether the interval covered it and the Brier score of the interval midpoint; the coverage against the nominal (80% intervals: 70%-90%, D3). Conclusion: passed, failed, insufficient_sample (fewer than 16 cells; no verdict) or not_calibratable (a behaviour without real aggregate data, or a single calibratable behaviour, stays uncalibrated, D4). Only passed and failed append a calibration event; passed makes the version selectable by NX-043 (D7). Immutable once written. Exclusion counts below 30 are written as \\"<30\\". A window overlapping one an earlier report of the version used is refused. The report carries its attempt number and the last 3 verdicts; a version is calibrated only when the latest verdict passed and none of the last 3 failed (K = 3).","type":"object","additionalProperties":false,"required":["schema","twin_id","version","twin_digest","world","grouping","windows","input","metrics","conclusion","reason","attempts","requested_by","request_id","created_at"],"properties":{"schema":{"const":"nexloop-twin-calibration-report/1"},"twin_id":{"type":"string","pattern":"^[a-z][a-z0-9_.-]{0,63}$"},"version":{"type":"integer","minimum":1},"twin_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"world":{"const":"real"},"grouping":{"const":"consumer"},"windows":{"type":"array","minItems":1,"maxItems":3,"items":{"type":"object","additionalProperties":false,"required":["window","split_at","span_days","reference","calibration","reference_consumers_excluded","input_digest","groups","suppressed","excluded","cells"],"properties":{"window":{"type":"integer","minimum":1,"maximum":3},"split_at":{"type":"string"},"span_days":{"enum":[28,56,84]},"reference":{"type":"array","items":{"type":"string"},"minItems":2,"maxItems":2},"calibration":{"type":"array","items":{"type":"string"},"minItems":2,"maxItems":2},"reference_consumers_excluded":{"type":["integer","string"],"minimum":30,"pattern":"^<30$"},"input_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"},"groups":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["group","consumers"],"properties":{"group":{"type":"string"},"consumers":{"type":"integer","minimum":30}}}},"suppressed":{"type":"array","items":{"enum":["all","daypart"]}},"excluded":{"type":"object","additionalProperties":false,"required":["non_real_persona","erasing","in_reference_window"],"properties":{"non_real_persona":{"type":["integer","string"],"minimum":30,"pattern":"^<30$"},"erasing":{"type":["integer","string"],"minimum":30,"pattern":"^<30$"},"in_reference_window":{"type":["integer","string"],"minimum":30,"pattern":"^<30$"}}},"cells":{"type":"integer","minimum":0}}}},"input":{"type":"object","additionalProperties":false,"required":["source","min_group_consumers","input_digest"],"properties":{"source":{"const":"authz.nexloop_twin_calibration_aggregates"},"min_group_consumers":{"const":30},"input_digest":{"type":"string","pattern":"^[0-9a-f]{64}$"}}},"metrics":{"type":"object","additionalProperties":false,"required":["cells","cell_count","covered_cells","coverage","nominal_coverage","coverage_band","min_cells","brier","uncalibrated_behaviors"],"properties":{"cells":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["behavior","window","group","consumers","observed_rate","low","high","nominal_coverage","covered","brier"],"properties":{"behavior":{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"},"window":{"type":"integer","minimum":1,"maximum":3},"group":{"type":"string"},"consumers":{"type":"integer","minimum":30},"observed_rate":{"type":"number","minimum":0,"maximum":1},"low":{"type":"number","minimum":0,"maximum":1},"high":{"type":"number","minimum":0,"maximum":1},"nominal_coverage":{"type":"number","exclusiveMinimum":0.5,"exclusiveMaximum":1},"covered":{"type":"boolean"},"brier":{"type":"number","minimum":0,"maximum":1}}}},"cell_count":{"type":"integer","minimum":0},"covered_cells":{"type":"integer","minimum":0},"coverage":{"type":["number","null"],"minimum":0,"maximum":1},"nominal_coverage":{"type":["number","null"]},"coverage_band":{"type":["array","null"],"items":{"type":"number"},"minItems":2,"maxItems":2},"min_cells":{"const":16},"brier":{"type":["number","null"],"minimum":0,"maximum":1},"uncalibrated_behaviors":{"type":"array","items":{"type":"string"}}}},"conclusion":{"enum":["passed","failed","insufficient_sample","not_calibratable"]},"reason":{"type":["string","null"],"maxLength":500},"attempts":{"type":"object","additionalProperties":false,"required":["attempt","recent_verdicts","k"],"properties":{"attempt":{"type":"integer","minimum":0},"recent_verdicts":{"type":"array","maxItems":3,"items":{"enum":["passed","failed"]}},"k":{"const":3}}},"requested_by":{"type":"string","minLength":1,"maxLength":200},"request_id":{"type":"string","minLength":1,"maxLength":200},"created_at":{"type":"string"}}}')
    schema: Literal['nexloop-twin-calibration-report/1']
    twin_id: str
    version: int
    twin_digest: str
    world: Literal['real']
    grouping: Literal['consumer']
    windows: list[TwinCalibrationReportWindowsItem]
    input: TwinCalibrationReportInput
    metrics: TwinCalibrationReportMetrics
    conclusion: Literal['passed', 'failed', 'insufficient_sample', 'not_calibratable']
    reason: str | None
    attempts: TwinCalibrationReportAttempts
    requested_by: str
    request_id: str
    created_at: str

class TwinSample(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:twin-sample","title":"twin-sample","description":"NX-042 T2 (design §2, §5, D1, D4, D6, D7): one twin instance of a seeded population sample in a simulation world. The decision layer gives every behaviour as an interval at its coverage (D4: never a single probability) from the twin version\'s parameters, and one simulated outcome drawn inside it; the probability drawn is internal and never output. The same seed and twin version give byte-identical samples. Every sample is a simulated output (origin twin, data_mode simulation) carrying the twin version and its calibration status - an uncalibrated twin runs, its output says so, and NX-043 cannot select it (D7). Never a fact, a user statement or a Claim.","type":"object","additionalProperties":false,"required":["schema","world","run_id","twin_id","twin_version","seed","instance","consumer_id","behaviors","calibration_status","data_mode","output_kind","origin"],"properties":{"schema":{"const":"nexloop-twin-sample/1"},"world":{"type":"string","pattern":"^(sim|shadow):[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"},"run_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"twin_id":{"type":"string","pattern":"^[a-z][a-z0-9_.-]{0,63}$"},"twin_version":{"type":"integer","minimum":1},"seed":{"type":"string","pattern":"^[A-Za-z0-9_.-]{1,64}$"},"instance":{"type":"integer","minimum":1},"consumer_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"behaviors":{"type":"object","minProperties":1,"maxProperties":32,"propertyNames":{"pattern":"^[a-z][a-z0-9_]{0,63}$"},"additionalProperties":{"type":"object","additionalProperties":false,"required":["low","high","coverage","simulated_outcome"],"properties":{"low":{"type":"number","minimum":0,"maximum":1},"high":{"type":"number","minimum":0,"maximum":1},"coverage":{"type":"number","exclusiveMinimum":0.5,"exclusiveMaximum":1},"simulated_outcome":{"type":"boolean"}}}},"calibration_status":{"enum":["uncalibrated","calibrated"]},"data_mode":{"const":"simulation"},"output_kind":{"const":"simulated_output"},"origin":{"const":"twin"}}}')
    schema: Literal['nexloop-twin-sample/1']
    world: str
    run_id: str
    twin_id: str
    twin_version: int
    seed: str
    instance: int
    consumer_id: str
    behaviors: dict[str, Any]
    calibration_status: Literal['uncalibrated', 'calibrated']
    data_mode: Literal['simulation']
    output_kind: Literal['simulated_output']
    origin: Literal['twin']

class WorkbenchArtifacts(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:workbench-artifacts","title":"workbench-artifacts","description":"Enterprise world model W4 (data assets): one page of a tenant\'s stored local Artifacts for the owner workbench, GET /api/v1/workbench/artifacts (workbench read verb `artifacts`; owners and operators, ADR-025 / ADR-035). Metadata only: id, purpose (from the binding that holds it), media type, size, the first 12 hex digits of its sha256, created and retention times, the source Run and the owning Consumer id; never content, storage keys or upload details. Newest first; `next_before` is the cursor \'<created_at>|<artifact_id>\' of the page\'s last item. An Artifact of a Consumer being erased, or one an erasure is deleting, is not listed and is counted in `hidden`. Each listed Artifact is audited. NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["items","total","hidden","next_before"],"properties":{"items":{"type":"array","maxItems":100,"items":{"type":"object","additionalProperties":false,"required":["artifact_id","purpose","media_type","size_bytes","sha256_prefix","created_at","retention_until","run_id","consumer_id"],"properties":{"artifact_id":{"type":"string","pattern":"^[a-f0-9]{32}$"},"purpose":{"enum":["message_context","fallback_context","role_context","other"]},"media_type":{"type":"string","minLength":1,"maxLength":255},"size_bytes":{"type":"integer","minimum":0,"maximum":16777216},"sha256_prefix":{"type":"string","pattern":"^[a-f0-9]{12}$"},"created_at":{"type":"string","format":"date-time"},"retention_until":{"type":"string","format":"date-time"},"run_id":{"anyOf":[{"type":"null"},{"type":"string","format":"uuid"}]},"consumer_id":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[a-f0-9]{64}$"}]}}}},"total":{"type":"integer","minimum":0},"hidden":{"type":"integer","minimum":0},"next_before":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[0-9][0-9T:. +-]{9,39}\\\\|[a-f0-9]{32}$"}]}}}')
    items: list[WorkbenchArtifactsItemsItem]
    total: int
    hidden: int
    next_before: None | str

class WorkbenchCapabilities(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:workbench-capabilities","title":"workbench-capabilities","description":"Enterprise world model W3 (owner 2026-10-19): the owner workbench\'s read-only capability catalog of one tenant, GET /api/v1/workbench/capabilities (workbench read verb `capabilities`). Metadata only: the governed capability registry, the tenant\'s business Action definitions with their effect categories (undeclared means closed, customer contact by default), inbound channel namespaces, the effect Actions active catalog offerings deliver through (counts), and the real dispatch switches from the same SQL source as the metrics read. No consumer, message, intent or credential data. NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["capabilities","actions","channels","routes","provider_routes","real_dispatch"],"properties":{"capabilities":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["capability","operation","subject_rule","source_task","registered_at"],"properties":{"capability":{"type":"string","pattern":"^[a-z][a-z0-9_]*(\\\\.[a-z][a-z0-9_]*)+$"},"operation":{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"},"subject_rule":{"enum":["human","agent_or_human"]},"source_task":{"type":"string","pattern":"^NX-[0-9]{3}$"},"registered_at":{"type":"string","format":"date-time"}}}},"actions":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["resource_id","stable_name","version","capability","capability_version","has_side_effects","active","effect_category","effect_category_declared","effect_manifest_version"],"properties":{"resource_id":{"type":"string","pattern":"^eios:action:[A-Za-z0-9][A-Za-z0-9._-]{0,159}:[1-9][0-9]{0,8}$"},"stable_name":{"type":"string","minLength":1},"version":{"type":"integer","minimum":1},"capability":{"type":["string","null"]},"capability_version":{"type":["string","null"]},"has_side_effects":{"type":"boolean"},"active":{"type":"boolean"},"effect_category":{"enum":["customer_contact","non_contact_service",null]},"effect_category_declared":{"type":"boolean"},"effect_manifest_version":{"type":["integer","null"],"minimum":1}}}},"channels":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["namespace","trust","skew_seconds"],"properties":{"namespace":{"type":"string","pattern":"^[a-z][a-z0-9.-]{1,63}$"},"trust":{"enum":["server","signed","client"]},"skew_seconds":{"type":"integer","minimum":0,"maximum":86400}}}},"routes":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["delivery_action","active_offerings"],"properties":{"delivery_action":{"type":"string","minLength":1,"maxLength":200},"active_offerings":{"type":"integer","minimum":1}}}},"provider_routes":{"const":"deployment_configuration"},"real_dispatch":{"type":"object","additionalProperties":false,"required":["world","tenant","actions"],"properties":{"world":{"const":"real"},"tenant":{"anyOf":[{"type":"null"},{"type":"object","additionalProperties":false,"required":["enabled","data_mode","revision"],"properties":{"enabled":{"type":"boolean"},"data_mode":{"enum":["real","test",null]},"revision":{"type":"integer","minimum":0}}}]},"actions":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["action_type","enabled","revision"],"properties":{"action_type":{"type":"string","pattern":"^eios:action:[A-Za-z][A-Za-z0-9_.]{0,159}:[1-9][0-9]{0,8}$"},"enabled":{"type":"boolean"},"revision":{"type":"integer","minimum":0}}}}}}}}')
    capabilities: list[WorkbenchCapabilitiesCapabilitiesItem]
    actions: list[WorkbenchCapabilitiesActionsItem]
    channels: list[WorkbenchCapabilitiesChannelsItem]
    routes: list[WorkbenchCapabilitiesRoutesItem]
    provider_routes: Literal['deployment_configuration']
    real_dispatch: WorkbenchCapabilitiesRealDispatch

class WorkbenchConsumerEvidence(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:workbench-consumer-evidence","title":"workbench-consumer-evidence","description":"K5 (design docs/design/k5-consumer-evidence-views.md v2, L6 PASS): the evidence graph of one consumer, GET /api/v1/workbench/consumers/{id}/evidence-graph (purpose consumer_evidence; world real only, other worlds 404 real_world_only; an erasing consumer 404). Five groups in this order: claim, commitment, action, outreach, candidate. Filtered on the server for the member\'s current role: a node the member may not see is counted in `invisible` and never listed, and no edge reaches it; a claim whose matched property (or, without a match, whose type has any withheld property or owner-restricted group) is withheld is invisible, and so are the commitments and candidates derived from it; erased claims are never listed: they are counted in `erased` for the owner only; for every other role `erased` is null and they are counted in `invisible`, so no role but the owner learns that content was erased. References never reveal an invisible claim: commitment.claim_id is null, candidate.dependent_claim_ids and claim.successor_claim_ids contain only claim ids listed in this response\'s claim items, and an edge (source to target) is returned only when both ends are items of this response. A `fulfils` edge (action to commitment) is inferred: it joins an action whose intent_id equals the intent_id the commitment was registered with; there is no stored action-commitment link. A claim quote is returned only to ontology.schema.review or nexloop.knowledge.read with READ of the source message, otherwise null with quote_status reviewer_only/restricted; corrected and superseded claims never carry predicate or quote. The outreach group is owner only: other roles get total with items empty, invisible=total and restricted_reason owner_only. Duplicate claims (equal statement key and state, recorded before write-time dedupe and kept in the data) are folded for display into the earliest recorded visible one, which carries duplicate_count; folding counts only visible claims, and pages count folded items. At most 25 items a group; `collapsed` counts the visible ones beyond the page, the next page is ?kind=<group>&after=<next_cursor>. NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["consumer_id","world","generated_at","group_limit","groups","edges"],"properties":{"consumer_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"world":{"const":"real"},"generated_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"group_limit":{"const":25},"groups":{"type":"array","minItems":5,"maxItems":5,"items":{"anyOf":[{"type":"object","additionalProperties":false,"required":["kind","total","invisible","erased","collapsed","restricted_reason","next_cursor","items"],"properties":{"kind":{"const":"claim"},"total":{"type":"integer","minimum":0},"invisible":{"type":"integer","minimum":0},"erased":{"anyOf":[{"type":"integer","minimum":0},{"type":"null"}]},"collapsed":{"type":"integer","minimum":0},"restricted_reason":{"anyOf":[{"enum":["owner_only"]},{"type":"null"}]},"next_cursor":{"anyOf":[{"type":"string","pattern":"^[A-Za-z0-9_-]{1,200}$"},{"type":"null"}]},"items":{"type":"array","maxItems":25,"items":{"type":"object","additionalProperties":false,"required":["claim_id","state","predicate","epistemic_kind","resolution_state","confidence","source","successor_claim_ids"],"properties":{"claim_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"state":{"enum":["active","corrected","superseded"]},"predicate":{"anyOf":[{"type":"string","minLength":1,"maxLength":120},{"type":"null"}]},"epistemic_kind":{"enum":["user_statement","verified_fact","preference","constraint","intent","need_problem","commitment","hypothesis","correction"]},"resolution_state":{"enum":["unresolved","hypothesis_only","needs_resolution","awaiting_definition","rejected_definition","resolved","superseded"]},"confidence":{"anyOf":[{"type":"number","minimum":0,"maximum":1},{"type":"null"}]},"source":{"type":"object","additionalProperties":false,"required":["conversation_id","sequence","speaker","quote","quote_status"],"properties":{"conversation_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"sequence":{"anyOf":[{"type":"integer","minimum":0},{"type":"null"}]},"speaker":{"enum":["consumer","agent"]},"quote":{"anyOf":[{"type":"string","minLength":1,"maxLength":8192},{"type":"null"}]},"quote_status":{"enum":["ok","reviewer_only","restricted","corrected","superseded","none"]}}},"successor_claim_ids":{"type":"array","items":{"type":"string","pattern":"^[0-9a-f]{64}$"},"uniqueItems":true,"maxItems":10},"duplicate_count":{"description":"How many claims this item stands for (1 when it folds none): claims with the same statement key (ontology.nexloop_claim_statement_key) and the same state, among the claims visible to this member, are shown once as the earliest recorded; a claim the member may not see is never counted here.","type":"integer","minimum":1}}}}}},{"type":"object","additionalProperties":false,"required":["kind","total","invisible","erased","collapsed","restricted_reason","next_cursor","items"],"properties":{"kind":{"const":"commitment"},"total":{"type":"integer","minimum":0},"invisible":{"type":"integer","minimum":0},"erased":{"anyOf":[{"type":"integer","minimum":0},{"type":"null"}]},"collapsed":{"type":"integer","minimum":0},"restricted_reason":{"anyOf":[{"enum":["owner_only"]},{"type":"null"}]},"next_cursor":{"anyOf":[{"type":"string","pattern":"^[A-Za-z0-9_-]{1,200}$"},{"type":"null"}]},"items":{"type":"array","maxItems":25,"items":{"type":"object","additionalProperties":false,"required":["commitment_id","revision","status","due_at","origin","claim_id","replaces_commitment_id"],"properties":{"commitment_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"revision":{"type":"integer","minimum":1},"status":{"enum":["conditional","open","in_progress","fulfilled","breached","cancelled","superseded"]},"due_at":{"anyOf":[{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},{"type":"null"}]},"origin":{"enum":["claim","extend"]},"claim_id":{"anyOf":[{"type":"string","pattern":"^[0-9a-f]{64}$"},{"type":"null"}]},"replaces_commitment_id":{"anyOf":[{"type":"string","pattern":"^[0-9a-f]{64}$"},{"type":"null"}]}}}}}},{"type":"object","additionalProperties":false,"required":["kind","total","invisible","erased","collapsed","restricted_reason","next_cursor","items"],"properties":{"kind":{"const":"action"},"total":{"type":"integer","minimum":0},"invisible":{"type":"integer","minimum":0},"erased":{"anyOf":[{"type":"integer","minimum":0},{"type":"null"}]},"collapsed":{"type":"integer","minimum":0},"restricted_reason":{"anyOf":[{"enum":["owner_only"]},{"type":"null"}]},"next_cursor":{"anyOf":[{"type":"string","pattern":"^[A-Za-z0-9_-]{1,200}$"},{"type":"null"}]},"items":{"type":"array","maxItems":25,"items":{"type":"object","additionalProperties":false,"required":["intent_id","operation","state","created_at"],"properties":{"intent_id":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"},"operation":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"state":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"created_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"}}}}}},{"type":"object","additionalProperties":false,"required":["kind","total","invisible","erased","collapsed","restricted_reason","next_cursor","items"],"properties":{"kind":{"const":"outreach"},"total":{"type":"integer","minimum":0},"invisible":{"type":"integer","minimum":0},"erased":{"anyOf":[{"type":"integer","minimum":0},{"type":"null"}]},"collapsed":{"type":"integer","minimum":0},"restricted_reason":{"anyOf":[{"enum":["owner_only"]},{"type":"null"}]},"next_cursor":{"anyOf":[{"type":"string","pattern":"^[A-Za-z0-9_-]{1,200}$"},{"type":"null"}]},"items":{"type":"array","maxItems":25,"items":{"type":"object","additionalProperties":false,"required":["intent_id","purpose","state","created_at"],"properties":{"intent_id":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"},"purpose":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"state":{"type":"string","pattern":"^[a-z][a-z0-9_.]{0,63}$"},"created_at":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"}}}}}},{"type":"object","additionalProperties":false,"required":["kind","total","invisible","erased","collapsed","restricted_reason","next_cursor","items"],"properties":{"kind":{"const":"candidate"},"total":{"type":"integer","minimum":0},"invisible":{"type":"integer","minimum":0},"erased":{"anyOf":[{"type":"integer","minimum":0},{"type":"null"}]},"collapsed":{"type":"integer","minimum":0},"restricted_reason":{"anyOf":[{"enum":["owner_only"]},{"type":"null"}]},"next_cursor":{"anyOf":[{"type":"string","pattern":"^[A-Za-z0-9_-]{1,200}$"},{"type":"null"}]},"items":{"type":"array","maxItems":25,"items":{"type":"object","additionalProperties":false,"required":["candidate_kind","candidate_id","status","match_decision","match_reason_code","dependent_claim_ids"],"properties":{"candidate_kind":{"enum":["proposal","definition"]},"candidate_id":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"},"status":{"type":"string","pattern":"^[a-z][a-z0-9_.:-]{0,79}$"},"match_decision":{"anyOf":[{"type":"string","pattern":"^[a-z][a-z0-9_.:-]{0,79}$"},{"type":"null"}]},"match_reason_code":{"anyOf":[{"type":"string","pattern":"^[a-z][a-z0-9_.:-]{0,79}$"},{"type":"null"}]},"dependent_claim_ids":{"type":"array","items":{"type":"string","pattern":"^[0-9a-f]{64}$"},"uniqueItems":true,"maxItems":25}}}}}}]}},"edges":{"type":"array","maxItems":500,"items":{"type":"object","additionalProperties":false,"required":["source","target","rel"],"properties":{"source":{"type":"string","pattern":"^(claim|commitment|action|outreach|candidate):[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"},"target":{"type":"string","pattern":"^(claim|commitment|action|outreach|candidate):[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"},"rel":{"enum":["derived_from","depends_on","fulfils","corrected_by"]}}}}}}')
    consumer_id: str
    world: Literal['real']
    generated_at: str
    group_limit: Literal[25]
    groups: list[WorkbenchConsumerEvidenceGroupsItem0 | WorkbenchConsumerEvidenceGroupsItem1 | WorkbenchConsumerEvidenceGroupsItem2 | WorkbenchConsumerEvidenceGroupsItem3 | WorkbenchConsumerEvidenceGroupsItem4]
    edges: list[WorkbenchConsumerEvidenceEdgesItem]

class WorkbenchConsumerPropertySources(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:workbench-consumer-property-sources","title":"workbench-consumer-property-sources","description":"Claim to Consumer phase three (design docs/implementation/claim-consumer-delivery-windows-design.md v2 §4.3, L6 condition C3): the `property_sources` block of GET /api/v1/workbench/consumers/{id} - where each structured Consumer property (a closed-vocabulary struct array such as delivery_windows) came from. Owner and operator only (authz.nexloop_workbench_property_sources); a property the member may not read is not listed; status restricted when the member may not read the Consumer. value is the current value; display its profile-page text (delivery_windows: \\"周五 白天；周六 晚上\\", any/any is \\"随时\\"). source names the Claim of the latest applied proposal, its Conversation and source Message - identifiers only: the quote is read from the evidence graph, which decides who may read it. stated_at is the Claim valid_time anchor (anchor_time(): the signed channel time when within the skew window, else the server acceptance time) (\\"来自 X 月 X 日的对话\\"; a newer statement replaces an older one by it); effective_at is when the value was applied, for display only. status applied (a value), corrected (no value, withdrawn through the correction chain) or unknown (never obtained: \\"暂无（未从对话中获得）\\"). NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["consumer_id","status","items"],"properties":{"consumer_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"status":{"enum":["ok","restricted"]},"items":{"type":"array","maxItems":64,"items":{"type":"object","additionalProperties":false,"required":["property_name","value","display","status","source","stated_at","effective_at"],"properties":{"property_name":{"type":"string","pattern":"^[a-z][a-z0-9_]{0,63}$"},"value":{"anyOf":[{"type":"array","minItems":1,"maxItems":64,"items":{"type":"object","maxProperties":8,"additionalProperties":{"type":"string","pattern":"^[a-z][a-z0-9_]{0,31}$"}}},{"type":"null"}]},"display":{"anyOf":[{"type":"string","minLength":1,"maxLength":200},{"type":"null"}]},"status":{"enum":["applied","corrected","unknown"]},"source":{"anyOf":[{"type":"object","additionalProperties":false,"required":["claim_id","conversation_id","message_id"],"properties":{"claim_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"conversation_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"message_id":{"anyOf":[{"type":"string","pattern":"^[0-9a-f]{64}$"},{"type":"null"}]}}},{"type":"null"}]},"stated_at":{"anyOf":[{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},{"type":"null"}]},"effective_at":{"anyOf":[{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},{"type":"null"}]}}}}}}')
    consumer_id: str
    status: Literal['ok', 'restricted']
    items: list[WorkbenchConsumerPropertySourcesItemsItem]

class WorkbenchConversationMetrics(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:workbench-conversation-metrics","title":"workbench-conversation-metrics","description":"K5 (design §2.5, Q3): fixed-size metrics of one conversation, GET /api/v1/workbench/conversations/{id}/metrics (purpose conversation_metrics; world real only, other worlds 404 real_world_only; requires READ of the conversation, an erasing consumer 404). response_ms: inbound accepted to the first following outbound, null without a sample. model_cost: owner only, model cost entries of the runs issued from this conversation\'s messages, summed per currency (amount a decimal string in the entry\'s own unit); other roles get null and `model_cost` in withheld. gate_blocks: scope denials, contact restrictions and dispatch refusals of this conversation, at most 20 codes. NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["conversation_id","world","as_of","response_ms","model_cost","claims","commitments","gate_blocks","withheld"],"properties":{"conversation_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"world":{"const":"real"},"as_of":{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},"response_ms":{"anyOf":[{"type":"object","additionalProperties":false,"required":["p50","p90","samples"],"properties":{"p50":{"type":"integer","minimum":0},"p90":{"type":"integer","minimum":0},"samples":{"type":"integer","minimum":1}}},{"type":"null"}]},"model_cost":{"anyOf":[{"type":"object","additionalProperties":false,"required":["totals","runs","unpriced_entries"],"properties":{"totals":{"type":"array","maxItems":8,"items":{"type":"object","additionalProperties":false,"required":["currency","amount","amount_unit","entries"],"properties":{"currency":{"type":"string","pattern":"^[A-Z]{3}$"},"amount":{"type":"string","pattern":"^\\\\d{1,16}(\\\\.\\\\d{1,8})?$"},"amount_unit":{"enum":["major","minor"]},"entries":{"type":"integer","minimum":1}}}},"runs":{"type":"integer","minimum":0},"unpriced_entries":{"type":"integer","minimum":0}}},{"type":"null"}]},"claims":{"type":"integer","minimum":0,"description":"Claims of this conversation visible to the member under the evidence-graph filter (invisible and erased ones not counted). Not a metric: extraction currently repeats claims (about 20 from one message, L3 ticket), so this is a raw count until that is fixed."},"commitments":{"type":"integer","minimum":0,"description":"Commitments derived from this conversation visible to the member under the evidence-graph filter."},"gate_blocks":{"type":"object","additionalProperties":false,"required":["total","by_code"],"properties":{"total":{"type":"integer","minimum":0},"by_code":{"type":"array","maxItems":20,"items":{"type":"object","additionalProperties":false,"required":["code","count"],"properties":{"code":{"type":"string","pattern":"^[a-z][a-z0-9_.:-]{0,79}$"},"count":{"type":"integer","minimum":1}}}}}},"withheld":{"type":"array","uniqueItems":true,"maxItems":1,"items":{"enum":["model_cost"]}}}}')
    conversation_id: str
    world: Literal['real']
    as_of: str
    response_ms: WorkbenchConversationMetricsResponseMs0 | None
    model_cost: WorkbenchConversationMetricsModelCost0 | None
    claims: int
    commitments: int
    gate_blocks: WorkbenchConversationMetricsGateBlocks
    withheld: list[Literal['model_cost']]

class WorkbenchMessageTrace(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:workbench-message-trace","title":"workbench-message-trace","description":"K5 (design §2.4, Q4 no trace table): the processing trace of one message, GET /api/v1/workbench/messages/{id}/trace (purpose message_trace; world real only, other worlds 404 real_world_only; requires READ of the message\'s conversation, an erasing consumer 404). Always the nine steps in order: message, relay, context, run, action, receipt, extraction, matching, ontology_update, each found by the existing correlation keys. `skipped` = not applicable, `none` = expected but not recorded, `restricted` = the member\'s role does not read that step (action and receipt follow the /effect-determination roles). Identifiers, codes and times only; at most 10 refs a step, `more` counts the rest. NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["message_id","conversation_id","world","steps"],"properties":{"message_id":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"},"conversation_id":{"type":"string","pattern":"^[0-9a-f]{64}$"},"world":{"const":"real"},"steps":{"type":"array","minItems":9,"maxItems":9,"items":{"type":"object","additionalProperties":false,"required":["step","status","at","finished_at","refs","more","code"],"properties":{"step":{"enum":["message","relay","context","run","action","receipt","extraction","matching","ontology_update"]},"status":{"enum":["done","running","failed","skipped","none","restricted"]},"at":{"anyOf":[{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},{"type":"null"}]},"finished_at":{"anyOf":[{"type":"string","format":"date-time","pattern":"^\\\\d{4}-\\\\d{2}-\\\\d{2}T\\\\d{2}:\\\\d{2}:\\\\d{2}(\\\\.\\\\d{1,9})?(Z|[+-]\\\\d{2}:\\\\d{2})$"},{"type":"null"}]},"refs":{"type":"array","maxItems":10,"uniqueItems":true,"items":{"type":"string","pattern":"^(message|run|context|model|intent|receipt|claim|match|proposal):[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"}},"more":{"type":"integer","minimum":0},"code":{"anyOf":[{"type":"string","pattern":"^[a-z][a-z0-9_.:-]{0,79}$"},{"type":"null"}]}}}}}}')
    message_id: str
    conversation_id: str
    world: Literal['real']
    steps: list[WorkbenchMessageTraceStepsItem]

class WorkbenchObjectNeighbors(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:workbench-object-neighbors","title":"workbench-object-neighbors","description":"Enterprise world model W2 (owner 2026-10-19, D3): the depth-1 neighbourhood of one object, GET /api/v1/workbench/objects/{type}/{id}/neighbors (workbench read verb `object_neighbors`). Groups by direction, edge (a governed relation name, or `property:<name>` for a reference property) and neighbour type. At most 25 candidates a group are checked: a neighbour is listed only when its ADR-025 READ holds and, for a property edge, the READ of the referencing property; the other checked candidates are `invisible`, those beyond 25 are `collapsed` (not checked, not shown). Identifiers only. NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["type_name","object_id","depth","group_limit","groups"],"properties":{"type_name":{"type":"string","pattern":"^[A-Z][A-Za-z0-9_]{0,63}$"},"object_id":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"},"depth":{"const":1},"group_limit":{"const":25},"groups":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["direction","via","type_name","items","invisible","collapsed"],"properties":{"direction":{"enum":["outgoing","incoming"]},"via":{"type":"string","pattern":"^(property:[A-Za-z][A-Za-z0-9_]{0,63}|[A-Za-z][A-Za-z0-9_.:-]{0,127})$"},"type_name":{"type":"string","pattern":"^[A-Z][A-Za-z0-9_]{0,63}$"},"items":{"type":"array","maxItems":25,"items":{"type":"object","additionalProperties":false,"required":["type_name","object_id"],"properties":{"type_name":{"type":"string","pattern":"^[A-Z][A-Za-z0-9_]{0,63}$"},"object_id":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"}}}},"invisible":{"type":"integer","minimum":0,"maximum":25},"collapsed":{"type":"integer","minimum":0}}}}}}')
    type_name: str
    object_id: str
    depth: Literal[1]
    group_limit: Literal[25]
    groups: list[WorkbenchObjectNeighborsGroupsItem]

class WorkbenchObjectPage(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:workbench-object-page","title":"workbench-object-page","description":"Enterprise world model W2 (owner 2026-10-19): one page of a type\'s instances for the owner workbench, GET /api/v1/workbench/objects/{type} (workbench read verb `objects`). Identifiers, schema versions, revisions and update times; since D-G1 (owner 2026-10-20) each listed object also carries `properties`: per schema property its value when the member\'s per-property READ holds (read through the same audited object read), or its name only (withheld: an owner-restricted group, or a property the member\'s role does not derive), or missing. Each object is listed only when the member\'s ADR-025 READ derivation holds (an audited read); the others on the page are counted in `invisible`. `total` is the type\'s instance count in the tenant (metadata). NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["type_name","items","invisible","total","next_after"],"properties":{"type_name":{"type":"string","pattern":"^[A-Z][A-Za-z0-9_]{0,63}$"},"items":{"type":"array","maxItems":100,"items":{"type":"object","additionalProperties":false,"required":["object_id","schema_version","revision","updated_at"],"properties":{"object_id":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"},"schema_version":{"type":"integer","minimum":1},"revision":{"type":"integer","minimum":1},"updated_at":{"type":"string","format":"date-time"},"properties":{"type":"array","maxItems":256,"items":{"type":"object","additionalProperties":false,"required":["name","status"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_]{0,63}$"},"status":{"enum":["ok","withheld","missing"]},"reason":{"enum":["restricted","not_permitted","erasing"]},"value":{"type":"string","maxLength":2000},"value_type":{"enum":["text","json"]},"truncated":{"const":true}}}}}}},"invisible":{"type":"integer","minimum":0,"maximum":100},"total":{"type":"integer","minimum":0},"next_after":{"anyOf":[{"type":"null"},{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"}]}}}')
    type_name: str
    items: list[WorkbenchObjectPageItemsItem]
    invisible: int
    total: int
    next_after: None | str

class WorkbenchObjectValues(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:workbench-object-values","title":"workbench-object-values","description":"Workbench Object property values (L4 capability gap D-G1, owner 2026-10-20; ADR-025, ADR-035): GET /api/v1/workbench/objects/{type}/{id} (workbench verbs `object_fields` and the audited object read). Per schema property: its value (text, or canonical JSON text, at most 2000 characters, `truncated` when cut) when the member\'s per-property READ holds; withheld with its name only when the owner restricted its group (`restricted`) or the member\'s role does not derive it (`not_permitted`), or its value names a Consumer being erased (`erasing`); or missing. An object the member may not read, including one whose Consumer is being erased, is 403; every read is audited. NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["type_name","object_id","schema_version","revision","properties"],"properties":{"type_name":{"type":"string","pattern":"^[A-Z][A-Za-z0-9_]{0,63}$"},"object_id":{"type":"string","pattern":"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$"},"schema_version":{"type":"integer","minimum":1},"revision":{"type":"integer","minimum":1},"properties":{"type":"array","maxItems":256,"items":{"type":"object","additionalProperties":false,"required":["name","status"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_]{0,63}$"},"status":{"enum":["ok","withheld","missing"]},"reason":{"enum":["restricted","not_permitted","erasing"]},"value":{"type":"string","maxLength":2000},"value_type":{"enum":["text","json"]},"truncated":{"const":true}}}}}}')
    type_name: str
    object_id: str
    schema_version: int
    revision: int
    properties: list[WorkbenchObjectValuesPropertiesItem]

class WorkbenchPending(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:workbench-pending","title":"workbench-pending","description":"K4 (owner 2026-11-01, dsh intake §3.3, Q-2 and Q-3): the workbench home \'waiting for me\' read of one tenant, GET /api/v1/workbench/pending (workbench read verb `pending`). Read-only: every count comes from an existing read projection or the K4 question register, filtered by what the signed-in member may act on as the server derives their current role; a question\'s audience only orders the list and never widens it. Six fixed categories (questions, approvals, remediations, reply escalations, takeovers expiring, candidate definitions awaiting review); alert acknowledgement is not part of it. questions carries at most the 20 oldest open questions this member may answer, text cut to 120 characters, the subject as a reference only. all_clear is true exactly when every count is zero. answer.operation names the governed Action that answers a question; holding it grants nothing by itself, the server checks question_kind against the member\'s role at dispatch. NexLoop target contract; server-derived identity required. This is not an existing upstream EIOS/Pi API.","type":"object","additionalProperties":false,"required":["all_clear","last_health_check_at","categories","questions"],"properties":{"all_clear":{"type":"boolean"},"last_health_check_at":{"anyOf":[{"type":"null"},{"type":"string","format":"date-time"}]},"categories":{"type":"array","minItems":6,"maxItems":6,"items":{"type":"object","additionalProperties":false,"required":["category","count","oldest_waiting_seconds","oldest_ref"],"properties":{"category":{"enum":["question","approval","remediation","reply_escalation","takeover_expiry","candidate_review"]},"count":{"type":"integer","minimum":0},"oldest_waiting_seconds":{"anyOf":[{"type":"null"},{"type":"integer","minimum":0}]},"oldest_ref":{"anyOf":[{"type":"null"},{"type":"string","minLength":3,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"}]}}}},"questions":{"type":"array","maxItems":20,"items":{"type":"object","additionalProperties":false,"required":["question_id","audience","question_kind","text","options","subject_ref","withdrawable","created_at","due_by","answer"],"properties":{"question_id":{"type":"string","format":"uuid","pattern":"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"},"audience":{"enum":["owner","operator"]},"question_kind":{"enum":["schedule_change","fulfilment_confirm","customer_fact","budget","contact_release","erasure","other"]},"text":{"type":"string","minLength":1,"maxLength":120},"options":{"type":"array","maxItems":4,"uniqueItems":true,"items":{"type":"string","minLength":1,"maxLength":60}},"subject_ref":{"anyOf":[{"type":"null"},{"type":"string","minLength":3,"maxLength":512,"pattern":"^[A-Za-z][A-Za-z0-9_.-]*:[^\\\\s]+$"}]},"withdrawable":{"type":"boolean"},"created_at":{"type":"string","format":"date-time"},"due_by":{"type":"string","format":"date-time"},"answer":{"type":"object","additionalProperties":false,"required":["operation"],"properties":{"operation":{"const":"nexloop.human_question.answer:1"}}}}}}}}')
    all_clear: bool
    last_health_check_at: None | str
    categories: list[WorkbenchPendingCategoriesItem]
    questions: list[WorkbenchPendingQuestionsItem]

class WorkbenchWorldModelV2(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v2:workbench-world-model","title":"workbench-world-model-v2","description":"Enterprise world model W1 (docs/design/workbench-world-model-design.md; owner 2026-10-19 D1-D7). GET /api/v1/workbench/world-model: a read-only snapshot of the tenant\'s published model metadata for a workbench member holding nexloop.workbench.read (SQL authz.nexloop_workbench_read verb world_model). The current version of each object type (with its properties), relation type and event type; the active Actions and Functions of the read world; instance counts per type. Metadata only: no instance content. A property in an owner-restricted group is listed by name with withheld=true and nothing else (AT-003). Server-derived from the authenticated session; grants nothing; there is no write counterpart (schema changes stay candidate review and trusted configuration). v2 (world-model glossary, owner 2026-10-29, docs/design/world-model-glossary.md): every identifier carries its Chinese gloss for display only (gloss, gloss_source manual | machine | null; a manual empty string is a deliberate English-only), relation types also inverse_gloss / inverse_gloss_source, and the snapshot carries glossary {manifest_version, sections}. Display metadata, never a business fact; v1 is kept unchanged.","type":"object","additionalProperties":false,"required":["world","computed_at","object_types","relation_types","event_types","actions","functions","glossary"],"properties":{"world":{"const":"real"},"computed_at":{"type":"string"},"object_types":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["name","version","display_name","description","title_property","primary_key","objects","properties","gloss","gloss_source"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"version":{"type":"integer","minimum":1},"display_name":{"type":"string"},"description":{"type":"string"},"title_property":{"type":"string"},"primary_key":{"type":"array","items":{"type":"string"}},"objects":{"type":"integer","minimum":0},"properties":{"type":"array","items":{"anyOf":[{"type":"object","additionalProperties":false,"required":["name","withheld","value_type","required","nullable","group","visibility","description","gloss","gloss_source"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"withheld":{"const":false},"value_type":{"type":"string"},"required":{"type":"boolean"},"nullable":{"type":"boolean"},"group":{"type":["string","null"]},"visibility":{"type":"string"},"description":{"type":"string"},"gloss":{"type":["string","null"],"maxLength":24},"gloss_source":{"enum":["manual","machine",null]}}},{"type":"object","additionalProperties":false,"required":["name","withheld","gloss","gloss_source"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"withheld":{"const":true},"gloss":{"type":["string","null"],"maxLength":24},"gloss_source":{"enum":["manual","machine",null]}}}]}},"gloss":{"type":["string","null"],"maxLength":24},"gloss_source":{"enum":["manual","machine",null]}}}},"relation_types":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["name","version","source_type","target_type","cardinality","inverse_name","description","property_count","gloss","gloss_source","inverse_gloss","inverse_gloss_source"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"version":{"type":"integer","minimum":1},"source_type":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"target_type":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"cardinality":{"enum":["one_to_one","one_to_many","many_to_one","many_to_many"]},"inverse_name":{"type":"string"},"description":{"type":"string"},"property_count":{"type":"integer","minimum":0},"gloss":{"type":["string","null"],"maxLength":24},"gloss_source":{"enum":["manual","machine",null]},"inverse_gloss":{"type":["string","null"],"maxLength":24},"inverse_gloss_source":{"enum":["manual","machine",null]}}}},"event_types":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["name","version","object_type","description","payload_property_count","gloss","gloss_source"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"version":{"type":"integer","minimum":1},"object_type":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"description":{"type":"string"},"payload_property_count":{"type":"integer","minimum":0},"gloss":{"type":["string","null"],"maxLength":24},"gloss_source":{"enum":["manual","machine",null]}}}},"actions":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["resource_id","name","version","risk_level","approval_mode","change_scope","has_side_effects","object_types","required_scopes","contract_digest","gloss","gloss_source"],"properties":{"resource_id":{"type":"string","pattern":"^eios:action:[A-Za-z][A-Za-z0-9_.]{0,159}:[1-9][0-9]{0,8}$"},"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"version":{"type":"integer","minimum":1},"risk_level":{"type":["string","null"]},"approval_mode":{"type":["string","null"]},"change_scope":{"type":["string","null"]},"has_side_effects":{"type":"boolean"},"object_types":{"type":"array","items":{"type":"string"}},"required_scopes":{"type":"array","items":{"type":"string"}},"contract_digest":{"type":["string","null"]},"gloss":{"type":["string","null"],"maxLength":24},"gloss_source":{"enum":["manual","machine",null]}}}},"functions":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["resource_id","name","version","applies_to","required_scopes","contract_digest","gloss","gloss_source"],"properties":{"resource_id":{"type":"string","pattern":"^eios:function:[A-Za-z][A-Za-z0-9_.]{0,159}:[1-9][0-9]{0,8}$"},"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"version":{"type":"integer","minimum":1},"applies_to":{"type":"array","items":{"type":["string","null"]}},"required_scopes":{"type":"array","items":{"type":"string"}},"contract_digest":{"type":["string","null"]},"gloss":{"type":["string","null"],"maxLength":24},"gloss_source":{"enum":["manual","machine",null]}}}},"glossary":{"type":"object","additionalProperties":false,"required":["manifest_version","sections"],"properties":{"manifest_version":{"type":"integer","minimum":0},"sections":{"type":"object","propertyNames":{"enum":["Object Type","Object","Property","Link","Function","Action","Object Set","Event Type","Payload Property","Table","Graph","Object View","Interface","Shared Property"]},"additionalProperties":{"type":"string","maxLength":24}}}}}}')
    world: Literal['real']
    computed_at: str
    object_types: list[WorkbenchWorldModelV2ObjectTypesItem]
    relation_types: list[WorkbenchWorldModelV2RelationTypesItem]
    event_types: list[WorkbenchWorldModelV2EventTypesItem]
    actions: list[WorkbenchWorldModelV2ActionsItem]
    functions: list[WorkbenchWorldModelV2FunctionsItem]
    glossary: WorkbenchWorldModelV2Glossary

class WorkbenchWorldModel(_Contract):
    _canonical_schema = json.loads('{"$schema":"https://json-schema.org/draft/2020-12/schema","$id":"urn:nexloop:contracts:v1:workbench-world-model","title":"workbench-world-model","description":"Enterprise world model W1 (docs/design/workbench-world-model-design.md; owner 2026-10-19 D1-D7). GET /api/v1/workbench/world-model: a read-only snapshot of the tenant\'s published model metadata for a workbench member holding nexloop.workbench.read (SQL authz.nexloop_workbench_read verb world_model). The current version of each object type (with its properties), relation type and event type; the active Actions and Functions of the read world; instance counts per type. Metadata only: no instance content. A property in an owner-restricted group is listed by name with withheld=true and nothing else (AT-003). Server-derived from the authenticated session; grants nothing; there is no write counterpart (schema changes stay candidate review and trusted configuration).","type":"object","additionalProperties":false,"required":["world","computed_at","object_types","relation_types","event_types","actions","functions"],"properties":{"world":{"const":"real"},"computed_at":{"type":"string"},"object_types":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["name","version","display_name","description","title_property","primary_key","objects","properties"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"version":{"type":"integer","minimum":1},"display_name":{"type":"string"},"description":{"type":"string"},"title_property":{"type":"string"},"primary_key":{"type":"array","items":{"type":"string"}},"objects":{"type":"integer","minimum":0},"properties":{"type":"array","items":{"anyOf":[{"type":"object","additionalProperties":false,"required":["name","withheld","value_type","required","nullable","group","visibility","description"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"withheld":{"const":false},"value_type":{"type":"string"},"required":{"type":"boolean"},"nullable":{"type":"boolean"},"group":{"type":["string","null"]},"visibility":{"type":"string"},"description":{"type":"string"}}},{"type":"object","additionalProperties":false,"required":["name","withheld"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"withheld":{"const":true}}}]}}}}},"relation_types":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["name","version","source_type","target_type","cardinality","inverse_name","description","property_count"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"version":{"type":"integer","minimum":1},"source_type":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"target_type":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"cardinality":{"enum":["one_to_one","one_to_many","many_to_one","many_to_many"]},"inverse_name":{"type":"string"},"description":{"type":"string"},"property_count":{"type":"integer","minimum":0}}}},"event_types":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["name","version","object_type","description","payload_property_count"],"properties":{"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"version":{"type":"integer","minimum":1},"object_type":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"description":{"type":"string"},"payload_property_count":{"type":"integer","minimum":0}}}},"actions":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["resource_id","name","version","risk_level","approval_mode","change_scope","has_side_effects","object_types","required_scopes","contract_digest"],"properties":{"resource_id":{"type":"string","pattern":"^eios:action:[A-Za-z][A-Za-z0-9_.]{0,159}:[1-9][0-9]{0,8}$"},"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"version":{"type":"integer","minimum":1},"risk_level":{"type":["string","null"]},"approval_mode":{"type":["string","null"]},"change_scope":{"type":["string","null"]},"has_side_effects":{"type":"boolean"},"object_types":{"type":"array","items":{"type":"string"}},"required_scopes":{"type":"array","items":{"type":"string"}},"contract_digest":{"type":["string","null"]}}}},"functions":{"type":"array","items":{"type":"object","additionalProperties":false,"required":["resource_id","name","version","applies_to","required_scopes","contract_digest"],"properties":{"resource_id":{"type":"string","pattern":"^eios:function:[A-Za-z][A-Za-z0-9_.]{0,159}:[1-9][0-9]{0,8}$"},"name":{"type":"string","pattern":"^[A-Za-z][A-Za-z0-9_.]{0,159}$"},"version":{"type":"integer","minimum":1},"applies_to":{"type":"array","items":{"type":["string","null"]}},"required_scopes":{"type":"array","items":{"type":"string"}},"contract_digest":{"type":["string","null"]}}}}}}')
    world: Literal['real']
    computed_at: str
    object_types: list[WorkbenchWorldModelObjectTypesItem]
    relation_types: list[WorkbenchWorldModelRelationTypesItem]
    event_types: list[WorkbenchWorldModelEventTypesItem]
    actions: list[WorkbenchWorldModelActionsItem]
    functions: list[WorkbenchWorldModelFunctionsItem]
