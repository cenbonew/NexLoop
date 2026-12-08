"""NX-033 local part: ref rules through real hooks, the immutable-SHA queue, the trusted judgement, merge by the controller only,
the CI result as NX-034's input, and GitHub sync as pending when unreachable (AT-053 local evidence).

Everything runs on temporary bare repositories and queue directories; identities and policies are synthetic."""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/ci'))
import nexloop_ci as ci  # noqa: E402

IDENTITIES = {'identities': {'line-a': 'developer', 'line-b': 'developer', 'integrator-a': 'integrator', 'maintainer-a': 'maintainer',
                             'merge-controller': 'controller', 'release-tool': 'release'}}
GIT_ENV = {'GIT_AUTHOR_NAME': 'Synthetic', 'GIT_AUTHOR_EMAIL': 'synthetic@example.invalid', 'GIT_COMMITTER_NAME': 'Synthetic',
           'GIT_COMMITTER_EMAIL': 'synthetic@example.invalid', 'GIT_CONFIG_GLOBAL': os.devnull, 'GIT_CONFIG_NOSYSTEM': '1'}
RESTRICTED_MARKER = 'synthetic-restricted-marker-'
# The candidate's own test script: writes one junit file with N passing tests (N from tests.count), or a failure/skip.
CI_TEST = """#!/bin/sh
set -e
test "$GIT_ALLOW_PROTOCOL" = file
mkdir -p .ci-results
n=$(cat tests.count)
{ echo '<testsuite>'; i=0; while [ $i -lt $n ]; do echo "<testcase name=\\"t$i\\"/>"; i=$((i+1)); done
  if [ -f fail.flag ]; then echo '<testcase name="bad"><failure/></testcase>'; fi
  if [ -f skip.flag ]; then echo '<testcase name="skipped"><skipped/></testcase>'; fi
  echo '</testsuite>'; } > .ci-results/unit.xml
"""


def run(*args, cwd=None, env=None, check=True, input=None):
    return subprocess.run(args, cwd=cwd, env={**os.environ, **GIT_ENV, **(env or {})}, capture_output=True, text=True, check=check, input=input)


@pytest.fixture
def lab(tmp_path):
    bare, work, queue = tmp_path / 'nexloop.git', tmp_path / 'work', tmp_path / 'queue'
    run('git', 'init', '-q', '--bare', '-b', 'main', str(bare))
    run('git', 'init', '-q', '-b', 'main', str(work))
    identities = tmp_path / 'identities.json'
    identities.write_text(json.dumps(IDENTITIES))
    # Synthetic restricted identifiers for the publication scan before every merge and sync push (the real list is private).
    restricted = tmp_path / 'restricted-identifiers.txt'
    restricted.write_text(RESTRICTED_MARKER + '[0-9]+\n')
    policy = tmp_path / 'trusted-policy'
    policy.mkdir()
    (policy / 'stages.v1.json').write_text(json.dumps({'schema': 'nexloop-ci-stages/1', 'version': 1, 'stages': [
        {'name': 'suite', 'network': 'test', 'argv': ['sh', 'ci-test.sh'], 'junit': ['.ci-results/*.xml']}]}))
    (policy / 'required-suites.v1.json').write_text(json.dumps({'schema': 'nexloop-ci-required-suites/1', 'version': 7,
        'deadline_gate_suite': 'unit', 'suites': {'unit': {'min_tests': 1, 'allowed_drop': 0}}}))
    hooks = bare / 'hooks'
    for name in ('pre-receive', 'post-receive'):
        extra = f'--identities {identities}' if name == 'pre-receive' else f'--queue {queue}'
        (hooks / name).write_text(f'#!/bin/sh\nexec "{sys.executable}" "{ROOT}/scripts/ci/nexloop_ci.py" {name} --repo "$PWD" {extra}\n')
        (hooks / name).chmod(0o755)
    run('git', 'remote', 'add', 'origin', str(bare), cwd=work)

    def commit(message, files=None, parent=None):
        if parent:
            run('git', 'checkout', '-q', '--detach', parent, cwd=work)
        for name, content in (files or {}).items():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_text(content)
        run('git', 'add', '-A', cwd=work)
        run('git', 'commit', '-q', '--allow-empty', '-m', message, cwd=work)
        return run('git', 'rev-parse', 'HEAD', cwd=work).stdout.strip()

    def push(identity, refspec, force=False):
        return run('git', 'push', '-q', *(['--force'] if force else []), 'origin', refspec, cwd=work, env={'NEXLOOP_PUSH_IDENTITY': identity}, check=False)

    base = commit('base', {'ci-test.sh': CI_TEST, 'tests.count': '3\n'})
    assert push('merge-controller', f'{base}:refs/heads/main').returncode == 0
    return dict(bare=bare, work=work, queue=queue, identities=ci.load_identities(identities), policy=ci.load_policy(policy), commit=commit,
                push=push, base=base, tmp=tmp_path, restricted=restricted)


def pending(lab):
    return sorted(p.name for p in (lab['queue'] / 'pending').glob('*.json')) if (lab['queue'] / 'pending').exists() else []


def once(lab, **kw):
    return ci.run_once(lab['bare'], lab['queue'], lab['policy'], lab['identities'], workroot=lab['tmp'] / 'builds',
                       restricted_identifiers=lab['restricted'], **kw)


def sync(lab, **kw):
    return ci.sync(lab['bare'], lab['queue'], 'github', timeout=10, restricted_identifiers=lab['restricted'], **kw)


def test_ref_namespaces_are_enforced_by_the_real_hooks_and_public_pr_refs_never_queue(lab):
    c, push = lab['commit'], lab['push']
    sha = c('feature', parent=lab['base'])
    assert push('line-a', f'{sha}:refs/heads/incoming/line-a/topic').returncode == 0
    assert [p.split('-', 1)[1] for p in pending(lab)] == [f'{sha}.json']
    refused = {
        'other identity': push('line-a', f'{sha}:refs/heads/incoming/line-b/topic'),
        'developer to main': push('line-a', f'{sha}:refs/heads/main'),
        'developer integration': push('line-a', f'{sha}:refs/heads/integration/s9'),
        'pull ref': push('maintainer-a', f'{sha}:refs/pull/7/head'),
        'unknown identity': push('stranger', f'{sha}:refs/heads/incoming/stranger/x'),
        'tag by developer': push('line-a', f'{sha}:refs/tags/v0.1.0'),
    }
    for case, result in refused.items():
        assert result.returncode != 0, case
    # A maintainer's review copy of a public PR is accepted but never queued (D3: unreviewed code never runs here).
    before = pending(lab)
    assert push('maintainer-a', f'{sha}:refs/heads/review/github-pr-7').returncode == 0
    assert pending(lab) == before
    # Integration is queued; deleting it is refused; tags are created once by the release identity and never moved.
    assert push('integrator-a', f'{sha}:refs/heads/integration/s9').returncode == 0 and len(pending(lab)) == 2
    assert push('integrator-a', ':refs/heads/integration/s9').returncode != 0
    assert push('release-tool', f'{sha}:refs/tags/v0.1.0').returncode == 0
    other = c('other', parent=lab['base'])
    assert push('release-tool', f'{other}:refs/tags/v0.1.0', force=True).returncode != 0
    # main: the controller only, fast-forward only.
    assert push('merge-controller', f'{other}:refs/heads/main').returncode == 0
    assert push('merge-controller', f'{sha}:refs/heads/main', force=True).returncode != 0
    assert ci.check_update(lab['bare'], lab['identities'], 'line-a', ci.ZERO, sha, 'refs/heads/incoming/line-a/x') is None


def test_the_queued_sha_is_immutable_built_in_a_fresh_checkout_and_reused(lab):
    c, push = lab['commit'], lab['push']
    first = c('first', parent=lab['base'])
    push('line-a', f'{first}:refs/heads/incoming/line-a/topic')
    # The ref moves (non-fast-forward) after enqueue: the queued SHA is still the one built.
    second = c('second', {'tests.count': '4\n'}, parent=lab['base'])
    push('line-a', f'{second}:refs/heads/incoming/line-a/topic', force=True)
    out = once(lab)
    assert out['outcome']['sha'] == first and out['outcome']['status'] == 'passed', out
    r = out['outcome']
    assert r['counts'] == {'tests': 3, 'passed': 3, 'failed': 0, 'errors': 0, 'skipped': 0} and r['deadline_gate'] == 'passed'
    assert r['parents'] == [lab['base']] and r['policy_version'] == 7 and r['controller_version'] == ci.CONTROLLER_VERSION and r['identity'] == 'line-a'
    assert set(r) >= {'started_at', 'finished_at', 'load', 'stages', 'suites', 'policy_change', 'attempt'}
    assert not (lab['tmp'] / 'builds' / f'{first}-1').exists()  # the fresh checkout is removed
    assert once(lab)['outcome']['sha'] == second
    # The same SHA again: the passed result is reused, no second build.
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/incoming/line-a/topic', first, 'line-a')
    again = once(lab)['outcome']
    assert again['reused'] is True and again['attempt'] == 1
    assert sorted(p.name for p in (lab['queue'] / 'results' / first).iterdir()) == ['attempt-1']


def test_the_trusted_policy_judges_even_when_the_candidate_changes_ci_or_hides_tests(lab):
    c, push = lab['commit'], lab['push']
    # A clean main result is the baseline (3 tests).
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/base', lab['base'], 'integrator-a')
    assert once(lab)['outcome']['status'] == 'passed'
    # The candidate rewrites its own CI policy to require nothing and drops a test: the trusted policy still decides.
    sneaky = c('sneaky', {'tests.count': '2\n', '.ci-policy/required-suites.v1.json': '{"suites": {}}', 'scripts/ci/check': 'exit 0\n'}, parent=lab['base'])
    push('line-a', f'{sneaky}:refs/heads/incoming/line-a/sneaky')
    r = once(lab)['outcome']
    assert r['status'] == 'failed' and r['reasons'] == ['test_count_dropped:unit'] and r['policy_change'] is True
    # Failures and skips are never a pass, and a re-run is a new attempt that keeps the first failure.
    failing = c('failing', {'fail.flag': 'x'}, parent=lab['base'])
    push('line-a', f'{failing}:refs/heads/incoming/line-a/failing')
    assert once(lab)['outcome']['reasons'] == ['suite_not_clean:unit']
    skipping = c('skipping', {'skip.flag': 'x', 'tests.count': '3\n'}, parent=lab['base'])
    push('line-a', f'{skipping}:refs/heads/incoming/line-a/skipping')
    assert once(lab)['outcome']['reasons'] == ['suite_not_clean:unit']
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/incoming/line-a/failing', failing, 'line-a')
    retry = once(lab)['outcome']
    assert retry['attempt'] == 2 and retry['first_failure'] == {'attempt': 1, 'reasons': ['suite_not_clean:unit']}


def test_only_the_controller_merges_a_passed_sha_whose_first_parent_is_main(lab):
    c, push = lab['commit'], lab['push']
    cand = c('candidate', {'feature.txt': 'x'}, parent=lab['base'])
    push('integrator-a', f'{cand}:refs/heads/integration/s1')
    # A developer cannot request a merge; a merge before any result is refused.
    assert ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/s1', cand, 'line-a', 'merge', lab['identities'])['reason'] == 'merge_requires_integrator'
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/s1', cand, 'integrator-a', 'merge', lab['identities'])
    # Queue order: the check first, then the merge request.
    assert once(lab)['outcome']['status'] == 'passed'
    merged = once(lab)['outcome']
    assert merged['merged'] is True and run('git', '-C', str(lab['bare']), 'rev-parse', 'main').stdout.strip() == cand
    assert merged['previous_main'] == lab['base'] and merged['result']['policy_version'] == 7
    # Built on an old main: refused, the integrator must rebuild on the new main.
    stale = c('stale', {'other.txt': 'y'}, parent=lab['base'])
    push('integrator-a', f'{stale}:refs/heads/integration/s2')
    assert once(lab)['outcome']['status'] == 'passed'
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/s2', stale, 'integrator-a', 'merge', lab['identities'])
    assert once(lab)['outcome']['reasons'] == ['first_parent_is_not_main']
    # A policy change needs a maintainer's acknowledgement first.
    policy = c('policy', {'deploy/stage/x.json': '{}'}, parent=cand)
    push('integrator-a', f'{policy}:refs/heads/integration/s3')
    assert once(lab)['outcome']['policy_change'] is True
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/s3', policy, 'integrator-a', 'merge', lab['identities'])
    assert once(lab)['outcome']['reasons'] == ['policy_change_not_acknowledged']
    assert ci.ack_policy(lab['queue'], policy, 'integrator-a', lab['identities'])['acknowledged'] is False
    assert ci.ack_policy(lab['queue'], policy, 'maintainer-a', lab['identities'])['acknowledged'] is True
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/s3', policy, 'integrator-a', 'merge', lab['identities'])
    done = once(lab)['outcome']
    assert done['merged'] is True and done['policy_change_ack']['maintainer'] == 'maintainer-a'
    # A failing merge gate (e.g. the prepush scan) refuses.
    nxt = c('next', {'n.txt': 'z'}, parent=policy)
    push('integrator-a', f'{nxt}:refs/heads/integration/s4')
    once(lab)
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/s4', nxt, 'integrator-a', 'merge', lab['identities'])
    assert once(lab, gates=[['false']])['outcome']['reasons'] == ['merge_gate_failed:false']


def test_a_dependency_cache_miss_fails_explicitly(lab):
    stages = {'schema': 'nexloop-ci-stages/1', 'version': 1, 'stages': [{'name': 'dependency-python', 'network': 'dependency', 'argv': ['false']},
              {'name': 'suite', 'network': 'test', 'argv': ['sh', 'ci-test.sh'], 'junit': ['.ci-results/*.xml']}]}
    policy = {**lab['policy'], 'stages': stages}
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/dep', lab['base'], 'integrator-a')
    r = ci.run_once(lab['bare'], lab['queue'], policy, lab['identities'], workroot=lab['tmp'] / 'builds', restricted_identifiers=lab['restricted'])['outcome']
    # No output names the network, so it is not called unavailable: a real dependency failure (dependency_failed).
    assert r['status'] == 'failed' and r['stages'][0]['status'] == 'dependency_failed' and len(r['stages']) == 1
    assert r['stages'][0]['failure_class'] == 'unknown'
    assert 'stage_failed:dependency-python' in r['reasons'] and 'suite_missing:unit' in r['reasons']  # never a skipped pass


def test_the_ci_result_is_accepted_by_the_release_manifest(lab, tmp_path):
    """Contract with NX-034: release.py manifest accepts the controller's result.json for exactly this commit."""
    sys.path.insert(0, str(ROOT / 'scripts/release'))
    import release
    from test_release_local import oci_archive
    # The release reads the commit's own lock file (base image digests); the synthetic commit carries a copy.
    sha = lab['commit']('release candidate', {'versions.lock.json': (ROOT / 'versions.lock.json').read_text()}, parent=lab['base'])
    lab['push']('integrator-a', f'{sha}:refs/heads/integration/rel')
    assert once(lab)['outcome']['status'] == 'passed'
    result = next((lab['queue'] / 'results' / sha).glob('attempt-*/result.json'))
    digest = 'sha256:' + 'a' * 64
    archive = oci_archive(tmp_path / 'api.tar', digest)
    images = tmp_path / 'images.json'
    images.write_text(json.dumps({'nexloop-api': {'archive': str(archive), 'digest': digest}}))
    manifest = release.build_manifest(sha=sha, images=images, ci_result=result, out=tmp_path / 'rel', root=lab['work'])
    assert manifest['commit'] == sha and manifest['ci_policy_version'] == 7 and manifest['deadline_gate'] == 'passed'
    assert manifest['tests'] == {'tests': 3, 'passed': 3, 'failed': 0, 'errors': 0, 'skipped': 0}
    # Another commit's result, or a failed one, is refused.
    with pytest.raises(release.Refused):
        release.build_manifest(sha=lab['commit']('x', parent=sha), images=images, ci_result=result, out=tmp_path / 'rel2', root=lab['work'])


def test_at053_github_unreachable_leaves_ci_and_merge_working_and_sync_pending(lab, tmp_path):
    c, push = lab['commit'], lab['push']
    github = tmp_path / 'github-mirror.git'
    run('git', 'init', '-q', '--bare', '-b', 'main', str(github))
    # The sync remote is unreachable (no route: the URL leads nowhere).
    run('git', '-C', str(lab['bare']), 'remote', 'add', 'github', str(tmp_path / 'unreachable' / 'nexloop.git'))
    state = sync(lab)
    assert state['status'] == 'sync_pending' and state['backlog'] == 1
    # Meanwhile local CI and merges proceed from the local repository only.
    cand = c('during outage', {'feature.txt': 'x'}, parent=lab['base'])
    push('integrator-a', f'{cand}:refs/heads/integration/outage')
    assert once(lab)['outcome']['status'] == 'passed'
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/outage', cand, 'integrator-a', 'merge', lab['identities'])
    assert once(lab)['outcome']['merged'] is True
    state = sync(lab)
    assert state['status'] == 'sync_pending' and state['backlog'] == 2 and state['failures'] == 2
    assert ci.status(lab['queue'])['sync'] == {'github': {'status': 'sync_pending', 'backlog': 2}}
    # Reachable again: one fast-forward push, the backlog clears.
    run('git', '-C', str(lab['bare']), 'remote', 'set-url', 'github', str(github))
    state = sync(lab)
    assert state['status'] == 'synced' and state['backlog'] == 0 and state['last_synced'] == cand
    assert run('git', '-C', str(github), 'rev-parse', 'main').stdout.strip() == cand


def test_cli_status_and_result(lab, capsys):
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/cli', lab['base'], 'integrator-a')
    assert ci.main(['status', '--queue', str(lab['queue'])]) == 0
    assert json.loads(capsys.readouterr().out)['pending'] == [lab['base']]
    assert ci.main(['result', '--queue', str(lab['queue']), '--sha', lab['base']]) == 1
    assert json.loads(capsys.readouterr().out)['status'] == 'not_available'
    once(lab)
    assert ci.main(['result', '--queue', str(lab['queue']), '--sha', lab['base']]) == 0
    assert json.loads(capsys.readouterr().out)['status'] == 'passed'


# A candidate whose suite fails with a message carrying credential-looking text, and errors in another case.
CI_TEST_FAILING = """#!/bin/sh
set -e
mkdir -p .ci-results
cat > .ci-results/unit.xml <<'XML'
<testsuite>
 <testcase classname="tests.test_ok" name="t_ok"/>
 <testcase classname="tests.test_pay" name="test_settles_once"><failure message="assert 1 == 2 while connecting postgresql://svc:hunter2@db/x password=hunter2 token: abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOP0123">Traceback line one
line two with the raw log</failure></testcase>
 <testcase classname="tests.test_pay" name="test_refund"><error>RuntimeError: boom
second line</error></testcase>
 <testcase classname="tests.test_pay" name="test_skip"><skipped/></testcase>
</testsuite>
XML
"""


def test_a_failed_run_keeps_the_failed_names_and_the_junit_files_and_release_refuses_it(lab, tmp_path):
    sys.path.insert(0, str(ROOT / 'scripts/release'))
    import release
    from test_release_local import oci_archive
    sha = lab['commit']('failing candidate', {'ci-test.sh': CI_TEST_FAILING, 'versions.lock.json': (ROOT / 'versions.lock.json').read_text()},
                        parent=lab['base'])
    lab['push']('integrator-a', f'{sha}:refs/heads/integration/failing')
    result = once(lab)['outcome']
    assert result['status'] == 'failed' and 'suite_not_clean:unit' in result['reasons']
    attempt = lab['queue'] / 'results' / sha / 'attempt-1'
    assert not (lab['tmp'] / 'builds' / f'{sha}-1').exists()  # the work directory is still removed
    # result.json: additive summary only (schema unchanged); the names are in failures.json next to it.
    assert result['schema'] == 'nexloop-ci-result/1' and result['failures'] == {'file': 'failures.json', 'count': 2, 'truncated': False}
    failures = json.loads((attempt / 'failures.json').read_text())
    assert failures['schema'] == 'nexloop-ci-failures/1' and failures['sha'] == sha and failures['attempt'] == 1
    unit = failures['suites']['unit']
    assert unit['stage'] == 'suite' and unit['count'] == 2 and unit['junit'] == 'junit/suite/unit.xml'
    cases = {(c['classname'], c['name'], c['kind']): c['message'] for c in unit['cases']}
    assert set(cases) == {('tests.test_pay', 'test_settles_once', 'failure'), ('tests.test_pay', 'test_refund', 'error')}
    message = cases[('tests.test_pay', 'test_settles_once', 'failure')]
    assert message.startswith('assert 1 == 2') and 'hunter2' not in message and 'abcdefghijklmnopqrstuvwxyzABCDEF' not in message
    assert 'postgresql://<redacted>@' in message and 'password=<redacted>' in message and len(message) <= 300
    assert cases[('tests.test_pay', 'test_refund', 'error')] == 'RuntimeError: boom'  # first line only, never the raw log
    # The JUnit file itself is kept, 0640, byte for byte.
    copy = attempt / 'junit' / 'suite' / 'unit.xml'
    assert copy.stat().st_mode & 0o777 == 0o640 and hashlib.sha256(copy.read_bytes()).hexdigest() == result['stages'][0]['junit']['unit']['sha256']
    # release.build_manifest still accepts only a passed result of this commit.
    digest = 'sha256:' + 'a' * 64
    images = tmp_path / 'images.json'
    images.write_text(json.dumps({'nexloop-api': {'archive': str(oci_archive(tmp_path / 'api.tar', digest)), 'digest': digest}}))
    with pytest.raises(release.Refused):
        release.build_manifest(sha=sha, images=images, ci_result=attempt / 'result.json', out=tmp_path / 'rel', root=lab['work'])


def test_a_passed_run_has_an_empty_failures_file_and_long_messages_and_lists_are_bounded(lab):
    sha = lab['commit']('passing', parent=lab['base'])
    lab['push']('integrator-a', f'{sha}:refs/heads/integration/passing')
    result = once(lab)['outcome']
    assert result['status'] == 'passed' and result['failures'] == {'file': 'failures.json', 'count': 0, 'truncated': False}
    assert json.loads((lab['queue'] / 'results' / sha / 'attempt-1' / 'failures.json').read_text())['suites'] == {}
    case = ci.ET.fromstring('<failure message="' + 'x ' * 400 + '"/>')
    assert len(ci._failure_message(case)) == ci.FAILURE_MESSAGE_LIMIT
    body = '<testsuite>' + ''.join(f'<testcase classname="c" name="t{i}"><failure/></testcase>' for i in range(ci.FAILURES_PER_SUITE + 5)) + '</testsuite>'
    path = lab['tmp'] / 'many.xml'
    path.write_text(body)
    assert len(ci.junit_failures(path)) == ci.FAILURES_PER_SUITE + 5  # bounded when stored (FAILURES_PER_SUITE, truncated flag)


def _github(lab, tmp_path, reachable=True):
    github = tmp_path / 'github.git'
    run('git', 'init', '-q', '--bare', '-b', 'main', str(github))
    run('git', '-C', str(lab['bare']), 'remote', 'add', 'github', str(github if reachable else tmp_path / 'unreachable' / 'nexloop.git'))
    return github


def _remote_ref(github, ref):
    found = run('git', '-C', str(github), 'rev-parse', '--verify', '-q', ref, check=False).stdout.strip()
    return found or None


def test_review_branches_fast_forward_to_github_and_a_refused_one_affects_nothing_else(lab, tmp_path):
    """Owner 2026-10-20 (PR flow): review/* is synced like main, fast-forward only, never forced, never deleted on the remote."""
    c, push = lab['commit'], lab['push']
    github = _github(lab, tmp_path)
    one = c('review one', {'r1.txt': '1'}, parent=lab['base'])
    two = c('review two', {'r2.txt': '2'}, parent=lab['base'])
    assert push('maintainer-a', f'{one}:refs/heads/review/one').returncode == 0
    assert push('maintainer-a', f'{two}:refs/heads/review/two').returncode == 0
    assert push('line-a', f'{one}:refs/heads/review/three').returncode != 0  # review/* is the maintainer's
    state = sync(lab)
    assert state['status'] == 'synced' and state['last_synced'] == lab['base']
    assert {n: e['status'] for n, e in state['review'].items()} == {'review/one': 'synced', 'review/two': 'synced'}
    assert _remote_ref(github, 'refs/heads/review/one') == one and _remote_ref(github, 'refs/heads/review/two') == two
    # review/one moves forward: fast-forwarded. review/two is rewritten here (not a fast-forward of what GitHub has): refused.
    one_next = c('review one, next', {'r1.txt': '1b'}, parent=one)
    two_rewritten = c('review two, rewritten', {'r2.txt': '2b'}, parent=lab['base'])
    assert push('maintainer-a', f'{one_next}:refs/heads/review/one').returncode == 0
    assert push('maintainer-a', f'{two_rewritten}:refs/heads/review/two', force=True).returncode == 0
    merged = c('main moves', {'m.txt': 'm'}, parent=lab['base'])
    assert push('merge-controller', f'{merged}:refs/heads/main').returncode == 0
    state = sync(lab)
    assert state['status'] == 'synced' and state['last_synced'] == merged and _remote_ref(github, 'refs/heads/main') == merged
    assert state['review']['review/one']['status'] == 'synced' and _remote_ref(github, 'refs/heads/review/one') == one_next
    assert state['review']['review/two']['status'] == 'sync_refused' and _remote_ref(github, 'refs/heads/review/two') == two  # never forced
    assert state['review']['review/two']['last_synced'] == two
    assert ci.status(lab['queue'])['sync']['github'] == {'status': 'synced', 'backlog': 0, 'review_refused': ['review/two']}
    # A review branch deleted here stays on GitHub.
    assert push('maintainer-a', ':refs/heads/review/one').returncode == 0
    state = sync(lab)
    assert state['review']['review/one']['status'] == 'local_absent' and _remote_ref(github, 'refs/heads/review/one') == one_next


def test_review_branches_wait_with_main_while_github_is_unreachable(lab, tmp_path):
    c, push = lab['commit'], lab['push']
    _github(lab, tmp_path, reachable=False)
    one = c('review one', {'r1.txt': '1'}, parent=lab['base'])
    assert push('maintainer-a', f'{one}:refs/heads/review/one').returncode == 0
    state = sync(lab)
    assert state['status'] == 'sync_pending' and state['review']['review/one']['status'] == 'sync_pending'
    assert state['review']['review/one']['sha'] == one and state['review']['review/one']['last_synced'] is None


def test_a_merge_between_reading_and_pushing_main_is_the_next_rounds(lab, tmp_path, monkeypatch):
    """2026-10-20 14:24: a merge landed between the sync's read of main and its push; the old SHA was recorded while the new one was
    pushed. Now the SHA read once is the one pushed and recorded; the merge that lands meanwhile is synced by the next round."""
    c, push = lab['commit'], lab['push']
    github = _github(lab, tmp_path)
    merged = c('merged meanwhile', {'m.txt': 'm'}, parent=lab['base'])
    real = ci.git

    def git(repo, *args, **kw):
        out = real(repo, *args, **kw)
        if args[:2] == ('rev-parse', 'refs/heads/main'):  # the merge controller fast-forwards main right after the read
            assert push('merge-controller', f'{merged}:refs/heads/main').returncode == 0
        return out
    monkeypatch.setattr(ci, 'git', git)
    state = sync(lab)
    monkeypatch.setattr(ci, 'git', real)
    assert state['status'] == 'synced' and state['last_synced'] == lab['base'] == _remote_ref(github, 'refs/heads/main')
    assert run('git', '-C', str(lab['bare']), 'rev-parse', 'main').stdout.strip() == merged
    state = sync(lab)
    assert state['last_synced'] == merged == _remote_ref(github, 'refs/heads/main') and state['backlog'] == 0


# Owner 2026-10-20 (v0.1.0): the owner signs the release tag on their own machine and pushes it to the LAN repository as the
# maintainer; the sync pushes it to GitHub. pre-receive and sync both check it against the owner's allowed signers file.
def _owner_key(tmp_path):
    key = tmp_path / 'owner-key'
    run('ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'synthetic-owner', '-f', str(key))
    signers = tmp_path / 'allowed_signers'
    signers.write_text('synthetic@example.invalid ' + (tmp_path / 'owner-key.pub').read_text())
    return key, signers


def _with_signers(lab, signers):
    """The lab's pre-receive hook with --tag-signers, as deploy/stage/ci/pre-receive.example installs it."""
    hook = lab['bare'] / 'hooks' / 'pre-receive'
    hook.write_text(hook.read_text().rstrip('\n') + f' --tag-signers {signers}\n')


def _tag(lab, name, sha, key=None, annotated=True, message='release'):
    work = lab['work']
    signing = ['-c', 'gpg.format=ssh', '-c', f'user.signingkey={key}'] if key else []
    flags = ['-s'] if key else (['-a'] if annotated else [])
    run('git', *signing, 'tag', '-f', *flags, *(['-m', message] if (key or annotated) else []), name, sha, cwd=work)
    return run('git', 'rev-parse', f'refs/tags/{name}', cwd=work).stdout.strip()


def test_the_owner_creates_a_signed_release_tag_and_nothing_else_passes(lab, tmp_path):
    c, push = lab['commit'], lab['push']
    key, signers = _owner_key(tmp_path)
    _with_signers(lab, signers)
    (tmp_path / 'other').mkdir()
    other_key, _ = _owner_key(tmp_path / 'other')
    side = c('not merged', {'side.txt': 's'}, parent=lab['base'])
    refused = {
        'developer': ('line-a', _tag(lab, 'v0.1.0', lab['base'], key), 'refs/tags/v0.1.0'),
        'integrator': ('integrator-a', _tag(lab, 'v0.1.0', lab['base'], key), 'refs/tags/v0.1.0'),
        'lightweight': ('maintainer-a', _tag(lab, 'v0.1.0', lab['base'], annotated=False), 'refs/tags/v0.1.0'),
        'unsigned': ('maintainer-a', _tag(lab, 'v0.1.0', lab['base']), 'refs/tags/v0.1.0'),
        'another signer': ('maintainer-a', _tag(lab, 'v0.1.0', lab['base'], other_key), 'refs/tags/v0.1.0'),
        'not on main': ('maintainer-a', _tag(lab, 'v0.1.0', side, key), 'refs/tags/v0.1.0'),
        'name mismatch': ('maintainer-a', _tag(lab, 'v0.0.9', lab['base'], key), 'refs/tags/v0.1.0'),
        'not a version': ('maintainer-a', _tag(lab, 'v0.1', lab['base'], key), 'refs/tags/v0.1'),
    }
    for case, (identity, obj, ref) in refused.items():
        result = push(identity, f'{obj}:{ref}')
        assert result.returncode != 0, case
    assert run('git', '-C', str(lab['bare']), 'tag', '-l', cwd=None).stdout == ''
    signed = _tag(lab, 'v0.1.0', lab['base'], key)
    accepted = push('maintainer-a', f'{signed}:refs/tags/v0.1.0')
    assert accepted.returncode == 0, accepted.stderr
    assert run('git', '-C', str(lab['bare']), 'rev-parse', 'refs/tags/v0.1.0').stdout.strip() == signed
    # Never moved, never deleted (even signed, even by the owner); an rc tag is a version too.
    moved = _tag(lab, 'v0.1.0', lab['base'], key, message='again')
    assert push('maintainer-a', f'{moved}:refs/tags/v0.1.0', force=True).returncode != 0
    assert push('maintainer-a', ':refs/tags/v0.1.0').returncode != 0
    assert push('maintainer-a', f"{_tag(lab, 'v0.1.1-rc.1', lab['base'], key)}:refs/tags/v0.1.1-rc.1").returncode == 0
    # Without the allowed signers file, no maintainer tag (fail closed).
    hook = lab['bare'] / 'hooks' / 'pre-receive'
    hook.write_text(hook.read_text().replace(f' --tag-signers {signers}', ''))
    assert push('maintainer-a', f"{_tag(lab, 'v0.1.2', lab['base'], key)}:refs/tags/v0.1.2").returncode != 0
    assert ci.version_tag_problem(lab['bare'], signed, 'v0.1.0', None) == 'tag_signers_missing'


def test_the_sync_pushes_each_verified_release_tag_by_its_own_refspec_create_only(lab, tmp_path, monkeypatch):
    c, push = lab['commit'], lab['push']
    key, signers = _owner_key(tmp_path)
    _with_signers(lab, signers)
    github = _github(lab, tmp_path)
    signed = _tag(lab, 'v0.1.0', lab['base'], key)
    assert push('maintainer-a', f'{signed}:refs/tags/v0.1.0').returncode == 0
    commands = []
    real = ci.subprocess.run

    def spy(argv, *a, **kw):
        if 'push' in argv:
            commands.append(list(argv))
        return real(argv, *a, **kw)
    monkeypatch.setattr(ci.subprocess, 'run', spy)
    # Without --tag-signers the sync pushes no tag (as before).
    state = sync(lab)
    assert 'tags' not in state and _remote_ref(github, 'refs/tags/v0.1.0') is None
    state = sync(lab, tag_signers=signers)
    assert state['tags'] == {'v0.1.0': {'status': 'synced', 'object': signed, 'synced_at': state['tags']['v0.1.0']['synced_at']}}
    assert _remote_ref(github, 'refs/tags/v0.1.0') == signed
    # Explicit refspecs only: never --tags, --force, --mirror, --all, never a deletion.
    flat = [a for cmd in commands for a in cmd]
    assert not {'--tags', '--force', '-f', '--mirror', '--all', '--delete', '--prune'} & set(flat)
    assert f'{signed}:refs/tags/v0.1.0' in flat and all(not a.startswith('+') and not a.startswith(':') for a in flat if ':' in a and 'refs/' in a)
    # Already synced: not pushed again. A GitHub tag with another object: that tag's sync_refused, never forced.
    before = len(commands)
    sync(lab, tag_signers=signers)
    assert not any('refs/tags/v0.1.0' in ' '.join(cmd) for cmd in commands[before:])
    rc = _tag(lab, 'v0.2.0-rc.1', lab['base'], key)
    assert push('maintainer-a', f'{rc}:refs/tags/v0.2.0-rc.1').returncode == 0
    run('git', '-C', str(github), 'tag', '-a', '-m', 'someone else', 'v0.2.0-rc.1', lab['base'])
    state = sync(lab, tag_signers=signers)
    assert state['tags']['v0.2.0-rc.1']['status'] == 'sync_refused' and _remote_ref(github, 'refs/tags/v0.2.0-rc.1') != rc
    assert ci.status(lab['queue'])['sync']['github']['tags_not_synced'] == ['v0.2.0-rc.1']
    # A tag in the LAN repository that does not verify (e.g. the signers file was replaced) is held, not pushed.
    (tmp_path / 'third').mkdir()
    _, third = _owner_key(tmp_path / 'third')
    run('git', '-C', str(github), 'tag', '-d', 'v0.2.0-rc.1')
    state = sync(lab, tag_signers=third)
    assert state['tags']['v0.2.0-rc.1'] == {'status': 'tag_unverified', 'reason': 'tag_signature_invalid', 'object': rc}
    assert _remote_ref(github, 'refs/tags/v0.2.0-rc.1') is None


# NX-060 follow-up: nothing reaches GitHub or main without the four publication gates (prepush-scan.sh of this installation).
# Leaking values are assembled at run time so that this file never contains one whole.
def _leaks():
    return {'credential': {'aws.cfg': 'aws_access_key_id = ' + 'AKIA' + 'Q4RT7WX2' + 'ZV3PMN6Y' + '\n'},
            'private path': {'local-only/notes.txt': 'synthetic\n'},
            'restricted identifier': {'notes.txt': 'host ' + RESTRICTED_MARKER + '42\n'}}


def test_the_sync_never_pushes_an_unscanned_leak_and_stays_blocked(lab, tmp_path, capsys):
    c, push = lab['commit'], lab['push']
    github = _github(lab, tmp_path)
    # The first sync has no synced base: the whole history is scanned (--root) and passes.
    assert sync(lab)['status'] == 'synced' and _remote_ref(github, 'refs/heads/main') == lab['base']
    tip = lab['base']
    for kind, files in _leaks().items():
        # A leak that is in main already (as if merged before the merge scan) and removed again by the next commit.
        leak = c(f'{kind} lands in main', files, parent=tip)
        removed = c('removed again', {name: 'removed\n' for name in files}, parent=leak)
        assert push('merge-controller', f'{removed}:refs/heads/main').returncode == 0
        state = sync(lab)
        assert state['status'] == 'sync_blocked' and state['blocked']['sha'] == removed, kind
        assert state['blocked']['gate'].startswith('FAIL') and state['last_synced'] == tip, kind
        assert _remote_ref(github, 'refs/heads/main') == tip, kind  # nothing pushed
        # Every later round scans again and stays blocked; the CLI fails the unit.
        assert ci.main(['sync', '--repo', str(lab['bare']), '--queue', str(lab['queue']), '--remote', 'github',
                        '--restricted-identifiers', str(lab['restricted'])]) == 1
        out = json.loads(capsys.readouterr().out)
        assert out['status'] == 'sync_blocked' and _remote_ref(github, 'refs/heads/main') == tip
        assert ci.status(lab['queue'])['sync']['github']['blocked'] == state['blocked']['gate']
        assert RESTRICTED_MARKER not in json.dumps(out) and 'AKIA' not in json.dumps(out)  # gate codes only, never content
        # Leave the leak out of main for the next kind (a test-only reset; main never moves backwards in operation).
        run('git', '-C', str(lab['bare']), 'update-ref', 'refs/heads/main', tip)
    # A clean main syncs and clears the block.
    clean = c('clean change', {'clean.txt': 'ok'}, parent=tip)
    assert push('merge-controller', f'{clean}:refs/heads/main').returncode == 0
    state = sync(lab)
    assert state['status'] == 'synced' and 'blocked' not in state and _remote_ref(github, 'refs/heads/main') == clean


def test_a_review_branch_with_a_leak_is_blocked_alone(lab, tmp_path):
    c, push = lab['commit'], lab['push']
    github = _github(lab, tmp_path)
    good = c('review good', {'g.txt': 'g'}, parent=lab['base'])
    bad = c('review bad', _leaks()['credential'], parent=lab['base'])
    assert push('maintainer-a', f'{good}:refs/heads/review/good').returncode == 0
    assert push('maintainer-a', f'{bad}:refs/heads/review/bad').returncode == 0
    state = sync(lab)
    assert state['status'] == 'synced' and state['review']['review/good']['status'] == 'synced'
    assert state['review']['review/bad']['status'] == 'sync_blocked' and _remote_ref(github, 'refs/heads/review/bad') is None
    assert ci.status(lab['queue'])['sync']['github']['review_blocked'] == ['review/bad']


def test_the_first_sync_scans_the_whole_history_and_a_missing_list_fails_closed(lab, tmp_path):
    c, push = lab['commit'], lab['push']
    github = _github(lab, tmp_path)
    leak = c('old leak', _leaks()['credential'], parent=lab['base'])
    removed = c('removed long ago', {'aws.cfg': 'removed\n'}, parent=leak)
    assert push('merge-controller', f'{removed}:refs/heads/main').returncode == 0
    state = sync(lab)  # nothing synced yet: --root sees the old leak
    assert state['status'] == 'sync_blocked' and _remote_ref(github, 'refs/heads/main') is None
    lab['restricted'].unlink()
    run('git', '-C', str(lab['bare']), 'update-ref', 'refs/heads/main', lab['base'])
    state = sync(lab)
    assert state['status'] == 'sync_blocked' and state['blocked']['gate'] == 'FAIL restricted identifier list missing'
    assert _remote_ref(github, 'refs/heads/main') is None


def test_a_merge_needs_the_publication_scan_of_main_to_candidate(lab):
    c, push = lab['commit'], lab['push']
    main = lab['base']
    for kind, files in _leaks().items():
        cand = c(f'{kind} candidate', files, parent=main)
        ref = 'refs/heads/integration/leak-' + kind.replace(' ', '-')
        pushed = push('integrator-a', f'{cand}:{ref}')
        assert pushed.returncode == 0, (kind, pushed.stderr)
        assert once(lab)['outcome']['status'] == 'passed', kind  # the CI result alone does not open main
        ci.enqueue(lab['bare'], lab['queue'], ref, cand, 'integrator-a', 'merge', lab['identities'])
        outcome = once(lab)['outcome']
        assert outcome['merged'] is False and outcome['reasons'] == ['merge_scan_failed'] and outcome['scan'].startswith('FAIL'), kind
        assert run('git', '-C', str(lab['bare']), 'rev-parse', 'main').stdout.strip() == main, kind
    # Without a restricted-identifier list a merge is refused too (a check-only lane may leave it out).
    clean = c('clean candidate', {'clean.txt': 'ok'}, parent=main)
    push('integrator-a', f'{clean}:refs/heads/integration/clean')
    assert once(lab)['outcome']['status'] == 'passed'
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/clean', clean, 'integrator-a', 'merge', lab['identities'])
    outcome = ci.run_once(lab['bare'], lab['queue'], lab['policy'], lab['identities'], workroot=lab['tmp'] / 'builds')['outcome']
    assert outcome['reasons'] == ['merge_scan_failed'] and outcome['scan'] == 'FAIL restricted identifier list missing'
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/clean', clean, 'integrator-a', 'merge', lab['identities'])
    assert once(lab)['outcome']['merged'] is True


def test_the_unit_examples_scan_before_every_merge_and_sync():
    for name, command in (('nexloop-ci-controller', 'run-once'), ('nexloop-ci-sync', 'sync')):
        text = (ROOT / 'deploy/stage/ci' / f'{name}.service.example').read_text()
        line = next(l for l in text.splitlines() if l.startswith('ExecStart='))
        argv = line.split('nexloop_ci.py', 1)[1].split()
        assert argv[0] == command and '--restricted-identifiers' in argv, name
        assert argv[argv.index('--restricted-identifiers') + 1] == '<GIT_ROOT>/private/restricted-identifiers.txt'
    # sync cannot start without the list (argparse refuses; there is no unscanned sync).
    with pytest.raises(SystemExit):
        ci.main(['sync', '--repo', 'r', '--queue', 'q', '--remote', 'github'])


def test_a_scan_timeout_kills_the_whole_process_group(tmp_path):
    pidfile = tmp_path / 'child.pid'
    code, _ = ci.run_process_group(['bash', '-c', f'sleep 60 & echo $! > {pidfile}; wait'], cwd=tmp_path, env=dict(os.environ),
                                   timeout=1)
    assert code is None
    child = int(pidfile.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            break
        time.sleep(0.1)
    else:
        raise AssertionError('the grandchild outlived the timeout')


# A dependency stage that fails with a network error is run again (at most 3 times); one that fails with an integrity, lock,
# resolution or parse error, a timeout or an unrecognised error is not.
FLAKY = """#!/bin/sh
n=$(($(cat "$1" 2>/dev/null || echo 0) + 1)); echo $n > "$1"
if [ $n -le "$2" ]; then echo "$3" >&2; exit 2; fi
"""


def _dependency_run(lab, tmp_path, monkeypatch, fails, message, *, ref):
    script, counter, pauses = tmp_path / 'flaky.sh', tmp_path / f'{ref}.count', []
    script.write_text(FLAKY)
    monkeypatch.setattr(ci, '_sleep', pauses.append)
    stages = {'schema': 'nexloop-ci-stages/1', 'version': 1, 'stages': [
        {'name': 'dependency-python', 'network': 'dependency', 'argv': ['sh', str(script), str(counter), str(fails), message]},
        {'name': 'suite', 'network': 'test', 'argv': ['sh', 'ci-test.sh'], 'junit': ['.ci-results/*.xml']}]}
    ci.enqueue(lab['bare'], lab['queue'], f'refs/heads/integration/{ref}', lab['base'], 'integrator-a')
    r = ci.run_once(lab['bare'], lab['queue'], {**lab['policy'], 'stages': stages}, lab['identities'], workroot=lab['tmp'] / 'builds',
                    restricted_identifiers=lab['restricted'])['outcome']
    return r, int(counter.read_text()), pauses


def test_a_dependency_stage_unavailable_twice_passes_on_the_third_run(lab, tmp_path, monkeypatch):
    r, runs, pauses = _dependency_run(lab, tmp_path, monkeypatch, 2, 'error: Failed to fetch: `https://pypi.example.invalid/simple/x/` Connection reset by peer', ref='flaky')
    stage = r['stages'][0]
    assert r['status'] == 'passed' and runs == 3 and stage['status'] == 'passed'
    assert stage['attempts'] == 3 and stage['retries'] == [{'exit': 2, 'class': 'unavailable'}] * 2 and stage['failure_class'] is None
    assert pauses == list(ci.DEPENDENCY_BACKOFF_SECONDS)
    assert 'Connection reset' not in json.dumps(r)  # class codes only, never the output
    directory = lab['queue'] / 'results' / lab['base'] / 'attempt-1'
    names = ['dependency-python-attempt-1.tail', 'dependency-python-attempt-2.tail']
    saved = (directory / 'result.json').read_text()
    assert json.loads(saved)['stages'][0]['failure_tails'] == names
    assert 'Connection reset' not in saved and 'failure_tails' not in r['stages'][1]
    assert sorted(p.name for p in directory.glob('*.tail')) == names
    for name in names:
        assert 'Connection reset' in (directory / name).read_text()
        assert (directory / name).stat().st_mode & 0o137 == 0



def test_a_dependency_stage_unavailable_every_time_stops_after_three_runs(lab, tmp_path, monkeypatch):
    r, runs, pauses = _dependency_run(lab, tmp_path, monkeypatch, 9, 'ERR_PNPM_META_FETCH_FAIL GET https://registry.example.invalid/x: ETIMEDOUT', ref='down')
    stage = r['stages'][0]
    assert r['status'] == 'failed' and runs == 3 and stage['status'] == 'dependency_unavailable' and len(r['stages']) == 1
    assert stage['attempts'] == 3 and len(stage['retries']) == 2 and stage['failure_class'] == 'unavailable' and len(pauses) == 2


@pytest.mark.parametrize('message,failure', [
    ('error: Hash mismatch for `x==1.0`: Connection reset while comparing', 'integrity'),
    ('ERR_PNPM_TARBALL_INTEGRITY  Got unexpected checksum for "https://registry.example.invalid/x.tgz"', 'integrity'),
    ('error: The lockfile at `uv.lock` needs to be updated, but `--locked` was provided', 'lock'),
    ('ERR_PNPM_OUTDATED_LOCKFILE  Cannot install with "frozen-lockfile" because pnpm-lock.yaml is not up to date', 'lock'),
    ('No solution found when resolving dependencies', 'resolution'),
    ('error: Failed to parse `uv.lock`', 'parse'),
    ('something else went wrong', 'unknown')])
def test_a_dependency_failure_a_retry_cannot_fix_fails_at_once(lab, tmp_path, monkeypatch, message, failure):
    r, runs, pauses = _dependency_run(lab, tmp_path, monkeypatch, 9, message, ref='fatal')
    stage = r['stages'][0]
    assert r['status'] == 'failed' and runs == 1 and pauses == []
    assert stage['attempts'] == 1 and stage['retries'] == [] and stage['failure_class'] == failure
    assert stage['status'] == 'dependency_failed'  # never the name of a temporary outage


def test_a_dependency_timeout_and_other_stages_are_never_retried(tmp_path):
    assert ci.dependency_failure_class('timeout', 'ETIMEDOUT') == 'timeout'
    assert [ci.dependency_status(c) for c in ('unavailable', 'timeout', 'integrity', 'lock', 'resolution', 'parse', 'unknown')] == [
        'dependency_unavailable'
    ] * 2 + ['dependency_failed'] * 5
    directory = tmp_path / 'results' / 'candidate' / 'attempt-1'
    assert ci.run_stage({'name': 'suite', 'network': 'test'}, ['sh', '-c', 'echo ECONNRESET; exit 1'], tmp_path, directory) == (
        1,
        [],
        None,
        ['suite-attempt-1.tail'],
    )
    assert (directory / 'suite-attempt-1.tail').read_text() == 'ECONNRESET\n'


# Before a retry the stage's half-written outputs are removed: a run never continues on what the failed one left.
LEAVES = """#!/bin/sh
n=$(($(cat "$1" 2>/dev/null || echo 0) + 1)); echo $n > "$1"
for d in $2; do if [ -e "$d/partial" ]; then echo "$d left over" >&2; exit 9; fi; mkdir -p "$d" && touch "$d/partial"; done
if [ $n -le 1 ]; then echo "error sending request: Connection reset by peer" >&2; exit 2; fi
"""


@pytest.mark.parametrize('stage_name,dirs', [('dependency-python', '.venv'),
                                             ('dependency-node', 'node_modules apps/web/node_modules packages/x/node_modules')])
def test_a_retry_starts_without_the_failed_run_s_outputs(lab, tmp_path, monkeypatch, stage_name, dirs):
    script, counter = tmp_path / 'leaves.sh', tmp_path / 'leaves.count'
    script.write_text(LEAVES)
    monkeypatch.setattr(ci, '_sleep', lambda seconds: None)
    stages = {'schema': 'nexloop-ci-stages/1', 'version': 1, 'stages': [
        {'name': stage_name, 'network': 'dependency', 'argv': ['sh', str(script), str(counter), dirs]},
        {'name': 'suite', 'network': 'test', 'argv': ['sh', 'ci-test.sh'], 'junit': ['.ci-results/*.xml']}]}
    ci.enqueue(lab['bare'], lab['queue'], 'refs/heads/integration/leaves', lab['base'], 'integrator-a')
    r = ci.run_once(lab['bare'], lab['queue'], {**lab['policy'], 'stages': stages}, lab['identities'], workroot=lab['tmp'] / 'builds',
                    restricted_identifiers=lab['restricted'])['outcome']
    assert r['status'] == 'passed' and r['stages'][0]['attempts'] == 2 and counter.read_text().strip() == '2'


def test_clearing_outputs_removes_a_link_and_never_follows_it(tmp_path):
    outside, work = tmp_path / 'outside', tmp_path / 'work'
    (outside / 'node_modules').mkdir(parents=True)
    (outside / 'node_modules' / 'keep').touch()
    (work / 'apps').mkdir(parents=True)
    (work / 'node_modules' / 'a' / 'node_modules').mkdir(parents=True)
    (work / 'apps' / 'node_modules').symlink_to(outside / 'node_modules')
    (work / 'linked').symlink_to(outside)
    (work / '.venv').mkdir()
    ci.clear_dependency_outputs({'name': 'dependency-node'}, work)
    assert not (work / 'node_modules').exists() and not (work / 'apps' / 'node_modules').is_symlink()
    assert (outside / 'node_modules' / 'keep').exists() and (work / '.venv').is_dir()  # only this stage's outputs


@pytest.mark.parametrize(
    'kind',
    [
        'userinfo',
        'Authorization',
        'Bearer',
        'token',
        'password',
        'secret',
        'api_key',
        'api-key',
        'base64',
        'hex',
        'pem',
        'private-ten',
        'private-range',
        'private-subnet',
        'link-local',
        'loopback',
        'ula',
        'v6-link-local',
        'email',
    ],
)
def test_stage_tail_scrubs_private_values_and_preserves_package_context(kind, monkeypatch):
    monkeypatch.setattr(ci, '_INDEX_HOSTS', {'index.example.org'})
    value = 'synthetic' + '-hidden'
    public = 'https://index.example.org/simple/demo-pkg/'
    private = {
        'userinfo': f'https://tester:{value}@index.example.org',
        'Authorization': f'Authorization: Basic {value}',
        'Bearer': f'Bearer {value}',
        'token': f'access_token={value}',
        'password': f'"password": "spaced {value}"',
        'secret': f'SECRET={value}',
        'api_key': f'API_KEY: {value}',
        'api-key': f'api-key={value}',
        'base64': 'Qy+/' * 8,
        'hex': 'a1' * 16,
        'pem': '-----BEGIN RSA ' + 'PRIVATE' + ' KEY-----\n' + (value + '\n') * 60 + '-----END RSA ' + 'PRIVATE' + ' KEY-----',
        'private-ten': '.'.join(['10', '1', '2', '3']),
        'private-range': '.'.join(['172', '31', '2', '3']),
        'private-subnet': '.'.join(['192', '168', '2', '3']),
        'link-local': '.'.join(['169', '254', '2', '3']),
        'loopback': '.'.join(['127', '0', '0', '1']),
        'ula': 'fd12' + '::123',
        'v6-link-local': 'fe80' + '::123',
        'email': value + '@example.org',
    }[kind]
    tail = ci.failure_tail(private + '\n' + public, '').decode()
    assert tail.splitlines()[-1] == public
    expected = {'userinfo': 'https://[REDACTED]index.example.org', 'token': 'access_[REDACTED]', 'password': '"[REDACTED]'}
    assert set(tail.splitlines()[:-1]) == {expected.get(kind, '[REDACTED]')}


@pytest.mark.parametrize('header', ['Cookie', 'Set-Cookie'])
@pytest.mark.parametrize('form', ['raw', 'curl', 'json'])
def test_tail_cookie_values(header, form):
    value = 'crumb' + '-hidden'
    prefix, suffix = {
        'raw': (f'response {header}: ', ''),
        'curl': (f"curl -H '{header}: ", "' /demo-pkg"),
        'json': (f'"{header.lower()}": "', '", "package": "demo-pkg"'),
    }[form]
    line = prefix + 'first=' + value + '; second=' + value + suffix
    assert ci.failure_tail(line, '').decode() == prefix + '[REDACTED]' + suffix + '\n'


@pytest.mark.parametrize(
    'name',
    (
        'sig signature sign x-amz-signature x-amz-credential x-amz-security-token x-goog-signature '
        'access_token id_token refresh_token code state key auth session jwt'
    ).split(),
)
def test_tail_query_preserves_request_and_other_fields(name):
    root = 'https://' + sorted(ci._INDEX_HOSTS)[0] + '/demo-pkg?'
    prefix = root + 'package=demo&' + name.upper() + '='
    value = 'short' + '-hidden'
    assert ci.failure_tail(prefix + value + '&page=2', '').decode() == prefix + '[REDACTED]&page=2\n'


def test_tail_sas_scope_is_one_query():
    fields = ['SE', 'sp', 'sv', 'sr']
    value = 'short' + '-hidden'
    plain = '&'.join(name + '=' + value for name in fields)
    hidden = '&'.join(name + '=[REDACTED]' for name in fields)
    line = f'/one?{plain}&Sig={value} /two?{plain} /three?SIG={value}&{plain}'
    assert ci.failure_tail(line, '').decode() == f'/one?{hidden}&Sig=[REDACTED] /two?{plain} /three?SIG=[REDACTED]&{hidden}\n'


@pytest.mark.parametrize('prefix', ['https://', 'Host: ', 'host ', 'connect to ', 'connect to host ', '//', 'resolve ', 'resolve host: '])
@pytest.mark.parametrize('host', ['mirror.example.org', 'pypi.org.example.org', '192.0.' + '2.19', '[2001:db8' + '::19]'])
def test_tail_host_context(prefix, host):
    assert ci.failure_tail(prefix + host + ':8443/demo-pkg', '').decode() == prefix + '[REDACTED]:8443/demo-pkg\n'


@pytest.mark.parametrize('address', ['198.51.' + '100.12', '2001:db8' + '::1234'])
def test_tail_bare_address(address):
    assert ci.failure_tail('peer ' + address + ' unavailable', '') == b'peer [REDACTED] unavailable\n'


def test_tail_preserves_index_and_ordinary_dotted_text():
    assert ci._INDEX_HOSTS == {'pypi.org', 'files.pythonhosted.org', 'registry.npmmirror.com'}
    for host in ci._INDEX_HOSTS:
        line = f'https://{host}:443/simple/demo-pkg/ v1.2.3.4 pkg.tools.parser setup.cfg tests/test_ci.py::TestQueue::test_run'
        assert ci.failure_tail(line, '').decode() == line + '\n'


def test_tail_authorization_scrub_precedes_generic_credential_rule():
    line = 'token Authorization: Custom ' + 'short' + '-hidden'
    assert ci.failure_tail(line, '') == b'[REDACTED]\n'


def test_tail_pathological_line():
    line = ('"cookie": "' + r'\x' * 200)[:400]
    start = time.monotonic()
    assert ci.failure_tail(line, '').decode() == '"cookie": [REDACTED]\n'
    assert time.monotonic() - start < 2


@pytest.mark.parametrize('line', ['line', '演' * 401])
def test_failed_stage_keeps_only_the_latest_bounded_text_lines(tmp_path, line):
    directory = tmp_path / 'results' / 'candidate' / 'attempt-1'
    script = (
        'import sys\n'
        'for i in range(100): print(str(i) + " " + sys.argv[1], flush=True)\n'
        'sys.stderr.buffer.write(b"binary-sentinel\\xff\\nnull-sentinel\\0\\nlast line\\n")\n'
        'sys.exit(7)'
    )
    rc, retries, failure, files = ci.run_stage({'name': 'suite'}, [sys.executable, '-c', script, line], tmp_path, directory)
    assert (rc, retries, failure, files) == (7, [], None, ['suite-attempt-1.tail'])
    data = (directory / files[0]).read_bytes()
    assert len(data) <= 8192
    lines = data.decode().splitlines()
    count = 39 if line == 'line' else 6
    assert lines == [(str(i) + ' ' + line)[:400] for i in range(100 - count, 100)] + ['last line']


def test_tail_write_refuses_symlinks_and_unsafe_stage_names(tmp_path):
    directory = tmp_path / 'results' / 'candidate' / 'attempt-1'
    directory.mkdir(parents=True)
    outside = tmp_path / 'outside'
    outside.mkdir()
    victim = outside / 'untouched'
    victim.write_text('original')
    (directory / 'suite-attempt-1.tail').symlink_to(victim)
    assert ci.write_failure_tail(directory, 'suite', 1, 'message', '') is None
    assert ci.write_failure_tail(directory, '../outside', 1, 'message', '') is None
    assert victim.read_text() == 'original'
    linked = directory.parent / 'attempt-2'
    linked.symlink_to(outside)
    assert ci.write_failure_tail(linked, 'suite', 1, 'message', '') is None
    assert list(outside.iterdir()) == [victim]


def test_timeout_keeps_partial_output_without_retry(tmp_path):
    directory = tmp_path / 'results' / 'candidate' / 'attempt-1'
    script = 'import time; print("request started", flush=True); time.sleep(60)'
    stage = {'name': 'dependency-python', 'network': 'dependency', 'timeout_seconds': 1}
    rc, retries, failure, files = ci.run_stage(stage, [sys.executable, '-c', script], tmp_path, directory)
    assert (rc, retries, failure, files) == ('timeout', [], 'timeout', ['dependency-python-attempt-1.tail'])
    assert (directory / files[0]).read_text() == 'request started\n'
