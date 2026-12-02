"""Backup repository probe (scripts/deploy/backup_repo_probe.py) offline: volume free-space thresholds at their boundaries, an unmounted
or unreadable repository path, the WAL archiver's failed_count delta and failing duration, and not configured is not healthy (refused
with exit 2, a journal err line; a configured check that saw nothing is a finding). statvfs, ismount and the archiver row are scripted."""
import io
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/deploy'))
import backup_repo_probe as P  # noqa: E402

GIB = 1024 ** 3
NOW = datetime(2026, 12, 2, 6, 0, tzinfo=UTC)
RESET = datetime(2026, 11, 1, tzinfo=UTC)


def config(tmp_path, *, drop=(), archiver=None, **over):
    value = {'schema': P.SCHEMA, 'host_label': 'stage', 'state_file': str(tmp_path / 'state.json'),
             'volumes': [{'name': 'pg-repo1', 'path': str(tmp_path / 'repo1')}], 'min_free_ratio': 0.15, 'min_free_bytes': 10 * GIB,
             'archiver': archiver if archiver is not None else {'dsn_file': str(tmp_path / 'dsn'), 'failed_delta_min': 1, 'failing_minutes': 10},
             **over}
    for key in drop:
        value.pop(key)
    path = tmp_path / 'probe.json'
    path.write_text(json.dumps(value))
    os.chmod(path, 0o600)
    return str(path)


def vfs(free, size, frsize=4096):
    return lambda _path: SimpleNamespace(f_blocks=size // frsize, f_bavail=free // frsize, f_frsize=frsize)


def archiver_row(failed=0, archived_at=NOW - timedelta(seconds=30), failed_at=None, reset=RESET):
    row = (100, failed, archived_at, failed_at, reset, NOW)

    class Db:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def execute(self, sql, *args):
            assert sql == P.ARCHIVER_SQL
            return SimpleNamespace(fetchone=lambda: row)
    return lambda: Db()


def run(path, *, free=50 * GIB, size=99 * GIB, mounted=True, connect=None, statvfs=None, dry_run=False):
    out, err = io.StringIO(), io.StringIO()
    argv = ['--config', path] + (['--dry-run'] if dry_run else [])
    code = P.main(argv, connect=connect or archiver_row(), statvfs=statvfs or vfs(free, size), ismount=lambda _p: mounted, out=out, err=err)
    return code, json.loads(out.getvalue()), err.getvalue()


def test_healthy_volume_and_archiver_pass(tmp_path):
    code, summary, err = run(config(tmp_path))
    assert code == 0 and summary['findings'] == [] and err == ''
    assert summary['volumes'][0]['low'] is False and summary['archiver']['observed'] is True


# Boundaries: 99 GiB volume; ratio 15% of 99 GiB = 14.85 GiB, so the byte floor (10 GiB) is below the ratio floor here.
@pytest.mark.parametrize('free, low', [
    (int(99 * GIB * 0.15) + 4096, False),   # just above 15%
    (int(99 * GIB * 0.15) - 4096, True),    # just below 15%
])
def test_ratio_threshold_boundary(tmp_path, free, low):
    code, summary, err = run(config(tmp_path), free=free, size=99 * GIB)
    assert summary['volumes'][0]['low'] is low and code == (1 if low else 0)
    assert ('volume_low host=stage item=pg-repo1' in err) is low


@pytest.mark.parametrize('free, low', [(10 * GIB, False), (10 * GIB - 4096, True)])
def test_byte_floor_boundary_exactly_at_floor_is_not_low(tmp_path, free, low):
    # A 500 GiB volume with the ratio floor at its minimum (1% = 5 GiB): only the byte floor decides.
    code, summary, _ = run(config(tmp_path, min_free_ratio=0.01), free=free, size=500 * GIB)
    assert summary['volumes'][0]['low'] is low and code == (1 if low else 0)


def test_full_volume_like_the_incident_is_found(tmp_path):
    code, summary, err = run(config(tmp_path), free=0, size=60 * GIB)
    assert code == 1 and 'volume_low:pg-repo1' in summary['findings'] and err.startswith('<3>nexloop-backup-repo-probe volume_low')


def test_unmounted_repository_path_is_a_finding_even_with_space(tmp_path):
    code, summary, err = run(config(tmp_path), mounted=False, free=500 * GIB, size=900 * GIB)
    assert code == 1 and summary['findings'] == ['volume_not_mounted:pg-repo1'] and 'volume_not_mounted' in err
    code, summary, _ = run(config(tmp_path, require_mount=False), mounted=False)
    assert code == 0


def test_unreadable_volume_is_blind_not_healthy(tmp_path):
    def missing(_path):
        raise FileNotFoundError
    code, summary, err = run(config(tmp_path), statvfs=missing)
    assert code == 1 and set(summary['findings']) == {'volume_unreadable:pg-repo1', 'blind:volumes'}
    assert str(tmp_path) not in err and str(tmp_path) not in json.dumps(summary)  # no path in the output


@pytest.mark.parametrize('drop, archiver, reason', [
    (('volumes',), None, 'volumes'),
    ((), {}, 'archiver'),  # an empty archiver section: no dsn_file
    (('archiver',), None, 'archiver'),
])
def test_not_configured_is_refused_not_passed(tmp_path, drop, archiver, reason):
    path = config(tmp_path, drop=drop, archiver=archiver)
    out, err = io.StringIO(), io.StringIO()
    code = P.main(['--config', path], connect=archiver_row(), statvfs=vfs(50 * GIB, 99 * GIB), ismount=lambda _p: True, out=out, err=err)
    assert code == 2 and reason in json.loads(out.getvalue())['refused'] and err.getvalue().startswith("<3>nexloop-backup-repo-probe not_configured")


def test_empty_volume_list_is_refused(tmp_path):
    code = P.main(['--config', config(tmp_path, volumes=[])], out=io.StringIO(), err=io.StringIO())
    assert code == 2


def test_missing_configuration_file_is_refused(tmp_path):
    out = io.StringIO()
    assert P.main(['--config', str(tmp_path / 'absent.json')], out=out, err=io.StringIO()) == 2


def test_archiver_unreadable_is_a_finding(tmp_path):
    def refuse():
        raise ConnectionError('no route')
    code, summary, err = run(config(tmp_path), connect=refuse)
    assert code == 1 and summary['findings'] == ['archiver_unreadable:archiver'] and 'no route' not in err


def test_failed_count_delta_needs_a_baseline_then_fires_at_threshold(tmp_path):
    path = config(tmp_path, archiver={'dsn_file': str(tmp_path / 'dsn'), 'failed_delta_min': 5, 'failing_minutes': 10})
    assert run(path, connect=archiver_row(failed=10))[0] == 0          # first run: baseline only
    assert run(path, connect=archiver_row(failed=14))[0] == 0          # delta 4 < 5
    code, summary, err = run(path, connect=archiver_row(failed=19))    # delta 5 (from 14) = threshold
    assert code == 1 and summary['findings'] == ['wal_archive_failed_delta:archiver'] and 'failed_delta=5' in err


def test_counter_reset_starts_a_new_baseline(tmp_path):
    path = config(tmp_path)
    run(path, connect=archiver_row(failed=1475))
    assert run(path, connect=archiver_row(failed=3, reset=NOW - timedelta(minutes=1)))[0] == 0
    assert run(path, connect=archiver_row(failed=2, reset=NOW - timedelta(minutes=1)))[0] == 0  # count went down: new baseline


def test_dry_run_keeps_the_baseline(tmp_path):
    path = config(tmp_path)
    run(path, connect=archiver_row(failed=1))
    run(path, connect=archiver_row(failed=50), dry_run=True)
    assert run(path, connect=archiver_row(failed=1))[0] == 0


@pytest.mark.parametrize('since_success, fires', [(timedelta(minutes=10), False), (timedelta(minutes=10, seconds=1), True)])
def test_failing_duration_boundary(tmp_path, since_success, fires):
    path = config(tmp_path)
    row = archiver_row(failed=0, archived_at=NOW - since_success, failed_at=NOW - timedelta(seconds=5))
    code, summary, _ = run(path, connect=row)
    assert summary['archiver']['failing'] is True and code == (1 if fires else 0)
    assert ('wal_archive_failing:archiver' in summary['findings']) is fires


def test_failure_older_than_last_success_is_not_failing(tmp_path):
    row = archiver_row(archived_at=NOW - timedelta(seconds=30), failed_at=NOW - timedelta(hours=2))
    code, summary, _ = run(config(tmp_path), connect=row)
    assert code == 0 and summary['archiver']['failing'] is False


def test_never_archived_but_failing_counts_from_stats_reset(tmp_path):
    row = archiver_row(archived_at=None, failed_at=NOW - timedelta(seconds=5), reset=NOW - timedelta(hours=1))
    code, summary, _ = run(config(tmp_path), connect=row)
    assert code == 1 and 'wal_archive_failing:archiver' in summary['findings']


def test_shipped_example_is_accepted_shape(tmp_path):
    example = json.loads((Path(__file__).resolve().parents[1] / 'deploy/examples/backup-repo-probe.example.json').read_text())
    assert example['schema'] == P.SCHEMA and example['volumes'] and example['archiver']['dsn_file'].startswith('/')
    example['state_file'] = str(tmp_path / 'state.json')
    for item in example['volumes']:
        item['path'] = str(tmp_path / item['name'])
    path = tmp_path / 'example.json'
    path.write_text(json.dumps(example))
    os.chmod(path, 0o600)
    P.load_config(str(path))


def test_unwritable_state_is_a_finding(tmp_path, monkeypatch):
    def refuse(*args, **kwargs):
        raise PermissionError
    monkeypatch.setattr(P.os, 'replace', refuse)
    code, summary, err = run(config(tmp_path))
    assert code == 1 and summary['findings'] == ['state_unwritable:state'] and 'state_unwritable host=stage' in err
    assert 'error=PermissionError' in err and str(tmp_path) not in err
