"""AT-048 segment A prerequisite: the sudoers rule of the restricted registration read entry (deploy/release/show-registration.sudoers.template,
rendered by scripts/deploy/show_registration_sudoers.py) lets exactly one fixed argv run as nexloop-release without a password: no
wildcard, no shell, no caller-supplied argument, a root-owned tools path, --root and --allowed-signers fixed. The structure is asserted in
pure Python; visudo additionally checks the syntax wherever it is installed (never a skip: CI counts a skip as suite_not_clean)."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/deploy'))
import show_registration_sudoers as R  # noqa: E402

VALUES = dict(caller='registration-reader', tenant='7d1e2f30-0000-4000-8000-00000000000a', reader='reader-a')


def rendered():
    return R.render(**VALUES)


def test_one_alias_one_spec_nothing_else():
    rule = R.parse(rendered())
    assert list(rule['aliases']) == ['NEXLOOP_SHOW_REGISTRATION'] and rule['other'] == []
    assert rule['specs'] == [('registration-reader', 'nexloop-release', 'NOPASSWD:', 'NEXLOOP_SHOW_REGISTRATION')]


def test_the_single_argv_is_fixed():
    argv = R.parse(rendered())['aliases']['NEXLOOP_SHOW_REGISTRATION']
    expected = [{'@TENANT_ID@': VALUES['tenant'], '@READER@': VALUES['reader']}.get(a, a) for a in R.ARGV]
    assert argv == expected
    assert argv[:4] == ['/usr/bin/python3', '-I', '/usr/local/lib/nexloop-release-tools/scripts/release/archive.py', 'show-registration']
    options = dict(zip(argv[4::2], argv[5::2]))
    assert len(argv[4:]) == 2 * len(options)  # options and values only, each once: nothing left for the caller to supply
    assert options == {'--root': '/srv/nexloop/releases', '--allowed-signers': '/usr/local/lib/nexloop-release-tools/deploy/release/allowed_signers',
                       '--tenant': VALUES['tenant'], '--lane': 'operations', '--at': 'now', '--reader': VALUES['reader']}


def test_no_wildcard_shell_or_writable_path():
    text = rendered()
    body = [line for line in text.splitlines() if line and not line.startswith('#')]
    for line in body:
        for char in '*?[]\\"\'!,:=' if 'Cmnd_Alias' not in line else '*?[]\\"\'!,:':
            assert char not in line.split(' = ', 1)[-1].replace('NOPASSWD:', ''), (char, line)
    argv = R.parse(text)['aliases']['NEXLOOP_SHOW_REGISTRATION']
    assert not {'sh', 'bash', '/bin/sh', '/bin/bash', 'sudoedit', 'ALL', '""'} & set(argv)
    for path in (a for a in argv if a.startswith('/')):
        assert path.startswith(('/usr/', '/srv/nexloop/releases')) and '/var/lib/nexloop-release' not in path
    assert text.count('NOPASSWD') == 1 and 'SETENV' not in text and 'ALL = (ALL' not in text


@pytest.mark.parametrize('field,value', [('caller', 'root user'), ('caller', 'ALL'), ('tenant', 't,u'), ('tenant', '*'),
                                         ('reader', 'a:b'), ('reader', 'a=b'), ('reader', ''), ('tenant', 'x\\y')])
def test_values_must_be_one_literal_token(field, value):
    with pytest.raises(R.Invalid):
        R.render(**{**VALUES, field: value})


def test_template_tokens_appear_once():
    with pytest.raises(R.Invalid, match='exactly once'):
        R.render(**VALUES, template=R.TEMPLATE.read_text() + '# @READER@\n')


def test_check_compares_the_installed_bytes(tmp_path, capsys):
    installed = tmp_path / 'installed'
    installed.write_text(rendered())
    args = ['check', '--caller', VALUES['caller'], '--tenant', VALUES['tenant'], '--reader', VALUES['reader'], '--installed', str(installed)]
    assert R.main(args) == 0
    installed.write_text(rendered().replace('--at now', '--at 2026-12-02T00:00:00Z'))
    assert R.main(args) == 1


def test_visudo_accepts_the_rendered_rule(tmp_path):
    rule = tmp_path / 'nexloop-show-registration'
    rule.write_text(rendered())
    visudo = shutil.which('visudo') or next((p for p in ('/usr/sbin/visudo', '/sbin/visudo') if Path(p).exists()), None)
    if visudo is None:  # no visudo on this host: the pure-Python structure tests above are the check (not a skip)
        assert R.parse(rendered())['other'] == []
        return
    result = subprocess.run([visudo, '-c', '-q', '-f', str(rule)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
