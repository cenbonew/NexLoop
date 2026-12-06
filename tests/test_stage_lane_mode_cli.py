"""Stage lane-mode write DSN routing."""
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from nexloop_eios import trusted_configuration

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/deploy'))
import stage_secrets as S


def test_bootstrap_write_uses_window_login(tmp_path, monkeypatch):
    env = tmp_path / 'env'
    env.write_text('')
    env.chmod(0o600)
    window, connect = MagicMock(), MagicMock()
    window.return_value.__enter__.return_value = 'window-dsn'
    db = connect.return_value.__enter__.return_value
    db.execute.return_value.fetchone.return_value = ({'mode': 'check'},)
    monkeypatch.setattr(S, 'configurator_window', window)
    monkeypatch.setattr(trusted_configuration, 'configurator_connection', connect)
    assert S.main(['lane-mode', '--bootstrap-dsn-file', 'bootstrap', '--tenant', 't', '--stage-env', str(env)]) == 0
    window.assert_called_once_with('bootstrap')
    connect.assert_called_once_with('window-dsn')
    db.execute.assert_called_once_with('select control.nexloop_lane_queue_mode_set(%s,%s,%s)', ('t', 'real', 'check'))
    window.return_value.__exit__.assert_called_once()


@pytest.mark.parametrize('options', [[], ['--configurator-dsn-file', 'configurator', '--bootstrap-dsn-file', 'bootstrap']])
def test_lane_mode_requires_exactly_one_dsn(options):
    with pytest.raises(SystemExit) as refused:
        S.main(['lane-mode', '--stage-env', 'env', '--tenant', 't', *options])
    assert refused.value.code == 2
