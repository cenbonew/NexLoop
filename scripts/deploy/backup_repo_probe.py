#!/usr/bin/env python3
"""Backup repository probe (incident 2026-12-02: the pgBackRest repo1 volume filled up, WAL archiving failed 1475 times and the
differential backup failed, and nothing alerted): free space of the backup repository volumes and the WAL archiver, observed from
outside the backup itself.

    backup_repo_probe.py --config /etc/nexloop/backup-repo-probe.json [--dry-run]

Run by a systemd timer every 5 minutes (deploy/stage/systemd/nexloop-backup-repo-probe.*.example; deployment notes in
docs/implementation/backup-repo-probe.md). Two checks, both required:
  volumes   os.statvfs of each configured repository path: available bytes (f_bavail, what a non-root writer gets) and the available
            ratio against the volume size. A volume is low when available < min_free_ratio of its size OR available < min_free_bytes
            (strictly below; exactly at the threshold is not low). A path that is missing or unreadable is a finding, and with
            require_mount (default true) a path that is not a mount point is one too: an unopened LUKS volume leaves the empty mount
            directory on the root file system, whose free space says nothing about the repository.
  archiver  pg_stat_archiver through a read-only DSN (a non-superuser login such as nexloop_metrics; the view is readable by every
            role): failed_count growing by at least failed_delta_min since the previous run (the state file keeps the last count; a
            counter reset or a new stats_reset starts a new baseline), or archiving failing - last_failed_time newer than
            last_archived_time (or nothing archived yet) - for longer than failing_minutes since the last success.

Not configured is not healthy (coverage 0 fails): a configuration without volumes, or without the archiver section, is refused (exit
2), and a configured check that observed nothing - no volume readable, the archiver unreadable - is a finding. Every finding is one
journal line of priority err (sd-daemon `<3>` prefix) and makes the run exit 1, so the unit's scheduled run fails: host health sees it
(timer key backup-repo-probe: timer_scheduled_failure) and the out-of-workbench notifier sends it.

Configuration (JSON, 0600, root): {"schema": "nexloop-backup-repo-probe/1", "host_label": "stage", "state_file":
"/var/lib/nexloop-backup-repo-probe/state.json", "volumes": [{"name": "pg-repo1", "path": "<repository mount point>"}],
"min_free_ratio": 0.15, "min_free_bytes": 10737418240, "require_mount": true, "archiver": {"dsn_file": "<0600 file>",
"failed_delta_min": 1, "failing_minutes": 10}}
Output: one JSON line (names, numbers, flags; never the DSN or a path). Exit 0 nothing found (or dry run with nothing found); 1 a
finding; 2 configuration refused. Standard library only, plus psycopg for the archiver read (imported late).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import stat
import sys
from datetime import UTC, datetime

SCHEMA = 'nexloop-backup-repo-probe/1'
NAME = re.compile(r'[a-z0-9][a-z0-9_.-]{0,63}')
LABEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}')
ARCHIVER_SQL = ('select archived_count, failed_count, last_archived_time, last_failed_time, stats_reset, now() '
                'from pg_stat_archiver')
GIB = 1024 ** 3


class Refused(ValueError):
    pass


def read_private(path, maximum=8192):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.geteuid():
            raise Refused('private file must be a regular 0600 file of the caller')
        return stream.read(maximum).decode('utf-8')


def _number(container, key, default, low, high, kind=int):
    value = container.get(key, default)
    if type(value) is bool or not isinstance(value, kind if kind is not float else (int, float)) or not low <= value <= high:
        raise Refused(f'configuration: {key} {low}..{high}')
    return value


def load_config(path):
    try:
        config = json.loads(read_private(path, 65536))
    except (OSError, ValueError):
        raise Refused('configuration unreadable') from None
    if type(config) is not dict or config.get('schema') != SCHEMA:
        raise Refused(f'configuration: schema {SCHEMA}')
    if type(config.get('host_label')) is not str or not LABEL.fullmatch(config['host_label']):
        raise Refused('configuration: host_label')
    if type(config.get('state_file')) is not str or not os.path.isabs(config['state_file']):
        raise Refused('configuration: state_file (absolute path)')
    volumes = config.get('volumes')
    if type(volumes) is not list or not volumes or len(volumes) > 20:
        raise Refused('configuration: volumes (1..20 items; not configured is not healthy)')
    names = set()
    for item in volumes:
        if (type(item) is not dict or set(item) != {'name', 'path'} or type(item['name']) is not str or not NAME.fullmatch(item['name'])
                or type(item['path']) is not str or not os.path.isabs(item['path']) or item['name'] in names):
            raise Refused('configuration: volumes item {name, path (absolute)}')
        names.add(item['name'])
    _number(config, 'min_free_ratio', 0.15, 0.01, 0.9, float)
    _number(config, 'min_free_bytes', 10 * GIB, 0, 1 << 50)
    if type(config.get('require_mount', True)) is not bool:
        raise Refused('configuration: require_mount')
    archiver = config.get('archiver')
    if type(archiver) is not dict or set(archiver) - {'dsn_file', 'failed_delta_min', 'failing_minutes'}:
        raise Refused('configuration: archiver {dsn_file, failed_delta_min, failing_minutes} (not configured is not healthy)')
    if type(archiver.get('dsn_file')) is not str or not os.path.isabs(archiver['dsn_file']):
        raise Refused('configuration: archiver.dsn_file (absolute path)')
    _number(archiver, 'failed_delta_min', 1, 1, 100000)
    _number(archiver, 'failing_minutes', 10, 1, 1440)
    return config


def check_volumes(config, statvfs=os.statvfs, ismount=os.path.ismount):
    """[{name, observed, free_bytes, size_bytes, free_ratio, low, mounted}] and findings [(kind, name, detail)]."""
    ratio, floor = config.get('min_free_ratio', 0.15), config.get('min_free_bytes', 10 * GIB)
    require_mount = config.get('require_mount', True)
    rows, findings = [], []
    for item in config['volumes']:
        try:
            mounted = bool(ismount(item['path']))
            info = statvfs(item['path'])
        except OSError as error:
            rows.append({'name': item['name'], 'observed': False})
            findings.append(('volume_unreadable', item['name'], f'error={type(error).__name__}'))
            continue
        size, free = info.f_blocks * info.f_frsize, info.f_bavail * info.f_frsize
        if size <= 0:
            rows.append({'name': item['name'], 'observed': False})
            findings.append(('volume_unreadable', item['name'], 'size=0'))
            continue
        free_ratio = free / size
        low = free_ratio < ratio or free < floor
        rows.append({'name': item['name'], 'observed': True, 'mounted': mounted, 'free_bytes': free, 'size_bytes': size,
                     'free_ratio': round(free_ratio, 4), 'low': low})
        if require_mount and not mounted:
            findings.append(('volume_not_mounted', item['name'], 'mount_point=false'))
        if low:
            findings.append(('volume_low', item['name'], f'free_bytes={free} size_bytes={size} free_ratio={free_ratio:.4f} '
                                                         f'min_free_ratio={ratio} min_free_bytes={floor}'))
    return rows, findings


def read_archiver(config, connect=None):
    if connect is None:
        import psycopg

        def connect():
            return psycopg.connect(read_private(config['archiver']['dsn_file']).strip(), autocommit=True, connect_timeout=10,
                                   options='-c default_transaction_read_only=on')
    with connect() as db:
        row = db.execute(ARCHIVER_SQL).fetchone()
    keys = ('archived_count', 'failed_count', 'last_archived_time', 'last_failed_time', 'stats_reset', 'now')
    return dict(zip(keys, row))


def _epoch(value):
    return value.timestamp() if isinstance(value, datetime) else None


def check_archiver(config, sample, previous):
    """(row, findings, state). previous is the last state {failed_count, stats_reset} or {}."""
    archiver = config['archiver']
    delta_min, failing_seconds = archiver.get('failed_delta_min', 1), archiver.get('failing_minutes', 10) * 60
    now = _epoch(sample['now'])
    archived, failed = _epoch(sample['last_archived_time']), _epoch(sample['last_failed_time'])
    count, reset = sample['failed_count'], _epoch(sample['stats_reset'])
    findings = []
    delta = None
    if (type(previous) is dict and type(previous.get('failed_count')) is int and previous.get('stats_reset') == reset
            and count >= previous['failed_count']):
        delta = count - previous['failed_count']
        if delta >= delta_min:
            findings.append(('wal_archive_failed_delta', 'archiver', f'failed_delta={delta} failed_delta_min={delta_min}'))
    failing = failed is not None and (archived is None or failed > archived)
    failing_for = None
    if failing:
        # From the last success; with nothing ever archived, from the stats reset (else from the first failure seen: unknown, so now).
        since = archived if archived is not None else reset
        failing_for = (now - since) if since is not None and now is not None else None
        if failing_for is None or failing_for > failing_seconds:
            findings.append(('wal_archive_failing', 'archiver', f'failing_seconds={None if failing_for is None else round(failing_for)} '
                                                                f'failing_minutes={failing_seconds // 60}'))
    row = {'observed': True, 'failed_count': count, 'failed_delta': delta, 'failing': failing,
           'failing_seconds': None if failing_for is None else round(failing_for),
           'last_archived_age_seconds': None if archived is None or now is None else round(now - archived)}
    return row, findings, {'failed_count': count, 'stats_reset': reset}


def load_state(path):
    try:
        with open(path, encoding='utf-8') as stream:
            value = json.load(stream)
        return value if type(value) is dict else {}
    except (OSError, ValueError):
        return {}


def save_state(path, value):
    try:
        tmp = path + '.tmp'
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream)
        os.replace(tmp, path)
    except OSError as error:
        return type(error).__name__
    return None


def local_alarm(err, message):
    """One journal line of priority err (sd-daemon prefix; StandardError=journal): names and numbers only."""
    print('<3>nexloop-backup-repo-probe ' + message, file=err, flush=True)


def main(argv=None, connect=None, statvfs=os.statvfs, ismount=os.path.ismount, out=sys.stdout, err=sys.stderr):
    p = argparse.ArgumentParser(description='Backup repository probe: volume free space and WAL archiver failures')
    p.add_argument('--config', required=True)
    p.add_argument('--dry-run', action='store_true')
    a = p.parse_args(argv)
    try:
        config = load_config(a.config)
    except Refused as error:
        print(json.dumps({'refused': str(error)}), file=out)
        local_alarm(err, f'not_configured error={str(error)[:120]}')
        return 2
    host = config['host_label']
    volumes, findings = check_volumes(config, statvfs, ismount)
    state = load_state(config['state_file'])
    try:
        sample = read_archiver(config, connect)
        archiver, more, archiver_state = check_archiver(config, sample, state.get('archiver'))
        findings += more
        state = {**state, 'archiver': archiver_state}
    except Exception as error:  # noqa: BLE001 - an unreadable archiver is a finding, named by type only (never the DSN)
        archiver = {'observed': False, 'error': type(error).__name__}
        findings.append(('archiver_unreadable', 'archiver', f'error={type(error).__name__}'))
    if not any(v['observed'] for v in volumes):
        findings.append(('blind', 'volumes', f'observed=0 expected={len(volumes)}'))
    if not a.dry_run:
        failed = save_state(config['state_file'], state)
        if failed:  # no baseline next round: the failed_count delta could never fire again
            findings.append(('state_unwritable', 'state', f'error={failed}'))
    for kind, name, detail in findings:
        local_alarm(err, f'{kind} host={host} item={name} {detail}')
    print(json.dumps({'host_label': host, 'volumes': volumes, 'archiver': archiver, 'findings': [f'{k}:{n}' for k, n, _ in findings],
                      'dry_run': a.dry_run}, sort_keys=True), file=out)
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main())
