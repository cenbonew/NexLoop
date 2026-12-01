"""ADR-047 §2.1 with ADR-045 (L6 W1, W3) on PostgreSQL with the workbench fixture.

(a) The stage owner grants and the follow stack: stage merge first (N x 1000 + s), then follow (N x 1000 + 100 + 10k + s, within the
roles_version bound of 1000000); each step rises, and more successors rise further. (b) Fail closed: once followed roles are applied, dropping the follow declaration, the stage
manifest, or a successor (k going down, as a deactivation would - ADR-047 §2.3) is refused as a version going back (0287), never a silent
withdrawal of grants. (c) The read-only preview over the configurator's lineage writes nothing."""
import copy
import json
import subprocess
import sys
from pathlib import Path

import psycopg
import pytest

from nexloop_eios import workbench_roles as W
from test_grants_follow_latest import action
from test_stage_owner_grants_pg import STAGE, marker
from test_workbench_read_pg import ROLES, browser_business, conversations, identity, members_file, published_action, uow, workbench  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
GOAL2 = 'eios:action:Goal.publish:2'


def lineage(*versions):
    return [action('Goal.publish', 1)] + [action('Goal.publish', v, schema=v, decision=None, publication=f'p{v}') for v in versions]


def roles_version(w, tenant):
    return w['admin'].execute('select max(roles_version) from control.nexloop_workbench_configurations where tenant_id=%s', (tenant,)).fetchone()[0]


def test_stage_and_follow_stack_rise_and_never_go_back_silently(workbench, tmp_path):
    w = workbench
    members = members_file((w['owner'], 'owner'), (w['operator'], 'operator'))
    tenant = members['tenant_id']
    s = json.loads(STAGE.read_text())['manifest_version']
    staged = W.with_stage_owner_actions(ROLES, STAGE, marker(tmp_path, 'stage'))
    assert staged['manifest_version'] == ROLES['manifest_version'] * 1000 + s
    one, two = W.with_follow(staged, lineage(2)), W.with_follow(staged, lineage(2, 3))
    assert one['manifest_version'] == ROLES['manifest_version'] * 1000 + 100 + 10 + s < two['manifest_version'] <= 1000000
    W.apply_members(staged, members, database_url_file=w['configurator'])
    W.apply_members(one, members, database_url_file=w['configurator'])
    assert roles_version(w, tenant) == one['manifest_version']
    owner = w['admin'].execute("""select grant_facts::text from control.nexloop_workbench_role_templates where tenant_id=%s and role='owner'
        order by version desc limit 1""", (tenant,)).fetchone()[0]
    assert GOAL2.removeprefix('eios:action:') in owner
    # (b) every way back is refused and leaves the applied version in place.
    no_follow = {k: v for k, v in copy.deepcopy(staged).items() if k != W.FOLLOW}
    followed_no_stage = W.with_follow(ROLES, lineage(2))
    fewer = W.with_follow(staged, [])  # k 1 -> 0, as a deactivated successor would make it
    for back in (no_follow, followed_no_stage, fewer, ROLES):
        with pytest.raises((W.WorkbenchRolesRejected, psycopg.Error)):
            W.apply_members(back, members, database_url_file=w['configurator'])
        assert roles_version(w, tenant) == one['manifest_version']
    W.apply_members(two, members, database_url_file=w['configurator'])  # more successors: a new, higher version
    assert roles_version(w, tenant) == two['manifest_version']


def test_the_preview_command_reads_the_lineage_and_writes_nothing(workbench, tmp_path):
    w = workbench
    members = members_file((w['owner'], 'owner'))
    path = tmp_path / 'members.json'
    path.write_text(json.dumps(members))
    before = w['admin'].execute('select count(*) from control.nexloop_workbench_configurations').fetchone()[0]
    out = subprocess.run([sys.executable, str(ROOT / 'scripts/deploy/workbench_roles.py'), '--roles', str(ROOT / 'deploy/authorization/workbench-roles.v1.json'),
                          '--members', str(path), '--preview', '--configurator-dsn-file', str(w['configurator'])], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    shown = json.loads(out.stdout)
    assert shown['refused'] == [] and shown['manifest_version'] == ROLES['manifest_version']
    assert shown['effective_manifest_version'] == W.follow_version(ROLES['manifest_version'], sum(len(v) for v in shown['added'].values()))
    assert w['admin'].execute('select count(*) from control.nexloop_workbench_configurations').fetchone()[0] == before


def test_a_lower_stage_manifest_with_more_successors_is_refused_before_writing(workbench, tmp_path, monkeypatch):
    """L6 W4 on PostgreSQL: applied k 1 with stage s 2; then s 1 with k 2 would be a higher version (121 > 112) - refused, nothing written."""
    w = workbench
    members = members_file((w['owner'], 'owner'))
    tenant = members['tenant_id']
    staged = W.with_stage_owner_actions(ROLES, STAGE, marker(tmp_path, 'stage'))
    high = W.validate_roles({**staged, 'manifest_version': ROLES['manifest_version'] * 1000 + 2})
    first = W.with_follow(high, lineage(2))
    W.apply_members(first, members, database_url_file=w['configurator'])
    lower = W.with_follow(staged, lineage(2, 3))
    assert lower['manifest_version'] > first['manifest_version']
    with pytest.raises(W.WorkbenchRolesRejected, match='stage_manifest_lowered'):
        W.apply_members(lower, members, database_url_file=w['configurator'])
    assert roles_version(w, tenant) == first['manifest_version']
