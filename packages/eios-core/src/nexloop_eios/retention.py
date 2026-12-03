"""NX-029 slices 1–2: retention settings, the retention keeper and erasure execution (docs/implementation/NX-029-design.md §3, §7, §8; 0141).

Settings come from deploy/configuration/retention.v1.json (tenant level, D9); the migration seeds the same canonical
text. ``RetentionKeeper`` (service principal retention_keeper, nexloop_domain_worker) asks the signed port which classes
are due and runs bounded sweep passes. Each pass is one transaction in SQL: message text, Claim quotes, prompt text and
job inputs are redacted in place, receipts, metric observations, financial records and cost entries are deleted, and a
tombstone without content records it. The keeper holds no table privilege, never sees content and cannot widen the
erasure scope: append-only rows are opened only inside the owner's sweep transaction (control.nexloop_erasure_scope).
"""
import hashlib
import logging
import http.client
import json
from pathlib import Path
import secrets
import socket
import ssl
import uuid

from nexloop_eios.plan_reevaluation import _SignedPort

_log=logging.getLogger(__name__)
ACTION='eios:action:nexloop.retention.execute:1'
ERASURE_ACTION='eios:action:nexloop.erasure.execute:1'
CLASSES=('message_text','claim_quote','prompt_text','job_input','commercial_receipt','metric_observation','run_files','commitment_closed','claim_superseded',
    'plan_closed','effect_text','job_records','model_request_manifest','read_audit','governance_audit','semantic_access','semantic_release','evolution_records','sim_world_summary')
SETTINGS_KEYS={'schema','version','decision','classes','sweep','records'}
RECORDS=('deletion_ledger_days','tombstone_days','backup_max_retention_days')
_SWEEP={'batch':(1,1000),'max_passes':(1,100),'interval_seconds':(60,86400)}


def load_settings(path):
    """Bounded deployment configuration; a class with a source never outlives it (NX-023-B, D2)."""
    value=json.loads(Path(path).read_text(encoding='utf-8'))
    if type(value) is not dict or set(value)!=SETTINGS_KEYS:raise ValueError('retention settings shape')
    if value['schema']!='nexloop-retention/1' or type(value['version']) is not int or value['version']<1:raise ValueError('retention settings version')
    if type(value['decision']) is not str or not value['decision'].strip():raise ValueError('retention settings decision')
    classes=value['classes']
    if type(classes) is not dict or not classes or not set(classes)<=set(CLASSES):raise ValueError('retention classes')
    for name,entry in classes.items():
        if (type(entry) is not dict or set(entry)!={'days','source'} or type(entry['days']) is not int or not 1<=entry['days']<=36500
                or (entry['source'] is not None and (entry['source'] not in classes or entry['days']>classes[entry['source']]['days']))):
            raise ValueError('retention class '+name)
    sweep=value['sweep']
    if type(sweep) is not dict or set(sweep)!=set(_SWEEP):raise ValueError('retention sweep settings')
    for key,(low,high) in _SWEEP.items():
        if type(sweep[key]) is not int or not low<=sweep[key]<=high:raise ValueError('retention sweep '+key)
    # v2 (slice 4, NX-035 D4): deletions in a backup stay replayable — ledger and tombstones outlive every backup.
    records=value['records']
    if (type(records) is not dict or set(records)!=set(RECORDS) or any(type(records[k]) is not int or not 1<=records[k]<=36500 for k in RECORDS)
            or records['backup_max_retention_days']>=min(records['deletion_ledger_days'],records['tombstone_days'])):
        raise ValueError('retention records')
    return value


def canonical_settings(path):
    value=json.loads(Path(path).read_text(encoding='utf-8'))
    text=json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    return text,hashlib.sha256(text.encode()).hexdigest()


class RetentionPort(_SignedPort):
    """Keeper port (eios:action:nexloop.retention.execute:1)."""
    PROTOCOL='nexloop-retention-v1';ACTION=ACTION;FUNCTION='nexloop_retention_command'

    def due(self):return self._signed({'verb':'due'})
    def sweep(self,item_class,sweep_ref):return self._signed({'verb':'sweep','item_class':str(item_class),'sweep_ref':str(sweep_ref)})
    # NX-056 A3/A5: ends approvals past due_by (never executes one), then redacts frozen bodies past their retention.
    def approvals_expire(self):return self._signed({'verb':'approvals_expire'})
    # NX-058 slice E2: the failed-login snapshots of members erased 90 days ago or more (username and email become the pseudonym).
    def member_login_clear(self):return self._signed({'verb':'member_login_clear'})
    def entry_tickets_clear(self):return self._signed({'verb':'entry_tickets_clear'})
    # K4b (D2): open human questions past due_by expire and wake their plan once.
    def questions_expire(self):return self._signed({'verb':'questions_expire'})
    def status(self):return self._signed({'verb':'status'})


class ErasurePort(_SignedPort):
    """Erasure port (eios:action:nexloop.erasure.execute:1; trusted configuration grants it to the keeper only)."""
    PROTOCOL='nexloop-erasure-v1';ACTION=ERASURE_ACTION;FUNCTION='nexloop_erasure_command'

    def requests(self,limit=50):return self._signed({'verb':'requests','limit':limit})['requests']
    def step(self,request_id):return self._signed({'verb':'step','request_id':str(request_id)})
    def run_purges(self,lane,limit=50):return self._signed({'verb':'run_purges','lane':lane,'limit':limit})['runs']
    def run_purged(self,run_id,lane,outcome):
        return self._signed({'verb':'run_purged','run_id':str(run_id),'lane':lane,'outcome':outcome})
    def synthetic_run_purges_pending(self):
        return self._signed({'verb':'synthetic_run_purges_pending','lane':'synthetic'})['pending']
    def residual_run_purges(self,after_run_id,limit=50):
        return self._signed({'verb':'residual_run_purges','lane':'synthetic','after_run_id':after_run_id,'limit':limit})['runs']
    def residual_run_checked(self,run_id,outcome):
        return self._signed({'verb':'residual_run_checked','lane':'synthetic','run_id':run_id,'outcome':outcome})
    def artifact_candidates(self,limit=50):return self._signed({'verb':'artifact_candidates','limit':limit})['artifacts']
    def artifact_claim(self,artifact_id,worker):return self._signed({'verb':'artifact_claim','artifact_id':artifact_id,'worker':worker})
    def artifact_deleted(self,artifact_id,worker,fence):
        return self._signed({'verb':'artifact_deleted','artifact_id':artifact_id,'worker':worker,'fence':fence})
    def status(self):return self._signed({'verb':'status'})


class _UnixHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, path, **kwargs):
        super().__init__('127.0.0.1', **kwargs)
        self.path = path

    def connect(self):
        raw = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            raw.settimeout(self.timeout)
            raw.connect(str(self.path))
            self.sock = self._context.wrap_socket(raw, server_hostname=self.host)
        except BaseException:
            raw.close()
            raise


class HostPurger:
    """TLS to the operations loopback or the synthetic Host's dedicated Unix socket, authenticated with the Host key.
    The reply is read with an upper bound like every other http.client read (NX-036, CVE-2025-13836): a longer body is a
    failure, never buffered whole."""

    RESPONSE_LIMIT=4096

    def __init__(self,*,key_file,ca_file,port=None,socket_path=None):
        from nexloop_eios.private_configuration import read_private_text
        if socket_path is None:
            if type(port) is not int or not 1024<=port<=65535:raise ValueError('host port')
        elif port is not None or not Path(socket_path).is_absolute():
            raise ValueError('host socket')
        self.port=port;self.key=read_private_text(key_file,maximum=128).strip()
        self.socket_path=socket_path
        self.context=ssl.create_default_context(cafile=str(ca_file))

    def _request(self,method,path,body=None):
        if self.socket_path is None:
            connection=http.client.HTTPSConnection('127.0.0.1',self.port,context=self.context,timeout=10)
            host=f'127.0.0.1:{self.port}'
        else:
            connection=_UnixHTTPSConnection(self.socket_path,context=self.context,timeout=10)
            host='127.0.0.1'
        try:
            connection.request(method,path,body=body,
                headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json','Host':host})
            response=connection.getresponse();body=response.read(self.RESPONSE_LIMIT+1)
            if response.status==200 and len(body)<=self.RESPONSE_LIMIT:
                payload=json.loads(body)
                if isinstance(payload,dict):
                    return payload
        except (OSError,ValueError,http.client.HTTPException):
            pass
        finally:
            connection.close()
        return {}

    def ready(self):
        return self._request('GET','/internal/v1/runs/purge/ready').get('ready') is True

    def __call__(self,run_id):
        run_id=str(run_id)
        payload=self._request('POST','/internal/v1/runs/purge',json.dumps({'run_id':run_id}))
        if self.socket_path is not None and payload.get('run_id')!=run_id:
            return 'failed'
        outcome=payload.get('outcome')
        return outcome if outcome in ('purged','absent') else 'failed'


class RetentionKeeper:
    """One tick: due expiry classes (bounded passes), confirmed erasures (bounded steps), then Run files and Artifacts, then approvals past due_by (NX-056 A3).

    Each Host purges its own lane's Run directories (None leaves that lane queued). ``artifact_store`` is the service's
    LocalBlobStore (None: Artifacts stay queued). A deletion is recorded after every configured store has been checked."""

    def __init__(self,pool,session,signer,*,host=None,synthetic_host=None,artifact_store=None,additional_artifact_stores=(),max_steps=50):
        self.pool,self.session,self.signer=pool,session,signer
        self.port=RetentionPort(pool,session,signer);self.erasure=ErasurePort(pool,session,signer)
        self.host,self.synthetic_host,self.max_steps=host,synthetic_host,max_steps
        self.artifact_stores=(() if artifact_store is None else (artifact_store,)) + tuple(additional_artifact_stores)

    def run_once(self):
        due=self.port.due();ref='sweep:'+str(uuid.uuid4())
        summary={'classes':0,'passes':0,'processed':0,'incomplete':0,'erasure_steps':0,'runs_purged':0,'runs_failed':0,
            'synthetic_runs_unconfigured':0,'synthetic_runs_failed':0,'artifacts_deleted':0,'artifacts_failed':0,
            'approvals_expired':0,'approvals_redacted':0,'approvals_failed':0,
            'member_logins_cleared':0,'member_login_events':0,'member_login_failed':0,
            'entry_tickets_cleared':0,'entry_ticket_events_cleared':0,'entry_tickets_failed':0,'questions_expired':0,'questions_failed':0}
        for item_class in due['due']:
            summary['classes']+=1
            for _ in range(due['max_passes']):
                result=self.port.sweep(item_class,ref);summary['passes']+=1;summary['processed']+=result['processed']
                if not result['more']:break
            else:
                summary['incomplete']+=1  # the class stays due; the next tick continues
        for request_id in self.erasure.requests():
            for _ in range(self.max_steps):
                step=self.erasure.step(request_id)
                if not step.get('progress'):break
                summary['erasure_steps']+=1
        for lane,host in (('operations',self.host),('synthetic',self.synthetic_host)):
            if host is None:
                if lane=='synthetic':
                    pending=self.erasure.synthetic_run_purges_pending()
                    summary['synthetic_runs_unconfigured']=pending
                    if pending:
                        _log.warning('synthetic purge host unconfigured %s',{'count':pending,'queue':lane})
                continue
            for run_id in self.erasure.run_purges(lane):
                outcome=host(run_id)
                self.erasure.run_purged(run_id,lane,outcome)
                summary['runs_failed' if outcome=='failed' else 'runs_purged']+=1
                if outcome=='failed' and lane=='synthetic':
                    summary['synthetic_runs_failed']+=1
        if summary['synthetic_runs_failed']:
            _log.warning('synthetic run purge failed %s',{'count':summary['synthetic_runs_failed'],'queue':'synthetic'})
        if self.artifact_stores:
            from nexloop_eios.local_artifacts import BlobReference
            for artifact_id in self.erasure.artifact_candidates():
                worker=secrets.token_hex(16)
                try:
                    claim=self.erasure.artifact_claim(artifact_id,worker)
                    ref=BlobReference(self.session.authentication.tenant_id,self.session.world,artifact_id,claim['sha256'],claim['size_bytes'],claim['media_type'])
                    for store in self.artifact_stores:
                        store.remove(ref)
                except Exception:
                    # The file may still exist: no tombstone; the lease expires and the next tick retries.
                    summary['artifacts_failed']+=1
                    continue
                self.erasure.artifact_deleted(artifact_id,worker,claim['fence']);summary['artifacts_deleted']+=1
        # NX-056 A3: after erasure (deletion propagation comes first); a failure is counted, never stops the tick.
        try:
            swept=self.port.approvals_expire()
            summary['approvals_expired'],summary['approvals_redacted']=swept['expired'],swept.get('redacted',0)
        except Exception as error:
            summary['approvals_failed']=1
            _log.warning('approval expiry sweep failed: %s',type(error).__name__)
        # NX-058 slice E2: counted like the expiry, never stops the tick.
        try:
            cleared=self.port.member_login_clear()
            summary['member_logins_cleared'],summary['member_login_events']=cleared['subjects'],cleared['events']
        except Exception as error:
            summary['member_login_failed']=1
            _log.warning('member login clearing failed: %s',type(error).__name__)
        # S81 (ADR-043): entry tickets and their events after 30 days; counted, never stops the tick.
        try:
            cleared=self.port.entry_tickets_clear()
            summary['entry_tickets_cleared'],summary['entry_ticket_events_cleared']=cleared['tickets'],cleared['events']
        except Exception as error:
            summary['entry_tickets_failed']=1
            _log.warning('entry ticket clearing failed: %s',type(error).__name__)
        # K4b (D2): human questions past due_by expire and wake their plan once; counted like the expiry, never stops the tick.
        try:
            summary['questions_expired']=self.port.questions_expire()['expired']
        except Exception as error:
            summary['questions_failed']=1
            _log.warning('human question expiry failed: %s',type(error).__name__)
        return summary

    def check_synthetic_residuals(self):
        """One-time C4 scan of purged synthetic Run IDs in bounded pages, using the same Host and audit port."""
        if self.synthetic_host is None or not self.synthetic_host.ready():
            raise ValueError('synthetic purge host unavailable')
        summary={'residual_checked':0,'residual_deleted':0,'residual_failed':0}
        after=None
        while runs:=self.erasure.residual_run_purges(after):
            for run_id in runs:
                outcome=self.synthetic_host(run_id)
                summary['residual_checked']+=1
                if outcome=='failed':
                    summary['residual_failed']+=1
                    continue
                self.erasure.residual_run_checked(run_id,outcome)
                summary['residual_deleted']+=outcome=='purged'
            after=runs[-1]
        return summary


__all__=['ErasurePort','HostPurger','RetentionKeeper','RetentionPort','load_settings','canonical_settings']
