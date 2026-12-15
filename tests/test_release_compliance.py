"""NX-036 §3 and §6 (scripts/release/release.py): the vulnerability policy (D5, D6, D12; owner decision 2026-10-11, as recommended),
its link to `sbom` (missing tools are still never a pass), the source-SBOM cross-check with the license inventory, and the
nine-step public preflight in which every missing condition fails. Stand-in tools and runners only; nothing is tagged,
published or sent anywhere."""
import json
import os
import sys
from datetime import date
from pathlib import Path

import pytest

pytestmark = pytest.mark.usefixtures('reclaim_passed_tmp_path')

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts' / 'release'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import release  # noqa: E402
from test_release_local import cli, fake_tool, inputs, make  # noqa: E402,F401

TODAY = date(2026, 10, 11)
# The public preflight reads the committed policy from a clean checkout, so its check date must lie inside the committed waivers'
# period (owner-approved 2026-10-15: created 2026-10-14, expires 2027-01-12). A waiver created after the check date is refused
# ('outside the allowed period'): that is the policy's meaning, not something the tests may relax.
PREFLIGHT_TODAY = date(2026, 10, 16)
APPROVAL = 'owner 2026-10-15 NX-036 D6 (docs/release/nx036-waiver-review-20261016.md)'
WAIVED_VERSIONS = {'zlib1g': '1:1.2.13.dfsg-1', 'libsqlite3-0': '3.40.1-2+deb12u2'}


def policy(**changes):
    """The committed thresholds without the committed waivers (the synthetic tests bring their own); the committed waivers are
    checked on their own in test_the_committed_policy_has_the_decided_values and test_the_approved_waivers_cover_exactly_the_wont_fix_criticals."""
    value = release.load_vulnerability_policy()
    value['waivers'] = []
    value.update(changes)
    return value


def finding(identifier='CVE-2026-0001', package='libx', version='1.2.3', severity='Critical', fix='fixed', scope='source'):
    return {'id': identifier, 'package': package, 'version': version, 'severity': severity, 'fix': fix, 'scope': scope}


def waiver(**changes):
    value = {'id': 'CVE-2026-0001', 'package': 'libx', 'version_pattern': r'1\.2\..*', 'scope': 'source', 'reason': 'synthetic: not reachable',
             'approved_by': 'owner decision (synthetic)', 'created': '2026-10-01', 'expires': '2026-12-01'}
    value.update(changes)
    return value


def test_the_committed_policy_has_the_decided_values():
    p = release.load_vulnerability_policy()
    assert p['thresholds']['stage']['block'] == [] and p['thresholds']['public']['block'] == [{'severity': 'Critical', 'fix': 'fixed'}]
    assert p['database_max_age_days'] == {'stage': None, 'public': 7} and p['waiver_max_days'] == 90
    # D6: the five owner-approved waivers (2026-10-15), each valid on its creation day and at most waiver_max_days long.
    assert len(p['waivers']) == 5 and all(w['approved_by'] == APPROVAL for w in p['waivers'])
    assert all(release._waiver_problem(w, p, date.fromisoformat(w['created'])) is None for w in p['waivers'])
    assert all((date.fromisoformat(w['expires']) - date.fromisoformat(w['created'])).days <= p['waiver_max_days'] for w in p['waivers'])
    assert 'owner decided' in p['decision'] and all(d in p['decision'] for d in ('D5', 'D6', 'D12'))


def test_stage_lists_but_does_not_block_and_public_blocks_an_unwaived_fixable_critical():
    rows = [finding(), finding('CVE-2026-0002', severity='High'), finding('CVE-2026-0003', severity='Critical', fix='not-fixed'), finding('CVE-2026-0004', severity='Low')]
    stage = release.evaluate_vulnerabilities(rows, policy(), 'stage', None, TODAY)
    assert stage['problems'] == [] and stage['summary']['listed'] == ['CVE-2026-0001', 'CVE-2026-0002']
    public = release.evaluate_vulnerabilities(rows, policy(), 'public', '2026-10-10T00:00:00Z', TODAY)
    assert public['summary']['blocking'] == ['CVE-2026-0001'] and public['summary']['listed'] == ['CVE-2026-0002']
    assert any('above the public threshold' in p for p in public['problems'])


def test_a_valid_waiver_clears_exactly_its_finding_and_an_unused_one_is_listed_for_cleanup():
    rows = [finding()]
    verdict = release.evaluate_vulnerabilities(rows, policy(waivers=[waiver(), waiver(id='CVE-2026-0999')]), 'public', '2026-10-10', TODAY)
    assert verdict['problems'] == [] and verdict['summary']['waived'] == ['CVE-2026-0001'] and verdict['summary']['cleanup'] == ['CVE-2026-0999']
    other_version = release.evaluate_vulnerabilities([finding(version='2.0.0')], policy(waivers=[waiver()]), 'public', '2026-10-10', TODAY)
    assert other_version['summary']['blocking'] == ['CVE-2026-0001']


def test_unused_waivers_follow_scan_prefixes_and_default_to_all_scopes():
    rules = policy(waivers=[waiver(scope='image:'), waiver(id='CVE-2026-0002', scope='image:other')])
    for scopes, cleanup, unseen in [
        (None, ['CVE-2026-0001', 'CVE-2026-0002'], []),
        (iter(['source']), [], ['CVE-2026-0001', 'CVE-2026-0002']),
        ({'image:backend'}, ['CVE-2026-0001'], ['CVE-2026-0002']),
    ]:
        summary = release.evaluate_vulnerabilities([], rules, 'stage', None, TODAY, scanned_scopes=scopes)['summary']
        assert summary['cleanup'] == cleanup and summary['not_scanned'] == unseen


@pytest.mark.parametrize('changes,reason', [({'expires': '2026-10-10'}, 'expired'), ({'created': '2026-08-01', 'expires': '2026-11-15'}, 'outside the allowed period'),
                                            ({'created': '2026-10-20'}, 'outside the allowed period'), ({'reason': ''}, 'malformed'),
                                            ({'version_pattern': '('}, 'malformed'), ({'expires': 'soon'}, 'malformed')])
def test_an_expired_or_invalid_waiver_fails_every_category(changes, reason):
    for category in ('stage', 'public'):
        verdict = release.evaluate_vulnerabilities([], policy(waivers=[waiver(**changes)]), category, '2026-10-10', TODAY)
        assert any(reason in p for p in verdict['problems'])
    extra = waiver()
    extra['note'] = 'x'
    assert any('malformed' in p for p in release.evaluate_vulnerabilities([], policy(waivers=[extra]), 'stage', None, TODAY)['problems'])


@pytest.mark.parametrize('built', [None, '', 'yesterday', '2026-10-03T00:00:00Z'])
def test_public_needs_a_vulnerability_database_at_most_seven_days_old(built):
    assert any('database' in p for p in release.evaluate_vulnerabilities([], policy(), 'public', built, TODAY)['problems'])
    assert release.evaluate_vulnerabilities([], policy(), 'stage', built, TODAY)['problems'] == []
    assert release.evaluate_vulnerabilities([], policy(), 'public', '2026-10-04T12:00:00Z', TODAY)['problems'] == []


def test_findings_keep_identifiers_only():
    report = {'matches': [{'vulnerability': {'id': 'GHSA-abcd-2345-wxyz', 'severity': 'High', 'fix': {'state': 'fixed'}, 'description': 'SECRET-TEXT'},
                           'artifact': {'name': 'libx', 'version': '1.0'}},
                          {'vulnerability': {'id': 'free text; rm -rf', 'severity': 'Weird'}, 'artifact': {}}]}
    rows = release.findings(report, 'image:api')
    assert 'SECRET-TEXT' not in json.dumps(rows)
    assert {(r['id'], r['severity'], r['fix']) for r in rows} == {('GHSA-abcd-2345-wxyz', 'High', 'fixed'), ('UNKNOWN', 'Unknown', 'unknown')}


def test_sbom_writes_findings_and_refuses_on_an_expired_waiver_but_still_needs_the_tools(inputs, monkeypatch):
    make(inputs)
    rel = inputs['tmp'] / 'release'
    pinned = release.pinned_tools()
    bin_dir = inputs['tmp'] / 'bin'
    bin_dir.mkdir()
    fake_tool(bin_dir, 'syft', pinned['syft']['version'], 'for a in "$@"; do case "$a" in spdx-json=*) echo \'{"spdxVersion":"SPDX-2.3"}\' > "${a#spdx-json=}";; esac; done')
    report = json.dumps({'matches': [{'vulnerability': {'id': 'CVE-2026-0001', 'severity': 'Critical', 'fix': {'state': 'fixed'}, 'description': 'SECRET-TEXT'},
                                      'artifact': {'name': 'libx', 'version': '1.2.3'}}], 'descriptor': {'db': {'status': {'schemaVersion': 'v6.1.10', 'built': '2026-10-10T00:00:00Z', 'valid': True}}}})
    fake_tool(bin_dir, 'grype', pinned['grype']['version'], f"echo '{report}'")
    monkeypatch.setenv('PATH', f'{bin_dir}:/usr/bin:/bin')
    result = release.sbom(rel)
    assert result['scan']['policy']['listed'] == ['CVE-2026-0001'] and result['scan']['policy']['category'] == 'stage'
    stored = json.loads((rel / 'sbom' / 'nexloop-api.findings.json').read_text())
    assert stored[0]['id'] == 'CVE-2026-0001' and 'SECRET-TEXT' not in json.dumps(stored)
    expired = policy(waivers=[waiver(expires='2026-01-01', created='2025-12-01')])
    monkeypatch.setattr(release, 'load_vulnerability_policy', lambda root=None: expired)
    with pytest.raises(release.Refused, match='expired'):
        release.sbom(rel)
    monkeypatch.setenv('PATH', '/usr/bin:/bin')
    with pytest.raises(release.NotInstalled):
        release.sbom(rel)


def spdx(*purls):
    return {'packages': [{'externalRefs': [{'referenceType': 'purl', 'referenceLocator': p}]} for p in purls]}


def test_the_source_sbom_and_the_license_inventory_must_list_the_same_third_party_packages():
    inventory = [{'ecosystem': 'python', 'name': 'Liba', 'version': '1.0'}, {'ecosystem': 'node', 'name': '@scope/left', 'version': '1.0.0'}]
    same = spdx('pkg:pypi/liba@1.0', 'pkg:npm/%40scope/left@1.0.0', 'pkg:pypi/nexloop-eios-core@0.1.0', 'pkg:golang/x@1')
    assert release.cross_check(same, inventory, {'nexloop-eios-core'}) == []
    problems = release.cross_check(spdx('pkg:pypi/liba@1.0', 'pkg:npm/extra@2.0.0'), inventory, set())
    assert problems == ['in the license inventory but not in the SBOM: node @scope/left@1.0.0', 'in the SBOM but not in the license inventory: node extra@2.0.0']


class Runner:
    """Stand-in for subprocess: git commands run for real, the dependency phase and the checks return chosen exit codes."""

    def __init__(self, fail=()):
        self.fail, self.calls = set(fail), []

    def __call__(self, command, cwd):
        self.calls.append((command, cwd))
        if command[0] == 'git':
            return release._run(command, cwd)
        joined = ' '.join(command)
        if 'check_licenses.py' in joined:
            Path(command[command.index('--report') + 1]).write_text(json.dumps([
                {'ecosystem': 'python', 'name': 'liba', 'version': '1.0', 'scope': 'runtime', 'license': 'LGPL-3.0-only', 'category': 'conditional', 'source': 'x'}]))
        for name in self.fail:
            if name in joined:
                return 1, ''
        return 0, ''


def sbom_ok():
    return spdx('pkg:pypi/liba@1.0'), [finding(severity='High')], '2026-10-10T00:00:00Z'


def preflight(tmp_path, runner, maker=sbom_ok, previous='HEAD~1', **kw):
    return release.public_preflight('HEAD', tmp_path / 'out', previous_public=previous, runner=runner, sbom_maker=maker, today=PREFLIGHT_TODAY, **kw)


def test_public_preflight_passes_only_when_all_nine_steps_pass_and_summarises_for_the_owner(tmp_path):
    runner = Runner()
    report = preflight(tmp_path, runner)
    assert report['ok'] is True and list(report['steps']) == list(release.PREFLIGHT_STEPS) and len(release.PREFLIGHT_STEPS) == 9
    summary = report['steps']['summary']['detail']['for_owner_confirmation']
    assert summary['waiver_cleanup'] == []
    assert summary['waiver_not_scanned'] == sorted(w['id'] for w in release.load_vulnerability_policy()['waivers'])
    assert summary['listed'] == ['CVE-2026-0001'] and summary['conditional_licenses'] == ['liba 1.0 (LGPL-3.0-only, runtime)']
    assert (tmp_path / 'out/checkout/scripts/check_publication.py').is_file() and (tmp_path / 'out/source.tar').is_file()
    assert not (tmp_path / 'out/checkout/.git').exists()  # tracked files only
    commands = [' '.join(c) for c, _ in runner.calls]
    assert any('check_public_files.py --public' in c for c in commands) and any('prepush-scan.sh' in c and 'HEAD~1' in c for c in commands)
    assert len(report['report_sha256']) == 64
    with pytest.raises(release.InputError):
        preflight(tmp_path, Runner())  # never reuses an earlier preflight's checkout


def test_public_preflight_counts_empty_reports_but_not_unscanned_manifest_images(tmp_path, monkeypatch):
    directory = tmp_path / 'release'
    (directory / 'sbom').mkdir(parents=True)
    images = [{'name': 'team/backend'}, {'name': 'postgres'}]
    (directory / 'manifest.json').write_text(json.dumps({'images': images}))
    (directory / 'sbom/team_backend.findings.json').write_text('[]')
    rules = policy(waivers=[waiver(scope='image:team/backend'), waiver(id='CVE-2026-0002', scope='image:postgres')])
    monkeypatch.setattr(release, 'load_vulnerability_policy', lambda root: rules)
    report = preflight(tmp_path, Runner(), release_dir=directory)
    assert report['ok']
    owner = report['steps']['summary']['detail']['for_owner_confirmation']
    assert owner['waiver_cleanup'] == ['CVE-2026-0001']
    assert owner['waiver_not_scanned'] == ['CVE-2026-0002']


@pytest.mark.parametrize('failing,step', [('uv sync', 'clean_checkout'), ('check_licenses.py', 'licenses'), ('check_public_files.py', 'public_files'),
                                          ('check_ci_isolation.py', 'ci_isolation'), ('check_publication.py', 'publication_scan'), ('prepush-scan.sh', 'history_scan')])
def test_any_failing_step_fails_the_preflight(tmp_path, failing, step):
    report = preflight(tmp_path, Runner([failing]))
    assert report['ok'] is False and report['steps'][step]['ok'] is False and report['steps']['summary']['ok'] is False


@pytest.mark.parametrize('condition', ['history', 'tool', 'stale', 'drift', 'critical', 'images'])
def test_missing_conditions_fail_the_preflight(tmp_path, condition):
    # One real archive/extraction per condition; each case keeps its own failure evidence.
    def missing_tool():
        raise release.NotInstalled('syft not installed')
    options = {
        'history': {'previous': None},
        'tool': {'maker': missing_tool},
        'stale': {'maker': lambda: (spdx('pkg:pypi/liba@1.0'), [], None)},
        'drift': {'maker': lambda: (spdx('pkg:pypi/liba@1.0', 'pkg:pypi/other@2'), [], '2026-10-10')},
        'critical': {'maker': lambda: (spdx('pkg:pypi/liba@1.0'), [finding()], '2026-10-10')},
        'images': {'release_dir': tmp_path / 'empty-release'},
    }
    if condition == 'images':
        (tmp_path / 'empty-release' / 'sbom').mkdir(parents=True)
    report = preflight(tmp_path, Runner(), **options[condition])
    if condition == 'history':
        assert report['ok'] is False and 'full-history audit' in report['steps']['history_scan']['detail']['refused']
    elif condition == 'tool':
        assert report['steps']['source_sbom']['ok'] is False and report['steps']['vulnerabilities']['ok'] is False and report['ok'] is False
    elif condition in ('stale', 'images'):
        assert report['steps']['vulnerabilities']['ok'] is False
    elif condition == 'drift':
        assert report['steps']['source_sbom']['ok'] is False
    else:
        assert report['steps']['vulnerabilities']['ok'] is False and report['steps']['summary']['detail']['for_owner_confirmation']['blocking'] == ['CVE-2026-0001']


def test_public_preflight_cli_is_a_refusal_without_the_tools(tmp_path):
    code, out = cli('public-preflight', '--ref', 'HEAD', '--out', tmp_path / 'out', env={**os.environ, 'PATH': '/usr/bin:/bin'})
    assert code == 1 and out['ok'] is False and out['steps']['source_sbom'] is False and out['steps']['history_scan'] is False


def test_the_approved_waivers_cover_exactly_the_wont_fix_criticals():
    """NX-036 D6 (owner 2026-10-15): the drafts were approved and moved into the policy; no draft is pending. Each committed waiver
    matches the wont-fix Critical it names (release 20261015-4736ea179063-1: zlib1g in backend, agent-host, postgres; libsqlite3-0 in
    backend, postgres), so a public check inside the period passes them, and before its creation day or after expiry it fails."""
    proposals = json.loads((ROOT / 'deploy/compliance/vulnerability-waivers.proposed.v1.json').read_text())
    assert proposals['schema'] == 'nexloop-vulnerability-waiver-proposals/1' and proposals['waivers'] == []
    committed = release.load_vulnerability_policy()
    assert sorted((w['id'], w['scope']) for w in committed['waivers']) == [
        ('CVE-2023-45853', 'image:agent-host'), ('CVE-2023-45853', 'image:backend'), ('CVE-2023-45853', 'image:postgres'),
        ('CVE-2025-7458', 'image:backend'), ('CVE-2025-7458', 'image:postgres')]
    rows = [{'id': w['id'], 'package': w['package'], 'version': WAIVED_VERSIONS[w['package']], 'severity': 'Critical', 'fix': 'wont-fix', 'scope': w['scope']}
            for w in committed['waivers']]
    inside = release.evaluate_vulnerabilities(rows, committed, 'public', '2026-10-15T00:00:00Z', PREFLIGHT_TODAY)
    # Every waiver is used by its own row (no cleanup entry), and the summary names the two CVEs (ids, deduplicated).
    assert inside['problems'] == [] and inside['summary']['waived'] == ['CVE-2023-45853', 'CVE-2025-7458'] and inside['summary']['cleanup'] == []
    other_scope = release.evaluate_vulnerabilities([{**rows[0], 'scope': 'image:gateway'}], committed, 'stage', None, PREFLIGHT_TODAY)
    assert other_scope['summary']['waived'] == []  # a waiver covers only its own image
    before = release.evaluate_vulnerabilities(rows, committed, 'public', '2026-10-10T00:00:00Z', date(2026, 10, 13))
    assert any('outside the allowed period' in p for p in before['problems'])
    after = release.evaluate_vulnerabilities(rows, committed, 'stage', None, date(2027, 1, 13))
    assert any('expired' in p for p in after['problems'])
    backend_sqlite = next(w for w in committed['waivers'] if w['package'] == 'libsqlite3-0' and w['scope'] == 'image:backend')
    assert 'file_backup' in backend_sqlite['reason'] and 'fixed' in backend_sqlite['reason']  # the corrected reason (review §1.2)



# ---- 2026-10-20 public-preflight false positive: packages locked only for a foreign platform (uv.lock markers) ----------------
LOCK = '''version = 1
[[package]]
name = "nexloop-eios-core"
version = "0.1.0"
source = { editable = "packages/eios-core" }
dependencies = [
    { name = "psycopg" },
    { name = "cffi", marker = "implementation_name != 'PyPy'" },
    { name = "shared", marker = "sys_platform == 'win32'" },
    { name = "compound", marker = "sys_platform == 'win32' and python_version < '3.13'" },
]
[package.dev-dependencies]
dev = [{ name = "pytest" }]
[[package]]
name = "psycopg"
version = "3.3.6"
dependencies = [{ name = "tzdata", marker = "sys_platform == 'win32'" }, { name = "shared" }]
[[package]]
name = "pytest"
version = "8.4.2"
dependencies = [{ name = "colorama", marker = "sys_platform == 'win32'" }, { name = "appnope", marker = "platform_system == 'Darwin'" }]
[[package]]
name = "colorama"
version = "0.4.6"
dependencies = [{ name = "winonly-child" }]
[[package]]
name = "winonly-child"
version = "1.0"
[[package]]
name = "tzdata"
version = "2026.5"
[[package]]
name = "appnope"
version = "0.1.4"
[[package]]
name = "shared"
version = "1.0"
[[package]]
name = "compound"
version = "1.0"
[[package]]
name = "cffi"
version = "2.0.0"
'''


def test_only_packages_locked_for_a_foreign_platform_alone_are_platform_only(tmp_path):
    (tmp_path / 'uv.lock').write_text(LOCK)
    # win32/darwin edges only (and what only they pull in); an unconditional edge elsewhere, a compound marker or an implementation
    # marker keeps a package installed.
    assert release.platform_only_python(tmp_path) == {'colorama', 'winonly-child', 'tzdata', 'appnope'}
    assert release.platform_only_python(tmp_path / 'absent') == frozenset()
    # The repository's own lock: exactly the two win32-only packages of the 2026-10-20 preflight.
    assert release.platform_only_python(Path(release.ROOT)) == {'colorama', 'tzdata'}


def test_cross_check_lets_platform_only_packages_miss_the_sbom_and_nothing_else():
    inventory = [{'ecosystem': 'python', 'name': 'colorama', 'version': '0.4.6'}, {'ecosystem': 'python', 'name': 'liba', 'version': '1.0'},
                 {'ecosystem': 'node', 'name': 'colorama', 'version': '0.4.6'}]
    sbom = spdx('pkg:pypi/liba@1.0', 'pkg:npm/colorama@0.4.6')
    assert release.cross_check(sbom, inventory, set(), frozenset({'colorama'})) == []
    assert release.cross_check(sbom, inventory, set()) == ['in the license inventory but not in the SBOM: python colorama@0.4.6']
    # An ordinary package missing from the SBOM is still a problem; the node package of the same name is not exempted.
    assert release.cross_check(spdx('pkg:pypi/colorama@0.4.6'), inventory, set(), frozenset({'colorama'})) == [
        'in the license inventory but not in the SBOM: node colorama@0.4.6', 'in the license inventory but not in the SBOM: python liba@1.0']
    # The other direction is never relaxed, even for a platform-only name or another version of it.
    extra = spdx('pkg:pypi/liba@1.0', 'pkg:npm/colorama@0.4.6', 'pkg:pypi/colorama@9.9', 'pkg:pypi/tzdata@2026.5')
    assert release.cross_check(extra, inventory, set(), frozenset({'colorama', 'tzdata'})) == [
        'in the SBOM but not in the license inventory: python colorama@9.9', 'in the SBOM but not in the license inventory: python tzdata@2026.5']


class WinOnlyRunner(Runner):
    """The license inventory also lists the win32-only colorama of the repository's uv.lock, as check_licenses does."""

    def __call__(self, command, cwd):
        code, out = super().__call__(command, cwd)
        if 'check_licenses.py' in ' '.join(command):
            path = Path(command[command.index('--report') + 1])
            path.write_text(json.dumps(json.loads(path.read_text()) + [
                {'ecosystem': 'python', 'name': 'colorama', 'version': '0.4.6', 'scope': 'dev', 'license': 'BSD-3-Clause', 'category': 'allowed', 'source': 'x'}]))
        return code, out


@pytest.mark.parametrize('difference', [False, True])
def test_public_and_stage_preflight_agree_on_a_win32_only_package_and_on_a_real_difference(tmp_path, difference):
    # Retain the direct public/stage comparison, with one pair per independently checked case.
    missing = lambda: (spdx(), [], '2026-10-10')  # noqa: E731
    public = preflight(tmp_path / 'p', WinOnlyRunner(), maker=missing if difference else sbom_ok)
    stage = release.stage_preflight('HEAD', tmp_path / 's', runner=WinOnlyRunner(), sbom_maker=missing if difference else sbom_ok, pinned_checker=lambda: [])
    if difference:
        assert public['steps']['source_sbom']['ok'] is False
        assert public['steps']['source_sbom']['detail']['problems'] == stage['steps']['source_sbom']['detail']['listed'] == [
            'in the license inventory but not in the SBOM: python liba@1.0']
    else:
        assert public['steps']['source_sbom']['ok'] is True and public['steps']['source_sbom']['detail']['problems'] == []
        assert public['steps']['source_sbom']['detail']['platform_only'] == ['colorama', 'tzdata']
        assert stage['steps']['source_sbom']['detail']['listed'] == [] and stage['steps']['source_sbom']['detail']['platform_only'] == ['colorama', 'tzdata']
