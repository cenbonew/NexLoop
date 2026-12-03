"""NX-028 slice 1 (D1/D2): workbench roles → Human Action grants, through trusted configuration only.

Public: deploy/authorization/workbench-roles.v<N>.json (role → Action resources). Private (never committed): the member
file {schema_version: nexloop-workbench-members/1, tenant_id, application_id, caller_application_id, members:[{principal_id,
subject_id, role}]}. Members are existing browser Humans the identity operator created; nothing here creates a Human.

Order (0140 enforces it): apply the members first (control.nexloop_configure_workbench, technical configurator), then the
compiled grant facts through the 0050 trusted-configuration manifest (``compile_members`` → ``authority_facts``). To shrink
a role or remove a member, revoke the grants first (empty grant sets), then apply the smaller member list.

Removing a member from the command line (G-WB-REVOKE): `--apply --revoke-member PRINCIPAL_ID` (repeatable) with a members file that no
longer lists it runs exactly that order (apply_revocations): the empty grant sets first, then the smaller member list.
"""
import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

from eios.authz import facts as F
from eios.authz.applications import ApplicationMode, OperationRestriction, ResourceRestriction
from eios.authz.grants import GrantSubjectKind
from eios.authz.operations import Operation
from eios.authz.policy.canonical import canonicalize_policy_expression
from eios.authz.policy.models import ActionParameterRef, Eq, LiteralValue
from eios.authz.policy.registry import PolicyEffect
from eios.authz.resources import ResourceReference, ResourceType
from eios.identity.models import SubjectKind

from nexloop_eios.authorization import WITNESS
from nexloop_eios.postgres_artifacts import canonical_payload

ROLES_SCHEMA = 'nexloop-workbench-roles/1'
MEMBERS_SCHEMA = 'nexloop-workbench-members/1'
ROLE_NAMES = ('operator', 'owner', 'reviewer')
_ACTION = re.compile(r'eios:action:[A-Za-z][A-Za-z0-9._-]{0,159}:[1-9][0-9]{0,5}')
_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._:-]{0,159}')
_TYPE = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,63}')


class WorkbenchRolesRejected(ValueError):
    pass


# ADR-047 §2.1 (owner 2026-12-01, D1 (b)): the workbench Actions whose role grants may follow a later version, one by one, with the same
# re-binding rule as service-grants (service_grants._rebinding_reason: a governed human publication with an unchanged permission digest,
# everything but object type versions equal) and the NX-068 N2 discipline (a closed list; deploy/authorization/workbench-roles declares
# exactly this set, tests assert both equal). Each is bound to Consumer only (system_catalog.ACTIONS), and a successor may move only
# Consumer's version (successor_scope_other_type otherwise). Widening the list is a manifest and code change, reviewed like any grant.
WORKBENCH_FOLLOWABLE = frozenset({'eios:action:Budget.set:1', 'eios:action:Contact.release:1', 'eios:action:Control.set:1',
                                  'eios:action:Goal.propose:1', 'eios:action:Goal.publish:1', 'eios:action:Metric.approve:1'})
FOLLOW = 'follow_latest_version'
FOLLOW_TYPE = 'Consumer'


def validate_roles(value):
    if (type(value) is not dict or value.get('schema_version') != ROLES_SCHEMA or type(value.get('manifest_version')) is not int
            or value['manifest_version'] < 1 or type(value.get('roles')) is not dict or tuple(sorted(value['roles'])) != ROLE_NAMES):
        raise WorkbenchRolesRejected('roles manifest')
    # NX-043 X1: the owner role passed 64 Actions (65 with the experiments scope); the bound is a sanity cap, not a grant-fact limit.
    for role, actions in value['roles'].items():
        if (type(actions) is not list or not 1 <= len(actions) <= 128 or len(set(actions)) != len(actions)
                or any(type(a) is not str or not _ACTION.fullmatch(a) for a in actions)):
            raise WorkbenchRolesRejected('role ' + role)
    # D2 / ADR-023 §2.4: owner-only Actions never appear in another role.
    owner_only = {'eios:action:Contact.release:1', 'eios:action:Commitment.cancel:1', 'eios:action:Commitment.mark_communication:1',
                  'eios:action:Goal.publish:1', 'eios:action:Metric.approve:1', 'eios:action:Budget.set:1', 'eios:action:Control.set:1',
                  'eios:action:nexloop.budget.loosen:1',  # NX-056 budget approval: loosening a budget, with another owner's approval
                  'eios:action:nexloop.alert.silence:1',  # NX-030: alert silencing is the owner's
                  'eios:action:nexloop.restore.open_scope:1',  # NX-035: opening a restored database is the owner's
                  'eios:action:nexloop.incentive.issue:1',  # AT-043: it spends the tenant incentive budget
                  'eios:action:nexloop.real_dispatch.set:1',  # 0153: opening real dispatch is the owner's
                  'eios:action:nexloop.contact_key.revoke:1',  # NX-053: re-allowing contact with an erased identity is the owner's
                  'eios:action:nexloop.effect.confirm_not_delivered:1',  # 0210: closing an unknown effect as not delivered is the owner's
                  'eios:action:nexloop.consumer.set_persona:1',  # 0220: who counts as a test persona is the owner's (ADR-034)
                  'eios:action:nexloop.consumer.erase_synthetic:1',  # 0220: erasing a synthetic Consumer is the owner's
                  'eios:action:nexloop.operator_persona.publish:1',  # 0227: how the operator speaks is the owner's
                  'eios:action:nexloop.operator_persona.assign:1',
                  'eios:action:nexloop.operator_persona.rules_publish:1',
                  'eios:action:nexloop.ai_disclosure.set:1',  # 0227: AI disclosure is the tenant owner's choice
                  'eios:action:nexloop.contact_preference.dismiss:1',  # 0228: declining a consumer's own preference is the owner's
                  'eios:action:nexloop.outreach_controls.set:1',  # 0232: when and how often the tenant reaches out is the owner's
                  'eios:action:nexloop.outreach_purposes.set:1',  # outreach slice 3: which purposes the tenant may use is the owner's
                  'eios:action:nexloop.object_set.publish:1',  # ADR-036: which object ranges the tenant defines is the owner's
                  'eios:action:nexloop.semantic_release.publish:1',  # NX-039 D39-8: what every Run sees as semantics is the owner's
                  'eios:action:nexloop.semantic_release.rollback:1',  # NX-039 D39-8: and so is going back
                  'eios:action:nexloop.semantic_release.stop:1',  # NX-039 V6: and so is stopping evolution
                  'eios:action:nexloop.sim_world.create:1',  # NX-041 D10: which simulation worlds exist is the owner's
                  'eios:action:nexloop.sim_world.delete:1',  # NX-041 D2: and so is deleting one as a whole
                  'eios:action:nexloop.sim_world.generate:1',  # NX-041 D8: and filling one with generated data
                  'eios:action:nexloop.sim_world.publish_catalog:1',  # NX-041 D10: and publishing its Action catalog
                  'eios:action:nexloop.sim_clock.control:1',  # NX-041 D5: and so is moving a simulation world's clock
                  'eios:action:nexloop.consumer_twin.publish:1',  # NX-042 D7: publishing a consumer twin version is the owner's
                  'eios:action:nexloop.consumer_twin.retire:1',  # NX-042 D7: and so is retiring one
                  'eios:action:nexloop.consumer_twin.erase_text:1',  # NX-042 D5: and erasing a version's texts
                  'eios:action:nexloop.consumer_twin.calibrate:1',  # NX-042 T5 (D7): and calibrating one
                  'eios:action:nexloop.strategy.publish:1',  # NX-043 D3: a strategy version is the owner's
                  'eios:action:nexloop.strategy.retire:1',  # NX-043 D3: and so is retiring one
                  'eios:action:nexloop.experiment.register:1',  # NX-043 D3: preregistering an experiment is the owner's
                  'eios:action:nexloop.experiment.start:1',  # NX-043 D3: and so is starting one
                  'eios:action:nexloop.experiment.stop:1',  # NX-043 D3: and stopping one
                  'eios:action:nexloop.shadow_copy.set:1',  # NX-043 D7: and the shadow copy switch
                  'eios:action:nexloop.experiment.report:1',  # NX-043: and reading the frozen reports
                  'eios:action:nexloop.workbench_member.issue_reset:1',  # NX-058: a member's reset code is the owner's to issue
                  'eios:action:nexloop.workbench_member.invite:1',  # NX-058: and so is inviting a member
                  'eios:action:nexloop.workbench_member.revoke_invitation:1',  # NX-058: and revoking an unused invitation
                  'eios:action:nexloop.workbench_member.change_role:1',  # NX-058 slice C: and every member change
                  'eios:action:nexloop.workbench_member.suspend:1',
                  'eios:action:nexloop.workbench_member.resume:1',
                  'eios:action:nexloop.workbench_member.revoke:1',
                  'eios:action:nexloop.workbench_member.link_external:1',  # NX-058 slice F: and a member's single sign-on link
                  'eios:action:nexloop.workbench_member.unlink_external:1',
                  'eios:action:nexloop.workbench_member.set_sso_group_mapping:1',  # NX-067: and how IdP groups narrow roles
                  'eios:action:nexloop.object_view.publish:1',  # capability gap P2: how an object's detail is laid out is the owner's
                  'eios:action:nexloop.outreach.send:1',  # outreach slice 4: a proactive message reaches a customer
                  'eios:action:nexloop.marketing_consent.record:1',  # outreach slice 7: whether a customer receives marketing is the owner's record
                  'eios:action:nexloop.context.strategy.publish:1',  # how Context is assembled is the owner's
                  'eios:action:nexloop.remediation.resolve:1',  # NX-057 R1: resolving a remediation is the owner's
                  'eios:action:nexloop.remediation.switch:1',  # NX-057 R1: and so is pausing or resuming remediation
                  'eios:action:nexloop.remediation.rule_release:1',  # NX-057 R2: and releasing a held rule
                  'eios:action:nexloop.claim_extraction.dead_letter_resolve:1',  # extraction dead letters: requeue or dismiss is the owner's
                  'eios:action:nexloop.world_glossary.set:1',  # world-model glossary: the Chinese glosses are the owner's
                  'eios:action:nexloop.relay.backlog_settle:1',  # S42: settling messages no relay will serve is the owner's
                  'eios:action:nexloop.action_claim.settle:1',  # stale action claims: ending one is the owner's
                  'eios:action:nexloop.machine_client.register:1',  # NX-062 M2b: machine access is the owner's (Q-4)
                  'eios:action:nexloop.machine_client.deactivate:1',  # NX-062 M2b: machine access is the owner's (Q-4)
                  'eios:action:nexloop.machine_client.activate:1',  # NX-062 M2b: machine access is the owner's (Q-4)
                  'eios:action:nexloop.action_definition.retire:1',  # NX-066: owner only
                  'eios:action:nexloop.action_definition.reactivate:1',  # NX-066: owner only
                  'eios:action:nexloop.machine_key.issue:1',  # NX-062 M2b: machine access is the owner's (Q-4)
                  'eios:action:nexloop.machine_key.rotate:1',  # NX-062 M2b: machine access is the owner's (Q-4)
                  'eios:action:nexloop.machine_key.revoke:1',  # NX-062 M2b: machine access is the owner's (Q-4)
                  'eios:action:nexloop.machine_client.grant:1',  # NX-062 M4a: machine grants are the owner's (ADR-041 A1)
                  'eios:action:nexloop.machine_client.revoke_grant:1',
                  'eios:action:nexloop.knowledge.read:1'}  # NX-028 D2 revision (2026-10-18): the owner reads the knowledge workbench
    if owner_only & (set(value['roles']['operator']) | set(value['roles']['reviewer'])):
        raise WorkbenchRolesRejected('owner-only Action in another role')
    # I35 (v52): per role, the object types it reads, listed one by one (sorted, unique; no wildcard). Absent before v52: none.
    if 'read_types' in value:
        listed = value['read_types']
        if type(listed) is not dict or tuple(sorted(listed)) != ROLE_NAMES or any(
                type(names) is not list or len(names) > 64 or names != sorted(set(names))
                or any(type(n) is not str or not _TYPE.fullmatch(n) for n in names) for names in listed.values()):
            raise WorkbenchRolesRejected('read_types')
    # ADR-047 §2.1 (D1 (b)): the Actions whose grants follow a later version, declared one by one; each one in WORKBENCH_FOLLOWABLE and in
    # at least one role. Absent: nothing follows.
    if FOLLOW in value:
        declared = value[FOLLOW]
        if (type(declared) is not list or declared != sorted(set(declared)) or any(type(a) is not str or a not in WORKBENCH_FOLLOWABLE for a in declared)
                or any(not any(a in actions for actions in value['roles'].values()) for a in declared)):
            raise WorkbenchRolesRejected(FOLLOW)
    return value


def read_types_payload(roles):
    """The argument of control.nexloop_configure_workbench_read_types (I35): the roles version and each role's listed types."""
    listed = roles.get('read_types') or {}
    return {'manifest_version': roles['manifest_version'], 'read_types': {role: list(listed.get(role, [])) for role in ROLE_NAMES}}


def validate_members(value, roles):
    if (type(value) is not dict or set(value) != {'schema_version', 'tenant_id', 'application_id', 'caller_application_id', 'members'}
            or value['schema_version'] != MEMBERS_SCHEMA or type(value['members']) is not list or len(value['members']) > 1000
            or any(type(value[k]) is not str or not _NAME.fullmatch(value[k]) for k in ('tenant_id', 'application_id'))
            or type(value['caller_application_id']) is not str or not value['caller_application_id'].startswith('eios:application:')):
        raise WorkbenchRolesRejected('members file')
    seen = set()
    for m in value['members']:
        if (type(m) is not dict or set(m) != {'principal_id', 'subject_id', 'role'} or m['role'] not in roles['roles']
                or any(type(m[k]) is not str or not _NAME.fullmatch(m[k]) for k in ('principal_id', 'subject_id')) or m['principal_id'] in seen):
            raise WorkbenchRolesRejected('member')
        seen.add(m['principal_id'])
    return value


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _digest(value):
    return F.canonical_authority_digest(value)


def application_facts(roles, tenant, caller_application_id, *, valid_from):
    """The workbench caller application: restricted to every Action some role carries (execute only)."""
    actions = sorted({a for items in roles['roles'].values() for a in items})
    version_digest = _digest({'schema': ROLES_SCHEMA, 'application': caller_application_id, 'version': str(roles['manifest_version']), 'actions': actions})
    return ('application', [caller_application_id, '1'], F.ApplicationFacts(tenant_id=tenant, repository_witness=WITNESS,
        application_id=caller_application_id, application_revision=1, version='1', version_revision=roles['manifest_version'],
        version_digest=version_digest, record_digest=version_digest, application_status='active', version_status='published', eligible=True,
        mode=ApplicationMode.RESTRICTED, break_glass=False,
        resources=tuple(ResourceRestriction(tenant_id=tenant, resource_type='action', resource_id=a) for a in actions),
        operations=(OperationRestriction(operation=Operation.EXECUTE),), published_at=valid_from, revoked_at=None, expires_at=None))


def compile_member(roles, tenant, member, *, valid_from, world='real'):
    """Deterministic Human authority facts for one member's role (no subject/membership/authentication: the browser
    directory owns those; configuration may only grant an existing Human, 0050)."""
    role = member['role']
    return human_facts(tenant, member['principal_id'], member['subject_id'], 'nexloop-workbench-role:' + role, roles['manifest_version'],
                       [(rid, ResourceType.ACTION) for rid in sorted(roles['roles'][role])], grant_prefix=role, binding_id='workbench-route',
                       clearance_id='workbench-clearance', policy_set_id='workbench-world', valid_from=valid_from, world=world)


def human_facts(tenant, pid, subject, role_id, role_version, resources, *, grant_prefix, binding_id, clearance_id, policy_set_id, valid_from,
                world='real', catalog_scopes=frozenset({'action.execute'})):
    """The authority facts that let one existing browser Human execute `resources` [(resource id, ResourceType.ACTION or
    FUNCTION)] in `world`: actor, subject authority (one role), and per resource the graph node, grant, scope, controls and world
    policy. Shared by the workbench roles and the webchat consumer role (webchat_consumers)."""
    base = dict(tenant_id=tenant, repository_witness=WITNESS)
    role_digest = _digest({'role': role_id, 'version': role_version})
    facts = [
        ('actor', [pid], F.ActorFacts(**base, actor_id=subject, actor_principal_id=pid, kind=SubjectKind.HUMAN, status='active', revision=1)),
        ('subject_authority', [pid], F.SubjectAuthorityFacts(**base, subject_kind=GrantSubjectKind.HUMAN, principal_id=pid, groups=(),
            roles=(F.RevisionedAuthority(authority_id=role_id, revision=1, digest=role_digest),), attribute_revisions=(), clearances=(), revision=1, valid_until=None)),
    ]
    clearance = F.SubjectClearanceFact(clearance_id=clearance_id, subject_kind=GrantSubjectKind.HUMAN, principal_id=pid,
        kind=F.ControlKind.ORGANIZATION, namespace='nexloop', value='internal', rank=0, dominates=frozenset(), revision=1,
        digest=_digest({'clearance': 'internal'}), valid_until=None)
    condition = Eq(op='eq', node_id='world-boundary', left=ActionParameterRef(kind='action_parameter', parameter_name='world'),
        right=LiteralValue(kind='literal', value=world))
    canonical = canonicalize_policy_expression(condition)
    scopes = frozenset(catalog_scopes)
    for rid, kind in resources:
        ref = ResourceReference(tenant_id=tenant, resource_id=rid, resource_type=kind, security_revision=1)
        op = Operation.EXECUTE
        scope = f'{kind.value}.{op.value}'
        facts.append(('resource_graph', [rid], F.ResourceGraphFacts(**base, root=F.ResourceNodeFact(resource=ref, parent=None, active=True), ancestors=(),
            dependencies=(), registry_revision=1, registry_digest=_digest(ref), closure_complete=True, next_cursor=None)))
        grant = F.EffectiveGrantFact(grant_id=f'{grant_prefix}:{rid}', subject_kind=GrantSubjectKind.HUMAN, subject_id=pid, role_id=role_id, role_revision=1,
            role_digest=role_digest, resource=ref, operations=frozenset({op}), inherited=False, valid_from=valid_from, valid_until=None, revision=1,
            digest=_digest({'grant': rid, 'principal': pid, 'operations': ['execute']}))
        facts.append(('grants', [pid, rid], F.GrantFacts(**base, subject_kind=GrantSubjectKind.HUMAN, principal_id=pid, grants=(grant,), valid_until=None,
            complete=True, next_cursor=None, revision=1)))
        facts.append(('scope', [pid, rid, op.value], F.ScopeAuthorityFacts(**base, principal_id=pid, binding_id=binding_id, catalog_id='nexloop-scopes',
            catalog_version='1', catalog_revision=1, catalog_digest=_digest({'scope': scope}), catalog_scopes=scopes,
            required_scopes=frozenset({scope}), authorities=(F.ScopeAuthority(scope=scope, resource_type=kind, operation=op, resource_id=rid),),
            risk=F.AuthorizationRisk.SENSITIVE, authorized_scopes=scopes, revision=1, valid_until=None)))
        requirement = F.ResourceControlRequirementFact(requirement_id='internal-resource', resource=ref, operation=op, kind=F.ControlKind.ORGANIZATION,
            namespace='nexloop', value='internal', minimum_rank=0, dominance=F.ControlDominance.EXACT, revision=1, digest=_digest({'requirement': 'internal'}), valid_until=None)
        facts.append(('controls', [pid, rid, op.value], F.ControlFacts(**base, subject_clearances=(clearance,), resource_requirements=(requirement,), complete=True,
            valid_until=None, revision=1)))
        rule = F.PolicyRuleFact(binding_id='world-policy', binding_digest=_digest({'world': world}), resource=ref, operation=op, policy_set_id=policy_set_id,
            active_version=1, version_digest=canonical.sha256, canonical_ast_utf8=canonical.utf8, canonical_ast_sha256=canonical.sha256, effect=PolicyEffect.REQUIRE,
            condition=condition, activation_head_revision=1, activation_head_digest=canonical.sha256, registry_revision=1, registry_digest=canonical.sha256,
            activation_witness=canonical.sha256, published_at=valid_from)
        facts.append(('policies', [pid, rid, op.value], F.PolicyFacts(**base, rules=(rule,), complete=True, valid_until=None, revision=1)))
    return facts


def revoke_member(roles, tenant, principal_id, actions=None):
    """Empty grant sets for a member's workbench Actions (revocation is a write, never a delete)."""
    actions = sorted(actions if actions is not None else {a for items in roles['roles'].values() for a in items})
    return [('grants', [principal_id, rid], F.GrantFacts(tenant_id=tenant, repository_witness=WITNESS, subject_kind=GrantSubjectKind.HUMAN,
        principal_id=principal_id, grants=(), valid_until=None, complete=True, next_cursor=None, revision=1)) for rid in actions]


def compile_members(roles, members, *, valid_from=None):
    """Authority facts for the trusted-configuration manifest (the 0050 ``authority_facts`` list)."""
    validate_roles(roles)
    validate_members(members, roles)
    valid_from = valid_from or datetime(2026, 10, 10, tzinfo=UTC)
    tenant = members['tenant_id']
    out = {}
    for kind, key, fact in [application_facts(roles, tenant, members['caller_application_id'], valid_from=valid_from),
                            *[f for m in members['members'] for f in compile_member(roles, tenant, m, valid_from=valid_from)]]:
        out[(kind, tuple(key))] = {'kind': kind, 'key': key, 'payload': fact.model_dump(mode='json')}
    return [out[k] for k in sorted(out)]


def configuration_payloads(roles, members):
    """The two arguments of control.nexloop_configure_workbench (subject ids stay out of the stored member map)."""
    validate_roles(roles)
    validate_members(members, roles)
    return roles, {'schema_version': MEMBERS_SCHEMA, 'tenant_id': members['tenant_id'], 'application_id': members['application_id'],
                   'members': [{'principal_id': m['principal_id'], 'role': m['role']} for m in members['members']]}


def resolve_follow(roles, lineage):
    """Pure (ADR-047 §2.1): (derived, refused) for the declared Actions. derived: [(role, successor resource)] for every successor :N of a
    declared :k in a role holding :k, walking :k+1, :k+2, ... while each step is a pure re-binding that moves only Consumer's version;
    refused: [{base, successor, reason}] at the first step that is not. lineage: control.nexloop_service_grant_action_lineage rows."""
    from nexloop_eios import service_grants as SG
    versions = {(row['stable_name'], row['version']): row for row in lineage if row['world'] == 'real'}
    derived, refused = [], []
    for base in roles.get(FOLLOW, []):
        name, version = SG._ACTION.fullmatch(base).groups()
        version = int(version)
        pred = versions.get((name, version))
        if pred is None:
            continue  # not published in this tenant yet: nothing to follow
        successors = []
        while (name, version + 1) in versions:
            succ = versions[(name, version + 1)]
            # An ADR-047 retirement removes the grant, while its immutable definition still proves the link.
            retired = succ.get('retired') is True and not succ['active']
            reason = SG._rebinding_reason(pred, {**succ, 'active': True} if retired else succ) or (
                'successor_scope_other_type' if any(d['type'] != FOLLOW_TYPE for d in SG.scope_diff(pred, succ)) else None)
            if reason:
                refused.append({'base': base, 'successor': succ['resource_id'], 'reason': reason})
                break
            if not retired:
                successors.append(succ['resource_id'])
            pred, version = succ, version + 1
        for role in sorted(roles['roles']):
            if base in roles['roles'][role]:
                derived += [(role, rid) for rid in successors if rid not in roles['roles'][role]]
    return derived, refused


def follow_version(version, derived):
    """ADR-047 §2.1 (L6 W1): the effective roles version of followed roles, in the one thousand-wide slot of the roles manifest version N
    (roles_version is at most 1000000, 0116/0387): N x 1000 + 100 + 10 x k + s, where s is the stage owner grants' manifest version
    (ADR-045 merged roles arrive as N x 1000 + s, s 1..9) and k the number of derived (role, successor) pairs (0..89). Every offset is
    below 1000, so a higher N is always higher; plain (N) and stage-only (N x 1000 + s) roles are always lower, so dropping the follow
    declaration or the stage manifest, or a successor (k down - a deactivation, ADR-047 §2.3), is a version going back and refused (0287),
    never a silent withdrawal. Outside those bounds: refused, nothing written."""
    base, stage = (version // 1000, version % 1000) if version >= 1000 else (version, 0)
    if not 0 <= stage <= 9:
        raise WorkbenchRolesRejected('follow_latest_version: stage manifest version above 9')
    if not 0 <= derived <= 89:
        raise WorkbenchRolesRejected('follow_latest_version: more than 89 derived grants')
    effective = base * 1000 + 100 + 10 * derived + stage
    if effective > 1000000:
        raise WorkbenchRolesRejected('follow_latest_version: roles version above 1000000')
    return effective


def stage_of(version):
    """The stage manifest version s inside a roles version: 0 for plain N, s for stage-only N x 1000 + s, the last digit for followed
    N x 1000 + 100 + 10k + s (follow_version)."""
    if version < 1000:
        return 0
    offset = version % 1000
    return offset % 10 if offset >= 100 else offset


def assert_stage_not_lowered(previous, version):
    """L6 W4: k sits above s in follow_version, so a lower stage manifest with more followed successors (k 1, s 9 = 119 -> k 2, s 1 = 121)
    would still rise and withdraw stage grants silently. Within one roles manifest version N, the stage manifest version may never go
    down; a higher N starts afresh (the stage grants are then re-declared by its own stage merge)."""
    if previous and previous // 1000 == version // 1000 and version >= 1000 and stage_of(version) < stage_of(previous):
        raise WorkbenchRolesRejected(f'stage_manifest_lowered: roles version {previous} -> {version} lowers the stage manifest version '
                                     f'{stage_of(previous)} -> {stage_of(version)}; raise manifest_version to withdraw stage grants')


def with_follow(roles, lineage):
    """ADR-047 §2.1: the roles with each declared Action's followed successors added to every role that holds it. A refused successor
    refuses the whole run (follow_latest_refused), before anything is written. The role templates are published per roles version with
    their sha256 (0335), so roles that follow get a version of their own (follow_version). Without a declaration the roles are unchanged.
    Revocation covers every version: revoke_member empties the grant set of every Action of the effective roles."""
    retired = {row['resource_id'] for row in lineage if row['world'] == 'real' and row.get('retired') and not row['active']}
    if not roles.get(FOLLOW) and not retired:
        return roles
    derived, refused = resolve_follow(roles, lineage)
    if refused:
        raise WorkbenchRolesRejected('follow_latest_refused: ' + ', '.join(f"{r['successor']} ({r['reason']})" for r in refused))
    version = follow_version(roles['manifest_version'], len(derived)) if roles.get(FOLLOW) else roles['manifest_version']
    out = {role: [rid for rid in actions if rid not in retired] for role, actions in roles['roles'].items()}
    for role, rid in derived:
        out[role].append(rid)
    effective = {**roles, 'manifest_version': version, 'roles': out}
    if retired and FOLLOW in roles:
        effective[FOLLOW] = [rid for rid in roles[FOLLOW] if rid not in retired]
    return validate_roles(effective)


def follow_preview(roles, lineage):
    """Read-only (ADR-047 §2.1, L6 W3): what with_follow would do, refusals reported instead of raised. {manifest_version (as given),
    effective_manifest_version (null when refused), added {role: [:N...]}, refused [{base, successor, reason}]}. Nothing is written."""
    derived, refused = resolve_follow(roles, lineage) if roles.get(FOLLOW) else ([], [])
    added = {role: [rid for r, rid in derived if r == role] for role in sorted(roles['roles'])}
    effective = None
    if roles.get(FOLLOW) and not refused:
        try:
            effective = follow_version(roles['manifest_version'], len(derived))
        except WorkbenchRolesRejected as error:
            refused = [{'base': None, 'successor': None, 'reason': str(error)}]
    elif not roles.get(FOLLOW):
        effective = roles['manifest_version']
    return {'manifest_version': roles['manifest_version'], 'effective_manifest_version': effective, 'added': added, 'refused': refused}


def action_lineage(database_url_file, tenant):
    from nexloop_eios.trusted_configuration import configurator_connection

    try:
        db = configurator_connection(database_url_file)
    except Exception:
        raise WorkbenchRolesRejected('configurator_role_required') from None
    with db, db.transaction():
        return db.execute('select control.nexloop_workbench_action_lineage(%s)', (tenant,)).fetchone()[0]


def followed(roles, database_url_file, tenant):
    return with_follow(roles, action_lineage(database_url_file, tenant))


# NX-058 (design v7 §1c, ADR-020 §3 amendment): the placeholders of a role template; the governed SQL replaces them with one member.
TEMPLATE_PRINCIPAL = 'nexloop-template-principal'
TEMPLATE_SUBJECT = 'nexloop-template-subject'


def role_templates(roles, tenant, *, valid_from=None):
    """Per workbench role, the Human authority facts compile_member writes and the revoke form revoke_member writes, for the template
    placeholders (control.nexloop_publish_workbench_role_templates). What a role grants is written here only, by the configurator."""
    validate_roles(roles)
    valid_from = valid_from or datetime(2026, 10, 10, tzinfo=UTC)
    def rows(facts):
        return [{'kind': kind, 'key': list(key), 'payload': fact.model_dump(mode='json')} for kind, key, fact in facts]
    member = lambda role: {'principal_id': TEMPLATE_PRINCIPAL, 'subject_id': TEMPLATE_SUBJECT, 'role': role}  # noqa: E731
    return {role: {'roles_manifest_version': roles['manifest_version'],
                   'grant_facts': rows(compile_member(roles, tenant, member(role), valid_from=valid_from)),
                   'revoke_facts': rows(revoke_member(roles, tenant, TEMPLATE_PRINCIPAL, roles['roles'][role]))}
            for role in sorted(roles['roles'])}


def write_read_types(db, tenant, roles):
    """I35: the roles version's read lists (control.nexloop_configure_workbench_read_types), in the configuration's transaction."""
    return db.execute('select control.nexloop_configure_workbench_read_types(%s,%s::jsonb)',
                      (tenant, canonical_payload(read_types_payload(roles)))).fetchone()[0]


def _assert_retirement_version(db, tenant, roles, previous):
    if not db.execute('select control.nexloop_check_workbench_action_retirements(%s,%s,%s,%s::jsonb)',
        (tenant, previous, roles['manifest_version'], canonical_payload(roles['roles']))).fetchone()[0]:
        raise WorkbenchRolesRejected('action_definition_retired: refresh lineage and raise manifest_version')


def _check_before_authority_publication(roles, tenant, database_url_file):
    from nexloop_eios.trusted_configuration import configurator_connection

    # Catch a refused retirement before the first (application authority) publication.
    # apply_members repeats the check in the role-template transaction.
    with configurator_connection(database_url_file) as db, db.transaction():
        db.execute("set local lock_timeout='3000ms'")
        previous = db.execute('select control.nexloop_workbench_template_revision(%s)', (tenant,)).fetchone()[0]
        assert_stage_not_lowered(previous, roles['manifest_version'])
        _assert_retirement_version(db, tenant, roles, previous)


def apply_members(roles, members, *, database_url_file, named_revocations=()):
    """Technical configurator only (0140 refuses any other session). One transaction, three steps (NX-058 §1c, L6 slice A review D-1,
    A-3): (1) the role templates, published as text with its sha256 and the expected revision (the last published roles manifest version,
    read before the transaction; a concurrent publication fails the check) - a changed role first revokes the previous version from
    every member holding it through an instantiation; (2) the member configuration; (3) those members get the role's new version.
    First in that transaction, under the member lock held to its commit (X1, review N-1): a member whose role or presence a governed
    change (an accepted invitation, a member Action) set since the last configurator version, and that this member file would set
    differently, refuses the run - except the principals --revoke-member names (Z2). After it: the role history of what the configuration changed, and the sessions of a member it removed or moved end."""
    import psycopg
    from nexloop_eios.trusted_configuration import configurator_connection
    roles_payload, members_payload = configuration_payloads(roles, members)
    tenant = members['tenant_id']
    db = configurator_connection(database_url_file)
    with db:
        with db.transaction():
            expected = db.execute('select control.nexloop_workbench_template_revision(%s)', (tenant,)).fetchone()[0]
        assert_stage_not_lowered(expected, roles['manifest_version'])
        try:
            return _apply_members_locked(db, roles, members, roles_payload, members_payload, tenant, expected, named_revocations)
        except psycopg.errors.LockNotAvailable:
            # L6 slice C review S-g: a governed member change (or another configurator run) held the member lock past lock_timeout.
            raise WorkbenchRolesRejected('workbench_members_locked: a member change is in progress; retry the configuration') from None


def _apply_members_locked(db, roles, members, roles_payload, members_payload, tenant, expected, named_revocations):
    """The one writing transaction of apply_members (X1 check first, under the member lock held to the commit)."""
    with db.transaction():
        db.execute("set local statement_timeout='10000ms'; set local lock_timeout='3000ms'")
        # L6 slice C review N-1: the X1 check in the writing transaction; it takes the member lock first and holds it to the commit.
        drift = db.execute('select control.nexloop_workbench_governed_drift(%s,%s::jsonb,%s)',
            (tenant, canonical_payload({m['principal_id']: m['role'] for m in members['members']}), list(named_revocations))).fetchone()[0]
        if drift:
            raise WorkbenchRolesRejected('members_changed_by_governed_actions: ' + ', '.join(f"{d['principal_id']}={d['role']}" for d in drift))
        _assert_retirement_version(db, tenant, roles, expected)
        templates = db.execute('select control.nexloop_publish_workbench_role_templates_v2(%s,%s,%s)',
            (tenant, canonical_payload(role_templates(roles, tenant)), expected)).fetchone()[0]
        configured = db.execute('select control.nexloop_configure_workbench(%s,%s::jsonb,%s::jsonb)',
            (tenant, canonical_payload(roles_payload), canonical_payload(members_payload))).fetchone()[0]
        read_types = write_read_types(db, tenant, roles)
        # I35-e: the configuration and its read lists commit together or not at all.
        state = db.execute('select control.nexloop_workbench_read_types_state(%s)', (tenant,)).fetchone()[0]
        if not state.get('present'):
            raise WorkbenchRolesRejected(f"read_types_missing: roles version {state.get('roles_version')} has no read lists")
        settled = db.execute('select control.nexloop_workbench_templates_settle_v2(%s)', (tenant,)).fetchone()[0]
        db.execute('select control.nexloop_revoke_retired_workbench_grants(%s)', (tenant,))
        history = db.execute('select control.nexloop_workbench_role_history_sync(%s)', (tenant,)).fetchone()[0]
        return {**configured, 'role_templates': templates['published'], 'template_publication_replayed': templates['replayed'],
                'instances_rewritten': settled, 'role_history_entries': history, 'read_types_recorded': read_types['recorded']}


def publish_human_authority(tenant, *, authority_facts, business_application, humans, label, database_url_file, signing_key_file, signing_key_id,
                            refused=WorkbenchRolesRejected):
    """One 0050 manifest (technical configurator) with Human authority facts and the browser application's 0045 business row
    (caller application, version, requested scopes). Every Human must be an existing browser Human (0050 refuses the grant otherwise);
    the tenant must exist. Shared by the workbench roles and the webchat consumer role."""
    import uuid
    from nexloop_eios import service_grants as G
    from nexloop_eios.trusted_configuration import apply_manifest_with_secrets
    current = G.inventory(database_url_file, tenant)
    if not current['tenant_present']:
        raise refused('tenant not configured yet')
    known = set(current.get('human_identifiers') or [])
    missing = sorted(h for h in humans if h not in known)
    if missing:
        raise refused('not an existing browser Human: ' + ', '.join(missing))
    body = {'schema_version': '1.0', 'tenant_id': tenant, 'expected_revision': current['authority_revision'], 'tenant_status': current['tenant_status'],
            'object_types': [], 'actions': [], 'functions': [], 'service_credentials': [], 'browser_applications': [], 'browser_rate_policies': [],
            'identity_allowances': [], 'authority_facts': authority_facts, 'browser_business_applications': [business_application]}
    body['manifest_id'] = str(uuid.uuid5(G.NAMESPACE, tenant + ':' + label + ':' + str(current['authority_revision']) + ':' + canonical_payload(body)))
    result = apply_manifest_with_secrets(body, database_url_file=database_url_file, signing_key_file=signing_key_file, signing_key_id=signing_key_id,
                                         service_secrets={})
    return result['authority_revision']


def apply(roles, members, *, database_url_file, signing_key_file, signing_key_id, named_revocations=(), follow=True):
    """G-WORKBENCH-AUTH: the whole workbench configuration in one run, in the order the SQL requires: the workbench caller application
    fact and its 0045 business row (0050; control.nexloop_configure_workbench refuses an application that is not a published browser
    business application), then the members (configure_workbench), then the members' grant facts (0050, 0140: grants follow the
    member list). Same input, same state."""
    validate_roles(roles)
    validate_members(members, roles)
    if follow:
        roles = followed(roles, database_url_file, members['tenant_id'])  # ADR-047 §2.1
    _check_before_authority_publication(roles, members['tenant_id'], database_url_file)
    facts = compile_members(roles, members)
    application = [f for f in facts if f['kind'] == 'application']
    common = dict(business_application={'application_id': members['application_id'], 'caller_application_id': members['caller_application_id'],
                                        'application_version': '1', 'requested_scopes': ['action.execute']},
                  database_url_file=database_url_file, signing_key_file=signing_key_file, signing_key_id=signing_key_id)
    publish_human_authority(members['tenant_id'], authority_facts=application, humans=[], label='workbench-application', **common)
    configured = apply_members(roles, members, database_url_file=database_url_file, named_revocations=named_revocations)
    revision = publish_human_authority(members['tenant_id'], authority_facts=facts, humans=[m['principal_id'] for m in members['members']],
                                       label='workbench-roles', **common)
    return {'configured': True, 'workbench': configured, 'authority_revision': revision, 'members': len(members['members']),
            'roles_manifest_version': roles['manifest_version']}


def apply_revocations(roles, members, revoked, *, database_url_file, signing_key_file, signing_key_id):
    """G-WB-REVOKE: remove members in the order this module requires. First one 0050 manifest with empty grant sets for every
    workbench Action of each revoked principal (revoke_member; the principal is still a member, so 0140 accepts the facts), then
    `apply` with the remaining member list (members, the remaining members' grant facts). The member file must no longer list a
    revoked principal. Same input, same state: a rerun writes the same empty sets and the same member list."""
    validate_roles(roles)
    validate_members(members, roles)
    if not revoked or len(set(revoked)) != len(revoked) or any(type(r) is not str or not _NAME.fullmatch(r) for r in revoked):
        raise WorkbenchRolesRejected('revoke-member: distinct principal ids')
    still = sorted(set(revoked) & {m['principal_id'] for m in members['members']})
    if still:
        raise WorkbenchRolesRejected('the members file still lists a revoked member: ' + ', '.join(still))
    tenant = members['tenant_id']
    roles = followed(roles, database_url_file, tenant)  # ADR-047 §2.1: the revocation empties every followed version too
    _check_before_authority_publication(roles, tenant, database_url_file)
    facts = [{'kind': kind, 'key': key, 'payload': fact.model_dump(mode='json')} for r in sorted(revoked) for kind, key, fact in revoke_member(roles, tenant, r)]
    business = {'application_id': members['application_id'], 'caller_application_id': members['caller_application_id'], 'application_version': '1',
                'requested_scopes': ['action.execute']}
    revision = publish_human_authority(tenant, authority_facts=facts, business_application=business, humans=sorted(revoked), label='workbench-revoke',
                                       database_url_file=database_url_file, signing_key_file=signing_key_file, signing_key_id=signing_key_id)
    applied = apply(roles, members, database_url_file=database_url_file, signing_key_file=signing_key_file, signing_key_id=signing_key_id,
                    named_revocations=sorted(revoked), follow=False)
    return {**applied, 'revoked': sorted(revoked), 'revoked_grant_sets': len(facts), 'revocation_revision': revision}


def with_stage_owner_actions(roles, stage_capabilities, deployment_marker):
    """ADR-045: the stage manifest's owner_actions join the owner role, only for a deployment marked stage (refused otherwise, before
    anything is compiled or applied); without the flags the roles are unchanged."""
    from nexloop_eios import catalog_publish as P
    if stage_capabilities is None and deployment_marker is not None:
        # The marker alone merges nothing; on a stage deployment that drops the stage-only owner grants, so say so (not an error).
        try:
            stage = P.deployment_environment(deployment_marker) == 'stage'
        except P.CatalogPublishRefused as refused:
            raise WorkbenchRolesRejected(str(refused)) from None
        if stage:
            print('workbench_roles: the deployment is marked stage but --stage-capabilities is missing: the stage-only owner grants '
                  '(deploy/stage/capabilities.stage.v1.json owner_actions) are not applied; on a database where they were applied this '
                  'apply is refused (roles version going back)', file=sys.stderr)
        return roles
    try:
        path = P.stage_only(stage_capabilities, deployment_marker)
        if path is None:
            return roles
        stage, _ = P.load_stage_manifest(path)
    except P.CatalogPublishRefused as refused:
        raise WorkbenchRolesRejected(str(refused)) from None
    owner = roles['roles']['owner'] + [a for a in stage['owner_actions'] if a not in roles['roles']['owner']]
    # R71: the role templates are published per roles manifest version with their sha256 (0335), so the merged roles need a version
    # of their own - never the global one (same version, other content: manifest_conflict). Global version x 1000 + the stage
    # manifest's version: above the global one and rising with it (54 -> 54001). Once merged, a plain apply on that database (53, 54)
    # is refused as a version going back instead of silently withdrawing the stage grants.
    if not 1 <= stage['manifest_version'] <= 999:
        raise WorkbenchRolesRejected('stage capabilities: manifest_version 1..999')
    return validate_roles({**roles, 'manifest_version': roles['manifest_version'] * 1000 + stage['manifest_version'],
                           'roles': {**roles['roles'], 'owner': owner}})


def main(argv=None, *, window=None):
    p = argparse.ArgumentParser(description='Workbench roles → Human Action grants (NX-028 D1/D2), trusted configuration only')
    p.add_argument('--roles', type=Path, required=True)
    p.add_argument('--members', type=Path)
    p.add_argument('--database-url-file', type=Path)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true')
    mode.add_argument('--compile-facts', action='store_true', help='print the authority_facts for the 0050 manifest')
    mode.add_argument('--apply-members', action='store_true')
    mode.add_argument('--apply', action='store_true', help='members, grant facts and the business application row (G-WORKBENCH-AUTH)')
    mode.add_argument('--preview', action='store_true',
                      help='ADR-047: read only - the followed successors each role would get, the effective roles version, refused successors')
    p.add_argument('--configurator-dsn-file', type=Path)
    p.add_argument('--bootstrap-dsn-file', type=Path)
    p.add_argument('--signing-key-file', type=Path)
    p.add_argument('--signing-key-id')
    p.add_argument('--stage-capabilities', type=Path, help='ADR-045: add the stage manifest\'s owner_actions to the owner role (stage only)')
    p.add_argument('--deployment-marker', type=Path, help='ADR-045: the private marker file of the target deployment (environment stage)')
    p.add_argument('--revoke-member', action='append', metavar='PRINCIPAL_ID',
                   help='with --apply: empty grant sets for this member first, then the members file (which must not list it); repeatable')
    a = p.parse_args(argv)
    try:
        roles = validate_roles(load(a.roles))
        roles = with_stage_owner_actions(roles, a.stage_capabilities, a.deployment_marker)
        if a.check:
            if a.members is not None:
                validate_members(load(a.members), roles)
            print(json.dumps({'valid': True, 'manifest_version': roles['manifest_version']}))
            return 0
        if a.members is None:
            raise WorkbenchRolesRejected('members file required')
        members = load(a.members)
        if a.preview:
            if (a.configurator_dsn_file is None) == (a.bootstrap_dsn_file is None):
                raise WorkbenchRolesRejected('preview needs one of --configurator-dsn-file / --bootstrap-dsn-file')
            validate_members(members, roles)
            def show(dsn):
                lineage = action_lineage(dsn, members['tenant_id'])
                return follow_preview(roles, lineage)
            if a.bootstrap_dsn_file is not None:
                if window is None:
                    raise WorkbenchRolesRejected('--bootstrap-dsn-file: use scripts/deploy/workbench_roles.py')
                with window(a.bootstrap_dsn_file) as dsn:
                    print(json.dumps(show(dsn), sort_keys=True))
            else:
                print(json.dumps(show(a.configurator_dsn_file), sort_keys=True))
            return 0
        if a.revoke_member and not a.apply:
            raise WorkbenchRolesRejected('--revoke-member needs --apply')
        if a.compile_facts:
            print(json.dumps(compile_members(roles, members), ensure_ascii=False, sort_keys=True))
            return 0
        if a.apply:
            if not (a.signing_key_file and a.signing_key_id) or (a.configurator_dsn_file is None) == (a.bootstrap_dsn_file is None):
                raise WorkbenchRolesRejected('apply needs one of --configurator-dsn-file / --bootstrap-dsn-file, --signing-key-file and --signing-key-id')
            def run(dsn):
                if a.revoke_member:
                    return apply_revocations(roles, members, a.revoke_member, database_url_file=dsn, signing_key_file=a.signing_key_file,
                                             signing_key_id=a.signing_key_id)
                return apply(roles, members, database_url_file=dsn, signing_key_file=a.signing_key_file, signing_key_id=a.signing_key_id)
            if a.bootstrap_dsn_file is not None:
                if window is None:
                    raise WorkbenchRolesRejected('--bootstrap-dsn-file: use scripts/deploy/workbench_roles.py')
                with window(a.bootstrap_dsn_file) as dsn:
                    print(json.dumps(run(dsn), sort_keys=True))
            else:
                print(json.dumps(run(a.configurator_dsn_file), sort_keys=True))
            return 0
        if a.database_url_file is None:
            raise WorkbenchRolesRejected('database url file required')
        roles = followed(roles, a.database_url_file, members['tenant_id'])  # ADR-047 §2.1
        print(json.dumps(apply_members(roles, members, database_url_file=a.database_url_file)))
        return 0
    except Exception as error:
        print(json.dumps({'valid': False, 'reason': str(error) if isinstance(error, WorkbenchRolesRejected) else type(error).__name__}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
