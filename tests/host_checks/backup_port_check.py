"""Read-only APP_HOST check, collected only when explicitly requested."""

import os
import re
from pathlib import Path


def check_backup_port(port, kernel_dir):
    ephemeral = (kernel_dir / 'ip_local_port_range').read_text().split()
    reserved = (kernel_dir / 'ip_local_reserved_ports').read_text().strip()
    low, high = map(int, ephemeral)
    assert 1 <= low <= high <= 65535, 'invalid ip_local_port_range'
    assert 1 <= port <= 65535, 'invalid PGBACKREST_TLS_PORT'
    covered = False
    for entry in reserved.split(',') if reserved else ():
        match = re.fullmatch(r'([0-9]+)(?:-([0-9]+))?', entry)
        assert match, 'invalid ip_local_reserved_ports entry'
        first = int(match[1])
        last = int(match[2] or match[1])
        assert 1 <= first <= last <= 65535, 'invalid reserved port interval'
        covered |= first <= port <= last
    assert not low <= port <= high or covered, 'ephemeral backup port is unreserved'


def test_backup_port_reservation():
    check_backup_port(int(os.environ['PGBACKREST_TLS_PORT']), Path('/proc/sys/net/ipv4'))
