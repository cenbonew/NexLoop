#!/usr/bin/env python3
"""NX-056 stage approval drill driver (docs/release/run-nx056-approvals-enable.md §8).

Single-step commands use one synthetic test account over HTTPS:

  list                                   the three approval columns (ids, statuses, counts only)
  request --operation OP --body-json J   submit one workbench operation (e.g. set_real_dispatch, loosen_budget); answers waiting_approval
  decide  --approval-id ID --decision approve|reject --reason R
  cancel  --approval-id ID --reason R
  execute --approval-id ID               resubmit the approved request with the frozen inputs from 待我执行 (a new request key)

Day 2: plan --config FILE --phase 0|A|B|C runs one phase. Single steps can also use --config FILE --account-label LABEL.
The configured password is read directly from Keychain into memory. Legacy single steps accept --password-file.
The password, session cookie, CSRF token and Idempotency-Key are never printed or written to evidence.

Target: --base-url is the stage workbench origin given by the operator (https, no path, query, fragment or user info);
nothing is hard-coded and redirects are never followed. Every step prints one JSON line (and appends it to --evidence-file
when given): step, account label, HTTP status, approval_id, status and the answer's fixed codes; never a body field beyond
those. --dry-run validates everything and prints the requests it would make without opening a connection.
Needs Python 3.11 or newer (run it with the repository's .venv/bin/python). Environment proxies are ignored.
Exit codes: 0 step or phase completed, 1 unexpected workbench result or interrupted, 2 invalid local input or Keychain failure.
"""
import argparse
import fcntl
import http.cookiejar
import json
import os
import re
import secrets
import select
import ssl
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime
from contextlib import contextmanager
from pathlib import Path

API = '/api/v1/workbench'
_UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')
_OPERATION = re.compile(r'[a-z][a-z0-9_]{1,63}')
_USERNAME = re.compile(r'[a-z0-9][a-z0-9._-]{2,63}')
_LABEL = re.compile(r'[a-z0-9][a-z0-9._-]{0,31}')
# The answer fields that are safe to show: ids, statuses and fixed codes. Anything else (a code or token an execution may show,
# a request body, a reason text) is dropped; a string that is not a fixed code is shown as '<omitted>'.
ANSWER_KEYS = ('approval_id', 'status', 'approval', 'reason', 'code', 'replayed', 'result', 'operation')
ROW_KEYS = ('approval_id', 'capability', 'operation', 'status', 'consumed', 'result', 'approvals', 'quorum', 'policy_version', 'due_by')
_CODE = re.compile(r'[A-Za-z0-9_.:+-]{1,80}')
_SECRET_KEY = re.compile(r'pass|secret|token', re.I)
_ACCOUNTS = ('approver3', 'approver2')
_KEYCHAIN_TIMEOUT = 5
_REASONS = {'R1', 'R1_close', 'R1_approve', 'R2', 'W', 'R3', 'R3_reject', 'R4', 'self_approval_probe'}


class DrillError(Exception):
    def __init__(self, message, *, http=None, code='workbench_error'):
        super().__init__(message)
        self.http, self.code = http, code


def check_base_url(value):
    u = urllib.parse.urlsplit(value)
    if (u.scheme != 'https' or not u.hostname or u.username is not None or u.path not in ('', '/')
            or re.search(r'[\s\\?#]', value) or u.port == 0):
        raise DrillError('base url must be an https origin without path, query, fragment or user info')
    return f'https://{u.netloc}'


def read_password(path):
    try:
        st = os.lstat(path)
    except OSError:
        raise DrillError('password file unreadable') from None
    if not stat.S_ISREG(st.st_mode) or stat.S_IMODE(st.st_mode) & 0o077 or st.st_uid != os.getuid():
        raise DrillError('password file must be a regular file of the caller with mode 0600')
    with open(path, encoding='utf-8') as f:
        value = f.read().rstrip('\r\n')
    if not value or '\n' in value or len(value) > 512:
        raise DrillError('password file must hold one line')
    return value


def keychain(service, *, presence_only=False):
    argv = ['security', 'find-generic-password', '-s', service]
    if not presence_only:
        argv.append('-w')
    try:
        result = subprocess.run(argv, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL if presence_only else subprocess.PIPE,
                                stderr=subprocess.DEVNULL, check=True, timeout=_KEYCHAIN_TIMEOUT)
        if not presence_only:
            value = result.stdout.removesuffix(b'\n').decode('utf-8')
            if not value:
                raise DrillError('keychain_empty')
            return value
    except subprocess.TimeoutExpired:
        raise DrillError('keychain_timeout') from None
    except (OSError, subprocess.SubprocessError, ValueError):
        raise DrillError('keychain_read_failed') from None


def private_open(path, flags):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_uid != os.getuid():
        os.close(fd)
        raise DrillError('private_file_requires_caller_and_mode_0600')
    return fd


def read_private_json(path, **options):
    with os.fdopen(private_open(path, os.O_RDONLY), encoding='utf-8') as stream:
        return json.load(stream, **options)


def config_object(pairs):
    # json invokes this for every object, including ones reached through arrays.
    if any(_SECRET_KEY.search(key) for key, _ in pairs):
        raise DrillError('forbidden_config_key')
    value = dict(pairs)
    if len(value) != len(pairs):
        raise DrillError('invalid_config')
    return value


def nonempty(value):
    return isinstance(value, str) and bool(value.strip()) and '\0' not in value


def read_config(path):
    config = read_private_json(path, object_pairs_hook=config_object)
    strings = {'base_url', 'ca_file', 'evidence_file', 'ids_file', 'switch_action_type'}
    if (not isinstance(config, dict)
            or set(config) != strings | {'schema', 'accounts', 'reasons', 'pause_after_8_3_seconds'}
            or config['schema'] != 'nexloop-approval-drill-plan/1'
            or not all(nonempty(config[key]) for key in strings)):
        raise DrillError('invalid_config')
    accounts, reasons, pause = (config[key] for key in ('accounts', 'reasons', 'pause_after_8_3_seconds'))
    if (not isinstance(accounts, dict) or set(accounts) != set(_ACCOUNTS)
            or not isinstance(reasons, dict) or set(reasons) != _REASONS
            or not all(nonempty(reason) and len(reason) <= 500 for reason in reasons.values())
            or type(pause) is not int or pause < 0):
        raise DrillError('invalid_config')
    for account in accounts.values():
        if (not isinstance(account, dict) or set(account) != {'username', 'keychain_service'}
                or not nonempty(account['keychain_service']) or not nonempty(account['username'])
                or not _USERNAME.fullmatch(account['username']) or account['username'] in _ACCOUNTS):
            raise DrillError('invalid_config_account')
    if accounts['approver2']['username'] == accounts['approver3']['username']:
        raise DrillError('invalid_config_account')
    if not re.fullmatch(r'eios:action:[A-Za-z][A-Za-z0-9_.]{0,159}:[1-9][0-9]{0,8}', config['switch_action_type']):
        raise DrillError('invalid_config')
    config['base_url'] = check_base_url(config['base_url'])
    for key in ('ca_file', 'evidence_file', 'ids_file'):
        config[key] = Path(config[key]).expanduser()
    paths = (Path(path), *(config[key] for key in ('ca_file', 'evidence_file', 'ids_file')))
    if len({item.resolve() for item in paths}) != len(paths):
        raise DrillError('invalid_config_paths')
    return argparse.Namespace(**config)


def _fixed(value):
    """A value shown only if it is a fixed code, number or boolean (never free text)."""
    if isinstance(value, (bool, int)) or value is None:
        return value
    if isinstance(value, str) and _CODE.fullmatch(value):
        return value
    return '<omitted>'


def answer_view(body):
    if not isinstance(body, dict):
        return {}
    view = {k: _fixed(body[k]) for k in ANSWER_KEYS if k in body}
    details = body.get('details')
    if isinstance(details, dict) and 'reason' in details:
        view['details_reason'] = _fixed(details['reason'])
    return view


def row_view(row):
    return {k: _fixed(row.get(k)) for k in ROW_KEYS}


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def default_opener(context=None):
    # No proxy from the environment (ProxyHandler({})): the session goes straight to the stage workbench given on the command line.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect,
                                      urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
                                      urllib.request.HTTPSHandler(context=context))


def config_tls(config):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=config.ca_file)
    return context


class Workbench:
    """The workbench over HTTP for one account. `opener` is injectable (tests)."""

    def __init__(self, origin, opener=None, timeout=20):
        self.origin, self.opener, self.timeout, self.csrf = origin, opener or default_opener(), timeout, None

    def _call(self, method, path, body=None, *, csrf=False, key=False):
        headers = {'Origin': self.origin, 'Accept': 'application/json'}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False, separators=(',', ':')).encode()
            headers['Content-Type'] = 'application/json'
        if csrf:
            headers['X-CSRF-Token'] = self.csrf
        if key:
            headers['Idempotency-Key'] = 'drill-' + secrets.token_hex(16)
        request = urllib.request.Request(self.origin + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                status, raw = response.status, response.read()
        except urllib.error.HTTPError as failure:
            status, raw = failure.code, failure.read()
        except (urllib.error.URLError, OSError) as failure:
            raise DrillError('workbench unreachable: ' + type(failure).__name__) from None
        try:
            parsed = json.loads(raw or b'{}')
        except ValueError:
            parsed = {}
        return status, parsed

    def login(self, username, password):
        status, body = self._call('POST', API + '/auth/login', {'username': username, 'password': password})
        if status != 200 or not isinstance(body, dict) or not isinstance(body.get('csrf_token'), str):
            code = body.get('code') if isinstance(body, dict) else None
            safe_code = 'unauthenticated' if code == 'unauthenticated' else None
            raise DrillError(f'login refused (HTTP {status}, code {safe_code})', http=status, code='login_refused')
        self.csrf = body['csrf_token']

    def logout(self):
        if self.csrf:
            self._call('POST', API + '/auth/logout', {}, csrf=True)
            self.csrf = None

    def approvals(self):
        status, body = self._call('GET', API + '/approvals')
        if status != 200 or not isinstance(body, dict):
            raise DrillError(f'approvals read refused (HTTP {status})', http=status, code='approvals_read_refused')
        return body

    def act(self, operation, body):
        return self._call('POST', f'{API}/actions/{operation}', body, csrf=True, key=True)


class DrillParser(argparse.ArgumentParser):
    def error(self, message):
        raise DrillError('arguments malformed')


def parse(argv):
    p = DrillParser(description=__doc__.split('\n')[0])
    p.add_argument('--base-url')
    p.add_argument('--username')
    credentials = p.add_mutually_exclusive_group()
    credentials.add_argument('--password-file')
    credentials.add_argument('--config')
    p.add_argument('--account-label', help='a name for the evidence (e.g. approver3); never the username')
    p.add_argument('--evidence-file')
    p.add_argument('--dry-run', action='store_true')
    sub = p.add_subparsers(dest='step', required=True)
    sub.add_parser('list')
    r = sub.add_parser('request'); r.add_argument('--operation', required=True); r.add_argument('--body-json', required=True)
    d = sub.add_parser('decide'); d.add_argument('--approval-id', required=True); d.add_argument('--decision', required=True, choices=('approve', 'reject'))
    d.add_argument('--reason', required=True)
    c = sub.add_parser('cancel'); c.add_argument('--approval-id', required=True); c.add_argument('--reason', required=True)
    e = sub.add_parser('execute'); e.add_argument('--approval-id', required=True)
    phase = sub.add_parser('plan')
    phase.add_argument('--config', required=True)
    phase.add_argument('--phase', required=True, choices=('0', 'A', 'B', 'C'))
    phase.add_argument('--dry-run', action='store_true', default=argparse.SUPPRESS)
    a = p.parse_args(argv)
    if a.config:
        a.settings = read_config(a.config)
        if any(value is not None for value in (a.base_url, a.username, a.evidence_file, a.password_file)):
            raise DrillError('arguments malformed')
        if a.step == 'plan':
            if a.account_label is not None:
                raise DrillError('arguments malformed')
            return a
        if a.account_label not in _ACCOUNTS:
            raise DrillError('invalid_config_account')
        a.base_url = a.settings.base_url
        a.evidence_file = a.settings.evidence_file
        a.username = a.settings.accounts[a.account_label]['username']
    elif not all((a.base_url, a.username, a.password_file, a.account_label)):
        raise DrillError('arguments malformed')
    a.base_url = check_base_url(a.base_url)
    if not _USERNAME.fullmatch(a.username) or not _LABEL.fullmatch(a.account_label) or a.account_label == a.username:
        raise DrillError('username or account label malformed (the label must not be the username)')
    if getattr(a, 'approval_id', None) is not None and not _UUID.fullmatch(a.approval_id):
        raise DrillError('approval id must be a uuid')
    if getattr(a, 'reason', None) is not None and not 1 <= len(a.reason.strip()) <= 500:
        raise DrillError('reason must be 1-500 characters')
    if a.step == 'request':
        if not _OPERATION.fullmatch(a.operation):
            raise DrillError('operation malformed')
        try:
            a.body = json.loads(a.body_json)
        except ValueError:
            raise DrillError('body json malformed') from None
        if not isinstance(a.body, dict):
            raise DrillError('body json must be an object')
    return a


def plan(a):
    """What the step sends (method, path, body keys): the dry-run output, without values."""
    steps = [('POST', API + '/auth/login', ['password', 'username'])]
    if a.step == 'list':
        steps.append(('GET', API + '/approvals', []))
    elif a.step == 'request':
        steps.append(('POST', f'{API}/actions/{a.operation}', sorted(a.body)))
    elif a.step == 'decide':
        steps.append(('POST', API + '/actions/decide_approval', ['approval_id', 'decision', 'reason']))
    elif a.step == 'cancel':
        steps.append(('POST', API + '/actions/cancel_approval', ['approval_id', 'reason']))
    else:
        steps += [('GET', API + '/approvals', []), ('POST', API + '/actions/<operation of the approval>', ['<frozen inputs>'])]
    steps.append(('POST', API + '/auth/logout', []))
    return [{'method': m, 'path': path, 'body_keys': keys} for m, path, keys in steps]


def run_step(a, wb):
    """Logged in already. Returns (record, ok)."""
    if a.step == 'list':
        body = wb.approvals()
        columns = {k: [row_view(r) for r in approval_rows(body, k)] for k in ('to_decide', 'to_execute', 'mine')}
        solo = body.get('solo_mode') if isinstance(body.get('solo_mode'), dict) else {}
        return {'http': 200, 'columns': columns, 'solo_mode': {k: _fixed(solo.get(k)) for k in ('enabled', 'others_eligible')}}, True
    if a.step == 'request':
        status, body = wb.act(a.operation, a.body)
    elif a.step == 'decide':
        status, body = wb.act('decide_approval', {'approval_id': a.approval_id, 'decision': a.decision, 'reason': a.reason})
    elif a.step == 'cancel':
        status, body = wb.act('cancel_approval', {'approval_id': a.approval_id, 'reason': a.reason})
    else:
        rows = [r for r in approval_rows(wb.approvals(), 'to_execute') if r.get('approval_id') == a.approval_id]
        if not rows:
            return {'http': None, 'approval_id': a.approval_id, 'error': 'not_in_to_execute'}, False
        row = rows[0]
        # A contradictory/expired/rejected projection is not execution evidence.
        if row.get('status') != 'approved' or not isinstance(row.get('inputs'), dict) or not _OPERATION.fullmatch(str(row.get('operation'))):
            return {'http': None, 'approval_id': a.approval_id, 'error': 'not_executable_from_workbench'}, False
        status, body = wb.act(row['operation'], row['inputs'])
        body = {**(body if isinstance(body, dict) else {}), 'operation': row['operation']}
        body.setdefault('approval_id', a.approval_id)
    record = {'http': status, **answer_view(body)}
    if a.step in ('decide', 'cancel'):
        record.setdefault('approval_id', a.approval_id)
    return record, 200 <= status < 300


def approval_rows(body, column):
    rows = body.get(column, [])
    if not isinstance(rows, list):
        raise DrillError('invalid_approval_projection')
    return [row for row in rows if isinstance(row, dict)]


def emit(a, record, *, evidence=True, number=None):
    at = datetime.now(UTC).isoformat(timespec='seconds')
    line = json.dumps({'at': at, 'step': number or a.step, 'account': a.account_label, **record}, ensure_ascii=False, sort_keys=True)
    print(line, flush=True)
    if evidence and a.evidence_file:
        flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
        fd = private_open(a.evidence_file, flags) if getattr(a, 'settings', None) else os.open(a.evidence_file, flags, 0o600)
        with os.fdopen(fd, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    return at


def load_ids(config):
    try:
        ids = read_private_json(config.ids_file)
    except FileNotFoundError:
        return {}
    if not isinstance(ids, dict) or not set(ids) <= {'A1', 'A2', 'A3', 'A4', 'progress'}:
        raise DrillError('invalid_ids_file')
    progress = ids.get('progress', {})
    if (not all(isinstance(value, str) and _UUID.fullmatch(value) for key, value in ids.items() if key != 'progress')
            or not isinstance(progress, dict) or not set(progress) <= {'A', 'B', 'C'}):
        raise DrillError('invalid_ids_file')
    for phase, checkpoint in progress.items():
        steps = [step.number for step in phase_steps(config, phase, ids)]
        if (not isinstance(checkpoint, dict) or set(checkpoint) != {'step', 'status'}
                or checkpoint['step'] not in steps or checkpoint['status'] not in ('pending', 'verified')):
            raise DrillError('invalid_ids_file')
    return ids


def save_ids(path, ids):
    fd, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(ids, stream, sort_keys=True)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(temporary).unlink(missing_ok=True)


@contextmanager
def phase_lock(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = private_open(path.with_name(path.name + '.lock'), os.O_RDWR | os.O_CREAT)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def phase_steps(config, phase, ids):
    def step(number, action, expected, *, account='approver3', id_key=None, save=None, **arguments):
        return argparse.Namespace(step=action, number=number, expected=expected, account_label=account,
                                  approval_id=ids.get(id_key), save=save, settings=config,
                                  evidence_file=config.evidence_file, **arguments)

    def request(number, reason, expected='requested', *, save=None, enabled=True):
        body = dict(scope_kind='action_type', action_type=config.switch_action_type, enabled=enabled,
                    data_mode=None, reason=config.reasons[reason])
        return step(number, 'request', expected, operation='set_real_dispatch', body=body, save=save)

    if phase == '0':
        yield step('N10', 'list', 'solo_off')
    elif phase == 'A':
        yield request('8.1', 'R1', save='A1')
        yield step('8.2a-list', 'list', 'mine_only', id_key='A1')
        yield step('8.2a', 'decide', 'self_approval', id_key='A1', decision='approve', reason=config.reasons['self_approval_probe'])
        yield step('8.2-list', 'list', 'to_decide', account='approver2', id_key='A1')
        yield step('8.2', 'decide', '2xx', account='approver2', id_key='A1', decision='approve', reason=config.reasons['R1_approve'])
        yield step('8.3', 'execute', 'consumed', id_key='A1')
        yield request('8.4', 'R1_close', 'closed', enabled=False)
        yield request('8.5-request', 'R2', save='A2')
        yield step('8.5-cancel', 'cancel', '2xx', id_key='A2', reason=config.reasons['W'])
        yield request('8.5-cooldown', 'R2', 'cooldown')
        yield request('8.6', 'R3', save='A3')
    elif phase == 'B':
        yield step('8.7', 'decide', 'rejected', account='approver2', id_key='A3', decision='reject', reason=config.reasons['R3_reject'])
        yield request('8.8', 'R4', save='A4')
    else:
        yield step('8.8-list', 'list', 'expired', id_key='A4')
        yield step('8.8-execute', 'execute', 'expired_refusal', id_key='A4')


def recovery_point(config, phase, ids):
    checkpoint = ids.get('progress', {}).get(phase)
    if checkpoint:
        number = checkpoint['step']
        if checkpoint['status'] == 'pending':
            return {'verify_step': number}
        steps = [step.number for step in phase_steps(config, phase, ids)]
        following = steps[steps.index(number) + 1:]
        if following:
            return {'next_step': following[0]}
        return {'next_phase': {'A': 'B', 'B': 'C', 'C': 'complete'}[phase]}
    # Older IDs prove the creation step but cannot prove subsequent decisions or writes.
    if phase == 'A':
        if 'A3' in ids or 'A4' in ids:
            return {'next_phase': 'C' if 'A4' in ids else 'B'}
        if 'A2' in ids:
            return {'verify_step': '8.5-cancel'}
        if 'A1' in ids:
            return {'verify_step': '8.2a-list'}
    if phase == 'B' and 'A4' in ids:
        return {'next_phase': 'C'}
    return None


def matches(step, record, ok):
    expected = step.expected
    if expected in ('self_approval', 'cooldown'):
        return (record.get('http') == 409 and record.get('code') == 'not_allowed_in_state'
                and record.get('details_reason') == expected)
    if expected == 'expired_refusal':
        return record.get('error') == 'not_in_to_execute' or record.get('http') == 409
    if not ok:
        return False
    if expected == 'requested':
        return bool(_UUID.fullmatch(str(record.get('approval_id')))) and record.get('status') == 'waiting_approval'
    if expected == 'closed':
        return 'approval_id' not in record
    if expected == 'consumed':
        return record.get('approval') == 'consumed'
    if expected == 'rejected':
        return record.get('status') == 'rejected'
    if expected == '2xx':
        return True
    if expected == 'solo_off':
        return record['solo_mode']['enabled'] is False
    columns = {key: [row for row in rows if row['approval_id'] == step.approval_id]
               for key, rows in record['columns'].items()}
    if expected == 'mine_only':
        return (bool(columns['mine']) and not columns['to_decide'] and not columns['to_execute']
                and record['solo_mode']['enabled'] is False)
    if expected == 'to_decide':
        return bool(columns['to_decide'])
    return any(row['status'] == 'expired' for row in columns['mine'])


_STATES = {'waiting_approval', 'approved', 'rejected', 'cancelled', 'expired', 'required', 'consumed', 'invalid', 'applied', 'succeeded'}
_OUTCOME_CODES = {'not_allowed_in_state', 'self_approval', 'cooldown', 'not_in_to_execute', 'not_executable_from_workbench',
                  'target_cannot_approve', 'quorum_unreachable_in_solo_mode', 'forbidden', 'not_requester', 'approver_unauthorized',
                  'unauthenticated', 'invalid_request', 'login_refused', 'approvals_read_refused', 'workbench_error'}


def safe_record(step, record, *, all_rows=False):
    result = {'http': record.get('http')}
    approval_id = record.get('approval_id') or step.approval_id
    if isinstance(approval_id, str) and _UUID.fullmatch(approval_id):
        result['approval_id'] = approval_id
    for keys, allowed in ((('status', 'approval'), _STATES), (('code', 'reason', 'details_reason', 'error'), _OUTCOME_CODES)):
        for key in keys:
            value = record.get(key)
            if isinstance(value, str) and value in allowed:
                result[key] = value
    if step.step == 'list' and 'columns' in record:
        solo = record['solo_mode']['enabled']
        if isinstance(solo, bool):
            result['solo_mode'] = {'enabled': solo}
        result['columns'] = {
            key: [{'approval_id': row['approval_id'], 'status': row['status']} for row in rows
                  if _UUID.fullmatch(str(row['approval_id'])) and row['status'] in _STATES
                  and (all_rows or row['approval_id'] == step.approval_id)]
            for key, rows in record['columns'].items()
        }
    return result


def wait_for_enter(timeout=None):
    if timeout is None:
        return sys.stdin.readline().endswith('\n')
    deadline = time.monotonic() + timeout
    while (remaining := deadline - time.monotonic()) > 0:
        if select.select([sys.stdin], [], [], min(remaining, 3600))[0]:
            data = os.read(sys.stdin.fileno(), 4096)
            if b'\n' in data:
                break
            if not data:
                time.sleep(max(0, deadline - time.monotonic()))
                break
    return True


def error_record(failure):
    return {'http': failure.http, 'error': failure.code}


def prepare_evidence(config):
    config.evidence_file.parent.mkdir(parents=True, exist_ok=True)
    os.close(private_open(config.evidence_file, os.O_WRONLY | os.O_APPEND | os.O_CREAT))


def run_phase(args, opener):
    config, phase = args.settings, args.phase
    presence = argparse.Namespace(step='N9', account_label=None, settings=config, evidence_file=config.evidence_file)
    if args.dry_run:
        if phase == '0':
            for label in _ACCOUNTS:
                presence.account_label = label
                emit(presence, {'dry_run': True}, evidence=False)
        for step in phase_steps(config, phase, {}):
            emit(step, {'dry_run': True, 'requests': plan(step)}, evidence=False, number=step.number)
        return 0

    if phase == '0':
        return execute_phase(config, phase, {}, opener, presence)
    with phase_lock(config.ids_file) as locked:
        if not locked:
            print(json.dumps({'phase': phase, 'error': 'phase_in_progress'}), flush=True)
            return 1
        ids = load_ids(config)
        point = recovery_point(config, phase, ids)
        if point:
            print(json.dumps({'phase': phase, 'error': 'phase_replay_refused', **point}), flush=True)
            return 1
        return execute_phase(config, phase, ids, opener, presence)


def execute_phase(config, phase, ids, opener, presence):
    required_id = {'B': 'A3', 'C': 'A4'}.get(phase)
    if required_id and required_id not in ids:
        raise DrillError('missing_approval_id')
    if phase == '0':
        for label in _ACCOUNTS:
            presence.account_label = label
            try:
                keychain(config.accounts[label]['keychain_service'], presence_only=True)
            except DrillError as failure:
                emit(presence, {'error': str(failure)}, evidence=False)
                return 2
    labels = _ACCOUNTS if phase in ('A', 'B') else ('approver3',)
    passwords = {label: keychain(config.accounts[label]['keychain_service']) for label in labels}
    context = config_tls(config)
    prepare_evidence(config)
    if phase == '0':
        for label in _ACCOUNTS:
            presence.account_label = label
            emit(presence, {'status': 'present'})

    sessions, times = {}, {}
    progress = ids.setdefault('progress', {})
    for step in phase_steps(config, phase, ids):
        plan(step)
        label = step.account_label
        try:
            if label not in sessions:
                wb = Workbench(config.base_url, opener or default_opener(context))
                wb.login(config.accounts[label]['username'], passwords.pop(label))
                sessions[label] = wb
            if step.step != 'list':
                # Persist before sending a possible write. A lost response is an unknown result.
                progress[phase] = {'step': step.number, 'status': 'pending'}
                save_ids(config.ids_file, ids)
            record, ok = run_step(step, sessions[label])
        except DrillError as failure:
            emit(step, error_record(failure), number=step.number)
            return 1
        except OSError:
            emit(step, {'error': 'ids_write_failed'}, number=step.number)
            return 1
        result = safe_record(step, record)
        if not matches(step, record, ok):
            emit(step, {**result, 'error': 'unexpected_result'}, number=step.number)
            return 1
        at = emit(step, result, number=step.number)
        if step.save:
            ids[step.save] = record['approval_id']
        if phase in progress:
            progress[phase] = {'step': step.number, 'status': 'verified'}
            try:
                save_ids(config.ids_file, ids)
            except OSError:
                emit(step, {**result, 'error': 'ids_write_failed'}, number=step.number)
                return 1
        time_key = {'8.1': 'T81', '8.3': '8.3', '8.4': '8.4', '8.6': 'T86', '8.8': 'T88'}.get(step.number)
        if time_key:
            times[time_key] = at
        if step.number == '8.3':
            print('请等待调度核对开关后按回车，超时自动继续。', file=sys.stderr, flush=True)
            wait_for_enter(config.pause_after_8_3_seconds)
        if step.number == '8.7':
            print('调度确认 approval_waiting 已解除后，请按回车。', file=sys.stderr, flush=True)
            if not wait_for_enter():
                emit(step, {'error': 'confirmation_required'}, number=step.number)
                return 1
    for wb in sessions.values():
        try:
            wb.logout()
        except DrillError:
            pass
    if times:
        print(json.dumps({'phase': phase, **times}), flush=True)
    return 0


def run_single(a, opener):
    if not a.config:
        password = read_password(a.password_file)
    if a.dry_run:
        emit(a, {'dry_run': True, 'requests': plan(a)}, evidence=False)
        return 0
    if a.config:
        password = keychain(a.settings.accounts[a.account_label]['keychain_service'])
        context = config_tls(a.settings)
        opener = opener or default_opener(context)
        prepare_evidence(a.settings)
    wb = Workbench(a.base_url, opener)
    try:
        wb.login(a.username, password)
        del password
        record, ok = run_step(a, wb)
    except DrillError as failure:
        emit(a, error_record(failure) if a.config else {'error': str(failure)})
        return 1
    finally:
        try:
            wb.logout()
        except DrillError:
            pass
    if a.config:
        a.approval_id = getattr(a, 'approval_id', None)
        record = safe_record(a, record, all_rows=True)
    emit(a, record)
    return 0 if ok else 1


def main(argv=None, opener=None):
    try:
        a = parse(sys.argv[1:] if argv is None else argv)
        return run_phase(a, opener) if a.step == 'plan' else run_single(a, opener)
    except DrillError as failure:
        print(json.dumps({'error': str(failure)}, ensure_ascii=False), file=sys.stderr)
        return 2
    except (OSError, ValueError, RecursionError, RuntimeError):
        print(json.dumps({'error': 'local_input_or_io_error'}), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print(json.dumps({'error': 'interrupted'}), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
