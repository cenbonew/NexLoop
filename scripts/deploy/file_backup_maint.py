#!/usr/bin/env python3
"""NX-035 on APP_HOST: the daily maintenance of the file backup's repo2 (S3 or HTTPS NAS), the entry of
nexloop-file-backup-maint.service (docs/implementation/NX-035-file-backup.md §6.4; dispatcher 2026-10-26, option 甲).

repo1 is the restore journal's repository on DATA_HOST and is maintained there (nexloop-restic-maint); this entry touches repo2 only and
accepts S3 or an HTTPS NAS repo with an explicitly pinned restic ID. One run:

  0 snapshots --json: any snapshot dated more than an hour ahead stops the run before forget (L6 F1: keep-within counts from a group's
    newest snapshot, so a future-dated one would make forget delete every real one; restic_future_guard.py)
  1 forget --retry-lock 10m --group-by host,tags --keep-within 14d --keep-monthly 1 --prune: each file kind (files_artifact,
    files_runtime: their tags) keeps D4's window. Under restic's default grouping (host,paths) every file snapshot, each from a new
    staging directory, is a group of one and is never forgotten.
  2 check --retry-lock 10m, without a cache (--no-cache: never the 15-minute round's cache, and every day a check that reads nothing
    from it); on Sundays (host time) check --read-data-subset N/10 as well, N = ISO week % 10 + 1, so ten Sundays read every pack
    once (a fixed 1/10 would read the same tenth every week).

--retry-lock: prune takes the exclusive lock; a file backup round (every 15 minutes, its shared lock) is waited for instead of failing
this run, and the timer runs between two rounds. --dry-run (installer step 5): forget --dry-run only, nothing removed, no check.
The repository location, the password and the object storage keys stay in their 0600 files (read only to prove they are private and
the backend is allowed); NAS reads its config through the pinned CA and requires the configured restic ID.
Only S3 receives AWS keys alongside PATH and LANG (nexloop_eios.file_backup._environment). It prints one
JSON line of states and counts, never a secret or restic's own output; exit 0 only when every step succeeded.

    file_backup_maint.py --restic BIN --repository-file F --password-file F --environment-file F [--s3-bucket-lookup auto|dns|path | --cacert F --expected-repo-id ID]
        [--dry-run] [--deep auto|always|never]
"""
import argparse
import json
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'packages/eios-core/src'))
sys.path.insert(0, str(Path(__file__).resolve().parent))  # restic_future_guard.py, its sibling in the release

from nexloop_eios.file_backup import BUCKET_LOOKUPS, _environment, _restic  # noqa: E402
from nexloop_eios.private_configuration import read_private_text  # noqa: E402
import restic_future_guard as guard  # noqa: E402

RETENTION = ['--group-by', 'host,tags', '--keep-within', '14d', '--keep-monthly', '1']
LOCK = ['--retry-lock', '10m']


def rotating_subset(now):
    """'N/10' with N = ISO week % 10 + 1 of the host time `now` (a struct_time): week after week every tenth of the packs is read."""
    week = datetime(now.tm_year, now.tm_mon, now.tm_mday).isocalendar()[1]
    return f'{week % 10 + 1}/10'


class NotRepo2(ValueError):
    pass


class Repo2ConfigUnavailable(ValueError):
    pass


class OffsiteKeysMissing(ValueError):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, unused):
        self.exit(2, 'configuration unavailable\n')


def _removed(stdout):
    """Snapshots forget removed (or would remove), from its JSON groups; None when the output is not that shape."""
    for line in reversed(stdout.splitlines()):
        try:
            groups = json.loads(line)
        except ValueError:
            continue
        if type(groups) is list and all(type(g) is dict for g in groups):
            return sum(len(g.get('remove') or []) for g in groups)
    return None


def maintain(*, restic, repository_file, password_file, environment_file, s3_bucket_lookup=None, cacert=None, expected_repo_id=None, dry_run=False, deep='auto', clock=time.localtime):
    location = read_private_text(repository_file, maximum=4096)
    read_private_text(password_file, maximum=4096)
    if location.startswith('s3:') and cacert is None and expected_repo_id is None:
        environment = _environment(environment_file)
        if not {'AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY'} <= set(environment):
            raise OffsiteKeysMissing('object storage keys missing')
        options = ('-o', 's3.bucket-lookup=' + s3_bucket_lookup) if s3_bucket_lookup else ()
    elif (location.startswith('rest:https://') and cacert is not None and cacert.is_file() and cacert.stat().st_size > 0
          and re.fullmatch('[0-9a-f]{64}', expected_repo_id or '') and s3_bucket_lookup is None):
        environment = _environment(None)
        options = ('--cacert', str(cacert))
    else:
        raise NotRepo2('unrecognized repo2 configuration')
    common = {'repository_file': repository_file, 'password_file': password_file, 'environment': environment,
              'timeout': 3 * 3600, 'options': options}
    if expected_repo_id is not None:
        try:
            config = _restic(restic, ['cat', 'config'], **common)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Repo2ConfigUnavailable('cannot read repo2 config') from error
        if config.returncode:
            raise Repo2ConfigUnavailable('cannot read repo2 config')
        try:
            identity = json.loads(config.stdout)
        except ValueError:
            raise Repo2ConfigUnavailable('invalid repo2 config') from None
        if not isinstance(identity, dict) or not isinstance(identity.get('id'), str) or not re.fullmatch('[0-9a-f]{64}', identity['id']):
            raise Repo2ConfigUnavailable('missing or invalid repo2 id')
        if identity['id'] != expected_repo_id:
            raise NotRepo2('repo2 identity mismatch')
    # L6 F1: a snapshot dated in the future would make keep-within forget every real one of its group: no forget then.
    listed = _restic(restic, ['snapshots', '--json', '--no-lock'], **common)
    try:
        verdict = guard.check(json.loads(listed.stdout or 'null'), datetime.now(UTC), 3600) if listed.returncode == 0 else None
    except ValueError:
        verdict = None
    if verdict is None or not verdict['ok']:
        return {'forget': 'refused_future_snapshots' if verdict else f'snapshots exit {listed.returncode}', 'removed': None, 'dry_run': dry_run,
                'check': 'not_run', **({'future': verdict['future'], 'unreadable': verdict['unreadable']} if verdict else {})}
    forget = _restic(restic, ['forget', *LOCK, *RETENTION, *(['--dry-run'] if dry_run else ['--prune']), '--json'], **common)
    result = {'forget': 'ok' if forget.returncode == 0 else f'exit {forget.returncode}', 'removed': _removed(forget.stdout) if forget.returncode == 0 else None,
              'dry_run': dry_run}
    if dry_run or forget.returncode != 0:
        result['check'] = 'not_run'
        return result
    checked = _restic(restic, ['check', *LOCK], **common)
    result['check'] = 'ok' if checked.returncode == 0 else f'exit {checked.returncode}'
    result['deep'] = deep == 'always' or (deep == 'auto' and clock().tm_wday == 6)
    if result['deep'] and checked.returncode == 0:
        part = rotating_subset(clock())
        subset = _restic(restic, ['check', *LOCK, '--read-data-subset', part], **common)
        result['deep_check'] = 'ok' if subset.returncode == 0 else f'exit {subset.returncode}'
        result['deep_subset'] = part
    return result


def main(argv=None, clock=time.localtime):
    p = _Parser(description='NexLoop file backup repo2 maintenance (APP_HOST)')
    p.add_argument('--restic', required=True)
    for name in ('repository-file', 'password-file', 'environment-file'):
        p.add_argument('--' + name, type=Path, required=True)
    p.add_argument('--cacert', type=Path)
    p.add_argument('--expected-repo-id')
    p.add_argument('--s3-bucket-lookup', choices=BUCKET_LOOKUPS)
    p.add_argument('--dry-run', action='store_true')
    p.add_argument('--deep', choices=('auto', 'always', 'never'), default='auto')
    a = p.parse_args(argv)
    try:
        result = maintain(restic=a.restic, repository_file=a.repository_file, password_file=a.password_file, environment_file=a.environment_file,
                          s3_bucket_lookup=a.s3_bucket_lookup, cacert=a.cacert, expected_repo_id=a.expected_repo_id, dry_run=a.dry_run, deep=a.deep, clock=clock)
    except Exception as error:  # noqa: BLE001 - the class name only (NotRepo2, OffsiteKeysMissing, PermissionError, ...), never a message
        print(json.dumps({'ok': False, 'error': type(error).__name__}))
        return 1
    ok = all(v == 'ok' for k, v in result.items() if k in ('forget', 'check', 'deep_check') and not (k == 'check' and a.dry_run))
    print(json.dumps({'ok': ok, **result}, sort_keys=True))
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
