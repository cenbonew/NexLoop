"""NX-048 / ADR-020 §3: versioned service-principal grants via trusted configuration.

The public manifest (deploy/authorization/service-grants.v<N>.json) names, for each
NexLoop service principal, the Action/queue authority it needs, why, and which task
introduced it. This module compiles it into ordinary EIOS authority facts and writes
them only through the 0050 configurator definer (`control.nexloop_configure_manifest`)
under the `nexloop_configurator` role: no direct table writes, no superuser runtime
connection. Facts are deterministic, so re-applying an unchanged manifest writes
nothing. `doctor` diffs current service authority against the manifest and reports
grants outside it.

Policy exclusions (ADR-020 §3) reject the whole manifest: Human principals,
`ontology.schema.review`, real outbound channel effects and REAL_DISPATCH_ENABLED.

follow_latest_version: an Action grant may declare it. Before diffing, the
manifest is expanded into an *effective* manifest: the same service principal
gets the same operations on each successor version of that Action that a human
review decision (NX-044) or a human NX-040 F3 Schema publication (permission digest
unchanged) published as a pure schema re-binding (same stable
name, version+1, same capability, definition unchanged except version / bound
schema references / derived digests, same object types). The first successor
that is not such a re-binding stops the chain and is reported, never followed.
Derived grants are applied exactly like listed ones: 0050 configurator path,
audited, idempotent.

property_access_rules (docs/implementation/property-grant-derivation.md): optional
per (service principal, object type) rules compiled into ``property_access_rule``
facts; SQL derives per-object property READ/EDIT from them at use. The restricted
property groups are an owner decision kept in a *separate* owner file
(``nexloop-owner-property-restrictions/1``): ``property_group_restriction`` facts are
written only from that file, never from the service manifest or computed defaults.
A rule listing a restricted group is reported (the group is never derived); a rule
whose type has no owner restriction fact derives nothing and is reported.

message_read_rules (deployment plan B, migration 0099): optional per (service
principal, read purpose) rules compiled into ``message_purpose_rule`` facts. SQL
derives Message/Conversation READ from them only for the work the purpose names:
``claim_extraction`` covers the Conversation and Messages of an extraction task the
principal's credential currently leases; ``claim_matching`` covers the evidence
Message (and Conversation object) of a Claim still to be matched. A rule requires the
purpose Action grant in the same manifest; removing a rule deactivates it.

retired_principals: service principals that an earlier manifest version declared and
that no longer hold any standing authority (e.g. ``context_assembler``, whose
nexloop.context.assemble:1 is now issued with each Run, migration 0104). apply revokes
every non-empty grant set they still have (empty grant facts, never deleted); doctor
treats them as managed, so a leftover grant is drift rather than foreign authority.
"""
import argparse,hashlib,json,re,sys,uuid
from datetime import UTC,datetime
import psycopg
from pathlib import Path

from eios.authz import facts as F
from eios.authz.applications import ApplicationMode,OperationRestriction,ResourceRestriction
from eios.authz.grants import GrantSubjectKind
from eios.authz.operations import Operation
from eios.authz.policy.canonical import canonicalize_policy_expression
from eios.authz.policy.models import ActionParameterRef,Eq,LiteralValue
from eios.authz.policy.registry import PolicyEffect
from eios.authz.resources import ResourceReference,ResourceType
from eios.identity.models import MembershipKind,SubjectKind
from nexloop_eios.authorization import WITNESS
from nexloop_eios.postgres_artifacts import canonical_payload
from nexloop_eios.private_configuration import read_private_text
from nexloop_eios.trusted_configuration import (FACT_MODELS,ConfigurationRejected,apply_manifest_with_secrets,
    configurator_connection,strict_json)

SCHEMA='nexloop-service-grants/1'
TOP={'schema_version','manifest_version','decision','valid_from','world','principals','grants','deferred','excluded_by_policy'}
PRINCIPAL={'role','subject_id','principal_id','credential_id','credential_reference','application_id','database_role','purpose','source_task'}
# Optional principal field: scopes beyond the grants' resource_type.operation that a credential must request. Only
# ontology.roles.manage, which 0057/0081 require in the caller credential's requested_scopes for the role Actions (G-ROLE).
EXTRA_SCOPES='requested_scopes'
ALLOWED_EXTRA_SCOPES=frozenset({'ontology.roles.manage'})
GRANT={'principal','resource_type','resource_id','operations','purpose','source_task'}
FOLLOW='follow_latest_version'
# NX-068 N2 (owner 2026-11-11, option 1): the declared grants that may follow, one by one (scripts/deploy/stage_secrets.FOLLOWABLE
# refuses any other stage declaration; the test asserts both sets equal). register writes the follow marker into the grant fact
# (grant_id suffix FOLLOW_MARKER) for these only; the pre-publication gate (authz.nexloop_schema_publish_gate) trusts the marker alone.
FOLLOWABLE=frozenset({'eios:action:nexloop.plan.bind_effect_context:1','eios:action:nexloop.effect.configure_control:1',
                      'eios:action:Consumer.create:1'})
FOLLOW_MARKER=':follow_latest_version'
RULES='property_access_rules'
RULE={'principal','type_name','operations','property_groups','include_review_published','basis_schema_version','valid_until','purpose','source_task'}
MESSAGE_RULES='message_read_rules'
RETIRED='retired_principals'
RETIRED_PRINCIPAL={'role','principal_id','retired_in','reason','source_task'}
MESSAGE_RULE={'principal','read_purpose','fields','valid_until','purpose','source_task'}
MESSAGE_FIELDS=('accepted_at','actor','body','conversation_id','sequence')
# 0161: per relay principal of this manifest, the Source principal that prepares its message Contexts (READ derived in SQL
# from the relay enrollments, docs/implementation/relay-multi-consumer-design.md §11).
RELAY_SOURCE_RULES='relay_source_read_rules'
# ADR-048 §2.2 (v26): the principals that may lease a queue's tasks beyond holding its Action. Applied through the configurator's
# definer functions control.nexloop_queue_claimant_register / _revoke only; SQL enforces the registry for queue 'synthetic'.
QUEUE_CLAIMANTS='queue_claimants'
QUEUE_CLAIMANT={'queue','principal','purpose'}
RELAY_SOURCE_RULE={'relay','source_principal_id','valid_until','purpose','source_task'}
RELAY_ACTION='eios:action:nexloop.conversation.route:1'
# Read purpose -> Action grants the principal must hold in the same manifest.
READ_PURPOSES={'claim_extraction':('eios:action:nexloop.claim.extract:1','eios:action:NexLoop.queue.claim-extraction:1'),
    'claim_matching':('eios:action:nexloop.claim.match:1',)}
OWNER_SCHEMA='nexloop-owner-property-restrictions/1'
OWNER_TOP={'schema_version','decided_by','decision','restrictions'}
_GROUP=re.compile(r'[a-z][a-z0-9_]{0,63}')
_TYPE=re.compile(r'[A-Z][A-Za-z0-9_]{0,63}')
_ACTION=re.compile(r'eios:action:([A-Za-z0-9][A-Za-z0-9._-]{0,159}):([1-9][0-9]{0,8})')
DATABASE_ROLES={'nexloop_api','nexloop_domain_worker','nexloop_action_worker','nexloop_scheduler'}
# Resource type -> the only operation a service principal may hold on it.
ALLOWED={'action':('execute',re.compile(r'eios:action:[A-Za-z0-9][A-Za-z0-9._-]{0,159}:[1-9][0-9]{0,8}')),
    'object_type':('read',re.compile(r'eios:object_type:[A-Z][A-Za-z0-9_]{0,63}'))}
# Object and property EDIT (owner 2026-11-10, option A): only the roles listed here, only on their type and properties, and the object
# id is never in the public manifest - the grant names PRIVATE_TARGET and resolve_private_targets expands it from a private file
# (stage_secrets: management/control-budget-targets.json). An unresolved grant never compiles (private_target_unresolved).
PRIVATE_TARGET='{control_budget_target}'
OBJECT_GRANT_ROLES={'control_budget_editor':('EffectControl',('budget_units','valid_until'))}
_OBJECT_GRANT=re.compile(r'eios:object:([A-Z][A-Za-z0-9_]{0,63})/(\{control_budget_target\}|[a-f0-9]{64})')
_PROPERTY_GRANT=re.compile(r'eios:property:([A-Z][A-Za-z0-9_]{0,63})/(\{control_budget_target\}|[a-f0-9]{64})/([a-z][a-z0-9_]{0,63})')
# ADR-020 §3 boundary: never granted by this path, whatever the manifest says.
# NX-037 gap B: nexloop.enterprise.deliver is an effect Action like service.request: granted only by the tenant's trusted
# configuration (authority facts of the executor and Run holders), never through this service grants manifest.
FORBIDDEN_MARKERS=('schema.review','real_dispatch','nexloop.service.request','nexloop.enterprise.deliver','nexloop.service.query',
    'nexloop.service.receipt_reconcile','nexloop.receipt.reconcile','channel.enable','external_effect')
ORDER=('subject','membership','actor','authentication','application','subject_authority','resource_graph','grants','scope','controls','policies','revision',
    'property_group_restriction','property_access_rule','message_purpose_rule','relay_source_read_rule','definition_read_rule')
_ID=re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,159}')
_ROLE=re.compile(r'[a-z][a-z0-9_]{0,63}')
NAMESPACE=uuid.UUID('9b7f3c52-2f43-4b0e-8f0e-4e5800480048')


class ServiceGrantsRejected(RuntimeError):
    def __init__(self,reason):
        super().__init__(reason);self.reason=reason


def _reject(reason):raise ServiceGrantsRejected(reason)


def validate(value):
    """Structural and policy validation of the public manifest (no I/O)."""
    if type(value) is not dict or set(value)-{RULES,MESSAGE_RULES,RETIRED,RELAY_SOURCE_RULES,QUEUE_CLAIMANTS}!=TOP or value['schema_version']!=SCHEMA:_reject('manifest_shape')
    if type(value['manifest_version']) is not int or value['manifest_version']<1:_reject('manifest_version')
    if type(value['world']) is not str or re.fullmatch(r'[a-z][a-z0-9_-]{0,79}',value['world']) is None:_reject('world')
    try:valid_from=datetime.fromisoformat(value['valid_from'])
    except Exception:_reject('valid_from')
    if valid_from.tzinfo is None or valid_from.utcoffset().total_seconds()!=0:_reject('valid_from')
    for key in ('principals','grants','deferred','excluded_by_policy'):
        if type(value[key]) is not list or len(value[key])>512:_reject('manifest_shape')
    # Policy exclusions apply to everything that would become authority.
    authority_text=canonical_payload({'principals':value['principals'],'grants':value['grants'],'rules':value.get(RULES,[]),
        'message_rules':value.get(MESSAGE_RULES,[]),'relay_source_rules':value.get(RELAY_SOURCE_RULES,[])}).lower()
    for marker in FORBIDDEN_MARKERS:
        if marker in authority_text:_reject('excluded_by_policy:'+marker)
    principals={};identifiers=set()
    for item in value['principals']:
        if type(item) is not dict or set(item)-{EXTRA_SCOPES}!=PRINCIPAL:_reject('principal_shape')
        if any(type(item[k]) is not str or not item[k] for k in PRINCIPAL):_reject('principal_shape')
        extra=item.get(EXTRA_SCOPES,[])
        if (EXTRA_SCOPES in item and (type(extra) is not list or not extra or len(set(extra))!=len(extra)
                or any(type(x) is not str for x in extra))) or not set(extra)<=ALLOWED_EXTRA_SCOPES:_reject('principal_requested_scopes')
        if _ROLE.fullmatch(item['role']) is None or item['role'] in principals:_reject('principal_role')
        for k in ('subject_id','principal_id','credential_id','credential_reference'):
            if _ID.fullmatch(item[k]) is None or item[k] in identifiers:_reject('principal_identifier')
            identifiers.add(item[k])
        if re.fullmatch(r'eios:application:[A-Za-z0-9][A-Za-z0-9._-]{0,120}',item['application_id']) is None:_reject('principal_application')
        if item['database_role'] not in DATABASE_ROLES:_reject('principal_database_role')
        principals[item['role']]=item
    seen=set()
    for item in value['grants']:
        if type(item) is not dict or set(item)-{FOLLOW}!=GRANT or item['principal'] not in principals:_reject('grant_shape')
        if FOLLOW in item and (item[FOLLOW] is not True or item['resource_type']!='action'):_reject('follow_latest_version_shape')
        if any(type(item[k]) is not str or not item[k] for k in GRANT-{'operations'}):_reject('grant_shape')
        if item['resource_type'] in ('object','property'):
            _validate_object_grant(item)
        else:
            allowed=ALLOWED.get(item['resource_type'])
            if allowed is None:_reject('excluded_by_policy:resource_type')
            operation,pattern=allowed
            if pattern.fullmatch(item['resource_id']) is None:_reject('grant_resource')
            if item['operations']!=[operation]:_reject('excluded_by_policy:operation')
        key=(item['principal'],item['resource_id'])
        if key in seen:_reject('grant_duplicate')
        seen.add(key)
    for role in principals:
        if not any(g['principal']==role for g in value['grants']):_reject('principal_without_grant')
    _validate_rules(value,principals)
    _validate_message_rules(value,principals)
    _validate_relay_source_rules(value,principals,identifiers)
    _validate_retired(value,principals,identifiers)
    _validate_queue_claimants(value,principals)
    return value


def _validate_object_grant(item):
    """Object/property EDIT only for a role of OBJECT_GRANT_ROLES, on its type and listed properties; every other role is refused."""
    scope=OBJECT_GRANT_ROLES.get(item['principal'])
    if scope is None:_reject('excluded_by_policy:resource_type')
    type_name,properties=scope
    match=(_OBJECT_GRANT if item['resource_type']=='object' else _PROPERTY_GRANT).fullmatch(item['resource_id'])
    if match is None or match.group(1)!=type_name:_reject('grant_resource')
    if item['resource_type']=='property' and match.group(3) not in properties:_reject('grant_resource')
    if item['operations']!=['edit']:_reject('excluded_by_policy:operation')


def resolve_private_targets(manifest,control_ids):
    """Each grant naming PRIVATE_TARGET becomes one grant per private control id (64 hex, distinct, at most 16); with no ids the
    grants are dropped (the principal keeps its other grants). Returns (manifest, number of resolved grants)."""
    if type(control_ids) is not list or len(control_ids)>16 or len(set(control_ids))!=len(control_ids) \
            or any(type(c) is not str or re.fullmatch('[a-f0-9]{64}',c) is None for c in control_ids):
        _reject('private_targets_invalid')
    grants=[];resolved=0
    for g in manifest['grants']:
        if PRIVATE_TARGET not in g['resource_id']:
            grants.append(g);continue
        for control in control_ids:
            grants.append({**g,'resource_id':g['resource_id'].replace(PRIVATE_TARGET,control)});resolved+=1
    return {**manifest,'grants':grants},resolved


def _validate_rules(value,principals):
    if RULES not in value:return
    rules=value[RULES]
    if type(rules) is not list or len(rules)>128:_reject('property_access_rule_shape')
    seen=set()
    for item in rules:
        if type(item) is not dict or set(item)!=RULE or item['principal'] not in principals:_reject('property_access_rule_shape')
        if any(type(item[k]) is not str or not item[k] for k in ('principal','type_name','valid_until','purpose','source_task')):_reject('property_access_rule_shape')
        if _TYPE.fullmatch(item['type_name']) is None:_reject('property_access_rule_shape')
        ops,groups=item['operations'],item['property_groups']
        if (type(ops) is not list or not ops or any(o not in ('read','edit') for o in ops) or ops!=sorted(set(ops))
                or type(groups) is not list or not groups or len(groups)>32 or any(type(g) is not str or _GROUP.fullmatch(g) is None for g in groups)
                or groups!=sorted(set(groups))):_reject('property_access_rule_shape')
        # Explicit, never defaulted (approved design decision 2).
        if type(item['include_review_published']) is not bool:_reject('property_access_rule_shape')
        if type(item['basis_schema_version']) is not int or item['basis_schema_version']<1:_reject('property_access_rule_shape')
        try:until=datetime.fromisoformat(item['valid_until'])
        except Exception:_reject('property_access_rule_shape')
        if until.tzinfo is None or until.utcoffset().total_seconds()!=0:_reject('property_access_rule_shape')
        # Derived proofs carry the principal's configured READ on the type itself.
        if not any(g['principal']==item['principal'] and g['resource_id']=='eios:object_type:'+item['type_name'] for g in value['grants']):
            _reject('property_access_rule_requires_type_read')
        key=(item['principal'],item['type_name'])
        if key in seen:_reject('property_access_rule_duplicate')
        seen.add(key)


def _validate_message_rules(value,principals):
    if MESSAGE_RULES not in value:return
    rules=value[MESSAGE_RULES]
    if type(rules) is not list or len(rules)>32:_reject('message_read_rule_shape')
    seen=set()
    for item in rules:
        if type(item) is not dict or set(item)!=MESSAGE_RULE or item['principal'] not in principals:_reject('message_read_rule_shape')
        if any(type(item[k]) is not str or not item[k] for k in ('principal','read_purpose','valid_until','purpose','source_task')):_reject('message_read_rule_shape')
        if item['read_purpose'] not in READ_PURPOSES:_reject('message_read_rule_purpose')
        fields=item['fields']
        if (type(fields) is not list or not fields or any(f not in MESSAGE_FIELDS for f in fields) or fields!=sorted(set(fields))
                or 'body' not in fields):_reject('message_read_rule_shape')
        try:until=datetime.fromisoformat(item['valid_until'])
        except Exception:_reject('message_read_rule_shape')
        if until.tzinfo is None or until.utcoffset().total_seconds()!=0:_reject('message_read_rule_shape')
        # The read purpose is bound to work the principal is itself authorized to do.
        held={g['resource_id'] for g in value['grants'] if g['principal']==item['principal']}
        if not set(READ_PURPOSES[item['read_purpose']])<=held:_reject('message_read_rule_requires_purpose_grant')
        key=(item['principal'],item['read_purpose'])
        if key in seen:_reject('message_read_rule_duplicate')
        seen.add(key)


def _validate_relay_source_rules(value,principals,identifiers):
    if RELAY_SOURCE_RULES not in value:return
    rules=value[RELAY_SOURCE_RULES]
    if type(rules) is not list or len(rules)>32:_reject('relay_source_rule_shape')
    seen=set()
    for item in rules:
        if type(item) is not dict or set(item)!=RELAY_SOURCE_RULE or item.get('relay') not in principals:_reject('relay_source_rule_shape')
        if any(type(item[k]) is not str or not item[k] for k in RELAY_SOURCE_RULE):_reject('relay_source_rule_shape')
        # The Source is the relay's own Context source, never a managed background principal of this manifest.
        if _ID.fullmatch(item['source_principal_id']) is None or item['source_principal_id'] in identifiers:_reject('relay_source_rule_principal')
        if not any(g['principal']==item['relay'] and g['resource_id']==RELAY_ACTION for g in value['grants']):_reject('relay_source_rule_requires_route_grant')
        try:until=datetime.fromisoformat(item['valid_until'])
        except Exception:_reject('relay_source_rule_shape')
        if until.tzinfo is None or until.utcoffset().total_seconds()!=0:_reject('relay_source_rule_shape')
        if item['source_principal_id'] in seen:_reject('relay_source_rule_duplicate')
        seen.add(item['source_principal_id'])


def _validate_queue_claimants(value,principals):
    if QUEUE_CLAIMANTS not in value:return
    claimants=value[QUEUE_CLAIMANTS]
    if type(claimants) is not list or len(claimants)>64:_reject('queue_claimant_shape')
    seen=set()
    for item in claimants:
        if type(item) is not dict or set(item)!=QUEUE_CLAIMANT or any(type(item[k]) is not str or not item[k] for k in QUEUE_CLAIMANT):
            _reject('queue_claimant_shape')
        if re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,63}',item['queue']) is None:_reject('queue_claimant_shape')
        if item['principal'] not in principals:_reject('queue_claimant_principal')
        # A claimant must hold the queue's Action in this manifest (the registry narrows the Action, never replaces it).
        if not any(g['principal']==item['principal'] and g['resource_id']==f"eios:action:NexLoop.queue.{item['queue']}:1" for g in value['grants']):
            _reject('queue_claimant_without_action')
        key=(item['queue'],item['principal'])
        if key in seen:_reject('queue_claimant_duplicate')
        seen.add(key)


def queue_claimant_plan(manifest):
    """{queue: {principal_id}} declared by the manifest (no I/O)."""
    ids={p['role']:p['principal_id'] for p in manifest['principals']};out={}
    for item in manifest.get(QUEUE_CLAIMANTS,[]):out.setdefault(item['queue'],set()).add(ids[item['principal']])
    return out


def apply_queue_claimants(manifest,tenant,*,database_url_file):
    """Registers the declared claimants and revokes the other active ones of the declared queues, through the definer functions."""
    declared=queue_claimant_plan(manifest);changes=[]
    if not declared:return changes
    db=configurator_connection(database_url_file)
    try:
        with db.transaction():
            for queue,wanted in sorted(declared.items()):
                active={r[0] for r in db.execute('select principal_id from control.nexloop_queue_claimants_active(%s,%s,%s)',(tenant,manifest['world'],queue))}
                for principal in sorted(wanted-active):
                    db.execute('select control.nexloop_queue_claimant_register(%s,%s,%s,%s)',(tenant,manifest['world'],queue,principal))
                    changes.append({'queue':queue,'principal_id':principal,'change':'registered'})
                for principal in sorted(active-wanted):
                    db.execute('select control.nexloop_queue_claimant_revoke(%s,%s,%s,%s)',(tenant,manifest['world'],queue,principal))
                    changes.append({'queue':queue,'principal_id':principal,'change':'revoked'})
    finally:db.close()
    return changes


def _validate_retired(value,principals,identifiers):
    if RETIRED not in value:return
    retired=value[RETIRED]
    if type(retired) is not list or len(retired)>64:_reject('retired_principal_shape')
    seen=set()
    for item in retired:
        if type(item) is not dict or set(item)!=RETIRED_PRINCIPAL:_reject('retired_principal_shape')
        if any(type(item[k]) is not str or not item[k] for k in RETIRED_PRINCIPAL-{'retired_in'}):_reject('retired_principal_shape')
        if type(item['retired_in']) is not int or not 1<=item['retired_in']<=value['manifest_version']:_reject('retired_principal_shape')
        if _ROLE.fullmatch(item['role']) is None or _ID.fullmatch(item['principal_id']) is None:_reject('retired_principal_shape')
        # A retired principal is never also an active one.
        if item['role'] in principals or item['principal_id'] in identifiers or item['principal_id'] in seen:_reject('retired_principal_active')
        seen.add(item['principal_id'])


def validate_owner_restrictions(value):
    """The owner's restricted-group decision; the only source of property_group_restriction facts."""
    if type(value) is not dict or set(value)!=OWNER_TOP or value['schema_version']!=OWNER_SCHEMA:_reject('owner_restrictions_shape')
    for key in ('decided_by','decision'):
        if type(value[key]) is not str or not value[key] or len(value[key])>300:_reject('owner_restrictions_shape')
    if type(value['restrictions']) is not list or len(value['restrictions'])>128:_reject('owner_restrictions_shape')
    seen=set()
    for item in value['restrictions']:
        if type(item) is not dict or set(item)!={'type_name','restricted_groups'} or type(item['type_name']) is not str or _TYPE.fullmatch(item['type_name']) is None:
            _reject('owner_restrictions_shape')
        groups=item['restricted_groups']
        if type(groups) is not list or len(groups)>32 or any(type(g) is not str or _GROUP.fullmatch(g) is None for g in groups) or groups!=sorted(set(groups)):
            _reject('owner_restrictions_shape')
        if item['type_name'] in seen:_reject('owner_restrictions_duplicate')
        seen.add(item['type_name'])
    return value


def load_owner_restrictions(path):
    try:
        raw=Path(path).read_text()
        if len(raw.encode())>1048576:raise ValueError()
        value=strict_json(raw)
    except Exception:raise ServiceGrantsRejected('owner_restrictions_unreadable') from None
    return validate_owner_restrictions(value)


def load(path):
    try:
        raw=Path(path).read_text()
        if len(raw.encode())>4194304:raise ValueError()
        value=strict_json(raw)
    except Exception:raise ServiceGrantsRejected('manifest_unreadable') from None
    return validate(value)


def manifest_digest(manifest):return hashlib.sha256(canonical_payload(manifest).encode()).hexdigest()


def _rebinding_reason(pred,succ):
    """None when succ is pred's successor as a pure schema re-binding; otherwise the refusal reason."""
    if not succ['active']:return 'successor_inactive'
    # NX-044 review decision, or NX-040 F3 Schema publication by a human with an unchanged permission digest (lineage, migration
    # schema_publication_successor_coexistence): either is a governed human publication.
    if not succ.get('review_decision_id') and not succ.get('schema_publication_id'):return 'not_published_by_review_decision'
    if succ['world']!=pred['world']:return 'world_changed'
    if succ['capability']!=pred['capability']:return 'capability_changed'
    strip=lambda d:{k:v for k,v in d.items() if k not in ('version','object_types','governance','contract_digest','previous_version','created_at')}
    a,b=pred['definition'],succ['definition']
    if strip(a)!=strip(b):return 'definition_changed'
    ga,gb=dict(a['governance']),dict(b['governance'])
    sa,sb=dict(ga.pop('change_scope')),dict(gb.pop('change_scope'))
    if ga!=gb:return 'governance_changed'
    for key in ('object_types',):
        refs_a,refs_b=sa.pop(key),sb.pop(key)
        if sa!=sb:return 'change_scope_changed'
        for left,right in ((a['object_types'],b['object_types']),(refs_a,refs_b)):
            if len(left)!=len(right):return 'resource_scope_changed'
            for x,y in zip(left,right):
                if {k:v for k,v in x.items() if k not in ('version','schema_digest')}!={k:v for k,v in y.items() if k not in ('version','schema_digest')}:
                    return 'resource_scope_changed'
    return None


def _create_scope_reason(name,pred,succ):
    """Q5' (owner 2026-11-10): a followed <Type>.create may move only the version of <Type> in its scope."""
    created=_CREATE.fullmatch(name)
    if created and any(d['type']!=created.group(1) for d in scope_diff(pred,succ)):return 'create_scope_other_type'
    return None


_CREATE=re.compile(r'([A-Za-z][A-Za-z0-9_]*)\.create')


def _published_by(succ):
    if succ.get('review_decision_id'):return ' (review decision '+str(succ['review_decision_id'])+')'
    return ' (schema publication '+str(succ['schema_publication_id'])+')'


def resolve_follow(manifest,lineage):
    """Pure: derived successor grants and refused successors for follow_latest_version grants."""
    versions={}
    for row in lineage:
        if row['world']==manifest['world']:versions[(row['stable_name'],row['version'])]=row
    listed={(g['principal'],g['resource_id']) for g in manifest['grants']}
    derived=[];refused=[]
    for grant in manifest['grants']:
        if not grant.get(FOLLOW):continue
        name,version=_ACTION.fullmatch(grant['resource_id']).groups();version=int(version)
        pred=versions.get((name,version))
        if pred is None:continue  # base Action not published in this tenant yet: nothing to follow
        while (name,version+1) in versions:
            succ=versions[(name,version+1)]
            reason=_rebinding_reason(pred,succ) or _create_scope_reason(name,pred,succ)
            if reason:
                refused.append({'principal':grant['principal'],'base':grant['resource_id'],'successor':succ['resource_id'],'reason':reason});break
            if (grant['principal'],succ['resource_id']) not in listed:
                derived.append({'principal':grant['principal'],'resource_type':'action','resource_id':succ['resource_id'],'operations':list(grant['operations']),
                    'purpose':'follow_latest_version of '+grant['resource_id']+_published_by(succ),
                    'source_task':'derived:'+grant['source_task']})
                listed.add((grant['principal'],succ['resource_id']))
            pred,version=succ,version+1
    return derived,refused


def scope_diff(pred,succ):
    """The object type references a derived grant moves across (L6 Q4: shown by register --dry-run): [{type, from, to}] for each
    reference whose version changes; every other part of the scope is equal, or the successor is refused (_rebinding_reason)."""
    out=[]
    for x,y in zip(pred['definition']['governance']['change_scope']['object_types'],succ['definition']['governance']['change_scope']['object_types']):
        if x['version']!=y['version']:out.append({'type':x['stable_name'],'from':x['version'],'to':y['version']})
    return out


def follow_preview(manifest,lineage):
    """register --dry-run (L6 Q4): each derived grant with its scope difference, and the refused successors."""
    derived,refused=resolve_follow(manifest,lineage)
    rows={row['resource_id']:row for row in lineage if row['world']==manifest['world']}
    preview=[]
    for grant in derived:
        succ=rows[grant['resource_id']]
        pred=rows.get('eios:action:'+succ['stable_name']+':'+str(succ['version']-1))
        preview.append({'principal':grant['principal'],'resource_id':grant['resource_id'],'purpose':grant['purpose'],
            'scope_diff':scope_diff(pred,succ) if pred else None})
    return {'derived':preview,'refused':refused}


def effective_manifest(manifest,lineage):
    derived,refused=resolve_follow(manifest,lineage)
    effective=validate({**manifest,'grants':manifest['grants']+derived})
    return effective,{'derived':derived,'refused':refused}


def action_lineage(database_url_file,tenant):
    try:db=configurator_connection(database_url_file)
    except Exception:raise ServiceGrantsRejected('configurator_role_required') from None
    with db,db.transaction():
        return db.execute('select control.nexloop_service_grant_action_lineage(%s)',(tenant,)).fetchone()[0]


def _expand(manifest,tenant,database_url_file):
    if not any(g.get(FOLLOW) for g in manifest['grants']):return manifest,{'derived':[],'refused':[]}
    return effective_manifest(manifest,action_lineage(database_url_file,tenant))


def expected_grants(manifest):
    roles={p['role']:p for p in manifest['principals']}
    return {(roles[g['principal']]['principal_id'],g['resource_id'],op) for g in manifest['grants'] for op in g['operations']}


def _digest(value):return F.canonical_authority_digest(value)


def compile_principal(manifest,tenant,principal,*,credential_expires_at,follow_marked=None):
    """Deterministic EIOS authority facts and credential binding for one service principal. follow_marked: the (role, resource)
    pairs declared follow_latest_version (default: the manifest's own declarations; stage_secrets register passes them, it resolves
    the follow itself and strips the key); only those in FOLLOWABLE get the marker (NX-068 N2)."""
    if follow_marked is None:
        follow_marked={(g['principal'],g['resource_id']) for g in manifest['grants'] if g.get(FOLLOW) is True}
    world=manifest['world'];past=datetime.fromisoformat(manifest['valid_from'])
    grants=sorted((g for g in manifest['grants'] if g['principal']==principal['role']),key=lambda g:g['resource_id'])
    scopes=frozenset(f"{g['resource_type']}.{op}" for g in grants for op in g['operations'])|frozenset(principal.get(EXTRA_SCOPES,()))
    if principal['role'] in OBJECT_GRANT_ROLES:
        # Fixed, whatever the private targets: adding or removing a target never changes the binding (no rotation).
        scopes|=frozenset({'object.edit','property.edit'})
    subject,pid,app=principal['subject_id'],principal['principal_id'],principal['application_id']
    base=dict(tenant_id=tenant,repository_witness=WITNESS)
    version_digest=_digest({'schema':SCHEMA,'application':app,'version':'1','principal':pid,'world':world})
    role_id='nexloop-service-role:'+principal['role'];role_digest=_digest({'role':role_id})
    binding=F.CredentialAuthenticationBinding(tenant_id=tenant,credential_tenant_id=tenant,credential_id=principal['credential_id'],
        subject_id=subject,subject_kind=SubjectKind.SERVICE,subject_principal_id=pid,subject_revision=1,membership_revision=1,
        credential_revision=1,credential_epoch=1,caller_application_id=app,caller_application_version='1',
        caller_application_digest=version_digest,requested_scopes=scopes,credential_kind='api_key')
    facts=[
        ('subject',[subject],F.SubjectFacts(**base,subject_id=subject,kind=SubjectKind.SERVICE,status='active',revision=1)),
        ('membership',[subject,pid],F.MembershipFacts(**base,subject_id=subject,principal_id=pid,kind=MembershipKind.HOME,status='active',valid_from=past,valid_until=None,revision=1)),
        ('actor',[pid],F.ActorFacts(**base,actor_id=subject,actor_principal_id=pid,kind=SubjectKind.SERVICE,status='active',revision=1)),
        ('authentication',[principal['credential_id']],F.CredentialAuthenticationFacts(**binding.model_dump(),status='active',expires_at=credential_expires_at,repository_witness=WITNESS)),
        ('application',[app,'1'],F.ApplicationFacts(**base,application_id=app,application_revision=1,version='1',version_revision=1,
            version_digest=version_digest,record_digest=version_digest,application_status='active',version_status='published',eligible=True,
            mode=ApplicationMode.RESTRICTED,break_glass=False,
            resources=tuple(ResourceRestriction(tenant_id=tenant,resource_type=g['resource_type'],resource_id=g['resource_id']) for g in grants),
            operations=tuple(OperationRestriction(operation=Operation(op)) for op in sorted({op for g in grants for op in g['operations']})),
            published_at=past,revoked_at=None,expires_at=None)),
        ('subject_authority',[pid],F.SubjectAuthorityFacts(**base,subject_kind=GrantSubjectKind.SERVICE,principal_id=pid,groups=(),
            roles=(F.RevisionedAuthority(authority_id=role_id,revision=1,digest=role_digest),),attribute_revisions=(),clearances=(),revision=1,valid_until=None)),
    ]
    clearance=F.SubjectClearanceFact(clearance_id='service-clearance',subject_kind=GrantSubjectKind.SERVICE,principal_id=pid,
        kind=F.ControlKind.ORGANIZATION,namespace='nexloop',value='internal',rank=0,dominates=frozenset(),revision=1,
        digest=_digest({'clearance':'internal'}),valid_until=None)
    condition=Eq(op='eq',node_id='world-boundary',left=ActionParameterRef(kind='action_parameter',parameter_name='world'),right=LiteralValue(kind='literal',value=world))
    canonical=canonicalize_policy_expression(condition)
    for g in grants:
        kind=ResourceType(g['resource_type']);rid=g['resource_id']
        if PRIVATE_TARGET in rid:_reject('private_target_unresolved')
        ref=ResourceReference(tenant_id=tenant,resource_id=rid,resource_type=kind,security_revision=1)
        ops=frozenset(Operation(op) for op in g['operations'])
        facts.append(('resource_graph',[rid],F.ResourceGraphFacts(**base,root=F.ResourceNodeFact(resource=ref,parent=None,active=True),ancestors=(),dependencies=(),
            registry_revision=1,registry_digest=_digest(ref),closure_complete=True,next_cursor=None)))
        marker=FOLLOW_MARKER if (principal['role'],rid) in follow_marked and rid in FOLLOWABLE else ''
        grant=F.EffectiveGrantFact(grant_id=f"{principal['role']}:{rid}{marker}",subject_kind=GrantSubjectKind.SERVICE,subject_id=pid,role_id=role_id,
            role_revision=1,role_digest=role_digest,resource=ref,operations=ops,inherited=False,valid_from=past,valid_until=None,revision=1,
            digest=_digest({'grant':rid,'principal':pid,'operations':sorted(op.value for op in ops)}))
        facts.append(('grants',[pid,rid],F.GrantFacts(**base,subject_kind=GrantSubjectKind.SERVICE,principal_id=pid,grants=(grant,),valid_until=None,complete=True,next_cursor=None,revision=1)))
        for op in sorted(ops,key=lambda o:o.value):
            scope=f'{kind.value}.{op.value}'
            facts.append(('scope',[pid,rid,op.value],F.ScopeAuthorityFacts(**base,principal_id=pid,binding_id=principal['role']+'-route',catalog_id='nexloop-scopes',
                catalog_version='1',catalog_revision=1,catalog_digest=_digest({'scope':scope}),catalog_scopes=scopes,required_scopes=frozenset({scope}),
                authorities=(F.ScopeAuthority(scope=scope,resource_type=kind,operation=op,resource_id=rid),),
                risk=F.AuthorizationRisk.READ_ONLY if op is Operation.READ else F.AuthorizationRisk.SENSITIVE,authorized_scopes=scopes,revision=1,valid_until=None)))
            requirement=F.ResourceControlRequirementFact(requirement_id='internal-resource',resource=ref,operation=op,kind=F.ControlKind.ORGANIZATION,
                namespace='nexloop',value='internal',minimum_rank=0,dominance=F.ControlDominance.EXACT,revision=1,digest=_digest({'requirement':'internal'}),valid_until=None)
            facts.append(('controls',[pid,rid,op.value],F.ControlFacts(**base,subject_clearances=(clearance,),resource_requirements=(requirement,),complete=True,valid_until=None,revision=1)))
            rule=F.PolicyRuleFact(binding_id='world-policy',binding_digest=_digest({'world':world}),resource=ref,operation=op,policy_set_id='service-world',
                active_version=1,version_digest=canonical.sha256,canonical_ast_utf8=canonical.utf8,canonical_ast_sha256=canonical.sha256,effect=PolicyEffect.REQUIRE,
                condition=condition,activation_head_revision=1,activation_head_digest=canonical.sha256,registry_revision=1,registry_digest=canonical.sha256,
                activation_witness=canonical.sha256,published_at=past)
            facts.append(('policies',[pid,rid,op.value],F.PolicyFacts(**base,rules=(rule,),complete=True,valid_until=None,revision=1)))
    return binding,facts


def compile_property_rules(manifest,tenant):
    from nexloop_eios.property_access import PropertyAccessRule
    roles={p['role']:p for p in manifest['principals']};facts=[]
    for item in manifest.get(RULES,[]):
        pid=roles[item['principal']]['principal_id']
        facts.append(('property_access_rule',[pid,item['type_name']],PropertyAccessRule(tenant_id=tenant,principal_id=pid,type_name=item['type_name'],
            operations=tuple(item['operations']),property_groups=tuple(item['property_groups']),include_review_published=item['include_review_published'],
            basis_schema_version=item['basis_schema_version'],active=True,valid_until=datetime.fromisoformat(item['valid_until']))))
    return facts


def compile_message_rules(manifest,tenant):
    from nexloop_eios.message_read import MessagePurposeRule
    roles={p['role']:p for p in manifest['principals']}
    return [('message_purpose_rule',[roles[item['principal']]['principal_id'],item['read_purpose']],MessagePurposeRule(tenant_id=tenant,
        principal_id=roles[item['principal']]['principal_id'],purpose=item['read_purpose'],type_name='Message',fields=tuple(item['fields']),
        active=True,valid_until=datetime.fromisoformat(item['valid_until']))) for item in manifest.get(MESSAGE_RULES,[])]


def _message_rule_plan(manifest,tenant,current):
    """Rule writes; rules of manifest principals that are no longer declared are deactivated (never deleted)."""
    from nexloop_eios.message_read import MessagePurposeRule
    writes=[];rules=compile_message_rules(manifest,tenant)
    for kind,key,fact in rules:
        stored=current.get((kind,tuple(key)))
        if stored is None or _model(kind,stored)!=fact:writes.append((kind,key,fact))
    managed={p['principal_id'] for p in manifest['principals']};listed={tuple(k) for _,k,_ in rules}
    for (kind,key),payload in current.items():
        if kind=='message_purpose_rule' and key[0] in managed and key not in listed and payload.get('active') is True:
            old=_model(kind,payload)
            if old is not None:writes.append((kind,list(key),MessagePurposeRule(**{**old.model_dump(),'active':False})))
    return writes


def compile_relay_source_rules(manifest,tenant):
    from nexloop_eios.property_access import RelaySourceReadRule
    roles={p['role']:p for p in manifest['principals']}
    return [('relay_source_read_rule',[item['source_principal_id']],RelaySourceReadRule(tenant_id=tenant,principal_id=item['source_principal_id'],
        relay_principal=roles[item['relay']]['principal_id'],active=True,valid_until=datetime.fromisoformat(item['valid_until'])))
        for item in manifest.get(RELAY_SOURCE_RULES,[])]


def _relay_source_rule_plan(manifest,tenant,current):
    """Rule writes; a rule for a relay of this manifest that is no longer listed is deactivated (never deleted)."""
    from nexloop_eios.property_access import RelaySourceReadRule
    writes=[];rules=compile_relay_source_rules(manifest,tenant)
    for kind,key,fact in rules:
        stored=current.get((kind,tuple(key)))
        if stored is None or _model(kind,stored)!=fact:writes.append((kind,key,fact))
    relays={p['principal_id'] for p in manifest['principals']};listed={tuple(k) for _,k,_ in rules}
    for (kind,key),payload in current.items():
        if kind=='relay_source_read_rule' and payload.get('relay_principal') in relays and key not in listed and payload.get('active') is True:
            old=_model(kind,payload)
            if old is not None:writes.append((kind,list(key),RelaySourceReadRule(**{**old.model_dump(),'active':False})))
    return writes


def compile_owner_restrictions(owner,tenant):
    from nexloop_eios.property_access import PropertyGroupRestriction
    decision=(owner['decision']+' — '+owner['decided_by'])[:500]
    return [('property_group_restriction',[r['type_name']],PropertyGroupRestriction(tenant_id=tenant,type_name=r['type_name'],
        restricted_groups=tuple(r['restricted_groups']),decision=decision)) for r in owner['restrictions']]


def _property_access_plan(manifest,tenant,current,owner):
    """Rule/restriction writes and findings. Restrictions come only from the owner file."""
    from nexloop_eios.property_access import PropertyAccessRule
    writes=[];findings=[]
    rules=compile_property_rules(manifest,tenant)
    restrictions=compile_owner_restrictions(owner,tenant) if owner is not None else []
    for kind,key,fact in rules+restrictions:
        stored=current.get((kind,tuple(key)))
        if stored is None or _model(kind,stored)!=fact:writes.append((kind,key,fact))
    # Rules of manifest principals no longer declared are deactivated (never deleted).
    managed={p['principal_id'] for p in manifest['principals']};listed={(k[0],k[1]) for _,k,_ in rules}
    for (kind,key),payload in current.items():
        if kind=='property_access_rule' and key[0] in managed and key not in listed and payload.get('active') is True:
            old=_model(kind,payload)
            if old is not None:writes.append((kind,list(key),PropertyAccessRule(**{**old.model_dump(),'active':False})))
    effective={tuple(k):f.restricted_groups for _,k,f in restrictions}
    for (kind,key),payload in current.items():
        if kind=='property_group_restriction' and key not in effective:
            if owner is not None:findings.append({'state':'restriction_outside_owner_file','type_name':key[0]})
            effective[key]=tuple(payload.get('restricted_groups',()))
    for _,key,fact in rules:
        restricted=effective.get((fact.type_name,))
        if restricted is None:
            findings.append({'state':'owner_restriction_missing','principal_id':fact.principal_id,'type_name':fact.type_name})
            continue
        listed_restricted=sorted(set(fact.property_groups)&set(restricted))
        if listed_restricted:
            findings.append({'state':'restricted_group_listed','principal_id':fact.principal_id,'type_name':fact.type_name,'groups':listed_restricted})
    return writes,findings


def _revision_fact(tenant):
    return ('revision',['catalog'],F.RevisionSourceFacts(tenant_id=tenant,repository_witness=WITNESS,schema_revision=1,
        schema_digest=_digest({'schema':'nexloop-authority-v1'}),event_high_water=1,revision=1))


def _model(kind,payload):
    try:return FACT_MODELS[kind].model_validate_json(json.dumps(payload))
    except Exception:return None


def _service_grant_triples(inventory):
    triples=set()
    for row in inventory['facts']:
        if row['kind']!='grants' or row['payload'].get('subject_kind') not in ('service','agent'):continue
        for grant in row['payload'].get('grants',[]):
            for op in grant.get('operations',[]):
                triples.add((row['payload']['principal_id'],grant['resource']['resource_id'],op))
    return triples


def plan(manifest,tenant,inventory,*,credential_expires_at=None,owner_restrictions=None,follow_marked=None):
    """Pure diff: facts to write (incl. revocations), credentials to create, findings."""
    if any(PRIVATE_TARGET in g['resource_id'] for g in manifest['grants']):
        # Not resolved by the caller (stage_secrets register resolves the private targets): no object grants, so earlier ones
        # are revoked; the principal's scopes stay fixed (compile_principal), so this never asks for a rotation.
        manifest,_=resolve_private_targets(manifest,[])
    human=set(inventory.get('human_identifiers',[]))
    current={(r['kind'],tuple(r['key'])):r['payload'] for r in inventory['facts']}
    # I31 (0384): a rotation leaves one credential_id with two tokens for a while; the credential is its active token that expires last.
    credentials={}
    for c in sorted(inventory['credentials'],key=lambda c:(c['status']=='active',datetime.fromisoformat(c['expires_at']))):credentials[c['credential_id']]=c
    writes=[];new_credentials=[];findings=[]
    for principal in manifest['principals']:
        if {principal['principal_id'],principal['subject_id']}&human:_reject('excluded_by_policy:human_principal')
        existing=credentials.get(principal['credential_id'])
        if existing is not None:expiry=datetime.fromisoformat(existing['expires_at'])
        elif credential_expires_at is not None:expiry=credential_expires_at
        else:expiry=None
        binding,facts=compile_principal(manifest,tenant,principal,
            credential_expires_at=expiry or datetime(2000,1,1,tzinfo=UTC),follow_marked=follow_marked)
        if existing is None:
            findings.append({'credential':principal['credential_reference'],'state':'missing'})
            new_credentials.append((principal,binding,expiry))
        else:
            stored=_binding(existing['binding'])
            if stored!=binding:findings.append({'credential':principal['credential_reference'],'state':'credential_rotation_required'})
            elif existing['status']!='active' or expiry<=datetime.now(UTC):findings.append({'credential':principal['credential_reference'],'state':'inactive_or_expired'})
            if existing['worlds']!=[manifest['world']]:findings.append({'credential':principal['credential_reference'],'state':'world_mismatch'})
        for kind,key,fact in facts:
            stored=current.get((kind,tuple(key)))
            if stored is None or _model(kind,stored)!=fact:writes.append((kind,key,fact))
        # Grants previously applied for this principal but no longer in the manifest are revoked (empty grant set).
        listed={g['resource_id'] for g in manifest['grants'] if g['principal']==principal['role']}
        for (kind,key),payload in current.items():
            if kind=='grants' and key[0]==principal['principal_id'] and key[1] not in listed and payload.get('grants'):
                writes.append(('grants',list(key),F.GrantFacts(tenant_id=tenant,repository_witness=WITNESS,subject_kind=GrantSubjectKind.SERVICE,
                    principal_id=principal['principal_id'],grants=(),valid_until=None,complete=True,next_cursor=None,revision=1)))
    # Retired principals: every grant set they still hold is revoked (emptied, never deleted).
    retired={r['principal_id'] for r in manifest.get(RETIRED,[])}
    for (kind,key),payload in current.items():
        if kind=='grants' and key[0] in retired and payload.get('grants'):
            writes.append(('grants',list(key),F.GrantFacts(tenant_id=tenant,repository_witness=WITNESS,subject_kind=GrantSubjectKind.SERVICE,
                principal_id=key[0],grants=(),valid_until=None,complete=True,next_cursor=None,revision=1)))
    property_writes,property_findings=_property_access_plan(manifest,tenant,current,owner_restrictions)
    writes+=property_writes
    writes+=_message_rule_plan(manifest,tenant,current)
    writes+=_relay_source_rule_plan(manifest,tenant,current)
    if ('revision',('catalog',)) not in current:writes.append(_revision_fact(tenant))
    unique={}
    for kind,key,fact in writes:unique[(kind,tuple(key))]=(kind,key,fact)
    writes=sorted(unique.values(),key=lambda w:(ORDER.index(w[0]),w[1]))
    expected=expected_grants(manifest);actual=_service_grant_triples(inventory)
    managed={p['principal_id'] for p in manifest['principals']}|{r['principal_id'] for r in manifest.get(RETIRED,[])}
    extra=[{'principal_id':p,'resource_id':r,'operation':o,'manifest_principal':p in managed} for p,r,o in sorted(actual-expected)]
    missing=[{'principal_id':p,'resource_id':r,'operation':o} for p,r,o in sorted(expected-actual)]
    return {'writes':writes,'new_credentials':new_credentials,'findings':findings,'extra_grants':extra,'missing_grants':missing,
        'property_access':property_findings}


def _binding(raw):
    try:return F.CredentialAuthenticationBinding.model_validate_json(json.dumps(raw))
    except Exception:return None


def inventory(database_url_file,tenant):
    try:db=configurator_connection(database_url_file)
    except Exception:raise ServiceGrantsRejected('configurator_role_required') from None
    with db,db.transaction():
        db.execute("set local statement_timeout='10000ms'")
        return db.execute('select control.nexloop_service_grant_inventory(%s)',(tenant,)).fetchone()[0]


def doctor(manifest,tenant,*,database_url_file,owner_restrictions=None):
    """Read-only comparison of current service authority with the manifest."""
    current=inventory(database_url_file,tenant)
    effective,follow=_expand(manifest,tenant,database_url_file)
    result=plan(effective,tenant,current,owner_restrictions=owner_restrictions)
    drift=[{'kind':k,'key':key} for k,key,_ in result['writes'] if k!='revision']
    report={'tenant':tenant,'manifest_digest':manifest_digest(manifest),'authority_revision':current['authority_revision'],
        'missing_grants':result['missing_grants'],'extra_grants':result['extra_grants'],'fact_drift':drift,'credentials':result['findings'],
        'follow_latest':follow,'property_access':result['property_access']}
    blocking=[f for f in result['property_access'] if f['state']!='restricted_group_listed']
    report['in_sync']=not (report['missing_grants'] or report['extra_grants'] or drift or result['findings'] or follow['refused'] or blocking)
    return report


def apply(manifest,tenant,*,database_url_file,signing_key_file,signing_key_id,service_secrets_file,credential_expires_at=None,owner_restrictions=None,
          follow_marked=None):
    """Idempotent apply through the 0050 configurator; returns an auditable change report."""
    current=inventory(database_url_file,tenant)
    effective,follow=_expand(manifest,tenant,database_url_file)
    if follow_marked is None:
        follow_marked={(g['principal'],g['resource_id']) for g in manifest['grants'] if g.get(FOLLOW) is True}
    result=plan(effective,tenant,current,credential_expires_at=credential_expires_at,owner_restrictions=owner_restrictions,follow_marked=follow_marked)
    blocking=[f for f in result['findings'] if f['state'] in ('credential_rotation_required','world_mismatch')]
    if blocking:_reject('credential_rotation_required')
    if result['new_credentials'] and any(expiry is None for _,_,expiry in result['new_credentials']):_reject('credential_expiry_required')
    report={'tenant':tenant,'manifest_digest':manifest_digest(manifest),'changed':False,
        'facts_written':[{'kind':k,'key':key} for k,key,_ in result['writes']],
        'credentials_created':[p['credential_reference'] for p,_,_ in result['new_credentials']],
        'grants_added':result['missing_grants'],
        'grants_revoked':[{'principal_id':key[0],'resource_id':key[1]} for k,key,f in result['writes'] if k=='grants' and not f.grants],
        'extra_grants_outside_manifest':[g for g in result['extra_grants'] if not g['manifest_principal']],
        'follow_latest':follow,'property_access':result['property_access'],'authority_revision':current['authority_revision']}
    if not result['writes'] and not result['new_credentials']:
        report['queue_claimants']=apply_queue_claimants(manifest,tenant,database_url_file=database_url_file)
        report['changed']=bool(report['queue_claimants'])
        return report
    secrets={}
    if result['new_credentials']:
        try:loaded=strict_json(read_private_text(service_secrets_file,maximum=1048576))
        except Exception:raise ServiceGrantsRejected('service_secrets_unreadable') from None
        for principal,_,_ in result['new_credentials']:
            secret=loaded.get(principal['credential_reference']) if type(loaded) is dict else None
            if type(secret) is not str:_reject('service_secret_missing')
            secrets[principal['credential_reference']]=secret
    body={'schema_version':'1.0','tenant_id':tenant,'expected_revision':current['authority_revision'],
        'tenant_status':current['tenant_status'] or 'active','object_types':[],'actions':[],'functions':[],
        'authority_facts':[{'kind':k,'key':list(key),'payload':f.model_dump(mode='json')} for k,key,f in result['writes']],
        'service_credentials':[{'reference':p['credential_reference'],'binding':b.model_dump(mode='json'),'worlds':[manifest['world']],
            'expires_at':expiry.isoformat(),'status':'active'} for p,b,expiry in result['new_credentials']],
        'browser_applications':[],'browser_business_applications':[],'browser_rate_policies':[],'identity_allowances':[]}
    # Stable manifest id: replaying the same change against the same revision is a no-op in 0050.
    body['manifest_id']=str(uuid.uuid5(NAMESPACE,tenant+':'+report['manifest_digest']+':'+str(current['authority_revision'])+':'+canonical_payload(body)))
    try:configured=apply_manifest_with_secrets(body,database_url_file=database_url_file,signing_key_file=signing_key_file,
            signing_key_id=signing_key_id,service_secrets=secrets)
    except ConfigurationRejected:raise ServiceGrantsRejected('configuration_rejected') from None
    report.update(changed=True,authority_revision=configured['authority_revision'],configuration_digest=configured['manifest_digest'])
    report['queue_claimants']=apply_queue_claimants(manifest,tenant,database_url_file=database_url_file)
    return report


def _credential_call(function,tenant,request,*,database_url_file,signing_key_file,signing_key_id,new_digest=None,fact=None):
    """One call of a 0384 credential function as the configurator with the signing key; the result is counts and ids only."""
    key=bytes.fromhex(read_private_text(signing_key_file,maximum=128))
    if len(key)!=32:_reject('signing_key_invalid')
    try:db=configurator_connection(database_url_file)
    except Exception:raise ServiceGrantsRejected('configurator_role_required') from None
    try:
        with db,db.transaction():
            db.execute("set local statement_timeout='10000ms'; set local lock_timeout='3000ms'")
            if function=='rotate':
                entry='nexloop_rotate_service_credential_scopes' if 'requested_scopes' in request else 'nexloop_rotate_service_credential'
                return db.execute(f'select control.{entry}(%s,%s::jsonb,%s,%s::jsonb,%s,%s)',
                                  (tenant,json.dumps(request),new_digest,json.dumps(fact),signing_key_id,key)).fetchone()[0]
            entry='nexloop_revoke_superseded_service_credential' if 'keep_digest' in request else 'nexloop_revoke_service_credential'
            return db.execute(f'select control.{entry}(%s,%s::jsonb,%s,%s)',(tenant,json.dumps(request),signing_key_id,key)).fetchone()[0]
    except psycopg.Error as e:
        raise ServiceGrantsRejected(f'credential_{function}_refused:{e.sqlstate}') from None


def rotate_credential(tenant,*,credential_id,current_secret,new_secret,expires_at,request_id,database_url_file,signing_key_file,signing_key_id,
                      requested_scopes=None):
    """I31: add new_secret as a second active token of credential_id (current_secret must be its only active one); only digests leave.
    S79 (0391): with requested_scopes the new token's binding and the authentication fact take those scopes (nothing else changes);
    the previous token's decisions are stale from then on, until it is revoked."""
    request={'request_id':str(request_id),'credential_id':credential_id,'current_digest':hashlib.sha256(current_secret.encode()).hexdigest(),
             'expires_at':expires_at.isoformat()}
    changes={'expires_at':expires_at.isoformat(),'snapshot_digest':None}
    if requested_scopes is not None:
        request['requested_scopes']=changes['requested_scopes']=sorted(requested_scopes)
    # The authentication fact with the new expiry (and scopes), sealed by the EIOS model (snapshot_digest); SQL accepts no other change to it.
    stored=next((f['payload'] for f in inventory(database_url_file,tenant)['facts'] if f['kind']=='authentication' and f['key']==[credential_id]),None)
    if stored is None:_reject('credential_unknown')
    fact=F.CredentialAuthenticationFacts.model_validate_json(json.dumps({**stored,**changes})).model_dump(mode='json')
    return _credential_call('rotate',tenant,request,database_url_file=database_url_file,signing_key_file=signing_key_file,
                            signing_key_id=signing_key_id,new_digest=hashlib.sha256(new_secret.encode()).hexdigest(),fact=fact)


def revoke_superseded_credential(tenant,*,credential_id,keep_secret,expires_at,request_id,database_url_file,signing_key_file,signing_key_id):
    """S79 (0391): revoke the active token of credential_id that expires exactly at expires_at, keeping keep_secret's token (it must be
    another active token of the credential that expires later); for a rotation whose files are already gone."""
    request={'request_id':str(request_id),'credential_id':credential_id,'keep_digest':hashlib.sha256(keep_secret.encode()).hexdigest(),
             'expires_at':expires_at.isoformat()}
    return _credential_call('revoke',tenant,request,database_url_file=database_url_file,signing_key_file=signing_key_file,signing_key_id=signing_key_id)


def revoke_credential(tenant,*,credential_id,request_id,database_url_file,signing_key_file,signing_key_id,secret=None,retired=False):
    """I31: revoke one token (another active token of the credential must expire later) or, retired, every token of a principal without grants."""
    if (secret is None)==(not retired):_reject('revoke_needs_secret_or_retired')
    request={'request_id':str(request_id),'credential_id':credential_id}
    request.update({'retired':True} if retired else {'token_digest':hashlib.sha256(secret.encode()).hexdigest()})
    return _credential_call('revoke',tenant,request,database_url_file=database_url_file,signing_key_file=signing_key_file,signing_key_id=signing_key_id)


def main(argv=None):
    p=argparse.ArgumentParser(description='Apply/inspect NexLoop service-principal grants through trusted configuration (ADR-020 §3)')
    p.add_argument('--manifest',type=Path,required=True);p.add_argument('--tenant')
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check',action='store_true');mode.add_argument('--doctor',action='store_true');mode.add_argument('--apply',action='store_true')
    p.add_argument('--database-url-file',type=Path);p.add_argument('--signing-key-file',type=Path);p.add_argument('--signing-key-id')
    p.add_argument('--service-secrets-file',type=Path);p.add_argument('--credential-expires-at')
    p.add_argument('--owner-restrictions',type=Path,help='owner property-group restriction file (nexloop-owner-property-restrictions/1)')
    a=p.parse_args(argv)
    try:
        manifest=load(a.manifest)
        owner=load_owner_restrictions(a.owner_restrictions) if a.owner_restrictions else None
        if a.check:
            print(canonical_payload({'checked':True,'manifest_digest':manifest_digest(manifest),'principals':len(manifest['principals']),'grants':len(manifest['grants']),
                'follow_latest_version':sorted(g['principal']+':'+g['resource_id'] for g in manifest['grants'] if g.get(FOLLOW))}));return 0
        if a.tenant is None or a.database_url_file is None:_reject('arguments')
        if a.doctor:
            report=doctor(manifest,a.tenant,database_url_file=a.database_url_file,owner_restrictions=owner);print(canonical_payload(report));return 0 if report['in_sync'] else 1
        if any(v is None for v in (a.signing_key_file,a.signing_key_id,a.service_secrets_file)):_reject('arguments')
        expiry=None
        if a.credential_expires_at:
            expiry=datetime.fromisoformat(a.credential_expires_at)
            if expiry.tzinfo is None:_reject('credential_expiry_required')
        print(canonical_payload(apply(manifest,a.tenant,database_url_file=a.database_url_file,signing_key_file=a.signing_key_file,
            signing_key_id=a.signing_key_id,service_secrets_file=a.service_secrets_file,credential_expires_at=expiry,owner_restrictions=owner)));return 0
    except ServiceGrantsRejected as error:
        print('service_grants_rejected:'+error.reason,file=sys.stderr);return 2
    except Exception:
        print('service_grants_unavailable',file=sys.stderr);return 3


if __name__=='__main__':raise SystemExit(main())
