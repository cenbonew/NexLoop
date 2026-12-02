"""Deployment registration (DEPLOY-REGISTRATION-DESIGN r2, L6 D1-D7): scripts/release/registration.py through archive.py, and the
stage_release register step. Offline: temporary ssh keys, synthetic readbacks and a synthetic signed release; no host, no database."""
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts' / 'release'))
sys.path.insert(0, str(ROOT / 'scripts' / 'deploy'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import archive  # noqa: E402
import registration as G  # noqa: E402
import release  # noqa: E402
from support.writable_tree import make_writable  # noqa: E402

TENANT = '7d1e2f30-0000-4000-8000-00000000000a'
OTHER = '7d1e2f30-0000-4000-8000-00000000000b'
IMG = {role: 'sha256:' + c * 64 for role, c in zip(G.REQUIRED_ROLES, 'abcd')}
DIGEST = {role: 'sha256:' + c * 64 for role, c in zip(G.REQUIRED_ROLES, '1234')}


@pytest.fixture(autouse=True)
def writable_after(tmp_path):
    yield
    make_writable(tmp_path)


def keypair(tmp, name='reg-key', namespaces=(release.NAMESPACE, G.NAMESPACE)):
    key = tmp / name
    subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'synthetic-test-key', '-f', str(key)], check=True)
    allowed = tmp / (name + '.allowed')
    allowed.write_text(f'{release.SIGNER_IDENTITY} namespaces="{",".join(namespaces)}" {(tmp / (name + ".pub")).read_text().strip()}\n')
    return key, allowed


def sealed_release(root, key, n=1):
    rid = f'20261201-{n:012x}-1'
    d = root / 'releases' / rid
    d.mkdir(parents=True)
    images = [{'name': role, 'reference': f'nexloop/{role}@{DIGEST[role]}'} for role in G.REQUIRED_ROLES]
    (d / 'manifest.json').write_text(json.dumps({'release_id': rid, 'commit': f'{n:040x}', 'images': images}))
    release.sign(d, key)
    archive._read_only(d)
    return rid


@pytest.fixture
def arc(tmp_path):
    key, allowed = keypair(tmp_path)
    root = tmp_path / 'release-root'
    rid = sealed_release(root, key)
    return {'root': root, 'key': key, 'allowed': allowed, 'rid': rid, 'tmp': tmp_path}


def running():
    return [{'role': r, 'instance': f'nexloop-{r}-1', 'image_id': IMG[r], 'manifest_digest': DIGEST[r]} for r in G.REQUIRED_ROLES]


def claimants():
    return [{'role': r, 'instance': f'nexloop-{r}-1', 'image_id': IMG[r]} for r in G.REQUIRED_ROLES]


def inputs(rid, **over):
    base = {'kind': 'deployment', 'release_id': rid, 'effective_at': '2026-12-02T01:00:00Z',
            'lane': {'name': 'lane-a', 'queue': 'queue-a', 'run_profile_sha256': 'e' * 64, 'claimants': claimants(), 'not_deployed': ['keeper']},
            'running': running(), 'expected_tenant_id': TENANT,
            'readback': {'ok': True, 'tenant_id': TENANT, 'subject_principal_id': 'relay-principal-a', 'world': 'real', 'read_at': '2026-12-02T01:00:05Z'},
            'entry': {'read_entry': {'name': 'show-registration', 'kind': G.ENTRY_KIND, 'reads': G.ENTRY_READS, 'role': 'reader-a',
                                     'fields': list(G.READABLE)},
                      'readers': [{'reader': 'reader-a', 'tenant_id': TENANT, 'fields': ['lane', 'release', 'effective_at', 'registration_id']}]},
            'deploy_log_record_sha256': 'f' * 64}
    base.update(over)
    return base


def register(a, doc):
    return G.register(a['root'], doc, a['key'], record_anchor=lambda x: archive.record_registration_anchor(a['root'], x))


def log_line(anchor):
    return json.dumps({'step': 'register', 'ok': True, 'facts': {'registration': {k: anchor[k] for k in ('registration_id', 'registration_sha256')}}})


def check(a, lines, **kw):
    return G.check(a['root'], a['allowed'], deployments=archive._deployments(a['root'], anchors=True), log_lines=lines, **kw)


def live():
    return {'claimants': claimants(), 'running': running(), 'run_profile_sha256': 'e' * 64}


def files(a):
    d = G.directory(a['root'])
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


def test_a_registration_is_written_once_signed_sealed_anchored_and_checks_ok(arc):
    anchor = register(arc, inputs(arc['rid']))
    names = files(arc)
    assert names == [f'000001-deployment-{arc["rid"]}.json', f'000001-deployment-{arc["rid"]}.json.sig', f'000001-deployment-{arc["rid"]}.tenant-readback.json']
    assert all(not os.access(G.directory(arc['root']) / n, os.W_OK) for n in names)
    record = json.loads((G.directory(arc['root']) / names[0]).read_text())
    assert record['tenant']['tenant_id'] == TENANT and record['tenant']['source'] == 'server_authentication'
    assert record['release']['commit'] == f'{1:040x}' and record['custodian'] == 'owner' and record['signed_as'] == 'nexloop-release'
    assert record['triggered_by'] == 'dispatcher' and record['previous_registration_sha256'] is None
    readback = (G.directory(arc['root']) / names[2]).read_bytes()
    assert G.sha256_bytes(readback) == record['tenant']['readback_sha256'] and set(json.loads(readback)) == set(G.READBACK_FIELDS)
    deployments = archive._deployments(arc['root'], anchors=True)
    assert deployments[-1]['registration_sha256'] == anchor['registration_sha256'] and 'deployed_at' not in deployments[-1]
    out = check(arc, [log_line(anchor)], current=live(), tenant=TENANT, lane='lane-a', at='2026-12-02T02:00:00Z')
    assert out['problems'] == [] and out['effective']['registration_id'] == anchor['registration_id']
    # Readers of deployment records (retention) skip the anchor entry: it has no deployed_at.
    archive.record_deployment(arc['root'], arc['rid'], known_good=True)
    assert [d['release_id'] for d in archive._deployments(arc['root'])] == [arc['rid']] and len(archive._deployments(arc['root'], anchors=True)) == 2


@pytest.mark.parametrize('over, why', [
    ({'expected_tenant_id': OTHER}, 'differs from the configured'),
    ({'readback': {'ok': True, 'tenant_id': TENANT, 'subject_principal_id': 'p', 'world': 'test', 'read_at': '2026-12-02T01:00:05Z'}}, 'world real'),
    ({'entry': {'read_entry': None, 'readers': [{'reader': 'reader-a', 'tenant_id': OTHER, 'fields': ['lane']}]}}, 'another tenant'),
    ({'entry': {'read_entry': {'name': 'x', 'kind': 'ssh_file', 'reads': 'any', 'role': 'r', 'fields': ['lane']}, 'readers': []}}, 'registration_projection'),
    ({'effective_at': '2026-12-02T01:00:00+00:00'}, 'Z'),
])
def test_a_wrong_tenant_source_reader_or_entry_writes_nothing(arc, over, why):
    with pytest.raises(G.Refused, match=why):
        register(arc, inputs(arc['rid'], **over))
    assert files(arc) == [] and archive._deployments(arc['root'], anchors=True) == []


def test_a_retry_with_an_unknown_result_is_refused_and_changes_nothing(arc):
    register(arc, inputs(arc['rid']))
    before = {n: (G.directory(arc['root']) / n).read_bytes() for n in files(arc)}
    with pytest.raises(G.Refused, match='already registered'):
        register(arc, inputs(arc['rid']))
    assert {n: (G.directory(arc['root']) / n).read_bytes() for n in files(arc)} == before
    with pytest.raises(FileExistsError):  # the exclusive create itself
        G._create(G.directory(arc['root']) / files(arc)[0], b'x')


def test_a_removed_or_inserted_record_breaks_the_chain_and_a_truncated_tail_shows_in_the_anchors(arc):
    a1 = register(arc, inputs(arc['rid']))
    a2 = register(arc, inputs(arc['rid'], effective_at='2026-12-03T01:00:00Z'))
    a3 = register(arc, inputs(arc['rid'], effective_at='2026-12-04T01:00:00Z'))
    lines = [log_line(a) for a in (a1, a2, a3)]
    assert check(arc, lines)['problems'] == []
    d = G.directory(arc['root'])
    make_writable(d)
    middle = sorted(d.glob('000002-*'))
    saved = {p: p.read_bytes() for p in middle}
    for p in middle:
        p.unlink()
    problems = check(arc, lines)['problems']
    assert any(p.startswith('chain_') for p in problems) and 'anchor_deployments_mismatch' in problems
    for p, data in saved.items():
        p.write_bytes(data)
    tail = sorted(d.glob('000003-*'))
    for p in tail:
        p.unlink()
    problems = check(arc, lines)['problems']
    assert problems == ['anchor_deployments_mismatch', 'anchor_log_mismatch']  # the chain alone cannot see a truncated tail (D2)
    assert 'anchor_log_not_checked' in check(arc, None)['problems']


def test_a_registration_signed_under_the_manifest_namespace_does_not_verify(arc):
    register(arc, inputs(arc['rid']))
    path = next(p for p in G.directory(arc['root']).glob('*-deployment-*.json') if not p.name.endswith('.tenant-readback.json'))
    sig = Path(str(path) + '.sig')
    make_writable(G.directory(arc['root']))
    sig.unlink()
    release.sign_file(path, arc['key'], namespace=release.NAMESPACE)
    assert any(p.startswith('registration_signature:') for p in check(arc, None)['problems'])
    with pytest.raises(release.Refused):  # and a manifest signature is not accepted under the registration namespace either
        release.verify_file(arc['root'] / 'releases' / arc['rid'] / 'manifest.json', arc['allowed'], namespace=G.NAMESPACE)


def test_a_signature_of_one_namespace_never_stands_in_for_the_other(arc):
    # A registration-namespace signature presented as the manifest signature is refused...
    d = arc['tmp'] / 'fake-release'
    d.mkdir()
    (d / 'manifest.json').write_text('{"release_id": "x"}')
    release.sign_file(d / 'manifest.json', arc['key'], namespace=G.NAMESPACE)
    with pytest.raises(release.Refused, match='manifest signature invalid'):
        release.verify_signature(d, arc['allowed'])
    # ...and a manifest (release-namespace) signature presented as a registration signature is refused too.
    e = arc['tmp'] / 'fake-registration.json'
    e.write_text('{}')
    release.sign_file(e, arc['key'], namespace=release.NAMESPACE)
    with pytest.raises(release.Refused, match='registration signature invalid'):
        release.verify_file(e, arc['allowed'], namespace=G.NAMESPACE, what='registration')
    assert 'namespace' not in release.sign.__code__.co_varnames and 'namespace' not in release.verify_signature.__code__.co_varnames


@pytest.mark.parametrize('value', ['10.1.2.3', 'app.nexloop.lan', 'postgresql://x', 'password=hunter2xx', 'deploy@relay-box', 'host=db1'])
def test_an_address_host_user_credential_or_dsn_is_refused(arc, value):
    doc = inputs(arc['rid'])
    doc['lane']['claimants'][0]['instance'] = 'nexloop-ok-1'
    doc['entry']['read_entry']['name'] = value
    with pytest.raises(G.Refused, match='forbidden value'):
        register(arc, doc)
    assert files(arc) == []


def test_a_missing_required_role_is_a_gap_and_a_required_role_is_never_not_deployed(arc):
    with pytest.raises(G.Refused, match='not deployed'):
        register(arc, inputs(arc['rid'], lane={**inputs(arc['rid'])['lane'], 'not_deployed': ['reply-guarantor']}))
    doc = inputs(arc['rid'])
    doc['running'] = [r for r in doc['running'] if r['role'] != 'agent-host']
    anchor = register(arc, doc)
    assert 'missing_running_role:agent-host:' + anchor['registration_id'] in check(arc, [log_line(anchor)])['problems']


def test_the_entry_returns_only_the_readers_fields_and_a_null_entry_is_a_gap(arc):
    anchor = register(arc, inputs(arc['rid']))
    shown = G.show(arc['root'], tenant=TENANT, lane='lane-a', at='2026-12-02T03:00:00Z', reader='reader-a')
    assert set(shown) == {'registration_sha256', 'lane', 'release', 'effective_at', 'registration_id'} and 'tenant' not in shown
    with pytest.raises(G.Refused, match='reader not named'):
        G.show(arc['root'], tenant=TENANT, lane='lane-a', at='2026-12-02T03:00:00Z', reader='someone-else')
    second = register(arc, inputs(arc['rid'], effective_at='2026-12-05T00:00:00Z', entry={'read_entry': None, 'readers': None}))
    assert 'read_entry_missing:' + second['registration_id'] in check(arc, [log_line(anchor), log_line(second)])['problems']


def test_revocation_ends_a_record_and_correction_replaces_it_without_rewriting_and_never_back_dated(arc):
    first = register(arc, inputs(arc['rid']))
    path = next(p for p in G.directory(arc['root']).glob('000001-*.json') if not p.name.endswith('.tenant-readback.json'))
    original = path.read_bytes()
    refers = {'registration_id': first['registration_id'], 'sha256': first['registration_sha256']}
    with pytest.raises(G.Refused, match='before'):
        register(arc, inputs(arc['rid'], kind='correction', refers_to=refers, effective_at='2026-12-01T00:00:00Z'))
    corr = register(arc, inputs(arc['rid'], kind='correction', refers_to=refers, effective_at='2026-12-02T05:00:00Z'))
    chain = G.records(arc['root'])
    assert G.effective(chain, TENANT, 'lane-a', '2026-12-02T04:00:00Z')[0]['registration_id'] == first['registration_id']
    assert G.effective(chain, TENANT, 'lane-a', '2026-12-02T06:00:00Z')[0]['registration_id'] == corr['registration_id']
    rev = register(arc, inputs(arc['rid'], kind='revocation', refers_to={'registration_id': corr['registration_id'], 'sha256': corr['registration_sha256']},
                               effective_at='2026-12-02T07:00:00Z'))
    chain = G.records(arc['root'])
    assert G.effective(chain, TENANT, 'lane-a', '2026-12-02T08:00:00Z') is None  # revoked: the interval ends, nothing older comes back
    assert G.effective(chain, TENANT, 'lane-a', '2026-12-02T06:30:00Z')[0]['registration_id'] == corr['registration_id']
    assert path.read_bytes() == original
    assert check(arc, [log_line(x) for x in (first, corr, rev)])['problems'] == []


def test_a_live_state_that_differs_from_the_registration_is_not_accepted(arc):
    anchor = register(arc, inputs(arc['rid']))
    for change in ({'run_profile_sha256': '0' * 64}, {'claimants': claimants()[:3]},
                   {'running': [{**r, 'image_id': 'sha256:' + '9' * 64} if r['role'] == 'agent-host' else r for r in running()]}):
        out = check(arc, [log_line(anchor)], current={**live(), **change}, tenant=TENANT, lane='lane-a', at='2026-12-02T02:00:00Z')
        assert 'registration_differs_from_current' in out['problems']


def test_a_rollback_is_a_new_deployment_record_and_the_old_one_stays(arc):
    rid2 = sealed_release(arc['root'], arc['key'], n=2)
    first = register(arc, inputs(arc['rid']))
    path = next(p for p in G.directory(arc['root']).glob('000001-*.json') if not p.name.endswith('.tenant-readback.json'))
    original = path.read_bytes()
    second = register(arc, inputs(rid2, effective_at='2026-12-03T00:00:00Z'))
    back = register(arc, inputs(arc['rid'], effective_at='2026-12-04T00:00:00Z'))
    chain = G.records(arc['root'])
    assert G.effective(chain, TENANT, 'lane-a', '2026-12-03T12:00:00Z')[0]['release']['release_id'] == rid2
    assert G.effective(chain, TENANT, 'lane-a', '2026-12-04T12:00:00Z')[0]['registration_id'] == back['registration_id']
    assert path.read_bytes() == original and check(arc, [log_line(x) for x in (first, second, back)])['problems'] == []


def test_the_archive_cli_registers_from_stdin_and_checks(arc):
    doc = inputs(arc['rid'])
    script = str(ROOT / 'scripts/release/archive.py')
    out = subprocess.run([sys.executable, script, 'register', '--root', str(arc['root']), '--key', str(arc['key']), '--input', '-'],
                         input=json.dumps(doc), capture_output=True, text=True)
    assert out.returncode == 0, out.stdout
    anchor = json.loads(out.stdout)
    log = arc['tmp'] / 'run.jsonl'
    log.write_text(log_line(anchor) + '\n')
    current = arc['tmp'] / 'current.json'
    current.write_text(json.dumps(live()))
    ok = subprocess.run([sys.executable, script, 'check-registration', '--root', str(arc['root']), '--allowed-signers', str(arc['allowed']),
                         '--deploy-log', str(log), '--current', str(current), '--tenant', TENANT, '--lane', 'lane-a', '--at', '2026-12-02T02:00:00Z'],
                        capture_output=True, text=True)
    assert ok.returncode == 0 and json.loads(ok.stdout)['problems'] == []
    gap = subprocess.run([sys.executable, script, 'check-registration', '--root', str(arc['root']), '--allowed-signers', str(arc['allowed'])],
                         capture_output=True, text=True)
    assert gap.returncode == 1 and 'anchor_log_not_checked' in json.loads(gap.stdout)['problems']


# ---- the stage_release register step ---------------------------------------------------------------------------------------
import stage_release as R  # noqa: E402
from test_stage_release_runner import ENTRY, PRIVATE, Fake, config, log  # noqa: E402


def run_steps(tmp_path, *argv, fake=None):
    out = io.StringIO()
    fake = fake or Fake()
    code = R.main(['--config', str(config(tmp_path, release={'sha': 'a' * 40, 'release_id': 'stage-20261021-1'})), *argv], executor=fake, out=out)
    return code, [json.loads(l) for l in out.getvalue().splitlines() if l.strip()], fake


def test_register_runs_after_promote_passes_the_inputs_on_stdin_and_logs_the_anchor(tmp_path):
    code, lines, fake = run_steps(tmp_path, '--from', 'gate', '--to', 'post')
    assert code == 0 and [l['step'] for l in lines] == ['gate', 'promote', 'register', 'post']
    reg = next(l for l in log(tmp_path) if l['step'] == 'register')
    assert reg['facts']['registration'] == {'registration_id': 'stage-20261021-1:lane-a:1', 'registration_sha256': 'd' * 64}
    sent = json.loads(fake.stdin[-1])
    assert sent['expected_tenant_id'] == PRIVATE['tenant'] and sent['lane']['name'] == ENTRY['lane']['name']
    assert sent['effective_at'].endswith('Z') and len(sent['deploy_log_record_sha256']) == 64
    assert PRIVATE['tenant'] not in json.dumps(log(tmp_path))  # the tenant id is a private value: redacted in the log
    assert G.log_anchors((tmp_path / 'run.jsonl').read_text().splitlines()) == [reg['facts']['registration']]


def test_register_never_runs_without_promote_and_its_failure_does_not_undo_promote(tmp_path):
    code, lines, fake = run_steps(tmp_path, '--from', 'gate', '--to', 'post', fake=Fake(promote=(1, 'no')))
    assert code == 1 and [l['step'] for l in lines] == ['gate', 'promote'] and not any(c[2][0] == 'register' for c in fake.calls)
    tmp2 = tmp_path / 'b'
    tmp2.mkdir()
    code, lines, fake = run_steps(tmp2, '--from', 'gate', '--to', 'post', fake=Fake(register=(1, '')))
    assert code == 1 and [l['step'] for l in lines] == ['gate', 'promote', 'register'] and lines[1]['ok'] is True
    assert not any(c[2][0] in ('post-check',) or 'rollback' in c[2] for c in fake.calls)


def test_a_tenant_readback_that_differs_stops_before_register(tmp_path):
    other = json.dumps({'ok': True, 'tenant_id': 'zz-other-tenant', 'subject_principal_id': 'p', 'world': 'real', 'read_at': '2026-12-01T00:00:00Z'})
    code, lines, fake = run_steps(tmp_path, '--from', 'gate', '--to', 'register', fake=Fake(readback=other))
    assert code == 1 and 'tenant readback differs' in lines[-1]['error'] and not any(c[2][0] == 'register' for c in fake.calls)


def test_a_register_dry_run_prints_the_commands_only(tmp_path):
    code, lines, fake = run_steps(tmp_path, '--step', 'register', '--dry-run')
    assert code == 0 and fake.calls == [] and [c['name'] for c in lines[0]['commands']] == ['readback', 'running', 'register']


def show_cli(a, *extra, at='now'):
    import contextlib
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = archive.main(['show-registration', '--root', str(a['root']), '--tenant', TENANT, '--lane', 'lane-a', '--at', at,
                             '--reader', 'reader-a', *extra])
    return code, json.loads(out.getvalue())


def test_show_registration_fixed_argv_at_now_and_signatures(arc):
    """The sudoers entry's argv: `--at now` resolves to the current second; --allowed-signers verifies every record first."""
    register(arc, inputs(arc['rid']))
    code, shown = show_cli(arc, '--allowed-signers', str(arc['allowed']))
    assert code == 0 and shown['release']['release_id'] == arc['rid'] and set(shown) == {'ok', 'registration_sha256', 'lane', 'release', 'effective_at', 'registration_id'}
    assert show_cli(arc, at='2026-12-02T00:59:59Z')[0] == 1  # before effective_at: nothing in effect
    _, other = keypair(arc['tmp'], 'other-key')
    code, refused = show_cli(arc, '--allowed-signers', str(other))
    assert code == 1 and refused['refused'].startswith('registration signature:')
    record = next(p for p in G.directory(arc['root']).glob('*.json') if not p.name.endswith('.tenant-readback.json'))
    make_writable(record.parent)
    Path(str(record) + '.sig').unlink()
    assert show_cli(arc)[0] == 0  # without --allowed-signers the projection is unchanged (existing callers)
    assert show_cli(arc, '--allowed-signers', str(arc['allowed']))[0] == 1
