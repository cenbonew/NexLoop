"""NX-030: metrics snapshot, alert rules and evaluator, workbench reads and the read-only loopback export (0151).

Real PostgreSQL, real workbench login cookies (slice 1 fixture), a real alert-evaluator service credential on the domain-worker
role, the real configurator for the rule file and the real nexloop_metrics role. State is seeded by admin as synthetic operational
rows (refusals, a dead-lettered feed item, an escalation, a breached commitment exception) plus process samples written through
the sample function; the evaluation itself is the production SQL.
"""
import hashlib
import secrets
import threading
import urllib.request
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo
from psycopg.types.json import Jsonb
from eios.authz.operations import Operation
from eios.authz.resources import ResourceType

from multi_authority_fixture import seed_multi_authority
from nexloop_eios.assembly import open_core
from nexloop_eios.authorization import authenticate_service
from nexloop_eios.observability import (AlertEvaluator, AlertRulesRejected, GUARD, GuardTimings, apply_rules, load_rules, record_sample,
    render_prometheus, serve_export, validate_rules)
from test_workbench_read_pg import (TENANT, browser_business, conversations, identity, private, provision, published_action, uow, workbench,
    workbench_login)

RULES = Path(__file__).resolve().parents[1] / 'deploy/configuration/alert-rules.v1.json'
RAW = '请不要再给我发短信了'


@pytest.fixture
def observed(workbench, admin, pg, tmp_path):
    w = workbench
    provision(w)
    assert apply_rules(load_rules(RULES), TENANT, database_url_file=w['configurator'])['configured'] is True
    with open_core(make_conninfo(pg, user='nexloop_domain_worker')) as pool:
        session, token = seed_multi_authority(admin, pool, [('eios:action:nexloop.alert.evaluate:1', ResourceType.ACTION, Operation.EXECUTE)],
            identity_suffix='-alert-evaluator')
        evaluator = lambda: AlertEvaluator(pool, authenticate_service(pool, token, world='real'), w['f']['reader'].signer).run_once()
        yield dict(w=w, admin=admin, pg=pg, evaluate=evaluator, domain=pool)


def seed_state(admin, f):
    consumer, conversation, message = f['consumer'], 'c' * 64, 'd' * 64
    admin.execute("insert into runtime.nexloop_dispatch_refusals(tenant_id,world,path,code,intent_id) values(%s,'real','effect','NXB01',%s)", (TENANT, uuid.uuid4()))
    admin.execute("insert into runtime.nexloop_work_feed(tenant_id,world,feed,item_key,payload,status,last_code) values(%s,'real','claim-match','synthetic-item','{}','dead_lettered','matcher_failed')", (TENANT,))
    admin.execute("insert into control.nexloop_reply_escalations(tenant_id,world,message_id,conversation_id,consumer_id,reason,detail) values(%s,'real',%s,%s,%s,'fallback_failed','{}')",
        (TENANT, message, conversation, consumer))
    admin.execute("insert into runtime.nexloop_commitment_exceptions(tenant_id,world,subject_ref,consumer_id,reason,detail) values(%s,'real',%s,%s,'breached','{}')",
        (TENANT, 'commitment:' + 'e' * 64, consumer))


def test_snapshot_is_codes_counts_and_ages_never_raw_text(observed):
    o = observed
    w, admin = o['w'], o['admin']
    seed_state(admin, w['f'])
    record_sample(w['f']['reader'].pool, 'guard', 'runtime-guard', {'calls': 100, 'timeouts': 3, 'errors': 0, 'p50_ms': 40, 'p95_ms': 1700, 'max_ms': 2300})
    with w['client']() as client:
        assert workbench_login(client, w['owner']).status_code == 200
        response = client.get('/api/v1/workbench/metrics')
        assert response.status_code == 200 and RAW not in response.text
        m = response.json()
        assert m['refusals']['last_5m'] == {'NXB01': 1} and m['replies']['escalations_last_hour'] == {'fallback_failed': 1}
        assert m['commitments']['exceptions_last_hour'] == {'breached': 1} and m['feeds']['claim-match']['dead_lettered_last_hour'] == 1
        assert m['guard']['status'] == 'ok' and m['guard']['timeout_rate'] == 0.03 and m['guard']['p95_ms_max'] == 1700
        assert m['host'] == {'status': 'unavailable'} and m['backup'] == {'status': 'unavailable'}
        assert m['effects']['unknown']['count'] == 0 and m['connections']['total'] >= 1
        # The overview backlog block is now served (was "unavailable" in slice 1).
        overview = client.get('/api/v1/workbench/overview').json()
        assert overview['backlog']['status'] == 'ok' and overview['backlog']['data']['feeds']['claim-match']['dead_lettered'] == 1
        assert client.get('/api/v1/workbench/metrics?world=test').status_code == 422
    with w['client']() as client:
        assert workbench_login(client, w['customer']).status_code == 200
        assert client.get('/api/v1/workbench/metrics').status_code == 403


def test_feed_counts_split_due_and_scheduled(observed):
    """NX-031 slice 3 (0149): a pending item scheduled for later is not due work; pending stays due + scheduled."""
    admin = observed['admin']
    counts = lambda feed: (lambda f: (f.get('pending', 0), f.get('due', 0), f.get('scheduled', 0)))(
        admin.execute("select runtime.nexloop_metrics_snapshot(%s,'real')->'feeds'", (TENANT,)).fetchone()[0].get(feed) or {})
    before = {feed: counts(feed) for feed in ('commitment-monitor', 'reply-due')}
    for key, offset in (('due-a', '-1 minute'), ('due-b', '-5 seconds'), ('later', '2 days')):
        admin.execute("insert into runtime.nexloop_work_feed(tenant_id,world,feed,item_key,payload,available_at) values(%s,'real','commitment-monitor',%s,'{}',clock_timestamp()+%s::interval)",
                      (TENANT, key, offset))
    admin.execute("insert into runtime.nexloop_work_feed(tenant_id,world,feed,item_key,payload,available_at) values(%s,'real','reply-due','only-later','{}',clock_timestamp()+interval '5 minutes')", (TENANT,))
    delta = lambda feed: tuple(a - b for a, b in zip(counts(feed), before[feed]))
    assert delta('commitment-monitor') == (3, 2, 1) and delta('reply-due') == (1, 0, 1)
    feeds = admin.execute("select runtime.nexloop_metrics_snapshot(%s,'real')->'feeds'", (TENANT,)).fetchone()[0]
    assert feeds['commitment-monitor']['oldest_due_seconds'] >= 0
    assert all(f['pending'] == f['due'] + f['scheduled'] for f in feeds.values())


def test_evaluator_fires_once_deduplicates_resolves_and_waits_for_duration(observed):
    o = observed
    w, admin = o['w'], o['admin']
    seed_state(admin, w['f'])
    record_sample(w['f']['reader'].pool, 'pool', 'synthetic-api', {'requests_waiting': 2, 'pool_size': 4, 'max_size': 4})
    first = o['evaluate']()
    assert first['evaluated'] is True and first['rules_version'] == 1
    events = lambda: admin.execute('select rule_id,coalesce(selector,\'\'),kind from control.nexloop_alert_events order by event_id').fetchall()
    fired = set(events())
    assert {('refusal_budget_exhausted', 'NXB01', 'firing'), ('reply_escalated', 'fallback_failed', 'firing'), ('commitment_breached', 'breached', 'firing'),
            ('feed_dead_letter', 'claim-match', 'firing')} <= fired
    # pool_waiting needs five minutes of breach: breached now, not yet firing.
    assert not any(r == 'pool_waiting' for r, _, _ in fired)
    assert admin.execute("select firing,breached_since is not null from control.nexloop_alert_state where rule_id='pool_waiting'").fetchone() == (False, True)
    # A second pass adds no event (one alert per rule and selector while it lasts).
    o['evaluate']()
    assert len(events()) == len(fired)
    # The dead letter ages out of the one-hour window: resolved once; pool waiting has lasted 6 minutes: fires.
    admin.execute("update runtime.nexloop_work_feed set changed_at=clock_timestamp()-interval '2 hours' where item_key='synthetic-item'")
    admin.execute("update control.nexloop_alert_state set breached_since=clock_timestamp()-interval '6 minutes' where rule_id='pool_waiting'")
    o['evaluate']()
    later = events()[len(fired):]
    assert ('feed_dead_letter', 'claim-match', 'resolved') in later and ('pool_waiting', 'synthetic-api', 'firing') in later
    with w['client']() as client:
        assert workbench_login(client, w['operator']).status_code == 200
        alerts = client.get('/api/v1/workbench/alerts').json()
        assert alerts['real_world_only'] is True and alerts['evaluator']['stale'] is False
        assert {a['rule_id'] for a in alerts['firing']} >= {'refusal_budget_exhausted', 'reply_escalated', 'commitment_breached', 'pool_waiting'}
        assert 'feed_dead_letter' not in {a['rule_id'] for a in alerts['firing']}
        # The human-action audit is the owner's.
        assert client.get('/api/v1/workbench/human-actions').status_code == 403
    with w['client']() as client:
        assert workbench_login(client, w['owner']).status_code == 200
        assert client.get('/api/v1/workbench/conversations/' + w['conversation']['id']).status_code == 200
        audit = client.get('/api/v1/workbench/human-actions').json()['items']
        assert audit[0]['category'] == 'read' and audit[0]['action'] == 'read.conversation' and audit[0]['principal_id'] == w['owner']['principal_id']
        assert RAW not in str(audit)
    # Append-only events.
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        admin.execute('delete from control.nexloop_alert_events')


def test_rules_are_trusted_configuration_only(observed):
    o = observed
    rules = load_rules(RULES)
    # The same version again is a replay; a lower or equal different version is refused.
    assert apply_rules(rules, TENANT, database_url_file=o['w']['configurator'])['replay'] is True
    changed = {**rules, 'rules': rules['rules'][:3]}
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        apply_rules(changed, TENANT, database_url_file=o['w']['configurator'])
    for broken in ({**rules, 'rules': [{**rules['rules'][0], 'condition': 'lt'}]}, {**rules, 'rules': [{**rules['rules'][0], 'metric': 'queues.*'}]},
                   {**rules, 'rules': rules['rules'] + [rules['rules'][0]]}, {**rules, 'schema_version': 'x'}):
        with pytest.raises(AlertRulesRejected):
            validate_rules(broken)
    with psycopg.connect(make_conninfo(o['pg'], user='nexloop_api')) as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute("select control.nexloop_configure_alert_rules('00000000-0000-4000-8000-00000000000a','{}'::jsonb)")
    with psycopg.connect(make_conninfo(o['pg'], user='nexloop_api')) as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute("select authz.nexloop_alert_evaluate('x','real','{}','x','{}')")


def test_samples_accept_numbers_only(observed):
    pool = observed['w']['f']['reader'].pool
    for kind, sample in [('guard', {'calls': 'many'}), ('guard', {'note': 1}), ('disk', {'calls': 1}), ('pool', {'requests_waiting': RAW})]:
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            record_sample(pool, kind, 'synthetic', sample)
    timings = GuardTimings()
    for ms in [10] * 98 + [1999, 2500]:
        timings.observe(ms)
    sample, _ = timings.drain()
    assert {k: v for k, v in sample.items() if not k.startswith('h_')} == {'calls': 100, 'timeouts': 1, 'errors': 0, 'p50_ms': 10.0, 'p95_ms': 10.0, 'max_ms': 2500.0}
    assert sum(v for k, v in sample.items() if k.startswith('h_')) == 100  # AT-060 5A histogram
    assert timings.drain()[0] is None and GUARD is not None


def test_read_only_metrics_role_and_loopback_export(observed, tmp_path):
    o = observed
    admin, pg = o['admin'], o['pg']
    seed_state(admin, o['w']['f'])
    dsn = private(tmp_path, 'metrics-dsn', make_conninfo(pg, user='nexloop_metrics'))
    with psycopg.connect(make_conninfo(pg, user='nexloop_metrics')) as db:
        for statement in ('select * from runtime.nexloop_dispatch_refusals', 'select * from ontology.objects', 'select * from runtime.nexloop_conversation_messages'):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                db.execute(statement)
            db.rollback()
        exported = db.execute('select authz.nexloop_metrics_export()').fetchone()[0]
    # NX-041 S1: exactly real and test per tenant ('simulation' is not a world; no sim world is registered here).
    assert {s['world'] for s in exported if s['tenant_id'] == TENANT} == {'real', 'test'} and all(s['world'] in ('real', 'test') for s in exported)
    with psycopg.connect(make_conninfo(pg, user='nexloop_api')) as db, pytest.raises(psycopg.errors.InsufficientPrivilege):
        db.execute('select authz.nexloop_metrics_export()')
    text = render_prometheus(exported)
    assert f'nexloop_refusals_last_5m{{key="NXB01",tenant="{TENANT}",world="real"}} 1' in text and RAW not in text
    server = serve_export(dsn, _free_port())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        body = urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/internal/metrics', timeout=5).read().decode()
        assert '# TYPE nexloop_refusals_last_5m gauge' in body and 'NXB01' in body and RAW not in body
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/metrics', timeout=5)
    finally:
        server.shutdown()
        server.server_close()


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def test_doctor_observability_gate(observed, tmp_path):
    import json as _json
    import subprocess
    import sys
    from nexloop_eios.doctor import observability
    o = observed
    dsn = private(tmp_path, 'metrics-dsn', make_conninfo(o['pg'], user='nexloop_metrics'))
    before = observability(dsn, RULES)
    assert before['checks']['metrics_export'] is True and before['checks']['alert_evaluator_recent'] is False
    record_sample(o['w']['f']['reader'].pool, 'pool', 'synthetic-api', {'requests_waiting': 0, 'pool_size': 2, 'max_size': 4})
    o['evaluate']()
    after = observability(dsn, RULES)
    assert all(after['checks'].values()), after
    assert after['details']['observability']['backup'] == ['unavailable']
    result = subprocess.run([sys.executable, '-m', 'nexloop_eios.doctor', '--observability', '--metrics-database-url-file', str(dsn), '--alert-rules', str(RULES)],
        capture_output=True, text=True, timeout=60)
    assert result.returncode == 0 and _json.loads(result.stdout)['foundation_checks_passed'] is True and 'password' not in result.stdout
    wrong = private(tmp_path, 'api-dsn', make_conninfo(o['pg'], user='nexloop_api'))
    assert observability(wrong, RULES)['checks']['metrics_export'] is False  # only the read-only metrics role is accepted


def test_maintain_rolls_only_recent_hours_in_one_pass(observed):
    # Alert-evaluate timeout (2026-10-18): maintain re-rolls from the newest stored hour minus one, not all 7 days, and its
    # rollup matches the per-key max/sum of the samples.
    admin = observed['admin']
    admin.execute('delete from runtime.nexloop_process_sample_hours')
    admin.execute('delete from runtime.nexloop_process_samples')
    insert = ("insert into runtime.nexloop_process_samples(kind,service,instance,window_start,window_seconds,sample) "
              "values('relay_step','claim','i1',date_trunc('hour',clock_timestamp())-%s::interval+interval '5 minutes',60,%s)")
    for ago, sample in [('3 hours', {'calls': 2, 'max_ms': 5}), ('3 hours', {'calls': 3, 'max_ms': 9, 'h_4': 1}), ('1 hour', {'calls': 7, 'ok': True})]:
        admin.execute(insert, (ago, Jsonb(sample)))
    admin.execute("insert into runtime.nexloop_process_samples(kind,service,instance,window_start,window_seconds,sample) "
                  "values('relay_step','claim','i1',date_trunc('hour',clock_timestamp())+interval '1 second',60,'{\"calls\":1}')")
    assert admin.execute('select runtime.nexloop_observability_maintain()').fetchone()[0]['rolled'] == 2
    rows = admin.execute("select clock_timestamp()-hour>interval '2 hours',samples,summary from runtime.nexloop_process_sample_hours order by hour").fetchall()
    assert rows == [(True, 2, {'max': {'calls': 5 - 2, 'max_ms': 9, 'h_4': 1}, 'sum': {'calls': 5, 'max_ms': 14, 'h_4': 1}}),
                    (False, 1, {'max': {'calls': 7}, 'sum': {'calls': 7}})]
    # The 3-hour-old rollup is older than newest-minus-one-hour: a second pass leaves it alone.
    admin.execute("update runtime.nexloop_process_sample_hours set samples=99 where clock_timestamp()-hour>interval '2 hours'")
    assert admin.execute('select runtime.nexloop_observability_maintain()').fetchone()[0]['rolled'] == 1
    assert admin.execute('select array_agg(samples order by hour) from runtime.nexloop_process_sample_hours').fetchone()[0] == [99, 1]


def test_staged_candidates_without_merge_configuration_block_and_rule_v5(observed, tmp_path):
    # Claim-matcher idle (2026-10-18): the 0216 candidates block, alert-rules v5 and the doctor check.
    from nexloop_eios.doctor import observability
    o, v5 = observed, RULES.parent / 'alert-rules.v5.json'
    rule = next(r for r in load_rules(v5)['rules'] if r['rule_id'] == 'candidates_without_merge_configuration')
    assert (rule['metric'], rule['severity'], rule['for_seconds']) == ('candidates.staged_without_configuration', 'warning', 600)
    assert apply_rules(load_rules(v5), TENANT, database_url_file=o['w']['configurator'])['configured'] is True
    snapshot = lambda: o['admin'].execute("select runtime.nexloop_metrics_snapshot(%s,'real')->'candidates'", (TENANT,)).fetchone()[0]
    o['admin'].execute('delete from ontology.nexloop_merge_configurations where tenant_id=%s', (TENANT,))
    assert snapshot() == {'staged': 0, 'merge_configuration_active': False, 'staged_without_configuration': 0}
    o['admin'].execute("""insert into ontology.nexloop_candidate_definitions(tenant_id,world,candidate_id,kind,dedupe_key,candidate,dependent_claims)
        values(%s,'real',%s,'vocabulary_value',%s,'{}',array['claim-1'])""", (TENANT, str(uuid.uuid4()), 'f' * 64))
    assert snapshot() == {'staged': 1, 'merge_configuration_active': False, 'staged_without_configuration': 1}
    dsn = private(tmp_path, 'metrics-dsn', make_conninfo(o['pg'], user='nexloop_metrics'))
    report = observability(dsn, v5)
    assert report['checks']['candidates_glueable'] is False and report['details']['observability']['merge_configuration_missing'] == [TENANT]
    assert o['evaluate']()['rules_version'] == 5


def test_api_samples_and_the_snapshot_api_block_merge_every_process(observed):
    """EIOS gap E4 (0323): kind 'api' per request class; the snapshot merges every API process's histogram (the load report's
    caliber) into p50/p95 per class with error and slow rates. Only read/write and the fixed keys are accepted."""
    import importlib.util
    import random
    from nexloop_eios.observability import API_SLOW_MS, ApiTimings
    spec = importlib.util.spec_from_file_location('load_report', Path(__file__).resolve().parents[1] / 'scripts/load/report.py')
    report = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(report)
    pool, admin = observed['w']['f']['reader'].pool, observed['admin']
    one, two = ApiTimings(), ApiTimings()
    for ms in [20] * 99 + [800]:
        one.observe('GET', 200, ms)
    for ms in [30] * 50 + [700] * 49:
        two.observe('GET', 200, ms)
    two.observe('HEAD', 503, 40)
    one.observe('POST', 201, 120)
    samples = {}
    for instance, timings in (('api-1:1', one), ('api-2:2', two)):
        drained, _ = timings.drain()
        for request_class, sample in drained.items():
            record_sample(pool, 'api', request_class, sample, instance=instance)
            samples.setdefault(request_class, []).append(sample)
    assert 'timeouts' not in samples['read'][0] and samples['read'][1]['slow'] == 49 and samples['read'][1]['errors'] == 1
    api = admin.execute("select runtime.nexloop_metrics_snapshot(%s,'real')->'api'", (TENANT,)).fetchone()[0]
    assert api['status'] == 'ok' and set(api['classes']) == {'read', 'write'}
    merged = {}
    for sample in samples['read']:
        for key, value in sample.items():
            if key.startswith('h_'):
                merged[int(key[2:])] = merged.get(int(key[2:]), 0) + value
    read = api['classes']['read']
    assert read['calls'] == 200 and float(read['p95_ms']) == report.histogram_quantile(merged, 0.95) and float(read['p95_ms']) >= API_SLOW_MS
    assert float(read['p50_ms']) == report.histogram_quantile(merged, 0.5)
    assert float(read['slow_rate']) == round(50 / 200, 4) and float(read['error_rate']) == round(1 / 200, 4)
    assert api['classes']['write']['calls'] == 1 and float(api['classes']['write']['slow_rate']) == 0
    # The SQL quantile is the report's, on any histogram.
    rng = random.Random(61)
    for _ in range(20):
        counts = {rng.randrange(0, 117): rng.randrange(1, 50) for _ in range(rng.randrange(1, 12))}
        for q in (0.5, 0.95, 0.99):
            got = admin.execute('select runtime.nexloop_histogram_quantile(%s,%s::numeric)', (Jsonb({f'h_{i}': n for i, n in counts.items()}), q)).fetchone()[0]
            assert float(got) == report.histogram_quantile(counts, q), (counts, q)
    assert admin.execute("select runtime.nexloop_histogram_quantile('{}'::jsonb,0.95)").fetchone()[0] is None
    text = render_prometheus([admin.execute("select runtime.nexloop_metrics_snapshot(%s,'real')", (TENANT,)).fetchone()[0]])
    assert 'nexloop_api_classes_p95_ms{key="read"' in text and 'nexloop_api_classes_slow_rate{key="write"' in text
    for service, sample in [('admin', {'calls': 1}), ('read', {'timeouts': 1}), ('read', {'calls': 'many'}), ('read', {'route': 1})]:
        with pytest.raises(psycopg.errors.InvalidParameterValue):
            record_sample(pool, 'api', service, sample)


@pytest.mark.parametrize('registered', [False, True], ids=['no-claimant', 'claimant-not-leasing'])
def test_stalled_synthetic_job_fires_without_a_lease(observed, registered):
    o = observed
    admin = o['admin']
    rules = load_rules(RULES.with_name('alert-rules.v41.json'))
    assert apply_rules(rules, TENANT, database_url_file=o['w']['configurator'])['configured']
    if registered:
        from nexloop_eios.trusted_configuration import configurator_connection
        with configurator_connection(o['w']['configurator']) as db:
            db.execute("select control.nexloop_queue_claimant_register(%s,'real','synthetic',%s)",
                       (TENANT, 'nexloop-service-synthetic-runtime-worker-principal'))
    assert admin.execute("""select count(*) from control.nexloop_queue_claimants
        where tenant_id=%s and world='real' and queue='synthetic' and revoked_at is null""", (TENANT,)).fetchone()[0] == int(registered)
    def evaluate():
        assert o['evaluate']()['rules_version'] == 41
        return admin.execute("""select firing from control.nexloop_alert_state
            where tenant_id=%s and world='real' and rule_id='synthetic_queue_stalled'""", (TENANT,)).fetchall()
    assert evaluate() == []
    job = str(uuid.uuid4())
    admin.execute("""insert into runtime.invocations(invocation_id,tenant_id,capability_name,capability_version,
        actor_id,trace_id,request_id,correlation_id,input_digest,status,job_id,created_at,updated_at)
        values(%s,%s,'NexLoop.queue.synthetic','1','fixture','fixture','fixture','fixture','fixture','pending',%s,now(),now())""",
                  (job, TENANT, job))
    admin.execute("""insert into runtime.jobs(job_id,invocation_id,tenant_id,world,queue,capability_name,capability_version,
        capability_type,execution_mode,actor_id,trace_id,request_id,normalized_input,plan_snapshot,status,created_at,updated_at,available_at)
        values(%s,%s,%s,'real','synthetic','NexLoop.queue.synthetic','1','runtime','async','fixture','fixture','fixture',
               '{}','{}','pending',now()-interval '11 minutes',now(),now()-interval '11 minutes')""", (job, job, TENANT))
    assert evaluate() == [(True,)]
    admin.execute("update runtime.jobs set status='succeeded' where job_id=%s", (job,))
    assert evaluate() == [(False,)]


def test_unknown_machine_prefix_warning_at_51(observed):
    admin = observed['admin']
    rules = load_rules(RULES.with_name('alert-rules.v42.json'))
    assert apply_rules(rules, TENANT, database_url_file=observed['w']['configurator'])['configured']
    # An expired UTC bucket must not tip fifty current refusals over the threshold.
    admin.execute("""insert into runtime.nexloop_machine_call_counts(day,tenant_id,outcome,calls)
                     values ((now() at time zone 'UTC')::date-2,null,'denied',1)""")
    for expected, additional in (([], 50), ([('machine_unknown_prefix_denials', 51)], 1)):
        for _ in range(additional):
            assert admin.execute('select authz.nexloop_machine_admit(%s,%s)',
                                 ('unknownkeyxx', '0' * 64)).fetchone()[0] == {'status': 'denied'}
        assert observed['evaluate']()['rules_version'] == 42
        assert admin.execute("""select rule_id,last_value from control.nexloop_alert_state
            where tenant_id=%s and world='real' and firing and rule_id in (%s,%s)""",
                             (TENANT, 'machine_key_denials', 'machine_unknown_prefix_denials')).fetchall() == expected
