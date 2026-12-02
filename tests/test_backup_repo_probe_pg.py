"""Backup repository probe against real PostgreSQL: pg_stat_archiver is read by a non-superuser login through a 0600 DSN file in a
read-only session, and an archiver that has never archived nor failed (the test cluster has archive_mode off) is not a finding."""
import io
import json
import os
from types import SimpleNamespace

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from test_backup_repo_probe import GIB, P, config


@pytest.mark.pg_empty
def test_archiver_read_as_non_superuser_through_dsn_file(pg, tmp_path):
    with psycopg.connect(pg, autocommit=True) as admin:
        admin.execute('create role probe_reader login nosuperuser')
    dsn = tmp_path / 'dsn'
    dsn.write_text(make_conninfo(pg, user='probe_reader'))
    os.chmod(dsn, 0o600)
    path = config(tmp_path)
    sample = P.read_archiver(P.load_config(path))
    assert sample['failed_count'] == 0 and sample['last_failed_time'] is None and sample['now'] is not None
    out, err = io.StringIO(), io.StringIO()
    code = P.main(['--config', path], statvfs=lambda _p: SimpleNamespace(f_blocks=99 * GIB // 4096, f_bavail=50 * GIB // 4096, f_frsize=4096),
                  ismount=lambda _p: True, out=out, err=err)
    summary = json.loads(out.getvalue())
    assert code == 0 and summary['archiver'] == {'observed': True, 'failed_count': 0, 'failed_delta': None, 'failing': False,
                                                 'failing_seconds': None, 'last_archived_age_seconds': None} and err.getvalue() == ''
    with psycopg.connect(make_conninfo(pg, user='probe_reader'), options='-c default_transaction_read_only=on') as db:
        assert db.execute('show default_transaction_read_only').fetchone()[0] == 'on'
