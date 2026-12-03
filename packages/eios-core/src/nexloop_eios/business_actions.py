"""Versioned business Action declarations compiled into trusted-configuration rows.

Pure builder: it reads a declaration (deploy/configuration/business-actions.v*.json),
the deployment's published object type schemas and an explicit frozen Capability
snapshot, and returns ``{'definition','capability'}`` rows for the trusted
configurator (0050). It grants nothing and never touches a database.
"""
import json
from pathlib import Path
import re

from eios.ontology.definitions import (ActionDefinition,DefinitionStatus,ActionGovernanceContract,ActionChangeScope,
    ActionRiskLevel,ActionApprovalMode,ActionIdempotencyPolicy,OntologySchemaReference,OntologySchemaType)
from eios.ontology.models import ObjectTypeDefinition
from eios.ontology.semantics import schema_contract_digest
from eios.ontology.version_resolution import CapabilityContractKind,validate_capability_binding

SCHEMA='nexloop-business-actions/1'
TOP={'schema_version','manifest_version','decision','actions'}
ACTION={'stable_name','version','object_type','capability_name','authority','risk_level','approval_mode','policy_refs',
    'idempotency_key_fields','target_systems','executor_role','purpose','source_task'}
# Deployment may publish exactly these profiles. A service-executed create or edit, or an Action whose
# executor is the human owner only (SQL refuses every non-human principal for it).
PROFILES={'ontology.object.create':'service','ontology.object.edit':'service','context.strategy.publish':'human_owner','context.audit':'human_owner',
    # NX-026: human-owner commitment Actions through the NX-022 governed entry (0111).
    'commitment.cancel':'human_owner','commitment.extend':'human_owner','commitment.attest':'human_owner','commitment.condition_met':'human_owner',
    'commitment.mark_communication':'human_owner',
    # NX-028 slice 2: human requests through the governed entry's capability registry (0150).
    'plan.request_reevaluation':'human_owner','service.query_request':'human_owner',
    # NX-027 on the 0124 registry (0140): commitment commercial binding and operator-entered costs.
    'commitment.bind_commercial':'human_owner','cost.record':'human_owner',
    # NX-029 slice 2 (0142): erasure and retention holds, human owner only.
    'consumer.erase':'human_owner','message.erase':'human_owner','retention.hold':'human_owner','retention.release_hold':'human_owner',
    'consumer.export':'human_owner',
    'conversation.takeover':'human_owner','conversation.handback':'human_owner','message.staff_send':'human_owner',
    # NX-027: the human owner's read of commercial observations, costs and key results (0134).
    'commercial.observe':'human_owner',
    # NX-030 on the 0124 registry (0150): the owner silences an alert rule for at most 7 days.
    'alert.silence':'human_owner',
    # AT-043 (0145): the owner issues a catalog incentive; budgeted at dispatch by the executor.
    'incentive.issue':'human_owner',
    # NX-035 (0147): the owner opens a scope of a restored database.
    'restore.open_scope':'human_owner',
    # 0153 (NX-037 prerequisite): the owner opens or closes real dispatch for the tenant or one of its Actions.
    'real_dispatch.set':'human_owner',
    # NX-053 (0154): the owner revokes an erased contact key.
    'contact_key.revoke':'human_owner',
    # 0210: the owner confirms an unknown effect did not happen.
    'service.confirm_not_delivered':'human_owner',
    # 0220 (ADR-034 first step): the owner marks a Consumer's persona and erases a synthetic Consumer.
    'consumer.set_persona':'human_owner','consumer.erase_synthetic':'human_owner',
    # 0227 operator persona slice 1: persona versions, assignment, segment rules and the tenant's AI disclosure.
    'operator_persona.publish':'human_owner','operator_persona.assign':'human_owner','operator_persona.rules_publish':'human_owner','ai_disclosure.set':'human_owner',
    # 0228: the owner declines (or reinstates) a consumer's communication preference; never adds one.
    'contact_preference.dismiss':'human_owner',
    # 0232 (outreach slice 2): the owner's tenant outreach controls (time zone, quiet hours, frequency, marketing and consent mode).
    'outreach_controls.set':'human_owner',
    # Outreach slice 3: the owner enables or disables a listed outreach purpose for the tenant.
    'outreach_purposes.set':'human_owner',
    # Outreach slice 4: the owner asks for one proactive message; every gate is rechecked at dispatch.
    'outreach.send':'human_owner',
    # Outreach slice 6: approve or reject a send waiting for approval (never the requester's own).
    'outreach.approve':'human_owner',
    'approvals.decide':'human_owner','approvals.cancel':'human_owner',  # NX-056 A1
    'consumer.erase_on_request':'human_owner',  # NX-056 A5
    'approvals.solo_mode.set':'human_owner',  # NX-056 A7
    # Outreach slice 7: the owner records marketing consent or resumes marketing after an unsubscribe, with evidence.
    'marketing_consent.record':'human_owner',
    # ADR-036: the owner publishes the next version of a read-only Object Set.
    'object_set.publish':'human_owner',
    # NX-039 V4 (D39-8): the owner publishes a semantic release version or rolls it back (scope ontology.semantic.release).
    'semantic_release.publish':'human_owner','semantic_release.rollback':'human_owner',
    # NX-039 V6: the release scope's stop switch for one evolution dimension.
    'semantic_release.stop':'human_owner',
    # Capability gap P2: the owner publishes the next version of a read-only Object View (layout only).
    'object_view.publish':'human_owner',
    # NX-041 S2 (D2, D10): the owner creates or deletes a simulation or shadow world.
    'sim_world.create':'human_owner','sim_world.delete':'human_owner',
    # NX-057 R1 (remediation_intents): the owner resolves an open remediation intent and pauses or resumes the tenant's remediation.
    'remediation.resolve':'human_owner','remediation.switch':'human_owner',
    # NX-057 R2 (remediation_wake): the owner releases a rule the breaker held.
    'remediation.rule_release':'human_owner',
    # NX-041 S3 (D8): the owner fills a simulation world with synthetic or structural data.
    'sim_world.generate':'human_owner',
    # NX-041 D10 follow-up: the owner publishes a simulation world's Action catalog (the stand-in whitelist).
    'sim_world.publish_catalog':'human_owner',
    # NX-041 S5 (D5): the owner moves a simulation world's clock forward.
    'sim_clock.control':'human_owner',
    # NX-042 T1 (D7): the owner publishes or retires a consumer twin version.
    'consumer_twin.publish':'human_owner','consumer_twin.retire':'human_owner','consumer_twin.erase_text':'human_owner',
    # NX-042 T5 (D3, D7): the owner runs a calibration of a twin version against real aggregates (a frozen report).
    'consumer_twin.calibrate':'human_owner',
    # NX-043 X1 (D1, D3): the owner publishes or retires a strategy version, preregisters, starts and stops an experiment.
    'strategy.publish':'human_owner','strategy.retire':'human_owner','experiment.register':'human_owner',
    'experiment.start':'human_owner','experiment.stop':'human_owner',
    # NX-043 X3 (D7): the owner switches the shadow copy of a tenant.
    'shadow_copy.set':'human_owner',
    # NX-043 (X3 review 4.3, X6): the owner reads the frozen aggregate reports.
    'experiment.report':'human_owner',
    # NX-058 slice B: the owner issues a one-time reset code for an operator or reviewer.
    'workbench_member.issue_reset':'human_owner',
    # NX-058 slice A: owner invitations of operators and reviewers, and their revocation.
    'workbench_member.invite':'human_owner','workbench_member.revoke_invitation':'human_owner',
    # NX-058 slice C: member changes of operators and reviewers.
    'workbench_member.change_role':'human_owner','workbench_member.suspend':'human_owner','workbench_member.resume':'human_owner',
    'workbench_member.revoke':'human_owner',
    # NX-058 slice D2: the owner-only member Actions, each under an NX-056 approval policy.
    'workbench_member.promote_owner':'human_owner','workbench_member.demote_owner':'human_owner','workbench_member.suspend_owner':'human_owner',
    'workbench_member.resume_owner':'human_owner','workbench_member.revoke_owner':'human_owner',
    # NX-058 slice D3: an owner's reset code and an owner invitation, under NX-056 approval.
    'workbench_member.issue_owner_reset':'human_owner','workbench_member.invite_owner':'human_owner',
    # NX-058 slice E: the staff offboarding erasure, under NX-056 approval.
    'workbench_member.erase_member':'human_owner',
    # NX-058 slice F: linking and unlinking an operator's or reviewer's IdP subject (single sign-on).
    'workbench_member.link_external':'human_owner','workbench_member.unlink_external':'human_owner',
    'workbench_member.set_sso_group_mapping':'human_owner',  # NX-067 (migration nx067_oidc_gaps)
    # Extraction dead letters (2026-10-26): the owner requeues or dismisses one dead-lettered claim-extraction job.
    'claim_extraction.dead_letter_resolve':'human_owner',
    # NX-056 budget approval: loosening a budget, under an NX-056 approval policy.
    'goals.budget.loosen':'human_owner',
    # World-model glossary (0374): the owner's correction of a Chinese gloss.
    'world_glossary.set':'human_owner',
    # S42 option A: the owner settles inbound messages no relay will serve.
    'relay.backlog_settle':'human_owner',
    # Stale action claims (2026-10-31): the owner ends a stale active claim whose result is settled.
    'action_claim.settle':'human_owner',
    # K4b (human_questions): a workbench member answers a reevaluation Run's question (owner and operator; the handler checks the kind).
    'human_question.answer':'human_owner',
    # ADR-045 (owner 2026-11-07): the stage-only test-Consumer model fault switch; its Action is only in deploy/stage/capabilities.stage.v1.json.
    'synthetic_fault.set':'human_owner',
    # NX-062 M2b (0435): the machine access lifecycle - register, deactivate and activate a machine client; issue, rotate and revoke its keys.
    'machine_client.register':'human_owner',
    'machine_client.deactivate':'human_owner',
    'machine_client.activate':'human_owner',
    'action_definition.retire':'human_owner',
    'action_definition.reactivate':'human_owner',
    'machine_key.issue':'human_owner',
    'machine_key.rotate':'human_owner',
    'machine_key.revoke':'human_owner',
    # NX-062 M4a (0440, ADR-041 A1): grant or revoke one machine read capability for a set of object types.
    'machine_client.grant':'human_owner','machine_client.revoke_grant':'human_owner',
    # NX-062 M5c (0443): the object note, workbench owner and operator, and machine clients through prepare and commit.
    'object.add_note':'human_owner'}
HUMAN_OWNER='human_owner'


class BusinessActionsRejected(ValueError):
    pass


def validate(value):
    if type(value) is not dict or set(value)!=TOP or value['schema_version']!=SCHEMA or type(value['manifest_version']) is not int or value['manifest_version']<1:
        raise BusinessActionsRejected('manifest shape')
    if type(value['actions']) is not list or not value['actions']:raise BusinessActionsRejected('actions')
    seen=set()
    for item in value['actions']:
        if type(item) is not dict or set(item)!=ACTION:raise BusinessActionsRejected('action shape')
        if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_.]{0,159}',str(item['stable_name'])) or type(item['version']) is not int or item['version']<1:
            raise BusinessActionsRejected('action identity')
        if (item['stable_name'],item['version']) in seen:raise BusinessActionsRejected('duplicate action')
        seen.add((item['stable_name'],item['version']))
        ref=item['object_type']
        if type(ref) is not dict or set(ref)!={'stable_name','version'} or type(ref['version']) is not int:raise BusinessActionsRejected('object type')
        # This path only publishes low-risk, no-approval, policy-free Actions of a known profile;
        # anything stronger needs the owner's own governance, not a deployment manifest.
        if (PROFILES.get(item['capability_name'])!=item['authority'] or item['risk_level']!='low' or item['approval_mode']!='none'
                or item['policy_refs']!=[] or item['idempotency_key_fields']!=['request_id'] or item['target_systems']!=['postgres']):
            raise BusinessActionsRejected('governance outside deployment scope')
        if (item['authority']==HUMAN_OWNER)!=(item['executor_role']==HUMAN_OWNER):
            raise BusinessActionsRejected('human-owner Actions are executed by the human owner only')
        for name in ('executor_role','purpose','source_task'):
            if type(item[name]) is not str or not item[name].strip():raise BusinessActionsRejected(name)
    return value


def load(path):
    return validate(json.loads(Path(path).read_text()))


def compile_actions(manifest,*,tenant,created_by,created_at,object_types,capability=None,capabilities=None,select=None):
    """object_types: the trusted manifest's published object type schema dicts.

    capabilities maps capability name → explicit frozen snapshot (``capability`` is the
    ontology.object.create shorthand). ``select`` limits compilation to named Actions.
    """
    validate(manifest)
    snapshots=dict(capabilities or {})
    if capability is not None:snapshots.setdefault('ontology.object.create',capability)
    for name,snapshot in snapshots.items():
        if name not in PROFILES or snapshot.capability_name!=name or snapshot.kind is not CapabilityContractKind.ATOMIC or not snapshot.idempotent:
            raise BusinessActionsRejected('capability')
        if name in ('ontology.object.create','ontology.object.edit') and not snapshot.has_side_effects:raise BusinessActionsRejected('capability')
    schemas={(row['type_name'],row['version']):ObjectTypeDefinition.model_validate(row) for row in object_types}
    rows=[]
    for item in manifest['actions']:
        if select is not None and item['stable_name'] not in select:continue
        snapshot=snapshots.get(item['capability_name'])
        if snapshot is None:raise BusinessActionsRejected('capability snapshot missing for '+item['stable_name'])
        schema=schemas.get((item['object_type']['stable_name'],item['object_type']['version']))
        if schema is None:raise BusinessActionsRejected('object type not published')
        ref=OntologySchemaReference(tenant_id=tenant,schema_type=OntologySchemaType.OBJECT_TYPE,stable_name=schema.type_name,
            version=schema.version,schema_digest=schema_contract_digest(schema))
        definition=ActionDefinition(tenant_id=tenant,stable_name=item['stable_name'],version=item['version'],status=DefinitionStatus.PUBLISHED,
            created_by=created_by,created_at=created_at,required_scopes=snapshot.required_scopes,capability_binding=snapshot.binding(),
            object_types=(ref,),governance=ActionGovernanceContract(change_scope=ActionChangeScope(object_types=(ref,),target_systems=tuple(item['target_systems'])),
                risk_level=ActionRiskLevel.LOW,approval_mode=ActionApprovalMode.NONE,policy_refs=(),
                idempotency=ActionIdempotencyPolicy(key_fields=tuple(item['idempotency_key_fields']))),receipt_schema={'type':'object'})
        validate_capability_binding(definition,snapshot)
        rows.append({'definition':definition.model_dump(mode='json'),'capability':snapshot.model_dump(mode='json')})
    if select is not None and {r['definition']['stable_name'] for r in rows}!=set(select):raise BusinessActionsRejected('selected Action not declared')
    return rows


def doctor(manifest,lineage):
    """Pure read-only check of the declaration against what the tenant already publishes (Action definitions are immutable).

    ``lineage`` is control.nexloop_service_grant_action_lineage (configurator). A declared Action already published
    under another Capability is a conflict the deployment must resolve (exclude it with ``select`` after checking that
    the existing one carries the declared profile); one published with the same Capability needs no publication.
    """
    validate(manifest)
    existing={(row['stable_name'],row['version']):row for row in lineage if row.get('world')=='real'}
    findings=[];publish=[]
    for item in manifest['actions']:
        row=existing.get((item['stable_name'],item['version']))
        resource=f"eios:action:{item['stable_name']}:{item['version']}"
        if row is None:publish.append(item['stable_name']);continue
        bound=row['definition'].get('capability_binding',{}).get('capability_name')
        if bound!=item['capability_name'] or row['capability'].get('capability_name')!=item['capability_name']:
            findings.append({'state':'conflict_different_capability','resource_id':resource,'declared':item['capability_name'],'published':bound,
                'remedy':'exclude it with select and decide (owner) which Action carries the profile; published definitions are immutable'})
        else:
            findings.append({'state':'already_published','resource_id':resource,'capability':bound,'active':row.get('active'),
                'remedy':'exclude it with select; the published Action already provides the profile'})
    return {'publish':publish,'findings':findings,'ok':not any(f['state']=='conflict_different_capability' for f in findings)}


def main(argv=None):
    import argparse,sys
    p=argparse.ArgumentParser(description='Business Action declaration doctor (read-only)')
    p.add_argument('command',choices=['doctor']);p.add_argument('--manifest',type=Path,required=True)
    p.add_argument('--tenant',required=True);p.add_argument('--database-url-file',type=Path,required=True)
    a=p.parse_args(argv)
    try:
        from nexloop_eios.service_grants import action_lineage
        report=doctor(load(a.manifest),action_lineage(a.database_url_file,a.tenant))
    except Exception as error:
        print(json.dumps({'ok':False,'error':type(error).__name__}),file=sys.stdout);return 2
    print(json.dumps(report,ensure_ascii=False,indent=2));return 0 if report['ok'] else 1


if __name__=='__main__':raise SystemExit(main())
