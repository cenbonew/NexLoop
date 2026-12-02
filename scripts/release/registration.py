"""Deployment registration (DEPLOY-REGISTRATION-DESIGN r2, L6 conditions D1-D7; owner 2026-12-01: custodian = the owner, signer =
nexloop-release, the dispatcher only triggers; merged before the 3461b1b3 deployment).

A signed, append-only record per promote saying which release id runs for which tenant on which lane from when, and who may read
which fields through which entry. Deployment metadata only: manifest digests, the server-side identity readback, the approved entry
file - never a business object, session, message, cost or policy, and never a grant (dispatch authority stays in EIOS/PG).

Layout: <RELEASE_ROOT>/registrations/<seq>-<kind>-<release_id>.json (+ .json.sig, + .tenant-readback.json), created with
O_CREAT|O_EXCL, fsynced, made read-only. One hash chain over every record (previous_registration_sha256). Two external anchors per
record (D2): an entry in deployments.json (written here) and the stage_release log line of the register step (written there); a
reader requires registrations <-> deployments.json <-> log to match one to one, so a truncated tail shows as an anchor without a
record. Kinds: deployment, revocation, correction (D6), all append-only; nothing is ever rewritten.

Escalation clause (D6, verbatim from INTAKE-CHECKLIST section 2 item 7): this registration supports the section-A wiring judgement
only. It does not release B, does not sign D or E, AT-023 or AT-024, and proves neither zero egress, zero cost nor sampling rights."""
import hashlib
import json
import os
import re
from datetime import datetime
from pathlib import Path

import release

SCHEMA = 'nexloop.deploy-registration.v1'
NAMESPACE = 'nexloop-deploy-registration'
KINDS = ('deployment', 'revocation', 'correction')
REQUIRED_ROLES = ('message-relay', 'message-relay-2', 'agent-host', 'reply-guarantor')  # D4
ENTRY_KIND, ENTRY_READS = 'registration_projection', 'deployment_registration_only'
READABLE = ('tenant', 'lane', 'release', 'effective_at', 'registration_id')
CUSTODIAN, SIGNED_AS, TRIGGERED_BY = 'owner', release.SIGNER_IDENTITY, 'dispatcher'
READBACK_FIELDS = ('tenant_id', 'subject_principal_id', 'world', 'read_at')
_UTC = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z')
_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}')
_IMAGE = re.compile(r'sha256:[0-9a-f]{64}')
_HEX64 = re.compile(r'[0-9a-f]{64}')
# Never written (design section 1 "禁止写入"): addresses, host names, users, credentials, DSNs. Checked on every string.
_FORBIDDEN = [
    ('address', re.compile(r'\b(?:\d{1,3}\.){3}\d{1,3}\b')),
    ('address', re.compile(r'\b[0-9a-f]{1,4}(?::[0-9a-f]{0,4}){3,7}\b', re.I)),
    ('dsn', re.compile(r'\b[a-z][a-z0-9+]*://', re.I)),
    ('credential', re.compile(r'(?:password|passwd|pwd|secret|token|api[_-]?key)\s*[=:]', re.I)),
    ('credential', re.compile(r'-----BEGIN [A-Z ]*KEY-----')),
    ('credential', re.compile(r'\b(?:ssh-(?:ed25519|rsa)|ecdsa-sha2-\S+) AAAA')),
    ('dsn', re.compile(r'\b(?:host|user|dbname|sslkey|sslcert|port)=\S', re.I)),
    ('user_or_host', re.compile(r'[A-Za-z0-9._-]+@[A-Za-z0-9.-]+')),
    ('host_name', re.compile(r'\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:lan|local|internal|home|corp|com|net|org|io|cn|dev|invalid|example|test)\b', re.I)),
]


class Refused(release.Refused):
    """Not written / not accepted."""


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return (json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')) + '\n').encode()


def _strings(value, path='$'):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(k, path + '.<key>')
            yield from _strings(v, f'{path}.{k}')
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _strings(v, f'{path}[{i}]')


def forbidden(value):
    """[(json path, category)] of every string that looks like an address, host name, user, credential or DSN."""
    hits = []
    for path, text in _strings(value):
        for category, pattern in _FORBIDDEN:
            if pattern.search(text):
                hits.append((path, category))
                break
    return hits


def _utc(text, what):
    if not isinstance(text, str) or not _UTC.fullmatch(text):
        raise Refused(f'{what}: UTC seconds ending in Z')
    return datetime.fromisoformat(text.replace('Z', '+00:00'))


def directory(root):
    return Path(root) / 'registrations'


def records(root):
    """[(path, bytes, record)] in sequence order."""
    d = directory(root)
    if not d.is_dir():
        return []
    out = []
    for path in sorted(d.glob('*.json')):
        if path.name.endswith('.tenant-readback.json'):
            continue
        data = path.read_bytes()
        out.append((path, data, json.loads(data)))
    return sorted(out, key=lambda r: r[2].get('seq', 0))


def _create(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _role_problems(record):
    problems = []
    running = {r.get('role') for r in (record.get('release') or {}).get('running') or []}
    claimants = {r.get('role') for r in (record.get('lane') or {}).get('claimants') or []}
    for role in REQUIRED_ROLES:
        if role not in running:
            problems.append('missing_running_role:' + role)
        if role not in claimants:
            problems.append('missing_claimant_role:' + role)
    return problems


def _entry_problems(record):
    entry = record.get('read_entry')
    if entry is None:
        return ['read_entry_missing']
    problems = []
    if entry.get('kind') != ENTRY_KIND or entry.get('reads') != ENTRY_READS:
        problems.append('read_entry_not_a_registration_projection')
    for key in ('name', 'role', 'fields'):
        if not entry.get(key):
            problems.append('read_entry_incomplete:' + key)
    readers = record.get('readers')
    if not readers:
        problems.append('readers_missing')
    tenant = (record.get('tenant') or {}).get('tenant_id')
    for reader in readers or []:
        if not reader.get('reader'):
            problems.append('reader_unnamed')
        if reader.get('tenant_id') != tenant:
            problems.append('reader_tenant_differs:' + str(reader.get('reader')))
        if set(reader.get('fields') or []) - set(READABLE):
            problems.append('reader_field_outside_registration:' + str(reader.get('reader')))
    return problems


def _manifest(root, release_id):
    d = Path(root) / 'releases' / release_id
    manifest = d / 'manifest.json'
    if not manifest.is_file() or not (d / 'manifest.json.sig').is_file():
        raise Refused('release not sealed in this archive: ' + release_id)
    return d, json.loads(manifest.read_text())


def build(root, inputs, *, previous=None):
    """The record a register call would write, or Refused. `inputs`: kind, release_id, lane {name, queue, run_profile_sha256,
    claimants, not_deployed}, running, readback (the identity_readback JSON), expected_tenant_id, entry {read_entry, readers},
    effective_at, deploy_log_record_sha256, refers_to {registration_id, sha256} (revocation/correction)."""
    kind = inputs.get('kind')
    if kind not in KINDS:
        raise Refused('kind: deployment | revocation | correction')
    rid = inputs.get('release_id')
    d, manifest = _manifest(root, rid)
    effective = _utc(inputs.get('effective_at'), 'effective_at')
    lane = inputs.get('lane') or {}
    if not _NAME.fullmatch(str(lane.get('name', ''))) or not _NAME.fullmatch(str(lane.get('queue', ''))):
        raise Refused('lane: name and queue')
    if not _HEX64.fullmatch(str(lane.get('run_profile_sha256', ''))):
        raise Refused('lane.run_profile_sha256')
    not_deployed = list(lane.get('not_deployed') or [])
    if set(not_deployed) & set(REQUIRED_ROLES):  # D4: a required role is never "not deployed"
        raise Refused('a required role is listed as not deployed')
    for group in (lane.get('claimants') or [], inputs.get('running') or []):
        for item in group:
            if not _NAME.fullmatch(str(item.get('role', ''))) or not _NAME.fullmatch(str(item.get('instance', ''))) \
                    or not _IMAGE.fullmatch(str(item.get('image_id', ''))):
                raise Refused('claimants/running: role, instance (container name), image_id sha256:<64 hex>')
    digests = {i['reference'].split('@', 1)[1] for i in manifest.get('images') or [] if '@' in i.get('reference', '')}
    for item in inputs.get('running') or []:
        if item.get('manifest_digest') not in digests:
            raise Refused('running: manifest_digest not in the signed manifest: ' + str(item.get('role')))
    readback = inputs.get('readback') or {}
    if set(readback) - {'ok'} != set(READBACK_FIELDS) or readback.get('world') != 'real':
        raise Refused('readback: the identity_readback fields of world real')
    _utc(readback.get('read_at'), 'readback.read_at')
    if readback.get('tenant_id') != inputs.get('expected_tenant_id'):  # D5: the configured value only compares
        raise Refused('the server-side tenant differs from the configured one')
    entry = inputs.get('entry') or {}
    readers = entry.get('readers')
    for reader in readers or []:
        if reader.get('tenant_id') != readback['tenant_id']:
            raise Refused('a reader names another tenant')
    read_entry = entry.get('read_entry')
    if read_entry is not None and (read_entry.get('kind') != ENTRY_KIND or read_entry.get('reads') != ENTRY_READS):
        raise Refused('read_entry: kind registration_projection, reads deployment_registration_only')
    chain = records(root)
    same_lane = [r for _, _, r in chain if r['tenant']['tenant_id'] == readback['tenant_id'] and r['lane']['name'] == lane['name']]
    if same_lane and effective < max(_utc(r['effective_at'], 'effective_at') for r in same_lane):
        raise Refused('effective_at before an earlier registration of this lane (no back-filled window)')
    refers = inputs.get('refers_to')
    if kind == 'deployment':
        if refers is not None:
            raise Refused('a deployment refers to nothing')
    else:
        target = next(((p, b, r) for p, b, r in chain if r['registration_id'] == (refers or {}).get('registration_id')), None)
        if target is None or sha256_bytes(target[1]) != refers.get('sha256'):
            raise Refused('refers_to: an existing registration and its sha256')
        if target[2]['kind'] == 'revocation':
            raise Refused('a revocation is not revoked or corrected')
        if effective < _utc(target[2]['effective_at'], 'effective_at'):
            raise Refused('a revocation or correction cannot take effect before the record it refers to')
    log_sha = inputs.get('deploy_log_record_sha256')
    if log_sha is not None and not _HEX64.fullmatch(str(log_sha)):
        raise Refused('deploy_log_record_sha256')
    seq = (chain[-1][2]['seq'] + 1) if chain else 1
    base = f'{seq:06d}-{kind}-{rid}'
    readback_bytes = canonical({k: readback[k] for k in READBACK_FIELDS})
    record = {
        'schema': SCHEMA, 'kind': kind, 'registration_id': f'{rid}:{lane["name"]}:{seq}', 'seq': seq,
        'previous_registration_sha256': sha256_bytes(chain[-1][1]) if chain else None,
        'refers_to': refers if kind != 'deployment' else None,
        'tenant': {'tenant_id': readback['tenant_id'], 'world': 'real', 'source': 'server_authentication',
                   'service_principal': readback['subject_principal_id'], 'readback_file': base + '.tenant-readback.json',
                   'readback_sha256': sha256_bytes(readback_bytes)},
        'lane': {'name': lane['name'], 'queue': lane['queue'], 'run_profile_sha256': lane['run_profile_sha256'],
                 'claimants': lane.get('claimants') or [], 'not_deployed': not_deployed},
        'release': {'release_id': rid, 'commit': manifest['commit'], 'manifest_sha256': release.sha256_file(d / 'manifest.json'),
                    'manifest_sig_sha256': release.sha256_file(d / 'manifest.json.sig'), 'running': inputs.get('running') or []},
        'effective_at': inputs['effective_at'], 'read_entry': read_entry, 'readers': readers,
        'signed_as': SIGNED_AS, 'custodian': CUSTODIAN, 'triggered_by': TRIGGERED_BY,
        'deploy_log_record_sha256': log_sha,
    }
    hits = forbidden(record) + forbidden({k: readback[k] for k in READBACK_FIELDS})
    if hits:
        raise Refused('refused to write a forbidden value at ' + ', '.join(f'{p} ({c})' for p, c in hits))
    return base, record, readback_bytes


def register(root, inputs, key, *, record_anchor):
    """Write one record (exclusive create, fsync, sign, read-only) and its deployments.json anchor. Returns the anchor fields.
    A result-unknown retry finds the same kind/release/lane/effective_at already written and is refused, never rewritten."""
    root = Path(root)
    chain = records(root)
    for _, data, r in chain:
        if (r['kind'], r['release']['release_id'], r['lane']['name'], r['effective_at']) == \
                (inputs.get('kind'), inputs.get('release_id'), (inputs.get('lane') or {}).get('name'), inputs.get('effective_at')):
            raise Refused(f'already registered: {r["registration_id"]} {sha256_bytes(data)}')
    base, record, readback_bytes = build(root, inputs)
    d = directory(root)
    d.mkdir(mode=0o755, exist_ok=True)
    body = canonical(record)
    readback_path, record_path = d / (base + '.tenant-readback.json'), d / (base + '.json')
    _create(readback_path, readback_bytes)
    _create(record_path, body)
    release.sign_file(record_path, key, namespace=NAMESPACE)
    for path in (readback_path, record_path, Path(str(record_path) + '.sig')):
        path.chmod(0o444)
    anchor = {'registration_id': record['registration_id'], 'registration_sha256': sha256_bytes(body), 'kind': record['kind'],
              'release_id': record['release']['release_id']}
    record_anchor(anchor)
    return anchor


def log_anchors(log_lines):
    """The register-step anchors of a stage_release log (the second external anchor, D2)."""
    out = []
    for line in log_lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        a = (entry.get('facts') or {}).get('registration') if entry.get('step') == 'register' and entry.get('ok') else None
        if isinstance(a, dict):
            out.append({'registration_id': a.get('registration_id'), 'registration_sha256': a.get('registration_sha256')})
    return out


def effective(chain, tenant, lane, at):
    """The record in effect for tenant/lane at `at` (half-open [effective_at, next record of the lane)), after revocations and
    corrections; None if none. Two in effect at once: Refused."""
    at = _utc(at, 'at')
    revoked, replaced = set(), set()
    for _, _, r in chain:
        if r['kind'] in ('revocation', 'correction') and _utc(r['effective_at'], 'effective_at') <= at:
            (revoked if r['kind'] == 'revocation' else replaced).add(r['refers_to']['registration_id'])
    candidates = [(d, r) for _, d, r in chain if r['kind'] != 'revocation' and r['tenant']['tenant_id'] == tenant
                  and r['lane']['name'] == lane and _utc(r['effective_at'], 'effective_at') <= at and r['registration_id'] not in replaced]
    if not candidates:
        return None
    latest = max(_utc(r['effective_at'], 'effective_at') for _, r in candidates)
    current = [(d, r) for d, r in candidates if _utc(r['effective_at'], 'effective_at') == latest]
    if len(current) != 1:
        raise Refused('two registrations in effect at the same time')
    data, r = current[0]
    if r['registration_id'] in revoked:  # revoked: nothing is in effect (the earlier record's interval ended where this one began)
        return None
    return r, sha256_bytes(data)


def check(root, allowed_signers, *, deployments, log_lines=None, current=None, tenant=None, lane=None, at=None):
    """Read-only verification for A (design section 3). Returns {problems: [...], effective: ...}; an empty list is a pass."""
    root = Path(root)
    problems = []
    chain = records(root)
    previous = None
    for seq, (path, data, r) in enumerate(chain, start=1):
        rid = r.get('registration_id')
        if r.get('schema') != SCHEMA or r.get('seq') != seq:
            problems.append(f'chain_sequence:{rid}')
        if r.get('previous_registration_sha256') != previous:
            problems.append(f'chain_broken:{rid}')
        previous = sha256_bytes(data)
        if canonical(r) != data:
            problems.append(f'not_canonical:{rid}')
        try:
            release.verify_file(path, allowed_signers, namespace=NAMESPACE, what='registration')
        except release.Refused:
            problems.append(f'registration_signature:{rid}')
        if r.get('custodian') != CUSTODIAN or r.get('signed_as') != SIGNED_AS or r.get('triggered_by') != TRIGGERED_BY:
            problems.append(f'custody:{rid}')
        t = r.get('tenant') or {}
        rb = directory(root) / str(t.get('readback_file'))
        if t.get('source') != 'server_authentication' or not rb.is_file() or sha256_bytes(rb.read_bytes()) != t.get('readback_sha256'):
            problems.append(f'tenant_readback:{rid}')
        if forbidden(r):
            problems.append(f'forbidden_value:{rid}')
        if r.get('kind') != 'revocation':
            problems += [f'{p}:{rid}' for p in _role_problems(r) + _entry_problems(r)]
            rel = r.get('release') or {}
            try:
                d, manifest = _manifest(root, rel.get('release_id'))
                release.verify_signature(d, allowed_signers)
                if release.sha256_file(d / 'manifest.json') != rel.get('manifest_sha256') or manifest.get('commit') != rel.get('commit'):
                    problems.append(f'manifest_differs:{rid}')
            except release.Refused:
                problems.append(f'manifest_signature:{rid}')
    # D2: registrations <-> deployments.json <-> log, one to one.
    ours = [{'registration_id': r['registration_id'], 'registration_sha256': sha256_bytes(data)} for _, data, r in chain]
    anchor1 = [{'registration_id': e.get('registration_id'), 'registration_sha256': e.get('registration_sha256')}
               for e in deployments if 'registration_sha256' in e]
    if anchor1 != ours:
        problems.append('anchor_deployments_mismatch')
    if log_lines is None:
        problems.append('anchor_log_not_checked')
    elif log_anchors(log_lines) != ours:
        problems.append('anchor_log_mismatch')
    result = {'records': len(chain), 'effective': None}
    if tenant is not None:
        try:
            found = effective(chain, tenant, lane, at)
        except Refused as error:
            problems.append(str(error).replace(' ', '_'))
            found = None
        if found is None:
            problems.append('no_registration_in_effect')
        else:
            r, digest = found
            result['effective'] = {'registration_id': r['registration_id'], 'registration_sha256': digest, 'commit': r['release']['commit']}
            if current is None:
                problems.append('current_projection_not_checked')
            else:  # D3: the live claimants, images and run profile must equal the registration in effect
                def pairs(items):
                    return sorted((i.get('role'), i.get('instance'), i.get('image_id')) for i in items or [])
                if pairs(current.get('claimants')) != pairs(r['lane']['claimants']) \
                        or pairs(current.get('running')) != pairs(r['release']['running']) \
                        or current.get('run_profile_sha256') != r['lane']['run_profile_sha256']:
                    problems.append('registration_differs_from_current')
    result['problems'] = problems
    return result


def show(root, *, tenant, lane, at, reader, allowed_signers=None):
    """The restricted entry's output: the record in effect, cut to the named reader's fields (D4). With allowed_signers every record
    of the chain (deployments, revocations, corrections) must carry a valid registration signature first: an unsigned or altered
    record can neither be shown nor hide the record in effect."""
    chain = records(root)
    if allowed_signers is not None:
        for path, _, r in chain:
            try:
                release.verify_file(path, allowed_signers, namespace=NAMESPACE, what='registration')
            except release.Refused:
                raise Refused('registration signature: ' + str(r.get('registration_id'))) from None
    found = effective(chain, tenant, lane, at)
    if found is None:
        raise Refused('no registration in effect')
    r, digest = found
    allowed = next((x for x in r.get('readers') or [] if x.get('reader') == reader), None)
    if allowed is None or allowed.get('tenant_id') != tenant:
        raise Refused('reader not named in the registration')
    out = {k: r[k] for k in allowed.get('fields') or [] if k in READABLE and k in r}
    return {'registration_sha256': digest, **out}
