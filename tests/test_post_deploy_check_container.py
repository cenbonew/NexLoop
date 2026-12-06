"""post_deploy_check.py follow-ups after the 3461b1b3 APP switch: a host python without psycopg is an input error naming the
container mode (never an ImportError), checks 6-7 can run in a one-off backend container, and --resolve-address pins
APP_HOST_NAME for curl without printing the address."""
import ipaddress
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/deploy'))
sys.path.insert(0, str(ROOT / 'tests'))
import post_deploy_check as P  # noqa: E402
from test_post_deploy_check import HOST, capture, run  # noqa: E402

ADDRESS = str(ipaddress.ip_address('192.0.2.0') + 7)  # documentation range, built at runtime
ENV = f'APP_HOST_NAME={HOST}\nGATEWAY_HTTPS_PORT=8443\nGATEWAY_REDIRECT_PORT=8080\nNEXLOOP_ROOT=/srv/nexloop\nAGENT_HOST_UID=10020\n'


def _cli(tmp_path, extra_capture=None):
    env = tmp_path / 'stage.env'; env.write_text(ENV)
    dirs = P.data_dirs.bind_dirs(P.COMPOSE, {'NEXLOOP_ROOT': '/srv/nexloop', 'AGENT_HOST_UID': '10020'})
    prepared = {d['path']: {'kind': 'directory', 'uid': d['uid'], 'mode': d.get('mode', 0o700), 'gid': d.get('gid', d['uid'])} for d in dirs}
    cap = tmp_path / 'capture.json'; cap.write_text(json.dumps({**capture(), 'stat': prepared, **(extra_capture or {})}))
    dsn = tmp_path / 'ro.dsn'; dsn.write_text('postgresql://ro@db.invalid/nexloop?sslmode=verify-full\n'); dsn.chmod(0o600)
    return ['--stage-env', str(env), '--capture', str(cap), '--route', '/api/v1/workbench/data-health'], dsn


def test_without_psycopg_the_database_checks_are_an_input_error_naming_the_container_mode(tmp_path, capsys, monkeypatch):
    base, dsn = _cli(tmp_path)
    monkeypatch.setattr(P, 'psycopg_available', lambda: False)
    assert P.main([*base, '--database-url-file', str(dsn), '--expected-revision', '0455']) == 2
    out = json.loads(capsys.readouterr().out)
    assert out['error'] == 'InputError' and '--database-container-image' in out['detail'] and 'db.invalid' not in json.dumps(out)
    assert P.main(['--database-only', '--database-url-file', str(dsn), '--expected-revision', '0455']) == 2
    assert json.loads(capsys.readouterr().out)['error'] == 'InputError'


def test_the_two_checks_report_a_missing_psycopg_instead_of_raising(monkeypatch):
    monkeypatch.setitem(sys.modules, 'psycopg', None)  # import psycopg -> ImportError
    assert P.check_database('postgresql://x', '0455') == {'pass': False, 'reason': 'psycopg_unavailable', 'expected_revision': '0455'}
    assert P.check_clock_skew('postgresql://x') == {'pass': False, 'reason': 'psycopg_unavailable'}


def test_the_container_argv_is_the_doctor_shape_and_carries_no_dsn(tmp_path):
    dsn = tmp_path / 'ro.dsn'; dsn.write_text('postgresql://ro@db.invalid/nexloop\n')
    argv = P.container_argv('backend@sha256:' + '0' * 64, 'container:nexloop-app-app-net-1', str(dsn), '0455', (0.5, 2.0))
    assert argv[:3] == ['docker', 'run', '--rm'] and '--read-only' in argv and argv[argv.index('--cap-drop') + 1] == 'ALL'
    assert argv[argv.index('--security-opt') + 1] == 'no-new-privileges' and argv[argv.index('--network') + 1] == 'container:nexloop-app-app-net-1'
    mounts = [argv[i + 1] for i, a in enumerate(argv) if a == '-v']
    assert len(mounts) == 3 and all(m.endswith(':ro') for m in mounts)
    assert '--database-only' in argv and argv[argv.index('--expected-revision') + 1] == '0455' and 'db.invalid' not in ' '.join(argv)


def test_the_container_results_become_the_database_and_clock_skew_checks(tmp_path, capsys):
    good = {'checks': {'database': {'pass': True, 'revision': '0455'}, 'clock_skew': {'pass': True, 'skew_seconds': 0.01}}}
    out = run({**capture(), 'database_container': good}, database_container=['docker', 'run'])
    assert out['pass'] is True and out['checks']['database'] == {'pass': True, 'revision': '0455', 'mode': 'container'}
    assert out['checks']['clock_skew']['mode'] == 'container'
    # No output (the container failed) or an unexpected one fails both checks, by class only.
    out = run(capture(), database_container=['docker', 'run'])
    assert out['failed'] == ['clock_skew', 'database'] and out['checks']['database']['reason'] == 'container_failed'
    out = run({**capture(), 'database_container': {'checks': {'database': {'pass': True}}}}, database_container=['docker', 'run'])
    assert out['checks']['clock_skew'] == {'pass': False, 'reason': 'container_output_unexpected', 'mode': 'container'}
    # The CLI: image and network go together, the network is container:<name>, and the mode needs the DSN file.
    base, dsn = _cli(tmp_path, {'database_container': good})
    image = ['--database-container-image', 'backend:x']
    assert P.main([*base, '--database-url-file', str(dsn), *image, '--database-container-network', 'container:app-net']) == 0
    assert json.loads(capsys.readouterr().out)['checks']['database']['mode'] == 'container'
    for bad in ([*image, '--database-url-file', str(dsn)], [*image, '--database-container-network', 'container:app-net'],
                [*image, '--database-url-file', str(dsn), '--database-container-network', 'host']):
        assert P.main([*base, *bad]) == 2
        assert json.loads(capsys.readouterr().out)['error'] == 'InputError'


def test_resolve_address_pins_the_name_for_curl_and_is_never_printed(tmp_path, capsys, monkeypatch):
    seen = []

    class Done:
        stdout = '200'
    monkeypatch.setattr(P.subprocess, 'run', lambda command, **kw: seen.append(command) or Done())
    assert P.Live(None, [f'{HOST}:8443:{ADDRESS}']).status(f'https://{HOST}:8443/') == 200
    assert seen[0][seen[0].index('--resolve') + 1] == f'{HOST}:8443:{ADDRESS}' and seen[0][-1] == f'https://{HOST}:8443/'
    built = []
    monkeypatch.setattr(P, 'Capture', lambda value, _c=P.Capture: built.append(value) or _c(value))
    real_live = P.Live
    monkeypatch.setattr(P, 'Live', lambda cacert, resolve: built.append(resolve) or real_live(cacert, resolve))
    base, _ = _cli(tmp_path)
    assert P.main([*base, '--resolve-address', ADDRESS]) == 0
    assert ADDRESS not in capsys.readouterr().out
    base_live = [a for a in base if a not in ('--capture',) and not a.endswith('capture.json')]
    assert P.main([*base_live, '--resolve-address', 'not-an-address']) == 2
    assert json.loads(capsys.readouterr().out)['detail'] == '--resolve-address is an IP address'


def test_a_dsn_path_with_a_colon_is_refused_in_the_container_mode(tmp_path, capsys):
    base, _ = _cli(tmp_path)
    colon = tmp_path / 'a:b.dsn'; colon.write_text('postgresql://ro@db.invalid/nexloop\n'); colon.chmod(0o600)
    assert P.main([*base, '--database-url-file', str(colon), '--database-container-image', 'backend:x',
                   '--database-container-network', 'container:app-net']) == 2
    assert 'must not contain' in json.loads(capsys.readouterr().out)['detail']


def test_fresh_host_interpreter_without_psycopg(tmp_path):
    import subprocess
    good = {'checks': {'database': {'pass': True}, 'clock_skew': {'pass': True}}}
    base, dsn = _cli(tmp_path, {'database_container': good})
    env = {**os.environ, 'PYTHONPATH': os.pathsep.join(str(ROOT / path) for path in ('packages/eios-core/src', 'scripts/deploy'))}
    script = """
import sys
class Block:
    def find_spec(self, name, *args):
        if name == 'psycopg':
            raise ModuleNotFoundError(name, name=name)
sys.meta_path.insert(0, Block())
import post_deploy_check
sys.exit(post_deploy_check.main(sys.argv[1:]))
"""
    for extra in ([], ['--database-url-file', str(dsn), '--database-container-image', 'backend:x',
                       '--database-container-network', 'container:app-net']):
        result = subprocess.run([sys.executable, '-c', script, *base, *extra],
                                capture_output=True, text=True, env=env)
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)['pass']
    result = subprocess.run([sys.executable, '-c', script, '--database-only',
                             '--database-url-file', str(dsn), '--expected-revision', '0459'], capture_output=True, text=True, env=env)
    assert result.returncode == 2
    assert 'psycopg unavailable' in json.loads(result.stdout)['detail']


def test_git_sha_is_rejected_before_reading_inputs(capsys):
    import pytest
    for flags in ([], ['--database-only']):
        with pytest.raises(SystemExit) as refused:
            P.main([*flags, '--expected-revision', 'aB' * 20])
        assert refused.value.code == 2
        message = capsys.readouterr().err
        assert 'migration revision' in message and '40-hex Git SHA' in message
