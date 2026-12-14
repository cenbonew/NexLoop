"""NX-035 deploy step 5.1 and M8: the host-side unit examples in deploy/stage/systemd.

Static checks (systemd-analyze verify also runs when the tool exists; neither the development machine nor the CI user has it):
INI structure, every backup service a oneshot under its backup identity behind RequiresMountsFor on the encrypted volumes, a
private EnvironmentFile and no secret value inline, schedules equal to backup.v1.json, the pgBackRest TLS server for DATA_HOST
only, and no host name, address or tenant written into any example."""
import configparser
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/deploy'))
import file_backup_install as installer  # noqa: E402

UNITS = ROOT / 'deploy/stage/systemd'
PLAN = json.loads((ROOT / 'deploy/configuration/backup.v1.json').read_text())
BACKUP = {'nexloop-pg-full': 'data', 'nexloop-pg-diff': 'data', 'nexloop-journal': 'data', 'nexloop-journal-restic@': 'data',
          'nexloop-restic-maint': 'data', 'nexloop-file-backup': 'app', 'nexloop-file-backup-maint': 'app'}
ENCRYPTED = ('/srv/nexloop/secrets', '/srv/nexloop-backup/')


def unit(name, text=None):
    parser = configparser.ConfigParser(strict=False, interpolation=None, delimiters=('=',))
    parser.optionxform = str
    if text is None:
        text = (UNITS / name).read_text()
    # systemd allows repeated keys (several ExecStart=); keep them all.
    sections, current = {}, None
    for line in text.splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        if line.startswith('['):
            current = sections.setdefault(line.strip('[]'), {})
            continue
        key, _, value = line.partition('=')
        current.setdefault(key, []).append(value)
    parser.read_string(text)  # also a plain INI parse must succeed
    return sections


def test_every_backup_service_is_a_private_oneshot_behind_the_encrypted_volumes():
    for name, host in BACKUP.items():
        s = unit(f'{name}.service.example')
        service = s['Service']
        assert service['Type'] == ['oneshot'], name
        assert service['User'] == [{'data': 'nexloop-backup', 'app': 'nexloop-file-backup'}[host]], name
        mounts = s['Unit']['RequiresMountsFor'][0].split()
        assert mounts and all(m.startswith(ENCRYPTED) for m in mounts), name
        assert service['EnvironmentFile'][0].startswith('/etc/nexloop/') and service['EnvironmentFile'][0].endswith('.env'), name
        assert service['UMask'] == ['0077'] and service['NoNewPrivileges'] == ['true'] and service['ProtectSystem'] == ['strict'], name
        for command in service['ExecStart']:
            # @PYTHON@: the file backup's interpreter, filled by scripts/deploy/file_backup_install.py (the host-health venv's).
            # /usr/bin/python3 -I -B /opt/nexloop/restic-maint/...: restic-maint's future-snapshot guard before each forget (L6 F1).
            assert command.split()[0].startswith(('/opt/nexloop/backup-venv/bin/', '/usr/local/bin/restic', '/bin/sh', '@PYTHON@')) or \
                command.startswith('/usr/bin/python3 -I -B /opt/nexloop/restic-maint/restic_future_guard.py '), (name, command)
            # Only paths reach a command: no password, key or DSN value, no repository location on the command line.
            literal = re.sub(r'\$\{[A-Z0-9_]+\}', '', command)  # variable references hold paths from the private env file
            assert not re.search(r'password(?!-file)|sk-|postgres(ql)?://|s3:|sftp:|aws_', literal, re.I), (name, command)
            assert all(re.fullmatch(r'\$\{[A-Z0-9_]+\}(/[a-z_.-]+)?', a) for a in re.findall(r'--(?:password-file|repository-file|recorder-dsn-file) (\S+)', command)), command
    text = ''.join(p.read_text() for p in UNITS.glob('*.example'))
    addresses = set(re.findall(r'\b\d{1,3}(?:\.\d{1,3}){3}\b', text))
    assert addresses <= {'127.0.0.1'} and '.invalid' not in text  # loopback only (the runtime worker's local Host)


def test_schedules_match_the_backup_plan():
    calendar = lambda name: unit(f'{name}.timer.example')['Timer']['OnCalendar'][0]
    assert PLAN['pg']['full_every_hours'] == 168 and calendar('nexloop-pg-full').startswith('Sun ')
    assert PLAN['pg']['differential_every_hours'] == 24 and calendar('nexloop-pg-diff').startswith('Mon..Sat ')
    assert PLAN['journal']['export_every_seconds'] == 60 and calendar('nexloop-journal') == '*-*-* *:*:00'
    assert PLAN['files']['snapshot_every_minutes'] == 15 and calendar('nexloop-file-backup').startswith('*-*-* *:0/15:')
    assert calendar('nexloop-journal-restic@repo1').startswith('*-*-* *:0/5:') and calendar('nexloop-journal-restic@repo2').startswith('*-*-* *:0/15:')
    # repo2's file maintenance (APP_HOST) daily between two file backup rounds (:00/:15/:30/:45 plus up to 60 s): 04:07 plus at most 120 s.
    maint = unit('nexloop-file-backup-maint.timer.example')['Timer']
    start = int(maint['OnCalendar'][0].split(':')[1]) % 15 * 60  # seconds after a file backup round's slot
    assert maint['OnCalendar'] == ['*-*-* 04:07:00'] and 60 < start and start + int(maint['RandomizedDelaySec'][0]) < 15 * 60
    for name in ('nexloop-pg-full', 'nexloop-pg-diff', 'nexloop-journal', 'nexloop-journal-restic@repo1', 'nexloop-journal-restic@repo2',
                 'nexloop-restic-maint', 'nexloop-file-backup', 'nexloop-file-backup-maint'):
        t = unit(f'{name}.timer.example')
        assert t['Timer']['Persistent'] == ['true'] and t['Install']['WantedBy'] == ['timers.target'], name
    # PG backups go to both repositories; repo2 (offsite) after repo1.
    for name, kind in (('nexloop-pg-full', 'pg_full'), ('nexloop-pg-diff', 'pg_diff')):
        commands = unit(f'{name}.service.example')['Service']['ExecStart']
        assert [re.search(r'--repo (repo\d)', c).group(1) for c in commands] == ['repo1', 'repo2']
        assert all(f'--kind {kind}' in c and '--expected-version ${PGBACKREST_VERSION}' in c for c in commands)
    maint = ' '.join(unit('nexloop-restic-maint.service.example')['Service']['ExecStart'])
    # Grouped by tag (host,tags): the journal and each file snapshot kind keep D4's window; host,paths (restic's default) would keep
    # every file snapshot forever, each from its own staging directory.
    # --retry-lock (L6 S2): the exclusive prune lock waits for a backup's shared lock instead of failing the daily run.
    assert maint.count('forget --retry-lock 10m --group-by host,tags --keep-within 14d --keep-monthly 1 --prune') == 2 and maint.count('check --read-data-subset $$(expr $$(date +%%V) %% 10 + 1)/10') == 2 and '1/10' not in maint  # ISO week rotation
    assert maint.count(' forget ') == 2
    assert '$$(date +%%u)' in maint  # systemd escapes: the shell sees $(date +%u)


def test_the_file_backup_unit_is_the_installers_and_sandboxed_as_d3():
    """Owner 2026-10-26 (D1-D6): enabled now through scripts/deploy/file_backup_install.py (no longer the M12 "not enabled" of the
    deploy days); D3: one capability, read only, and of /srv/nexloop only the four data roots and its own secrets/backup."""
    text = (UNITS / 'nexloop-file-backup.service.example').read_text()
    assert 'NOT ENABLED' not in text and 'file_backup_install' in text
    service = unit('nexloop-file-backup.service.example')['Service']
    commands = service['ExecStart']
    assert [re.search(r'--kind (\w+)', c).group(1) + '/' + re.search(r'--repo (repo\d)', c).group(1) for c in commands] == [
        'artifact/repo1', 'artifact/repo2', 'runtime/repo1', 'runtime/repo2']  # the installer reads the results in this order
    assert [re.search(r'--additional-source-root (\S+)', c).group(1) for c in commands] == [
        '/srv/nexloop/data/artifacts-synthetic', '/srv/nexloop/data/artifacts-synthetic',
        '/srv/nexloop/data/runtime-synthetic', '/srv/nexloop/data/runtime-synthetic']
    rendered = installer.render_service(text, {'python': '/usr/bin/python3'}, '/usr/bin/restic')
    assert all(('--environment-file' in c) == ('repo2' in c) for c in unit('nexloop-file-backup.service.example', rendered)['Service']['ExecStart'])
    nas = installer.render_service(text, {'python': '/usr/bin/python3', 'repo2_nas': {'expected_repo_id': '1' * 64}}, '/usr/bin/restic')
    runs = unit('nexloop-file-backup.service.example', nas)['Service']['ExecStart']
    assert all(c.endswith(' $FILE_BACKUP_REPO2_OPTIONS') == ('--repo repo2' in c) for c in runs)
    # repo1's options (the installer's env file: --cacert <stage CA bundle> once repo1 is DATA_HOST's rest-server), on repo1 lines only.
    assert all(c.endswith(' $FILE_BACKUP_REPO1_OPTIONS') == ('repo1' in c) for c in commands)
    assert all(c.startswith('@PYTHON@ -I -B /opt/nexloop/file-backup/current/scripts/deploy/file_backup_run.py ') and c.count('--restic @RESTIC@') == 1
               for c in commands)
    assert service['AmbientCapabilities'] == service['CapabilityBoundingSet'] == ['CAP_DAC_READ_SEARCH']
    assert service['TemporaryFileSystem'] == ['/srv/nexloop:ro'] and 'ReadOnlyPaths' not in service
    assert service['BindReadOnlyPaths'][0].split() == ['/srv/nexloop/data/artifacts', '/srv/nexloop/data/artifacts-synthetic', '/srv/nexloop/data/runtime', '/srv/nexloop/data/runtime-synthetic', '/srv/nexloop/secrets/backup']
    assert service['ReadWritePaths'] == ['/var/lib/nexloop-file-backup/staging /var/lib/nexloop-file-backup/cache'] and service['MemoryDenyWriteExecute'] == ['@MDWE@']
    hidden = service['InaccessiblePaths'][0].split()
    # /etc/nexloop must exist (no "-"): the host-health DSN and every other private configuration of this host are under it.
    assert '/etc/nexloop' in hidden and {'-/etc/shadow', '-/srv/nexloop-backup', '-/var/lib/docker', '-/etc/ssh/ssh_host_ed25519_key'} <= set(hidden)
    assert service['ProtectHome'] == ['true'] and service['ProtectProc'] == ['invisible'] and service['RestrictSUIDSGID'] == ['true']
    # L6 F1: with CAP_DAC_READ_SEARCH, open_by_handle_at would open any inode past the hidden mounts; both handle calls are filtered.
    assert service['SystemCallFilter'] == ['~open_by_handle_at name_to_handle_at'] and service['SystemCallErrorNumber'] == ['EPERM']
    assert service['SystemCallArchitectures'] == ['native']


def test_the_pgbackrest_tls_server_serves_repo1_to_the_data_host_client_only():
    s = unit('nexloop-pgbackrest-server.service.example')
    assert s['Service']['User'] == ['nexloop-pgbackrest'] and s['Service']['ExecStart'] == ['/usr/bin/pgbackrest --config=/etc/pgbackrest/pgbackrest-server.conf server']
    # repo1 is the owner's mount point of the encrypted volume (<PG_BACKUP_REPO>, the same value in the unit and the conf).
    assert s['Unit']['RequiresMountsFor'][0].split() == ['/srv/nexloop/secrets', '<PG_BACKUP_REPO>'] and s['Service']['ReadWritePaths'] == ['<PG_BACKUP_REPO>']
    conf = (UNITS / 'pgbackrest-server.conf.example').read_text()
    assert 'repo1-path=<PG_BACKUP_REPO>' in conf
    # The certificate files are the APP_HOST host files stage_secrets generates (pgbackrest-server/).
    files = dict(re.findall(r'^tls-server-(cert|key|ca)-file=(.*)$', conf, re.M))
    assert files == {k: f'/srv/nexloop/secrets/pgbackrest-server/{n}' for k, n in (('cert', 'server.crt'), ('key', 'server.key'), ('ca', 'ca.crt'))}
    assert 'tls-server-port=<PGBACKREST_TLS_PORT>' in conf and 'tls-server-address=<APP_HOST_ADDR>' in conf
    assert re.findall(r'^tls-server-auth=(.*)$', conf, re.M) == ['pgbackrest-data-client=nexloop']
    assert 'cipher-pass' not in conf


@pytest.mark.skipif(shutil.which('systemd-analyze') is None, reason='systemd-analyze is not installed here; the static checks above apply')
def test_systemd_analyze_verify_accepts_the_units(tmp_path):
    for path in UNITS.glob('*.example'):
        if path.name.endswith(('.service.example', '.timer.example', '.socket.example')):
            # Installer tokens (@PYTHON@, @RESTIC@, @MDWE@, ...) take plausible values, as the installers fill them.
            text = path.read_text()
            if path.name in {installer.SERVICE + '.example', installer.MAINT_SERVICE + '.example'}:
                text = installer.render_service(text, {'python': '/usr/bin/true'}, '/usr/bin/true')
            text = re.sub(r'@MDWE@', 'true', text)
            (tmp_path / path.name.removesuffix('.example')).write_text(re.sub(r'@[A-Z_]+@', '/usr/bin/true', text))
    run = subprocess.run(['systemd-analyze', 'verify', '--man=no', *sorted(str(p) for p in tmp_path.glob('nexloop-*'))],
                         capture_output=True, text=True, timeout=60)
    errors = [l for l in run.stderr.splitlines() if 'Unknown' in l or 'Invalid' in l or 'Failed to parse' in l]
    assert not errors, errors


def test_oidc_timer_separates_analysis_from_privileged_reads():
    drift = unit('nexloop-oidc-drift.service.example')
    analysis = drift['Service']
    reader = unit('nexloop-oidc-reader@.service.example')['Service']
    listener = unit('nexloop-oidc-reader.socket.example')['Socket']
    account = ['nexloop-oidc-drift']
    assert analysis['User'] == analysis['Group'] == account
    assert analysis['CapabilityBoundingSet'] == analysis['AmbientCapabilities'] == ['']
    assert analysis['LoadCredential'] == ['stage.env:/srv/nexloop/config/stage.env']
    assert drift['Unit']['Requires'] == ['nexloop-oidc-reader.socket']
    assert listener['SocketGroup'] == account and listener['SocketUser'] == ['root']
    assert listener['SocketMode'] == ['0660'] and listener['Accept'] == ['yes']
    assert listener['ListenStream'] == ['/run/nexloop-oidc-reader.sock']
    assert reader['User'] == reader['Group'] == ['root']
    assert reader['CapabilityBoundingSet'] == ['CAP_NET_ADMIN'] and 'AmbientCapabilities' not in reader
    assert reader['StandardInput'] == ['socket'] and reader['StandardOutput'] == ['inherit']
    assert reader['RuntimeDirectory'] == ['nexloop-oidc-reader-%i']
    assert reader['RuntimeDirectoryMode'] == ['0700']
    assert reader['Environment'] == ['PATH=/usr/sbin:/usr/bin DOCKER_HOST=unix:///run/docker.sock '
                                     'DOCKER_CONFIG=/run/' + reader['RuntimeDirectory'][0]]
    base = '/usr/bin/python3 -ISB /opt/nexloop/oidc-drift/'
    assert reader['ExecStart'] == [base + 'deploy/stage/oidc_drift_reader.py']
    assert analysis['ExecStart'] == [base + 'scripts/deploy/oidc_drift_check.py --env %d/stage.env --reader-socket '
                                     + listener['ListenStream'][0]]
    for service in (analysis, reader):
        assert 'docker' not in ' '.join(service.get('SupplementaryGroups', [])).split()
        assert service['NoNewPrivileges'] == service['PrivateTmp'] == service['ProtectHome'] == ['true']
        assert service['ProtectSystem'] == ['strict'] and service['UMask'] == ['0077']
        assert {key for key in service if key.startswith('Exec')} == {'ExecStart'}
        assert all('/srv/nexloop/release' not in command for command in service['ExecStart'])
