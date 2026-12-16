"""NX-040 F3: the reviewer's Schema publication port (design §4, §5, §6; D22 publication by hand only, divergence 1 decided
2026-10-20: a rollback is the next Schema version, never an SQL migration).

Runs for an actual Human browser session holding eios:action:ontology.schema.review:1 (as the review decision does). For a frozen
proposal (F2) the backend reads the publication basis (the proposal, the latest version of its type, the active Actions bound to
it, the owner-restricted property names), judges the change with the F1 compatibility library and builds the next version and the
successor Actions; the SQL function (authz.nexloop_schema_proposal_publish) re-derives the expected version from the proposal,
re-checks the successors and the permission proof, and publishes atomically - or answers the codes and writes nothing. The next
version is built on the stored JSON of the latest version (plain additions), so it is exactly what SQL re-derives.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid

from eios.ontology.definitions import ActionDefinition
from eios.ontology.models import ObjectTypeDefinition, PropertyTypeDescriptor
from eios.ontology.semantics import SchemaCompatibilityError, assert_object_compatible, schema_contract_digest
from nexloop_eios.candidate_merge import ReviewQueueReader
from nexloop_eios.evolution.schema_compat import judge
from nexloop_eios.review_actions import _human

PROTOCOL = 'nexloop-schema-publication-v1'
NAMESPACE = uuid.UUID('6d1f0c40-4e1c-4a40-9f04-0f1d2b3c4d40')
_KEY = re.compile(r'[A-Za-z0-9._~-]{16,160}')


def _h(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()


def _f1_actions(rows):
    out = []
    for row in rows:
        d = row['definition']
        out.append({'stable_name': d['stable_name'], 'version': d['version'], 'object_types': [{'stable_name': r['stable_name'], 'version': r['version']}
                    for r in d['object_types']], 'input_schema_hash': _h(d.get('input_schema')), 'capability_schema_hash': _h(row['capability']),
                    'risk_level': (d.get('governance') or {}).get('risk_level'), 'effect_categories': sorted((row['capability'] or {}).get('effect_categories') or [])})
    return out


def _descriptor_dump(descriptor):
    """The EIOS dump of a proposal's descriptor; one EIOS refuses stays as given (F1 then refuses it: value_type_not_allowed)."""
    if descriptor is None:
        return None
    try:
        return PropertyTypeDescriptor.model_validate(descriptor).model_dump(mode='json')
    except ValueError:
        return descriptor


def successors(basis, new_schema: dict) -> list[dict]:
    """The active Actions bound to the old version, each re-bound to the next one (version + 1, Schema reference and digest only)."""
    if not basis['actions']:
        return []
    new = ObjectTypeDefinition.model_validate(new_schema)
    digest = schema_contract_digest(new)
    out = []
    for row in basis['actions']:
        body = json.loads(json.dumps(row['definition']))
        body.pop('contract_digest', None)
        body['version'] = body['version'] + 1
        rebind = lambda refs: [dict(r, version=new.version, schema_digest=digest) if r['stable_name'] == new.type_name else r for r in refs]  # noqa: E731
        body['object_types'] = rebind(body['object_types'])
        body['governance']['change_scope']['object_types'] = rebind(body['governance']['change_scope']['object_types'])
        out.append({'definition': ActionDefinition.model_validate_json(json.dumps(body)).model_dump(mode='json'), 'capability': row['capability']})
    return out


def build(basis: dict, kind: str, property_name: str | None = None, *, batch: bool = False) -> tuple[dict, dict]:
    """(publication {schema, actions}, compatibility report) for publish or hide. batch (D25): more than 10 000 objects move in batches."""
    op, change, name, old = basis['operation'], basis['change'], basis['type_name'], basis['schema']
    if op == 'add_relation_type':
        verdict = judge({'op': op, 'type_name': name, 'change': change if kind == 'publish' else None},
                        {'types': dict.fromkeys(basis.get('endpoint_types', ())), 'relation_names': basis.get('relation_names', ())})
        return ({'schema': verdict['candidate_definition'], 'actions': []},
                {k: verdict[k] for k in ('op', 'allowed', 'change_class', 'reason', 'codes')})
    parent = {'types': {name: old} if old else {}, 'object_counts': {name: basis.get('object_count') or 0},
              'actions': _f1_actions(basis['actions']), 'restricted_names': basis.get('restricted_names') or []}
    if kind == 'hide':
        new = {**old, 'version': old['version'] + 1,
               'properties': [dict(p, visibility='hidden') if p['property_name'] == property_name else p for p in old['properties']]}
        try:
            assert_object_compatible(ObjectTypeDefinition.model_validate(old), ObjectTypeDefinition.model_validate(new))
            report = {'op': 'hide_property', 'allowed': True, 'change_class': 'minor', 'codes': []}
        except (SchemaCompatibilityError, ValueError):
            report = {'op': 'hide_property', 'allowed': False, 'change_class': 'major', 'codes': ['breaking_change']}
        return {'schema': new, 'actions': successors(basis, new)}, report
    if op == 'add_optional_property':
        # Display name, description and a structured descriptor come from the proposal (migration schema_structured_property); the
        # descriptor is published in its EIOS dump form, as SQL expands it.
        descriptor = change.get('type_descriptor')
        np = {'property_name': change['property_name'], 'value_type': change['value_type'], 'required': False, 'nullable': True, 'default_value': None,
              'description': change.get('description', ''), 'display_name': change.get('display_name', ''), 'render_hint': 'plain', 'visibility': 'normal',
              'type_descriptor': _descriptor_dump(descriptor)}
        new = {**old, 'version': old['version'] + 1, 'properties': list(old['properties']) + [np]}
        f1 = {'op': op, 'type_name': name, 'property': {**{k: np[k] for k in ('property_name', 'value_type', 'required', 'nullable')},
                                                         **({'type_descriptor': descriptor} if descriptor is not None else {})}}
    elif op == 'add_vocabulary_value':
        props = []
        for p in old['properties']:
            if p['property_name'] == change['property_name'] and (p.get('type_descriptor') or {}).get('enum'):
                p = {**p, 'type_descriptor': {**p['type_descriptor'], 'enum': list(p['type_descriptor']['enum']) + [change['value']]}}
            props.append(p)
        new = {**old, 'version': old['version'] + 1, 'properties': props}
        f1 = {'op': op, 'type_name': name, 'property_name': change['property_name'], 'value': change['value']}
    else:  # add_object_type: version 1, edited only through governed Actions, no key, no Action (published separately)
        new = {'type_name': name, 'version': 1, 'only_edit_via_actions': True, 'primary_key': list(change.get('primary_key') or []),
               'properties': [{'property_name': p['property_name'], 'value_type': p['value_type'], 'required': False, 'nullable': True}
                              for p in change.get('properties') or []]}
        f1 = {'op': op, 'type_name': name, 'definition': new}
    # F1 first (the change against the Parent); successors are built only for an allowed change (a refused one may not even be a
    # valid next version, e.g. a duplicate property).
    probe = judge({**f1, 'successor_actions': [{'stable_name': a['stable_name'], 'replaces': a['version'], **a, 'version': a['version'] + 1,
                                                 'object_types': [dict(t, version=t['version'] + 1) if t['stable_name'] == name else t for t in a['object_types']]}
                                                for a in parent['actions']]}, parent)
    actions = successors(basis, new) if op != 'add_object_type' and probe['allowed'] else []
    if probe['allowed']:
        f1['successor_actions'] = [{'stable_name': a['stable_name'], 'replaces': a['version'] - 1, **a} for a in _f1_actions(actions)]
        verdict = judge(f1, parent)
    else:
        verdict = probe
    report = {k: verdict[k] for k in ('op', 'allowed', 'change_class', 'reason', 'codes')}
    if batch and report['codes'] == ['migration_over_limit']:  # D25: a batched publication is allowed above the limit
        report = {**report, 'allowed': True, 'reason': None, 'codes': []}
        if op != 'add_object_type':
            actions = successors(basis, new)
    publication = {'schema': new, 'actions': actions, **({'batch': True} if batch else {})}
    return publication, report


# NX-068 Q8: what the reviewer must do first, by gate code prefix (authz.nexloop_schema_publish_gate; codes before ':' are fixed,
# what follows names the A' refusal or the holder). Every code the gate can return has an entry (tests/test_nx068_publish_gate_pg.py).
GATE_REMEDIES = {
    'effect_successor_unprovable': '效应 Action 只能用 A′ 跨版本证明（ADR-046），A′ 只接受追加可选属性：把这次变更改为追加可选属性，或等方案 B 交付',
    'registrar_successor_missing': '这次发布没有给效应 context 登记 Action 生成后继：先检查提案的 Parent 版本',
    'registrar_successor_not_rebinding': '登记 Action 的后继不只是改了类型版本（L6 Q4），register 不会跟随：先查明后继为何不同',
    'registrar_successor_scope_other_type': '登记 Action 的后继改了其他类型的版本（L6 Q4），register 不会跟随',
    'registrar_holder_without_follow': '这个服务主体持有登记 Action 却没有 follow 标记：在 stage-principals 为它声明 follow_latest_version（必须在 FOLLOWABLE 内，需负责人决定），register 之后再发布',
    'create_successor_missing': '这次发布没有给 <类型>.create 生成后继：先检查提案的 Parent 版本',
    'create_successor_not_rebinding': '<类型>.create 的后继不只是改了类型版本，register 不会跟随',
    'create_successor_scope_other_type': '<类型>.create 的后继改了其他类型的版本（create_scope_other_type），register 不会跟随',
    'create_holder_without_follow': '这个服务主体持有 <类型>.create 却没有 follow 标记，发布后它不能新建对象（Q6 不回落）：声明 follow（必须在 FOLLOWABLE 内，需负责人决定）并 register，再发布',
    'scope_lineage_gap': '没有任何 Action 绑定当前版本，但有 Action 绑定其他版本：先确认这些 Action 是否需要后继',
    'successor_coexists': '后继与前任并存（0432），无需处理；角色清单若只授予旧版本，发布后应用新角色清单',
}


def gate_remedy(code: str) -> str | None:
    return GATE_REMEDIES.get(code.split(':', 1)[0])


class SchemaPublicationPort(ReviewQueueReader):
    """The reviewer's governed Schema publication (by hand only, D22)."""

    def __init__(self, pool, session, signer):
        super().__init__(pool, _human(session), signer)

    def basis(self, proposal_id: str) -> dict | None:
        return self._call('nexloop_read_schema_publication_basis', {'proposal_id': proposal_id})

    def dependents(self, proposal_id: str) -> dict | None:
        """A1: the published Definitions that mention the proposal's type (0322), for nexloop_eios.schema_impact."""
        return self._call('nexloop_read_schema_dependents', {'proposal_id': proposal_id})

    def readiness(self, proposal_id: str) -> dict | None:
        """NX-068 Q8 precheck (read only): the pre-publication gate on the proposal's next Schema version, each item with its remedy.
        The publish transaction runs the same gate on the real successors and refuses there (published:false, source gates)."""
        basis = self.basis(proposal_id)
        if basis is None:
            return None
        return self.readiness_for_build(proposal_id, *build(basis, 'publish'))

    def readiness_for_build(self, proposal_id, publication, report):
        if not report['allowed'] or report['codes']:
            return {'source': 'compatibility', 'verdict': 'refuse', 'acknowledge_required': False,
                    'items': [{'code': f'compatibility:{code}', 'level': 'refuse',
                               'remedy': '核对提案的变更与当前类型定义，修正冲突后重新提交提案'} for code in report['codes']]}
        value = self._call('nexloop_read_schema_publish_readiness', {'proposal_id': proposal_id, 'schema': publication['schema']})
        if value is None:
            return None
        return {**value, 'source': 'publish_gate', 'items': [{**item, 'remedy': gate_remedy(item['code'])} for item in value['items']],
                'acknowledge_required': value['verdict'] == 'warn'}

    def _publish(self, proposal_id, kind, rationale, idempotency_key, property_name=None, batch=False):
        if type(rationale) is not str or not 1 <= len(rationale.strip()) <= 2000:
            raise ValueError('rationale')
        if type(idempotency_key) is not str or not _KEY.fullmatch(idempotency_key):
            raise ValueError('idempotency key')
        basis = self.basis(proposal_id)
        if basis is None:
            raise LookupError('schema proposal unknown')
        publication, report = build(basis, kind, property_name, batch=batch)
        auth = self.session.authentication
        payload = {'publication_id': str(uuid.uuid5(NAMESPACE, f'{auth.tenant_id}:{auth.subject_principal_id}:{idempotency_key}')),
                   'proposal_id': proposal_id, 'kind': kind, 'rationale': rationale.strip(), 'publication': publication, 'compatibility_report': report,
                   **({'property_name': property_name} if property_name else {})}
        return self._call('nexloop_schema_proposal_publish', payload, PROTOCOL)

    def publish(self, proposal_id: str, *, rationale: str, idempotency_key: str, batch: bool = False) -> dict:
        """Uses the candidate's release permit once (NX-040 F4). batch: above 10 000 objects, the first 10 000 move now (D25)."""
        return self._publish(proposal_id, 'publish', rationale, idempotency_key, batch=batch)

    def migrate_batch(self, publication_id: str) -> dict:
        """The next 10 000 objects of a batched publication (D25)."""
        return self._call('nexloop_schema_migrate_batch', {'publication_id': publication_id}, PROTOCOL)

    def hide(self, proposal_id: str, *, rationale: str, idempotency_key: str) -> dict:
        """The rollback of a published optional property: the next Schema version with it hidden (no SQL migration)."""
        basis = self.basis(proposal_id)
        if basis is None:
            raise LookupError('schema proposal unknown')
        return self._publish(proposal_id, 'hide', rationale, idempotency_key, basis['change']['property_name'])
