"""ADR-048 G1: signed keeper, restricted PG role, and actual synthetic Host file removal."""
from datetime import timedelta

import pytest

from test_erasure_pg import (act, commitments, erasing, erasure_port, execution_plan, fault,  # noqa: F401
                            governed_effect_executor, identity, keeper, request, uow, pytestmark)
from test_host_run_purge import synthetic_purge_host  # noqa: F401
from test_retention_expiry_pg import NOW, run, TENANT
from nexloop_eios.plan_reevaluation import PlanUnavailable


def purge_item(admin, run_id):
    return admin.execute('select state, reason from runtime.nexloop_run_purge_items where run_id=%s', (run_id,)).fetchone()


def write_run(root, run_id):
    directory=root/run_id
    directory.mkdir(mode=0o700)
    (directory/'runtime.sqlite').write_bytes(b'synthetic runtime contents')
    return directory


@pytest.mark.parametrize('prior_expiry', [False, True])
def test_confirmed_synthetic_erasure_waits_for_its_own_host(erasing, admin, synthetic_purge_host, caplog, prior_expiry):
    root, synthetic, _, _=synthetic_purge_host
    consumer=erasing['consumer']
    admin.execute("""insert into control.nexloop_consumer_personas(tenant_id,world,consumer_id,persona,revision,updated_by)
        values(%s,'real',%s,'synthetic',1,'test')""",(TENANT,consumer))
    run_id=run(admin,'succeeded',NOW()-timedelta(days=31 if prior_expiry else 0),lane='synthetic')
    fault(admin,"""update runtime.jobs set normalized_input=jsonb_build_object('run_command',jsonb_build_object('consumer_ref',%s::text))
        where job_id=(select task_id from authz.nexloop_runtime_run_bindings where run_id=%s)""",('consumer:'+consumer,run_id))
    directory=write_run(root,run_id)
    reason='retention_expiry' if prior_expiry else 'consumer_erasure'
    if prior_expiry:
        assert keeper(erasing).run_once()['synthetic_runs_unconfigured']==1
        assert purge_item(admin,run_id)==('pending',reason)
    with admin.transaction():
        waiting=admin.execute('select runtime.nexloop_consumer_erasure_requested(%s,%s,%s,%s)',
                              (TENANT,'real',consumer,'synthetic-purge')).fetchone()[0]
    assert waiting['state']=='pending_confirmation'
    act(erasing['owner_actions'],'erase_consumer','confirm-synthetic',consumer_id=consumer,reason='确认合成顾客删除')
    assert request(admin,consumer)[1]=='settling'

    operations_calls=[]
    def absent_on_operations(value):
        operations_calls.append(value)
        return 'absent'

    summary=keeper(erasing,host=absent_on_operations).run_once()
    assert summary['synthetic_runs_unconfigured']==1
    assert 'synthetic purge host unconfigured' in caplog.text
    assert operations_calls==[] and directory.is_dir()
    assert purge_item(admin,run_id)==('pending',reason)
    assert request(admin,consumer)[1]=='purging'
    with pytest.raises(PlanUnavailable):
        erasure_port(erasing).run_purged(run_id,'operations','absent')
    assert purge_item(admin,run_id)==('pending',reason)

    worker=keeper(erasing,host=absent_on_operations,synthetic_host=synthetic)
    assert worker.run_once()['runs_purged']==1 and operations_calls==[]
    assert not directory.exists() and purge_item(admin,run_id)==('purged',reason)
    assert request(admin,consumer)[1]=='purging'
    worker.run_once()
    assert request(admin,consumer)[1]=='completed'


def test_expiry_uses_enrollment_and_audits_missing_lane(erasing, admin, synthetic_purge_host):
    root, synthetic, _, _=synthetic_purge_host
    aged=NOW()-timedelta(days=31)
    synthetic_run=run(admin,'succeeded',aged,lane='synthetic')
    operations_run=run(admin,'succeeded',aged,lane='operations')
    legacy_run=run(admin,'succeeded',aged)
    directory=write_run(root,synthetic_run)
    operations_calls=[]
    def operations(value):
        operations_calls.append(value)
        return 'absent'

    # Queue expiry with the Host unavailable, then verify both cross-lane acknowledgements fail.
    erasing_keeper=keeper(erasing)
    assert erasing_keeper.run_once()['synthetic_runs_unconfigured']==1
    for run_id,lane in [(operations_run,'synthetic'),(legacy_run,'synthetic'),(synthetic_run,'operations')]:
        assert purge_item(admin,run_id)==('pending','retention_expiry')
        with pytest.raises(PlanUnavailable):
            erasure_port(erasing).run_purged(run_id,lane,'absent')
    assert keeper(erasing,host=operations,synthetic_host=synthetic).run_once()['runs_purged']==3
    assert set(operations_calls)=={operations_run,legacy_run}
    assert not directory.exists()
    for run_id in (synthetic_run,operations_run,legacy_run):
        assert purge_item(admin,run_id)==('purged','retention_expiry')
    assert admin.execute("""select payload from runtime.audit_events
        where action='nexloop.erasure.run_purge_lane_missing'""").fetchall()==[({'run_id':legacy_run,'lane':'operations'},)]


def test_residual_check_deletes_only_already_purged_synthetic_rows(erasing, admin, synthetic_purge_host):
    root, synthetic, _, _=synthetic_purge_host
    targets=[run(admin,'succeeded',NOW(),lane=lane) for lane in ('synthetic','synthetic','operations')]
    residual, pending, unrelated=[write_run(root,run_id) for run_id in targets]
    for run_id,state in zip(targets,('purged','pending','purged')):
        admin.execute("""insert into runtime.nexloop_run_purge_items(tenant_id,world,run_id,request_ref,reason,state)
            values(%s,'real',%s,'erasure:test','consumer_erasure',%s)""",(TENANT,run_id,state))
    worker=keeper(erasing,synthetic_host=synthetic)
    assert worker.check_synthetic_residuals()=={'residual_checked':1,'residual_deleted':1,'residual_failed':0}
    assert not residual.exists() and pending.is_dir() and unrelated.is_dir()
    assert admin.execute("""select payload from runtime.audit_events
        where action='nexloop.erasure.run_purge_residual_checked'""").fetchall()==[
            ({'run_id':targets[0],'lane':'synthetic','outcome':'purged'},)]
    assert worker.check_synthetic_residuals()=={'residual_checked':1,'residual_deleted':0,'residual_failed':0}
    assert purge_item(admin,targets[0])==('purged','consumer_erasure')
