from pathlib import Path

import pytest
from host_checks.backup_port_check import check_backup_port

from nexloop_eios import stage_render


def test_render_backup_port(tmp_path):
    stage = Path(__file__).resolve().parents[1] / 'deploy/stage'
    env = tmp_path / 'stage.env'
    env.write_text((stage / 'stage.env.example').read_text().replace('PGBACKREST_TLS_PORT=58432', 'PGBACKREST_TLS_PORT=58001'))
    env.chmod(0o600)
    template = stage / 'sysctl/90-nexloop-reserved-ports.conf.template'
    out = tmp_path / 'sysctl.conf'
    assert stage_render.main(['--env', str(env), '--template', str(template), '--out', str(out)]) == 0
    assert out.read_text().splitlines()[-1] == 'net.ipv4.ip_local_reserved_ports = 58001'


@pytest.mark.parametrize(('port', 'reserved'), [(58432, '58000,58432'), (58432, '58430-58432,58500'), (61000, '')])
def test_allowed(port, reserved, tmp_path):
    (tmp_path / 'ip_local_port_range').write_text('32768\t60999\n')
    (tmp_path / 'ip_local_reserved_ports').write_text(reserved + '\n')
    check_backup_port(port, tmp_path)


def test_missing_reservation(tmp_path):
    (tmp_path / 'ip_local_port_range').write_text('32768 60999')
    (tmp_path / 'ip_local_reserved_ports').write_text('58431,58433-58435')
    with pytest.raises(AssertionError, match='unreserved'):
        check_backup_port(58432, tmp_path)


@pytest.mark.parametrize('missing', ['ip_local_port_range', 'ip_local_reserved_ports'])
def test_unreadable(tmp_path, missing):
    for name, value in [('ip_local_port_range', '32768 60999'), ('ip_local_reserved_ports', '')]:
        if name != missing:
            (tmp_path / name).write_text(value)
    with pytest.raises(FileNotFoundError):
        check_backup_port(61000, tmp_path)
