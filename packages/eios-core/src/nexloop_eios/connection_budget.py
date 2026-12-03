"""PostgreSQL connection budget of a deployment (11_DEPLOYMENT §6, ADR-024).

The versioned deployment declares every service process that opens a PostgreSQL
pool (deploy/stage/connection-budget.v1.json). The policy limits below are fixed
here, not read from that file, so a deployment file cannot loosen them:
the sum of pool max x process count must stay within APPLICATION_POOL_LIMIT and
the server must allow at least MIN_MAX_CONNECTIONS (the difference is reserved
for operations and recovery).
"""
import json
import re

APPLICATION_POOL_LIMIT = 60
MIN_MAX_CONNECTIONS = 80
# Owner 2026-12-03: 60 application + 8 simulation + 2 synthetic + 7 operations.
SIMULATION_POOL_LIMIT = 8
SYNTHETIC_POOL_LIMIT = 2
SYNTHETIC_WORKER = 'runtime-worker-synthetic'
OPERATIONS_RESERVE = 7
SCHEMA = 'nexloop.connection-budget.v1'
_NAME = re.compile('[a-z][a-z0-9-]{0,63}')
_SERVICE_KEYS = {'name', 'processes', 'pool_max'}
# NX-038 E3 wiring (L6 review 5.1): a process's semantic-read pool of the Context assembly (0..4 connections), counted per process.
_OPTIONAL_KEYS = {'semantic_read_pool_max'}
_RUNTIME_KEYS = {'name', 'processes', 'guard_workers', 'dispatcher_pool_max', 'guard_pool_max', 'dispatch_loops'}


# NX-031 D7: every long-running process that opens a PostgreSQL pool. A deployment budget must declare each of them, so the
# sum the doctor checks is the real ceiling; a missing entry fails the check (fixed here, like the limits).
BASE_SERVICES = ('api', 'api-browser-identity', 'domain-worker', 'action-worker', 'webchat-delivery', 'runtime-worker', 'message-relay', 'outbound-recorder')
LAUNCHERS = ('plan-reevaluator-launcher', 'reply-guarantor-launcher')


def required_services():
    from nexloop_eios.background_services import ONE_SHOT,SERVICES
    # A one-shot service (--once from a timer, one connection while it runs) is in the operations reserve, not the application budget.
    return (*BASE_SERVICES, *(s for s in SERVICES if s not in ONE_SHOT), *LAUNCHERS)


class BudgetInvalid(ValueError):
    pass


def _positive(value, field, maximum):
    if type(value) is not int or not 1 <= value <= maximum:
        raise BudgetInvalid(f'{field} must be an integer 1..{maximum}')
    return value


def service_connections(service):
    """Connections one declared service may hold at most."""
    if type(service) is not dict or type(service.get('name')) is not str or not _NAME.fullmatch(service['name']):
        raise BudgetInvalid('service name must be a lowercase identifier')
    processes = _positive(service.get('processes'), 'processes', 64)
    if 'guard_workers' in service:
        # Runtime Worker (ADR-024): N=1 -> one Backend serves dispatcher and guard (guard pool);
        # N>1 -> dispatcher-only parent pool + N guard child pools.
        if set(service) != _RUNTIME_KEYS:
            raise BudgetInvalid('runtime worker entry has unexpected fields')
        workers = _positive(service['guard_workers'], 'guard_workers', 16)
        dispatcher = _positive(service['dispatcher_pool_max'], 'dispatcher_pool_max', 32)
        guard = _positive(service['guard_pool_max'], 'guard_pool_max', 32)
        if guard < 2:
            raise BudgetInvalid('guard_pool_max must be at least 2')
        # NX-031: the dispatch loops share the dispatcher pool (one short transaction at a time each); they add no pool.
        _positive(service['dispatch_loops'], 'dispatch_loops', 16)
        per_process = guard if workers == 1 else dispatcher + workers * guard
    else:
        if not _SERVICE_KEYS <= set(service) <= _SERVICE_KEYS | _OPTIONAL_KEYS:
            raise BudgetInvalid('service entry has unexpected fields')
        per_process = _positive(service['pool_max'], 'pool_max', 32)
        if 'semantic_read_pool_max' in service:
            semantic = service['semantic_read_pool_max']
            if type(semantic) is not int or not 0 <= semantic <= 4:
                raise BudgetInvalid('semantic_read_pool_max must be an integer 0..4')
            per_process += semantic
    return processes * per_process


def dispatch_loops(document):
    """Concurrent Runs the declared Runtime Workers can dispatch: processes x dispatch_loops over every runtime entry."""
    return sum(service['processes'] * service['dispatch_loops'] for service in document['services'] if 'guard_workers' in service)


def section_services(document, name):
    section = document.get(name)
    if type(section) is not dict or set(section) != {'services'} or type(section['services']) is not list:
        raise BudgetInvalid(f'connection budget {name} section is invalid')
    return section['services']


def _service_totals(services):
    totals = {}
    for service in services:
        connections = service_connections(service)
        name = service['name']
        if name in totals:
            raise BudgetInvalid('service names must be unique')
        totals[name] = connections
    return totals


def evaluate(document, *, max_connections=None, superuser_reserved=None):
    """Check a parsed budget document (and, when given, the server's max_connections and superuser_reserved_connections)."""
    if type(document) is not dict or document.get('schema') != SCHEMA or type(document.get('services')) is not list:
        raise BudgetInvalid('connection budget document is invalid')
    if set(document) - {'schema', 'decision', 'services', 'simulation', 'synthetic'}:
        raise BudgetInvalid('connection budget document has unexpected fields')
    if not document['services']:
        raise BudgetInvalid('connection budget declares no services')
    per_service = _service_totals(document['services'])
    simulation = _service_totals(section_services(document, 'simulation'))
    synthetic_entries = section_services(document, 'synthetic')
    synthetic = _service_totals(synthetic_entries)
    if (set(per_service) & (simulation.keys() | synthetic.keys())
            or SYNTHETIC_WORKER in per_service):
        raise BudgetInvalid('service names must be unique across budget sections')
    if any(not name.startswith('sim-') for name in simulation):
        raise BudgetInvalid('simulation service names start with sim-')
    if any(entry['name'] != SYNTHETIC_WORKER or entry.get('guard_workers') != 1
           or entry['dispatch_loops'] != 1 for entry in synthetic_entries):
        raise BudgetInvalid('synthetic runtime worker requires one in-process guard and one dispatch loop')
    total = sum(per_service.values())
    missing = sorted(set(required_services()) - set(per_service))
    # Every dispatch loop keeps one Run active on the APP_HOST's Agent Host; more loops than the Host's deployment limit
    # (ADR-022 §4) would only wait in its admission queue and time out the dispatcher's start request.
    from nexloop_eios.host_concurrency import MAXIMUM_HOST_ACTIVE_RUNS
    loops = dispatch_loops(document)
    simulation_total = sum(simulation.values())
    synthetic_total = sum(synthetic.values())
    checks = {'application_pool_total': total <= APPLICATION_POOL_LIMIT, 'all_services_declared': not missing,
              'runtime_dispatch_loops': loops <= MAXIMUM_HOST_ACTIVE_RUNS, 'simulation_pool_total': simulation_total <= SIMULATION_POOL_LIMIT,
              'synthetic_pool_total': synthetic_total <= SYNTHETIC_POOL_LIMIT}
    if max_connections is not None:
        checks['max_connections'] = type(max_connections) is int and max_connections >= MIN_MAX_CONNECTIONS
    if max_connections is not None and superuser_reserved is not None:
        # All three budgets and the operations reserve fit the server's capacity (max_connections minus the server's own
        # superuser_reserved_connections). The doctor reads both and counts a missing check as failed.
        checks['server_capacity'] = (type(max_connections) is int and type(superuser_reserved) is int and superuser_reserved >= 0
                                     and total + simulation_total + synthetic_total + OPERATIONS_RESERVE <= max_connections - superuser_reserved)
    return {'checks': checks, 'passed': all(checks.values()),
            'details': {'services': per_service, 'application_pool_total': total, 'missing_services': missing,
                        'application_pool_limit': APPLICATION_POOL_LIMIT, 'max_connections': max_connections,
                        'min_max_connections': MIN_MAX_CONNECTIONS, 'runtime_dispatch_loops': loops,
                        'host_active_runs_limit': MAXIMUM_HOST_ACTIVE_RUNS, 'simulation_services': simulation,
                        'simulation_pool_total': simulation_total, 'simulation_pool_limit': SIMULATION_POOL_LIMIT,
                        'synthetic_services': synthetic, 'synthetic_pool_total': synthetic_total,
                        'synthetic_pool_limit': SYNTHETIC_POOL_LIMIT, 'operations_reserve': OPERATIONS_RESERVE, 'superuser_reserved': superuser_reserved}}


def load(path):
    try:
        return json.loads(open(path, encoding='utf-8').read())
    except (OSError, ValueError):
        raise BudgetInvalid('connection budget file is unreadable') from None


def server_limits(connection):
    """Read the two PostgreSQL settings used by the capacity check."""
    return {
        'max_connections': int(connection.execute('show max_connections').fetchone()[0]),
        'superuser_reserved': int(connection.execute('show superuser_reserved_connections').fetchone()[0]),
    }


def server_report(document, **limits):
    checks = {'connection_budget_file': True}
    try:
        result = evaluate(document, **limits)
    except BudgetInvalid as error:
        return {'checks': {'connection_budget_file': False}, 'details': {'connection_budget_error': str(error)}}
    for name, check in (
        ('connection_budget_total', 'application_pool_total'),
        ('connection_budget_services', 'all_services_declared'),
        ('runtime_dispatch_loops', 'runtime_dispatch_loops'),
        ('simulation_connection_budget_total', 'simulation_pool_total'),
        ('synthetic_connection_budget_total', 'synthetic_pool_total'),
        ('max_connections', 'max_connections'),
        ('server_capacity', 'server_capacity'),
    ):
        checks[name] = result['checks'].get(check, False)
    return {'checks': checks, 'details': {'connection_budget': result['details']}}
