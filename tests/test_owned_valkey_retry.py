"""Offline coverage for the owned Valkey fixture's Docker command handling."""

from subprocess import CompletedProcess
from unittest.mock import Mock

import pytest

import test_infrastructure_faults as faults


def collision(port):
    return CompletedProcess([], 125, '', f'failed to bind host port for 127.0.0.1:{port}:192.0.2.1:6379/tcp: address already in use')


def test_run_removes_verified_container_before_retry(monkeypatch):
    calls = []

    def run(argv, **kwargs):
        calls.append(argv[1:])
        if len(calls) == 1:
            return collision(50001)
        stdout = {
            'inspect': '[{"Name":"/owned","Id":"first","Config":{"Labels":{"nexloop.fault-owner":"owner"}}}]',
            'rm': 'first',
            'run': 'second',
        }[argv[1]]
        return CompletedProcess(argv, 0, stdout, '')

    monkeypatch.setattr(faults.subprocess, 'run', run)
    assert faults.launch_owned_valkey('run', cleanup=lambda: faults.remove_owned_valkey('owned', 'owner')) == 'second'
    assert calls == [['run'], ['inspect', 'owned'], ['rm', '--force', 'first'], ['run']]


def test_start_other_failure_is_immediate(monkeypatch):
    error = 'x' * 2048 + ' listen tcp 127.0.0.1:50001: bind: permission denied'
    runner = Mock(return_value=CompletedProcess([], 1, '', error))
    monkeypatch.setattr(faults.subprocess, 'run', runner)
    with pytest.raises(faults.DockerError) as caught:
        faults.launch_owned_valkey('start', 'owned')
    assert str(caught.value) == f'docker start exited 1: {error[-1024:]}'
    runner.assert_called_once()


def test_start_exhausted_names_each_refused_port(monkeypatch):
    runner = Mock(side_effect=[collision(port) for port in (50001, 50002, 50003)])
    monkeypatch.setattr(faults.subprocess, 'run', runner)
    with pytest.raises(RuntimeError, match='refused ports: 50001, 50002, 50003'):
        faults.launch_owned_valkey('start', 'owned')
    assert runner.call_count == 3
