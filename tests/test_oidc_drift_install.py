"""Run the documented Bash decisions without querying a host or installing anything."""
import re
import subprocess
from pathlib import Path

import pytest

DOC = Path(__file__).resolve().parents[1] / 'deploy/stage/oidc-drift-install.md'
BLOCKS = re.findall(r'```bash\n(.*?)```', DOC.read_text(), re.S)
DENIED = 'User release is not allowed to run sudo on example.invalid.'
HEADER = 'User release may run the following commands on example.invalid:\n'
FIXED = '    (root) NOPASSWD: /usr/bin/python3 '


def test_install_shell():
    subprocess.run(['bash', '-n'], input='\n'.join(BLOCKS), text=True, check=True)
    assert 'check_release\n' in BLOCKS[0]
    assert 'mkdir ' not in BLOCKS[0] and 'install -' not in BLOCKS[0]


@pytest.mark.parametrize(('groups', 'case', 'allowed'), [
    ('release dockerless', 'none', True),
    ('release docker operators', 'none', False),
    ('docker', 'fixed', False),
    ('release', 'fixed', True),
    ('release', 'multiple', True),
    ('release', 'missing', False),
    ('release', 'all', False),
    ('release', 'wildcard', False),
    ('release', 'unexpected', False),
    ('release', 'writable', False),
    ('release', 'error', False),
])
def test_release_preflight(tmp_path, groups, case, allowed):
    script = tmp_path / 'gate.py'
    script.touch()
    manifest = tmp_path / 'loads' / script.relative_to('/')
    manifest.parent.mkdir(parents=True)
    manifest.write_text('/opt/modules\n/opt/modules/helper.py\n')
    listing = {
        'none': DENIED,
        'all': HEADER + '    (ALL : ALL) ALL',
        'wildcard': HEADER + FIXED + '/opt/*.py',
        'error': 'sudo: policy unavailable',
    }.get(case, HEADER + FIXED + str(script))
    if case in ('multiple', 'missing'):
        second = tmp_path / 'promote.py'
        second.touch()
        listing += '\n' + FIXED + str(second)
        if case == 'multiple':
            manifest.with_name(second.name).write_text('/opt/promote/config\n')
    (tmp_path / 'expected').write_text(('' if case == 'unexpected' else listing) + '\n')
    shell = BLOCKS[0].split('test "$EUID"')[0] + """
id() { [[ $* = "-Gn release" ]] || return 2; echo "$fixture_groups"; }
sudo() { [[ $* = "-n -l -U release" ]] || return 2; echo "$fixture_listing"; return "$fixture_rc"; }
check_path() { echo "checked $1"; [[ $1 != "$blocked" ]]; }
check_release
"""
    run = subprocess.run(['bash'], input=shell, text=True, capture_output=True, env={
        'RELEASE_USER': 'release', 'VERIFIED': str(tmp_path), 'POLICY': str(tmp_path),
        'fixture_groups': groups, 'fixture_listing': listing, 'fixture_rc': '1' if case in ('none', 'error') else '0',
        'blocked': '/opt/modules/helper.py' if case == 'writable' else '',
    })
    assert listing in run.stdout
    assert (run.returncode == 0) == allowed, run.stderr
    if not allowed:
        assert 'H3 does not hold' in run.stderr
    if case == 'multiple':
        assert 'checked /opt/promote/config' in run.stdout.splitlines()
    if case == 'fixed' and allowed:
        assert 'checked /usr/bin/python3' in run.stdout
        for path in (script, tmp_path, manifest, '/opt/modules', '/opt/modules/helper.py'):
            assert f'checked {path}' in run.stdout.splitlines()
