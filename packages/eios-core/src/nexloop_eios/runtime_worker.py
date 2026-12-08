"""Private standalone queue Worker + live EIOS activation guard.

This entry point never bootstraps/migrates a database or starts/manages a Host.
All secret material comes from explicitly named private service-owned files.
SIGTERM/SIGINT stop subsequent claims; a current bounded dispatch settles using
its original lease/fence, without blind cancellation or a new Run submission.
"""
import argparse
import json
import logging
import math
import os
from pathlib import Path
import re
import signal
import ssl
import sys
import threading

from nexloop_eios.assembly import RUNTIME_WORKER_ROLES,verify_application_role
from nexloop_eios.backend import open_backend
from nexloop_eios.host_control import HostControlConfiguration
from nexloop_eios.private_configuration import read_private_text
from nexloop_eios.runtime_control import create_runtime_guard_server
from nexloop_eios.runtime_dispatch import RuntimeDispatcher
from nexloop_eios.worlds import WORLD_GROUPS,group_accepts


class _Parser(argparse.ArgumentParser):
    def error(self,message):
        # Never echo invalid arguments, file content, credentials or DSNs.
        self.exit(2,'Runtime Worker configuration unavailable\n')


class _FreshGuard:
    def __init__(self,backend,credential_file,world):
        self.backend,self.credential_file,self.world=backend,credential_file,world
        self._request=threading.local()

    def service(self):
        token=read_private_text(self.credential_file,maximum=16384)
        current=self.backend.authenticate(token,world=self.world)
        # The guard answers one request per connection thread (Connection: close), so this is the current request's session.
        self._request.current=current
        return current

    def runtime_effect_tool(self,**arguments):
        from nexloop_eios import effect_profile
        if getattr(getattr(self.backend, '_pool', None), 'connection_class', None) is effect_profile.ProfileConnection:
            with effect_profile.request_profile(arguments.get('tool_operation'), 'authenticate'):
                return self.service().runtime_effect_tool(**arguments)
        return self.service().runtime_effect_tool(**arguments)

    def record_plan_outcome(self,**arguments):
        # NX-024: run-outcome of a plan reevaluation Run, under a fresh current service session.
        return self.service().record_plan_outcome(**arguments)

    def issue_run_incentive(self,**arguments):
        # AT-043: the Agent's incentive tool, under a fresh current service session.
        return self.service().issue_run_incentive(**arguments)

    def send_run_outreach(self,**arguments):
        # Outreach slice 5: the reevaluation Run's proactive message, under a fresh current service session.
        return self.service().send_run_outreach(**arguments)

    def submit_run_stand_in(self,*,activation_ref,command,action,parameters):
        # NX-041 S6b: a simulation Run's effect tool records a stand-in intent (S4), never a real effect. The live activation is
        # re-authorized first; the guard's own credential is the simulation world's (S2 D10); the server takes the world's time.
        from psycopg.types.json import Jsonb
        from nexloop_eios.stand_in_tools import present,stand_in_payload
        payload=stand_in_payload(command,self.world,action,parameters)
        current=self.service()
        current.authorize_runtime_activation(activation_ref=activation_ref,command=command,operation='tool')
        with current._backend._pool.connection() as db,db.transaction():
            row=db.execute('select authz.nexloop_sim_effect_submit(%s,%s,%s)',(current._session.token_digest,self.world,Jsonb(payload))).fetchone()[0]
        return {'run_id':command['run_id'],'receipt':present({**row,'status':row.get('state')})}

    def find_run_stand_in(self,*,activation_ref,command,intent_id):
        # NX-041 S6b: only the stand-in intent this Run's reply tool derived is readable here (a simulated outcome, never a fact).
        from nexloop_eios.stand_in_tools import present,stand_in_intent_id
        from nexloop_eios.worlds import world_kind
        if world_kind(self.world) not in ('simulation','shadow') or type(command) is not dict or command.get('world_id')!=self.world:
            raise ValueError('stand-in: simulation world required')
        if intent_id!=stand_in_intent_id(str(command.get('run_id')),'nexloop.service.request'):raise PermissionError('effect_intent_unavailable')
        current=self.service()
        current.authorize_runtime_activation(activation_ref=activation_ref,command=command,operation='tool')
        with current._backend._pool.connection() as db,db.transaction():
            row=db.execute('select authz.nexloop_sim_effect_query(%s,%s,%s)',(current._session.token_digest,self.world,intent_id)).fetchone()[0]
        if row is None:raise PermissionError('effect_intent_unavailable')
        return {'run_id':command['run_id'],'receipt':present(row)}

    def record_tool_timing(self,*,run_id,elapsed_ms):
        # NX-031 D6: one tool request's time added to its Run (the Run must belong to this guard's tenant; numbers only).
        # Reuses the session this same request just authenticated (no second credential read and authentication, ~1 ms);
        # revocation still takes effect immediately: the SQL function re-checks that the credential is active and unexpired
        # and its tenant active at write time (0004/0033). A request that authenticated nothing authenticates afresh.
        current=getattr(self._request,'current',None) or self.service()
        self._request.current=None
        with current._backend._pool.connection() as db,db.transaction():
            db.execute('select authz.nexloop_record_run_tool_timing(%s::text,%s::text,%s::uuid,%s::numeric)',(current._session.token_digest,current._session.world,run_id,elapsed_ms))

    def authorize_runtime_activation(self,**arguments):
        # Each guard request constructs an actual current authenticated EIOS
        # service session; no persisted Run token or cached authority is used.
        return self.service().authorize_runtime_activation(**arguments)


def _arguments(argv):
    parser=_Parser(description=__doc__)
    for option in ('database-url-file','signing-key-file','service-credential-file','artifact-root',
        'host-control-key-file','host-ca-file','guard-key-file','guard-certificate-file','guard-tls-key-file'):
        parser.add_argument('--'+option,type=Path,required=True)
    parser.add_argument('--cache-configuration-file',type=Path)
    parser.add_argument('--signing-key-id',default='active')
    # AT-046 / NX-041 S6 (D3): real and test in the real group; one sim:/shadow: world only with --world-group simulation.
    parser.add_argument('--world',required=True);parser.add_argument('--world-group',default='real',choices=list(WORLD_GROUPS))
    parser.add_argument('--queue',required=True)
    # NX-041 S6c: the simulation group's guard connects as its own role (nexloop_sim_guard) in child processes; the real group has none.
    parser.add_argument('--guard-database-url-file',type=Path)
    parser.add_argument('--host-origin',required=True);parser.add_argument('--guard-port',type=int,required=True)
    parser.add_argument('--lease-seconds',type=int,default=30)
    parser.add_argument('--total-timeout',type=float,default=30)
    parser.add_argument('--request-timeout',type=float,default=2)
    parser.add_argument('--poll-seconds',type=float,default=.05)
    parser.add_argument('--tick-seconds',type=float,default=.25)
    parser.add_argument('--once',action='store_true',help='one bounded dispatch tick; no provider selection or real Action success claim')
    parser.add_argument('--guard-workers',type=int,default=1,help='serve the guard from N child processes (ADR-024; default 1: in-process thread, stage deployment uses 4)')
    parser.add_argument('--dispatcher-pool-max',type=int,default=2,help='PG pool max of the dispatcher-only parent when --guard-workers > 1 (ADR-024)')
    parser.add_argument('--dispatch-loops',type=int,default=DEFAULT_DISPATCH_LOOPS,
        help='concurrent dispatch loops sharing the queue (NX-031; default 4 = the Agent Host default maximum_active_runs, ADR-022 §4)')
    args=parser.parse_args(argv)
    if not group_accepts(args.world_group,args.world):parser.error('world')
    if (args.world_group=='simulation')!=(args.guard_database_url_file is not None) or (args.world_group=='simulation' and args.guard_workers<2):
        parser.error('guard')
    if (not 1024<=args.guard_port<=65535 or re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,63}',args.queue) is None
        or not args.world or len(args.world)>255 or not args.signing_key_id or len(args.signing_key_id)>255
        or not math.isfinite(args.tick_seconds) or not 0<args.tick_seconds<=30 or not 1<=args.guard_workers<=16
        or not 1<=args.dispatcher_pool_max<=32 or not 1<=args.dispatch_loops<=16):parser.error('configuration')
    try:args.guard_pool_max=guard_pool_max(os.environ)
    except ValueError:parser.error('configuration')
    return args


# One RuntimeDispatcher loop drives one Run at a time (it polls the Host until the Run settles), so a single loop caps the Host's
# active Runs at 1. N loops share the queue; claim/lease fencing gives each task to one loop, and a dead loop's lease expires
# and the task is reclaimed. The default equals the Agent Host's default maximum_active_runs (ADR-022 §4).
DEFAULT_DISPATCH_LOOPS=4


def guard_pool_max(environ):
    """PG pool max of every Backend that serves the guard (NEX_EIOS_DB_POOL_MAX, default 4).

    LifecycleLock admits pool_max // 2 guard requests per process, so at least 2."""
    value=environ.get('NEX_EIOS_DB_POOL_MAX','4').strip()
    if not value.isdigit() or not 2<=int(value)<=32:raise ValueError('NEX_EIOS_DB_POOL_MAX must be 2..32')
    return int(value)


def backend_pool_max(arguments):
    """N=1: the single Backend serves dispatcher and guard. N>1: the parent only dispatches."""
    return arguments.guard_pool_max if arguments.guard_workers==1 else arguments.dispatcher_pool_max


def run(arguments,stop):
    # Validate all private files and the fixed loopback destination before any
    # backend opens or guard listener claims work. No ambient env fallback.
    from nexloop_eios.valkey_wakeup import ValkeyWakeup
    cache=ValkeyWakeup.from_file(arguments.cache_configuration_file) if arguments.cache_configuration_file else None
    dsn=read_private_text(arguments.database_url_file,maximum=16384)
    read_private_text(arguments.service_credential_file,maximum=16384)
    key=read_private_text(arguments.host_control_key_file,maximum=64)
    if re.fullmatch('[0-9a-f]{64}',key) is None:raise ValueError('private transport key unavailable')
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    tls.load_verify_locations(cadata=read_private_text(arguments.host_ca_file,maximum=32768))
    host=HostControlConfiguration(arguments.host_origin,arguments.host_control_key_file,arguments.host_ca_file)
    with open_backend(database_url=dsn,artifact_root=arguments.artifact_root,
        signing_key_file=arguments.signing_key_file,signing_key_id=arguments.signing_key_id,pool_max_size=backend_pool_max(arguments)) as backend:
        with backend._pool.connection() as connection:
            if verify_application_role(connection) not in RUNTIME_WORKER_ROLES[arguments.world_group]:
                raise ValueError('restricted Worker role required')
        guard=_FreshGuard(backend,arguments.service_credential_file,arguments.world)
        # Preflight current authentication and dispatch config before binding.
        RuntimeDispatcher(guard.service(),host,queue=arguments.queue,lease_seconds=arguments.lease_seconds,
            total_timeout=arguments.total_timeout,request_timeout=arguments.request_timeout,poll_seconds=arguments.poll_seconds,cache_wakeup=cache)
        server=None;thread=None;thread_started=False;pool=None
        try:
            if arguments.guard_workers==1:
                server=create_runtime_guard_server(guard,port=arguments.guard_port,key_file=arguments.guard_key_file,
                    certificate_file=arguments.guard_certificate_file,tls_key_file=arguments.guard_tls_key_file)
                thread=threading.Thread(target=server.serve_forever,name='nexloop-runtime-guard',daemon=True)
                thread.start();thread_started=True
            else:
                from nexloop_eios.runtime_guard_worker import GuardFiles,GuardWorkerPool
                pool=GuardWorkerPool(GuardFiles(arguments.guard_database_url_file or arguments.database_url_file,arguments.signing_key_file,arguments.signing_key_id,
                    arguments.service_credential_file,arguments.artifact_root,arguments.world,arguments.guard_key_file,
                    arguments.guard_certificate_file,arguments.guard_tls_key_file,arguments.world_group),port=arguments.guard_port,workers=arguments.guard_workers,
                    pool_max=arguments.guard_pool_max,on_failure=stop.set)
                pool.start()
            # NX-030 M08–M10: once a minute, the Agent Host's concurrency counters (pulled over the same loopback + key), this
            # process's pool counters and, with an in-process guard, its latency. Best effort; numbers only.
            from nexloop_eios.observability import HostCounters, flush_guard, flush_host, record_pool_sample, start_sampler
            counters=HostCounters()
            def observe():
                flush_host(backend._pool,host,counters)
                if arguments.guard_workers==1:flush_guard(backend._pool)
                else:record_pool_sample(backend._pool,'runtime-worker')
            start_sampler(stop,60,observe)
            print('Runtime Worker ready',flush=True)
            def dispatch_loop():
                while not stop.is_set():
                    try:
                        # File rotation/current realm facts are read afresh each tick.
                        dispatcher=RuntimeDispatcher(guard.service(),host,queue=arguments.queue,lease_seconds=arguments.lease_seconds,
                            total_timeout=arguments.total_timeout,request_timeout=arguments.request_timeout,poll_seconds=arguments.poll_seconds,cache_wakeup=cache)
                        if stop.is_set():break
                        result=dispatcher.run_once()
                        if arguments.once:
                            # Strict allowlist; no task/Run/ref/payload/exception text.
                            status=result.get('status','idle')
                            if status not in {'idle','succeeded','failed','retry_wait','dead_lettered','lease_lost'}:status='unavailable'
                            summary={'claimed':result.get('claimed') is True,'status':status}
                            if cache is not None:summary['cache']=cache.health()
                            print(json.dumps(summary,separators=(',',':')),flush=True)
                            return 0
                    except Exception:
                        if arguments.once:
                            print('Runtime Worker dispatch unavailable',file=sys.stderr,flush=True)
                            return 1
                        # Stay silent on repeated failures; every future tick rechecks
                        # actual credentials and authority without minting a Run.
                    if arguments.once:break
                    stop.wait(arguments.tick_seconds)
                return None
            if arguments.once:
                outcome=dispatch_loop()
                if outcome is not None:return outcome
            else:
                # --once stays one bounded tick; otherwise N loops, each settling its own current dispatch on SIGTERM.
                loops=[threading.Thread(target=dispatch_loop,name=f'nexloop-runtime-dispatch-{n}',daemon=True) for n in range(arguments.dispatch_loops)]
                for loop in loops:loop.start()
                # Python runs signal handlers on the main thread. If SIGTERM wakes another
                # thread, an unbounded join here can keep stop_claiming from running.
                for loop in loops:
                    while loop.is_alive():
                        loop.join(timeout=0.25)
            if pool is not None and pool.failed:
                # Children kept exiting: stop claiming and leave restart to the service manager.
                print('Runtime guard workers unavailable',file=sys.stderr,flush=True)
                return 1
            return 0
        finally:
            if pool is not None:pool.stop()
            if server is not None:
                if thread_started:server.shutdown()
                server.server_close()
            if thread_started:
                thread.join(5)
                if thread.is_alive():raise RuntimeError('guard shutdown unavailable')


def main(argv=None):
    # NX-030 / AT-049: every log record leaves this process as one allowlisted structured line (IDs, codes, durations only).
    from nexloop_eios.structured_log import configure as _structured_logging
    _structured_logging('runtime-worker')
    arguments=_arguments(argv);stop=threading.Event();previous={}
    # Pool retry diagnostics may contain connection host/user/error context.
    # This dedicated CLI exposes only its fixed summaries, even on bad DSNs.
    pool_logger=logging.getLogger('psycopg.pool');was_disabled=pool_logger.disabled
    pool_logger.disabled=True
    def stop_claiming(signum,frame):stop.set()
    try:
        for signum in (signal.SIGTERM,signal.SIGINT):
            previous[signum]=signal.signal(signum,stop_claiming)
        return run(arguments,stop)
    except Exception:
        print('Runtime Worker unavailable',file=sys.stderr,flush=True)
        return 1
    finally:
        pool_logger.disabled=was_disabled
        for signum,handler in previous.items():signal.signal(signum,handler)


if __name__=='__main__':raise SystemExit(main())
