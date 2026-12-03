"""ADR-047 §2.1 (owner 2026-12-01, D1 (b)): workbench role grants follow a later Action version, declared one by one.

Pure: the closed list WORKBENCH_FOLLOWABLE equals the deploy manifest's declaration (NX-068 N2 discipline) and holds only Actions bound
to Consumer alone; a declared Action's successors join every role holding it when each step is a pure re-binding by a governed human
publication that moves only Consumer's version; any other successor refuses the run; the effective roles get a version of their own that
only rises; revocation empties every followed version. No publication, no deactivation (ADR-047 §2.3 waits)."""
import copy
import json
from pathlib import Path

import pytest
from nexloop_eios import system_catalog as S
from nexloop_eios import workbench_roles as W
from test_grants_follow_latest import action

ROOT = Path(__file__).resolve().parents[1]
ROLES = W.validate_roles(json.loads((ROOT / 'deploy/authorization/workbench-roles.v1.json').read_text()))
GOAL1, GOAL2, GOAL3 = ('eios:action:Goal.publish:%d' % n for n in (1, 2, 3))


def test_the_closed_list_equals_the_manifest_declaration_and_is_bound_to_consumer_only():
    assert set(ROLES[W.FOLLOW]) == W.WORKBENCH_FOLLOWABLE
    types = {a.name: a.types for a in S.ACTIONS}
    for resource in W.WORKBENCH_FOLLOWABLE:
        name = resource.split(':')[2]
        assert types[name] == ('Consumer',), resource


def chain(*steps, name='Goal.publish'):
    return [action(name, 1)] + [action(name, v, schema=v, **{'decision': None, 'publication': f'p{v}', **kw}) for v, kw in steps]


def test_successors_join_every_role_holding_the_base_and_the_version_rises():
    effective = W.with_follow(ROLES, chain((2, {}), (3, {})))
    owner = effective['roles']['owner']
    assert GOAL2 in owner and GOAL3 in owner and owner[:len(ROLES['roles']['owner'])] == ROLES['roles']['owner']
    for role in ('operator', 'reviewer'):
        assert effective['roles'][role] == ROLES['roles'][role]
    assert effective['manifest_version'] == ROLES['manifest_version'] * 1000 + 100 + 20
    assert W.with_follow(ROLES, chain((2, {})))['manifest_version'] < effective['manifest_version']  # more successors, never back
    # Nothing published yet: same grants, the follow version of its own.
    assert W.with_follow(ROLES, [])['roles'] == ROLES['roles'] and W.with_follow(ROLES, [])['manifest_version'] == ROLES['manifest_version'] * 1000 + 100


def goal_moves(d):
    for refs in (d['object_types'], d['governance']['change_scope']['object_types']):
        for r in refs:
            if r['stable_name'] == 'Goal':
                r['version'] = 2


@pytest.mark.parametrize('successor,reason', [
    (dict(capability={'capability_name': 'goal.delete'}), 'capability_changed'),
    (dict(change=lambda d: d['governance'].update(risk_level='high')), 'governance_changed'),
    (dict(active=False), 'successor_inactive'),
    (dict(publication=None), 'not_published_by_review_decision'),
])
def test_a_successor_that_is_no_pure_rebinding_refuses_the_run(successor, reason):
    with pytest.raises(W.WorkbenchRolesRejected, match=f'follow_latest_refused: {GOAL2} \\({reason}\\)'):
        W.with_follow(ROLES, chain((2, successor)))


def test_a_successor_moving_another_type_is_refused():
    lineage = [action('Goal.publish', 1, types=('Consumer', 'Goal')),
               action('Goal.publish', 2, schema=1, decision=None, publication='p2', types=('Consumer', 'Goal'), change=goal_moves)]
    derived, refused = W.resolve_follow(ROLES, lineage)
    assert derived == [] and refused == [{'base': GOAL1, 'successor': GOAL2, 'reason': 'successor_scope_other_type'}]


def test_only_declared_actions_follow_and_no_declaration_changes_nothing():
    lineage = chain((2, {})) + chain((2, {}), name='Commitment.cancel')
    derived, _ = W.resolve_follow(ROLES, lineage)
    assert {rid for _, rid in derived} == {GOAL2}
    plain = {k: v for k, v in copy.deepcopy(ROLES).items() if k != W.FOLLOW}
    assert W.with_follow(plain, lineage) == plain


@pytest.mark.parametrize('declared', [
    ['eios:action:Commitment.cancel:1'],                             # not in the closed list
    ['eios:action:Goal.publish:1', 'eios:action:Budget.set:1'],     # not sorted
    ['eios:action:Budget.set:1', 'eios:action:Budget.set:1'],       # duplicate
    'eios:action:Budget.set:1',                                      # not a list
])
def test_the_declaration_is_checked(declared):
    with pytest.raises(W.WorkbenchRolesRejected, match=W.FOLLOW):
        W.validate_roles({**copy.deepcopy(ROLES), W.FOLLOW: declared})


def test_a_declared_action_must_be_in_a_role():
    roles = copy.deepcopy(ROLES)
    roles['roles']['owner'].remove('eios:action:Budget.set:1')
    with pytest.raises(W.WorkbenchRolesRejected, match=W.FOLLOW):
        W.validate_roles(roles)


def test_grants_application_and_revocation_cover_every_followed_version():
    effective = W.with_follow(ROLES, chain((2, {})))
    members = {'schema_version': W.MEMBERS_SCHEMA, 'tenant_id': 't', 'application_id': 'workbench', 'caller_application_id': 'eios:application:workbench',
               'members': [{'principal_id': 'owner-1', 'subject_id': 's-1', 'role': 'owner'}, {'principal_id': 'op-1', 'subject_id': 's-2', 'role': 'operator'}]}
    facts = W.compile_members(effective, members)
    grants = {tuple(f['key']) for f in facts if f['kind'] == 'grants'}
    assert ('owner-1', GOAL2) in grants and ('op-1', GOAL2) not in grants
    application = next(f for f in facts if f['kind'] == 'application')
    assert GOAL2 in {r['resource_id'] for r in application['payload']['resources']}
    revoked = {key[1] for _, key, _ in W.revoke_member(effective, 't', 'owner-1')}
    assert {GOAL1, GOAL2} <= revoked
    templates = W.role_templates(effective, 't')
    assert templates['owner']['roles_manifest_version'] == effective['manifest_version']
    assert GOAL2 in {r['key'][1] for r in templates['owner']['revoke_facts']}


def test_the_preview_reports_what_apply_would_add_and_writes_nothing():
    """L6 W3: the read-only preview - per role the followed successors, the effective version, refused successors (not raised)."""
    out = W.follow_preview(ROLES, chain((2, {}), (3, {})))
    assert out['added']['owner'] == [GOAL2, GOAL3] and out['added']['operator'] == [] and out['added']['reviewer'] == []
    assert out['effective_manifest_version'] == W.with_follow(ROLES, chain((2, {}), (3, {})))['manifest_version'] and out['refused'] == []
    bad = W.follow_preview(ROLES, chain((2, {'active': False})))
    assert bad['effective_manifest_version'] is None and bad['refused'] == [{'base': GOAL1, 'successor': GOAL2, 'reason': 'successor_inactive'}]
    plain = {k: v for k, v in copy.deepcopy(ROLES).items() if k != W.FOLLOW}
    assert W.follow_preview(plain, chain((2, {}))) == {'manifest_version': plain['manifest_version'], 'effective_manifest_version': plain['manifest_version'],
                                                       'added': {'operator': [], 'owner': [], 'reviewer': []}, 'refused': []}


def test_the_follow_version_stays_in_the_manifest_slot_and_orders_every_way_back():
    """L6 W1: N x 1000 + 100 + 10k + s, at most 1000000 (0116/0387): plain < stage-only < follow; stage on top rises; k down, the
    declaration or the stage manifest dropped all go back; outside the bounds refused."""
    n = ROLES['manifest_version']
    v = W.follow_version
    assert n < n * 1000 + 1 < v(n, 0) < v(n * 1000 + 1, 0) < v(n, 1) < v(n * 1000 + 1, 1) < v(n + 1, 0)
    assert v(n * 1000 + 1, 2) == n * 1000 + 121 and v(999 * 1000 + 9, 89) == 999999
    for args in ((n, 90), (n * 1000 + 10, 0), (1000 * 1000 + 1, 0)):
        with pytest.raises(W.WorkbenchRolesRejected):
            v(*args)


def test_the_stage_manifest_version_never_goes_down_within_one_manifest_version():
    """L6 W4: k above s would let k 1, s 9 (119) -> k 2, s 1 (121) rise while lowering the stage manifest; refused. A higher N, the same
    or a higher s, and plain or stage-only predecessors pass."""
    n = ROLES['manifest_version']
    v = W.follow_version
    assert [W.stage_of(x) for x in (n, n * 1000 + 3, v(n * 1000 + 9, 1), v(n, 4))] == [0, 3, 9, 0]
    with pytest.raises(W.WorkbenchRolesRejected, match='stage_manifest_lowered'):
        W.assert_stage_not_lowered(v(n * 1000 + 9, 1), v(n * 1000 + 1, 2))
    with pytest.raises(W.WorkbenchRolesRejected, match='stage_manifest_lowered'):
        W.assert_stage_not_lowered(n * 1000 + 5, v(n * 1000 + 2, 3))
    for previous, version in ((v(n * 1000 + 9, 1), v((n + 1) * 1000 + 1, 0)), (v(n * 1000 + 1, 1), v(n * 1000 + 1, 2)),
                              (n * 1000 + 1, v(n * 1000 + 2, 0)), (n, v(n, 0)), (0, v(n * 1000 + 1, 0))):
        W.assert_stage_not_lowered(previous, version)


def test_governed_retirement_excludes_the_grant_but_keeps_the_immutable_lineage():
    rows = chain((2, {'active': False}), (3, {}))
    rows[1]['retired'] = True
    effective = W.with_follow(ROLES, rows)
    assert GOAL2 not in effective['roles']['owner'] and GOAL3 in effective['roles']['owner']
    rows[0].update(active=False, retired=True)
    effective = W.with_follow(ROLES, rows)
    assert GOAL1 not in effective['roles']['owner'] and GOAL3 in effective['roles']['owner']


def test_lifecycle_actions_are_granted_to_the_owner_only_and_never_followed():
    for verb in ('retire', 'reactivate'):
        rid = f'eios:action:nexloop.action_definition.{verb}:1'
        assert [role for role, grants in ROLES['roles'].items() if rid in grants] == ['owner']
        assert rid not in W.WORKBENCH_FOLLOWABLE
