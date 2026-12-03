"""ADR-024 / 11_DEPLOYMENT §6: declared PG pools <= 60 and server max_connections >= 80, checked before start."""
import copy,ipaddress,json,os,re,subprocess,sys
from pathlib import Path
import psycopg
import pytest
import yaml
from nexloop_eios import connection_budget as budget
from nexloop_eios.runtime_worker import _arguments,backend_pool_max,guard_pool_max

ROOT=Path(__file__).resolve().parents[1]
STAGE=ROOT/'deploy/stage'
DOCUMENT=json.loads((STAGE/'connection-budget.v1.json').read_text())


def runtime(document):return next(s for s in document['services'] if s['name']=='runtime-worker')


def test_declared_stage_budget_is_within_policy():
    result=budget.evaluate(DOCUMENT,max_connections=80)
    assert result['details']['synthetic_services']['runtime-worker-synthetic'] == 2
    assert result['details']['missing_services'] == []
    assert result['passed'], result['details']
    assert result['details']['services']['runtime-worker']==2+4*4


def test_dispatch_loops_share_the_dispatcher_pool_and_stay_within_the_host_limit():
    # NX-031: N loops add no pool; processes x dispatch_loops may not exceed the Agent Host deployment limit (ADR-022 §4).
    result=budget.evaluate(DOCUMENT)
    assert result['checks']['runtime_dispatch_loops'] and result['details']['runtime_dispatch_loops']==4==result['details']['host_active_runs_limit']
    for change in ({'dispatch_loops':5},{'processes':2}):
        document=copy.deepcopy(DOCUMENT);runtime(document).update(change)
        over=budget.evaluate(document)
        assert not over['checks']['runtime_dispatch_loops'] and not over['passed']
    document=copy.deepcopy(DOCUMENT);runtime(document)['dispatch_loops']=1
    assert budget.evaluate(document)['details']['services']['runtime-worker']==2+4*4


def test_runtime_worker_single_process_counts_only_the_guard_pool():
    entry=dict(runtime(DOCUMENT),guard_workers=1)
    assert budget.service_connections(entry)==entry['guard_pool_max']


@pytest.mark.parametrize('max_connections,passed',[(80,True),(100,True),(79,False),(None,True)])
def test_max_connections_floor(max_connections,passed):
    result=budget.evaluate(DOCUMENT,max_connections=max_connections)
    assert ('max_connections' in result['checks']) == (max_connections is not None)
    assert result['checks'].get('max_connections', True) is passed


def test_total_over_sixty_fails():
    baseline = budget.evaluate(DOCUMENT)['details']['application_pool_total']
    document=copy.deepcopy(DOCUMENT);runtime(document)['guard_workers']=5
    result=budget.evaluate(document)
    assert not result['passed'] and result['details']['application_pool_total']==baseline+4


def relay(document):return next(s for s in document['services'] if s['name']=='message-relay')


def test_the_semantic_read_pool_is_counted_per_process():
    """NX-038 E3 wiring (L6 review 5.1): a declared semantic_read_pool_max adds processes x that to the service and the total; the
    stage budget declares one per relay process (dispatcher 2026-10-22)."""
    baseline = budget.evaluate(DOCUMENT)['details']['application_pool_total']
    assert relay(DOCUMENT)['semantic_read_pool_max'] == 1
    document=copy.deepcopy(DOCUMENT);relay(document)['semantic_read_pool_max']=0
    assert budget.evaluate(document)['details']['application_pool_total']==baseline-2
    relay(document)['semantic_read_pool_max']=2
    result=budget.evaluate(document)
    assert result['details']['services']['message-relay']==2*(2+2) and result['details']['application_pool_total']==baseline+2
    assert not result['passed'] and result['checks']['application_pool_total'] is False


@pytest.mark.parametrize('mutate',[
    lambda d:relay(d).update(semantic_read_pool_max=5),
    lambda d:relay(d).update(semantic_read_pool_max=-1),
    lambda d:relay(d).update(semantic_read_pool_max='1'),
    lambda d:runtime(d).update(semantic_read_pool_max=1),                     # not on the runtime worker entry
    lambda d:d.update(schema='nexloop.connection-budget.v0'),
    lambda d:d.update(services=[]),
    lambda d:d['services'].append(dict(d['services'][0])),                     # duplicate name
    lambda d:d['services'][0].update(processes=0),
    lambda d:d['services'][0].update(pool_max='4'),
    lambda d:d['services'][0].update(pool_max=4,extra=1),                      # unexpected field
    lambda d:d['services'][0].update(name='API Server'),
    lambda d:runtime(d).update(guard_pool_max=1),                              # admits no guard request
    lambda d:runtime(d).update(guard_workers=17),
    lambda d:runtime(d).pop('dispatcher_pool_max'),
    lambda d:runtime(d).pop('dispatch_loops'),
    lambda d:runtime(d).update(dispatch_loops=0),
    lambda d:runtime(d).update(dispatch_loops=17),
    lambda d:runtime(d).update(pool_max=4),                                    # mixed shapes
])
def test_invalid_budget_documents_are_refused(mutate):
    document=copy.deepcopy(DOCUMENT);mutate(document)
    with pytest.raises(budget.BudgetInvalid):budget.evaluate(document)


def private(path,value):
    path.write_text(value);path.chmod(0o600);return path


def doctor(*arguments):
    return subprocess.run([sys.executable,'-m','nexloop_eios.doctor',*arguments],capture_output=True,text=True,timeout=60,
        env={k:v for k,v in os.environ.items() if not k.startswith(('DATABASE_','NEXLOOP_DATABASE'))})


@pytest.mark.pg_empty  # starts from an empty cluster (tests/conftest.py)
def test_doctor_budget_gate_against_real_postgres(pg,tmp_path):
    dsn=private(tmp_path/'dsn',pg)
    passed=doctor('--budget-only','--connection-budget',str(STAGE/'connection-budget.v1.json'),'--database-url-file',str(dsn))
    report=json.loads(passed.stdout)
    assert passed.returncode==0,report
    assert report['checks']=={'connection_budget_file':True,'connection_budget_total':True,'connection_budget_services':True,'runtime_dispatch_loops':True,
                               'max_connections':True,'database_configuration':True,'simulation_connection_budget_total':True,'synthetic_connection_budget_total':True,'server_capacity':True}
    assert report['details']['connection_budget']['max_connections']>=80 and pg not in passed.stdout+passed.stderr
    # ADR-037 (L6 review 1.1): the superuser reserve is the server's own value, read by the doctor.
    with psycopg.connect(pg) as c:
        assert report['details']['connection_budget']['superuser_reserved']==int(c.execute('show superuser_reserved_connections').fetchone()[0])
    sim=copy.deepcopy(DOCUMENT);simulation(sim)['sim-runtime-worker']['guard_pool_max']=4
    report=json.loads(doctor('--budget-only','--connection-budget',str(private(tmp_path/'sim.json',json.dumps(sim))),'--database-url-file',str(dsn)).stdout)
    assert report['checks']['simulation_connection_budget_total'] is False and report['checks']['connection_budget_total'] is True
    over=copy.deepcopy(DOCUMENT);runtime(over)['guard_workers']=10
    failed=doctor('--budget-only','--connection-budget',str(private(tmp_path/'over.json',json.dumps(over))),'--database-url-file',str(dsn))
    assert failed.returncode==1 and json.loads(failed.stdout)['checks']['connection_budget_total'] is False
    # NX-031 D7: a long-running service missing from the budget fails the gate even when the sum is within the limit.
    partial=copy.deepcopy(DOCUMENT);partial['services']=[s for s in partial['services'] if s['name']!='outbound-recorder']
    missing=doctor('--budget-only','--connection-budget',str(private(tmp_path/'partial.json',json.dumps(partial))),'--database-url-file',str(dsn))
    report=json.loads(missing.stdout)
    assert missing.returncode==1 and report['checks']['connection_budget_services'] is False and report['checks']['connection_budget_total'] is True
    assert report['details']['connection_budget']['missing_services']==['outbound-recorder']
    # NX-031: more dispatch loops than the Agent Host deployment limit fail the gate (no extra connection is counted).
    loops=copy.deepcopy(DOCUMENT);runtime(loops)['dispatch_loops']=5
    report=json.loads(doctor('--budget-only','--connection-budget',str(private(tmp_path/'loops.json',json.dumps(loops))),'--database-url-file',str(dsn)).stdout)
    assert report['checks']['runtime_dispatch_loops'] is False and report['checks']['connection_budget_total'] is True
    broken=doctor('--budget-only','--connection-budget',str(private(tmp_path/'broken.json','{')),'--database-url-file',str(dsn))
    assert broken.returncode==1 and json.loads(broken.stdout)['checks']['connection_budget_file'] is False


def test_doctor_budget_gate_fails_without_reachable_database(tmp_path):
    dsn=private(tmp_path/'dsn','host=/nonexistent-nexloop-socket dbname=none user=none connect_timeout=1')
    result=doctor('--budget-only','--connection-budget',str(STAGE/'connection-budget.v1.json'),'--database-url-file',str(dsn))
    assert result.returncode==1 and json.loads(result.stdout)['checks']['max_connections'] is False
    assert doctor('--budget-only').returncode==2  # the gate needs a budget file


def compose_runtime():
    return yaml.safe_load((STAGE/'compose.runtime-worker.example.yaml').read_text())['services']


def flag(command,name):return str(command[command.index(name)+1])


def test_stage_examples_match_the_declared_budget():
    entry=runtime(DOCUMENT)
    services=compose_runtime();worker=services['runtime-worker']
    assert flag(worker['command'],'--guard-workers')==str(entry['guard_workers'])==str(4)
    assert flag(worker['command'],'--dispatcher-pool-max')==str(entry['dispatcher_pool_max'])
    assert worker['environment']['NEX_EIOS_DB_POOL_MAX']==str(entry['guard_pool_max'])
    assert worker['depends_on']=={'runtime-worker-budget':{'condition':'service_completed_successfully'}}
    assert services['runtime-worker-budget']['command'][:3]==['--budget-only','--connection-budget','/etc/nexloop/connection-budget.v1.json']
    unit=(STAGE/'systemd/nexloop-runtime-worker.service.example').read_text()
    assert f"--guard-workers {entry['guard_workers']} " in unit and f"--dispatcher-pool-max {entry['dispatcher_pool_max']} " in unit
    assert flag(worker['command'],'--dispatch-loops')==str(entry['dispatch_loops'])==str(4) and f"--dispatch-loops {entry['dispatch_loops']}\n" in unit
    assert f"Environment=NEX_EIOS_DB_POOL_MAX={entry['guard_pool_max']}" in unit
    assert re.search(r'^ExecStartPre=\S*nexloop-doctor --budget-only --connection-budget ',unit,re.M)
    assert 'KillMode=mixed' in unit and 'TimeoutStopSec=40' in unit and worker['stop_grace_period']=='40s'


DOCUMENTATION_RANGES=('192.0.2.0/24','198.51.100.0/24','203.0.113.0/24')  # RFC 5737


def example_address_allowed(candidate):
    """In stage examples only loopback, the unspecified address (0.0.0.0 in reject rules and container binds) and the RFC 5737
    documentation ranges may appear; private (RFC 1918), shared (100.64/10) and public addresses never do."""
    address=ipaddress.ip_address(candidate)
    return address.is_loopback or address.is_unspecified or any(address in ipaddress.ip_network(n) for n in DOCUMENTATION_RANGES)


def test_stage_examples_contain_no_real_addresses():
    for path in STAGE.rglob('*'):
        if not path.is_file():continue
        text=path.read_text()
        for candidate in re.findall(r'\b\d{1,3}(?:\.\d{1,3}){3}\b',text):
            assert example_address_allowed(candidate),f'{path.name}: {candidate}'
        assert not re.search(r'\b[a-z0-9-]+\.(?:lan|local|internal|home)\b',text),path.name


def test_the_address_rule_still_refuses_private_shared_and_public_addresses():
    # Built from integers so that no private or shared address literal is tracked (the publication scan refuses them).
    def dotted(a,b,c,d):return str(ipaddress.ip_address((a<<24)|(b<<16)|(c<<8)|d))
    refused_addresses=(dotted(10,0,0,1),dotted(10,255,255,254),dotted(172,16,0,1),dotted(172,31,250,7),dotted(192,168,1,1),
                       dotted(100,64,0,1),dotted(100,127,255,254),dotted(8,8,8,8),dotted(1,1,1,1),
                       dotted(192,0,3,1),dotted(198,51,101,1),dotted(203,0,114,1))
    for refused in refused_addresses:
        assert not example_address_allowed(refused),refused
    for allowed in ('127.0.0.1','0.0.0.0','192.0.2.10','198.51.100.200','203.0.113.5'):
        assert example_address_allowed(allowed),allowed


def test_runtime_worker_pool_sizes(monkeypatch,tmp_path):
    base=['--database-url-file','d','--signing-key-file','s','--service-credential-file','c','--artifact-root','a',
        '--host-control-key-file','k','--host-ca-file','ca','--guard-key-file','g','--guard-certificate-file','gc','--guard-tls-key-file','gt',
        '--world','real','--queue','operations','--host-origin','https://127.0.0.1:1','--guard-port','2000']
    monkeypatch.delenv('NEX_EIOS_DB_POOL_MAX',raising=False)
    single=_arguments(base)
    assert (single.guard_workers,single.guard_pool_max,backend_pool_max(single))==(1,4,4)  # unchanged default
    multi=_arguments(base+['--guard-workers','4'])
    assert (multi.dispatcher_pool_max,multi.guard_pool_max,backend_pool_max(multi))==(2,4,2)
    monkeypatch.setenv('NEX_EIOS_DB_POOL_MAX','6')
    assert backend_pool_max(_arguments(base))==6 and _arguments(base+['--guard-workers','4']).guard_pool_max==6
    for value in ('1','33','x',''):
        assert pytest.raises(ValueError,guard_pool_max,{'NEX_EIOS_DB_POOL_MAX':value})
        monkeypatch.setenv('NEX_EIOS_DB_POOL_MAX',value)
        with pytest.raises(SystemExit):_arguments(base)
    monkeypatch.delenv('NEX_EIOS_DB_POOL_MAX')
    for value in ('0','33'):
        with pytest.raises(SystemExit):_arguments(base+['--dispatcher-pool-max',value])
    assert single.dispatch_loops==4 and _arguments(base+['--dispatch-loops','1']).dispatch_loops==1  # NX-031 default = Host default
    for value in ('0','17','x'):
        with pytest.raises(SystemExit):_arguments(base+['--dispatch-loops',value])


def test_every_background_service_is_budgeted_with_the_pool_it_opens():
    """NX-031 D7: each background service process (and the two launchers' API pools) is declared with exactly the pool size
    the code opens by default, so the doctor's sum is the real ceiling."""
    from nexloop_eios import background_services as B
    declared={s['name']:s for s in DOCUMENT['services']}
    for service in B.SERVICES:
        if service in B.ONE_SHOT:  # world-model glossary: --once from a timer, the operations reserve (never in the application budget)
            assert service not in declared;continue
        assert declared[service]=={'name':service,'processes':1,'pool_max':B.POOL_MAX},service
        assert B._parser(service).parse_args(['--database-url-file','x','--signing-key-file','x','--service-credential-file','x',
            '--artifact-root','x','--world','real',*_required(service)]).pool_max==B.POOL_MAX
    assert set(budget.required_services())=={s['name'] for s in DOCUMENT['services']}
    for service in ('plan-reevaluator','reply-guarantor'):
        assert declared[service+'-launcher']=={'name':service+'-launcher','processes':1,'pool_max':B.API_POOL_MAX}
        assert B._parser(service).parse_args(['--database-url-file','x','--signing-key-file','x','--service-credential-file','x','--artifact-root','x',
            '--world','real',*_required(service)]).api_pool_max==B.API_POOL_MAX
    assert (B.POOL_MAX,B.API_POOL_MAX)==(1,2)
    from nexloop_eios import effect_worker,message_relay_cli,outbound_messages
    for name,module in (('action-worker',effect_worker),('message-relay',message_relay_cli),('outbound-recorder',outbound_messages)):
        # Two relays (dispatcher 2026-10-13, budget option B: each with its own vault in the stage Compose).
        # NX-038 E3 wiring (dispatcher 2026-10-22): each relay also budgets one semantic-read connection.
        assert declared[name]=={'name':name,'processes':2 if name=='message-relay' else 1,'pool_max':2,
                                **({'semantic_read_pool_max':1} if name=='message-relay' else {})} and module.POOL_MAX==2,name
    from nexloop_eios import domain_worker
    assert declared['domain-worker']['pool_max']==domain_worker.POOL_MAX==2


def _required(service):
    from nexloop_eios import background_services as B
    extra={'claim-extraction-worker':['--model-env-file','x'],'claim-matcher':['--model-env-file','x','--match-config-file','x'],
        'recall-indexer':['--types-file','x'],'commitment-keeper':['--settings-file','x'],'commercial-recorder':['--settings-file','x'],
        'plan-reevaluator':['--settings-file','x','--api-database-url-file','x','--effect-action','eios:action:x:1',
            *[a for n in B.LAUNCH_CREDENTIALS for a in (f'--{n}-credential-file','x')]],
        'incentive-issuer':['--ledger-directory','x'],'outreach-sender':['--outbox-directory','x'],
        'reply-guarantor':['--policy-file','x','--api-database-url-file','x','--recipe-file','x',*[a for n in B.RELAY_CREDENTIALS for a in (f'--{n}-credential-file','x')]]}
    return extra.get(service,[])


def test_a_missing_long_running_service_fails_the_budget():
    """NX-031 D7: the sum alone is not enough; every long-running service must be declared."""
    for name in budget.required_services():
        document=copy.deepcopy(DOCUMENT);document['services']=[s for s in document['services'] if s['name']!=name]
        result=budget.evaluate(document)
        assert not result['passed'] and result['checks']['all_services_declared'] is False
        assert result['details']['missing_services']==[name]


def test_the_deploy_gate_requires_the_semantic_pool_flag_to_match_the_budget():
    """NX-038 E3 wiring (L6 review 5.1): the relay's --semantic-read-pool-max equals its budget entry (absent = 0)."""
    from nexloop_eios.deploy_checks import compose_budget
    budget_doc = copy.deepcopy(DOCUMENT)
    services = {'relay': {'labels': {'nexloop.budget-service': 'message-relay'}, 'command': ['--pool-max', '2']}}
    compose = {'services': services}
    entry = relay(budget_doc)
    entry.pop('semantic_read_pool_max', None)
    assert 'semantic_read_pool_differs:relay' not in compose_budget(budget_doc, compose)['details']['compose_budget']
    entry['semantic_read_pool_max'] = 1
    assert 'semantic_read_pool_differs:relay' in compose_budget(budget_doc, compose)['details']['compose_budget']
    services['relay']['command'] += ['--semantic-read-pool-max', '1']
    assert 'semantic_read_pool_differs:relay' not in compose_budget(budget_doc, compose)['details']['compose_budget']
    entry.pop('semantic_read_pool_max')
    assert 'semantic_read_pool_differs:relay' in compose_budget(budget_doc, compose)['details']['compose_budget']


# --- ADR-037: the simulation group's own budget (owner 2026-10-22) -------------------------------------------------------------------

def simulation(document):return {s['name']:s for s in document['simulation']['services']}


def test_each_lane_has_its_own_budget_and_all_fit_server_capacity():
    result = budget.evaluate(DOCUMENT, max_connections=80, superuser_reserved=3)
    details = result['details']
    assert result['passed'] and details['application_pool_total'] == 60
    assert details['simulation_services'] == {'sim-runtime-worker': 6, 'sim-stand-in-executor': 1, 'sim-world-files': 1}
    assert details['synthetic_services'] == {'runtime-worker-synthetic': 2}
    assert {'sim-runtime-worker', 'runtime-worker-synthetic'}.isdisjoint(details['services'])
    assert (details['application_pool_total'], details['simulation_pool_total'], details['synthetic_pool_total'],
            details['operations_reserve']) == (60, 8, 2, 7)
    assert (budget.APPLICATION_POOL_LIMIT, budget.SIMULATION_POOL_LIMIT, budget.SYNTHETIC_POOL_LIMIT, budget.OPERATIONS_RESERVE) == (60, 8, 2, 7)
    assert budget.evaluate(DOCUMENT, max_connections=80, superuser_reserved=4)['checks']['server_capacity'] is False
    assert 'server_capacity' not in budget.evaluate(DOCUMENT, max_connections=80)['checks']


def test_a_synthetic_group_over_two_fails():
    document = copy.deepcopy(DOCUMENT)
    document['synthetic']['services'][0]['guard_pool_max'] = 3
    result = budget.evaluate(document, max_connections=100, superuser_reserved=3)
    assert not result['passed'] and not result['checks']['synthetic_pool_total'] and result['checks']['server_capacity']


def test_an_environment_without_the_synthetic_lane_declares_an_empty_section():
    document = {**DOCUMENT, 'synthetic': {'services': []}}
    result = budget.evaluate(document, max_connections=80, superuser_reserved=3)
    assert result['passed'] and result['details']['synthetic_services'] == {} and result['details']['synthetic_pool_total'] == 0


def test_a_simulation_group_over_eight_fails():
    document = copy.deepcopy(DOCUMENT)
    simulation(document)['sim-stand-in-executor']['pool_max'] = 2
    result = budget.evaluate(document, max_connections=100, superuser_reserved=3)
    assert not result['passed'] and result['details']['simulation_pool_total'] == 9
    assert not result['checks']['simulation_pool_total'] and result['checks']['server_capacity']



@pytest.mark.parametrize('mutate',[
    lambda d:d.pop('simulation'),
    lambda d:d.pop('synthetic'),
    lambda d:d['services'].append(d['synthetic']['services'][0]),
    lambda d:d['synthetic']['services'][0].update(guard_workers=2),
    lambda d:d['simulation']['services'].append({'name':'runtime-worker-x','processes':1,'pool_max':1}),   # not sim-
    lambda d:d['simulation']['services'].append({'name':'api','processes':1,'pool_max':1}),                # an application name
    lambda d:d['simulation'].update(extra=1),
    lambda d:d.update(extra=1),
])
def test_invalid_simulation_sections_are_refused(mutate):
    document=copy.deepcopy(DOCUMENT);mutate(document)
    with pytest.raises(budget.BudgetInvalid):budget.evaluate(document)


def test_the_simulation_compose_matches_its_budget_both_ways():
    from nexloop_eios.deploy_checks import simulation_compose_budget
    compose=yaml.safe_load((STAGE/'compose.simulation.example.yaml').read_text())
    result=simulation_compose_budget(DOCUMENT,compose)
    assert result['checks']['simulation_compose_matches_budget'],result
    worker=compose['services']['sim-runtime-worker']
    assert worker['environment']['NEX_EIOS_DB_POOL_MAX']=='2' and flag(worker['command'],'--guard-workers')=='2' and flag(worker['command'],'--dispatcher-pool-max')=='2'
    assert flag(worker['command'],'--dispatch-loops')=='2'==str(simulation(DOCUMENT)['sim-runtime-worker']['dispatch_loops'])  # L6 review 4.2
    assert compose['services']['sim-agent-host']['labels']['nexloop.budget-service']=='none'  # opens no PostgreSQL connection
    pools=copy.deepcopy(compose);pools['services']['sim-runtime-worker']['environment']['NEX_EIOS_DB_POOL_MAX']='4'
    assert simulation_compose_budget(DOCUMENT,pools)['details']['simulation_compose_budget']==['simulation_runtime_pools_differ:sim-runtime-worker']
    unlabelled=copy.deepcopy(compose);unlabelled['services']['sim-world-files']['labels']={'nexloop.budget-service':'none'}
    assert 'budget_entry_without_service:sim-world-files' in simulation_compose_budget(DOCUMENT,unlabelled)['details']['simulation_compose_budget']
    extra=copy.deepcopy(DOCUMENT);extra['simulation']['services'].append({'name':'sim-extra','processes':1,'pool_max':1})
    assert 'budget_entry_without_service:sim-extra' in simulation_compose_budget(extra,compose)['details']['simulation_compose_budget']


def test_an_environment_without_the_simulation_group_declares_an_empty_section():
    """L6 review 5.1: {"services": []} is valid (0 connections), so a real deployment without the group is never refused for it."""
    document=copy.deepcopy(DOCUMENT);document['simulation']={'services':[]}
    result=budget.evaluate(document,max_connections=80,superuser_reserved=3)
    assert result['checks']['simulation_pool_total'] and result['details']['simulation_pool_total']==0 and result['details']['simulation_services']=={}


def test_the_deploy_gate_fails_when_the_simulation_project_runs_without_its_compose(tmp_path):
    """L6 review 2.1: the inventory lists nexloop-simulation as running and no simulation Compose is given: the gate fails."""
    from nexloop_eios.deploy_checks import deploy_gate
    budget_file=tmp_path/'budget.json';budget_file.write_text(json.dumps(DOCUMENT))
    def run(projects,**extra):
        after=tmp_path/'after.json';after.write_text(json.dumps({'phase':'after','compose_projects':projects}))
        return deploy_gate({'host_role':'app','connection_budget':str(budget_file),'inventory_after':str(after),**extra})
    assert run({'nexloop-app':{},'nexloop-simulation':{}})['details']['simulation_compose_budget']==['simulation_running_without_compose']
    assert run({'nexloop-app':{},'nexloop-simulation':{}})['checks']['simulation_compose_matches_budget'] is False
    assert 'simulation_compose_matches_budget' not in run({'nexloop-app':{}})['checks']  # not running, not given: nothing to check
    compose=tmp_path/'sim.json';compose.write_text(json.dumps(yaml.safe_load((STAGE/'compose.simulation.example.yaml').read_text())))
    assert run({'nexloop-simulation':{}},simulation_compose_json=str(compose))['checks']['simulation_compose_matches_budget'] is True


def test_the_simulation_group_is_recognised_by_its_services_under_another_project_name(tmp_path):
    """L6 sim-connection-budget review 1.1: a simulation group started with another -p name runs the same services (compose labels): the
    gate still fails without its Compose. A real project, whatever its name, runs none of them."""
    from nexloop_eios.deploy_checks import deploy_gate, simulation_projects
    budget_file=tmp_path/'budget.json';budget_file.write_text(json.dumps(DOCUMENT))
    def run(projects,services,**extra):
        after=tmp_path/'after.json';after.write_text(json.dumps({'phase':'after','compose_projects':projects,'compose_services':services}))
        return deploy_gate({'host_role':'app','connection_budget':str(budget_file),'inventory_after':str(after),**extra})
    renamed=run({'nexloop-app':{},'sim-renamed':{}},{'nexloop-app':['api','agent-host'],'sim-renamed':['sim-agent-host','sim-runtime-worker']})
    assert renamed['checks']['simulation_compose_matches_budget'] is False and renamed['details']['simulation_projects_running']==['sim-renamed']
    assert 'simulation_compose_matches_budget' not in run({'nexloop-app':{}},{'nexloop-app':['api','agent-host','runtime-worker']})['checks']
    assert simulation_projects({'compose_projects':{'nexloop-simulation':{}},'compose_services':{}})=={'nexloop-simulation'}
    assert simulation_projects({'compose_projects':{'x':{}},'compose_services':{'x':['sim-world-files']}})=={'x'}
    assert simulation_projects({'compose_projects':{'x':{}}})==set()  # an inventory before 10-23 (no compose_services): by name only


def test_the_simulation_services_are_those_of_the_simulation_compose():
    from nexloop_eios.deploy_checks import SIMULATION_SERVICES
    services=yaml.safe_load((STAGE/'compose.simulation.example.yaml').read_text())['services']
    assert SIMULATION_SERVICES=={n for n,s in services.items() if s.get('profiles')==['simulation']}
