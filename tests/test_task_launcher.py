import json
import os
from pathlib import Path
import socket
import subprocess
import sys

import pytest

from nexloop_eios import task_launcher as launcher

# Only the business child is substituted. Keep the supervisor's actual Popen
# kwargs, stream inheritance, child exit, signal handling and reaping.
CHILD = """
import json,os,signal,socket,sys,time
from pathlib import Path
root, mode, fd, scenario = sys.argv[1:]
fd = int(fd)
with socket.socket(fileno=fd) as channel:
    st = os.fstat(channel.fileno())
    Path(root,mode).write_text(json.dumps([st.st_dev, st.st_ino]))
    if scenario == 'interrupt' and mode == 'issue':
        os.kill(os.getppid(),signal.SIGTERM)
        time.sleep(30)
    if mode == 'issue':
        if scenario == 'failure': sys.exit(1)
        channel.sendall(b'x')
        print('queued_for_receiver')
    else:
        assert channel.recv(1) == b'x'
        assert channel.recv(1) == b''
        print('observed_fulfilled')
"""


@pytest.fixture(scope="module")
def channel_probe(tmp_path_factory):
    executable = tmp_path_factory.mktemp("fd-probe") / "check_channel"
    source = Path(__file__).parent / "fixtures/task_launcher/check_channel.c"
    subprocess.run(["cc", "-Wall", "-Werror", str(source), "-o", str(executable)], check=True)
    return executable


@pytest.mark.parametrize("scenario", ["extra_file", "extra_pipe", "child_open"])
def test_exec_boundary_controls(channel_probe, tmp_path, scenario):
    path = tmp_path / "shared"
    path.touch()
    with path.open("rb") as parent_file, socket.socket() as channel:
        read, write = os.pipe()
        try:
            passed = [channel.fileno()]
            if scenario == "extra_file":
                passed.append(parent_file.fileno())
            elif scenario == "extra_pipe":
                passed.append(read)
            child = "import os,sys; f=open(sys.argv[1], 'rb'); print(os.fstat(f.fileno()).st_ino)"
            result = subprocess.run(
                [channel_probe, str(channel.fileno()), sys.executable, "-I", "-S", "-c", child, path],
                pass_fds=passed, close_fds=True, capture_output=True, text=True, env={},
            )
            if scenario == "child_open":
                assert result.returncode == 0
                assert result.stdout.strip() == str(os.fstat(parent_file.fileno()).st_ino)
            else:
                assert result.returncode == 3
                assert result.stderr.strip() == f"unexpected inherited fd {passed[-1]}"
                assert result.stdout == ""
        finally:
            os.close(read)
            os.close(write)


@pytest.mark.parametrize('scenario', ['normal','failure','interrupt','spawn_error'])
def test_one_shot_real_pipes(tmp_path, monkeypatch, capsys, scenario, channel_probe):
    config = dict.fromkeys((*launcher.ISSUER,*launcher.RECEIVER,'profile'),'synthetic')
    path = tmp_path/'config'
    path.write_text(json.dumps(config))
    path.chmod(0o600)
    original = subprocess.Popen
    calls = []
    ends = []
    children = []
    def parent_closed():
        for fd, info in ends:
            try: current = os.fstat(fd)
            except OSError: continue
            assert (info.st_dev,info.st_ino) != (current.st_dev,current.st_ino)

    def spawn(args, **kwargs):
        mode = args[args.index('--profile')-1]
        fd, = kwargs['pass_fds']
        assert args[args.index('--channel-fd')+1] == str(fd)
        assert kwargs['close_fds'] and kwargs['env'] == {}
        if mode == 'receive':
            assert all('--'+key not in args for key in launcher.ISSUER)
        calls.append(mode)
        ends.append((fd, os.fstat(fd)))
        if mode == 'issue' and scenario == 'spawn_error':
            raise OSError('synthetic spawn failure')
        child = original([channel_probe,str(fd),sys.executable,'-I','-S','-c',CHILD,
                          str(tmp_path),mode,str(fd),scenario], **kwargs)
        children.append(child)
        if mode == 'issue':
            poll = child.poll
            def poll_after_handoff():
                parent_closed()
                return poll()
            child.poll = poll_after_handoff
        return child

    monkeypatch.setattr(subprocess,'Popen',spawn)
    assert launcher.main(['--config',str(path)]) == 0
    assert calls == [] and capsys.readouterr().out == 'disabled\n'
    result = launcher.main(['--run-once','--config',str(path)])
    assert calls == ['receive','issue']
    assert result == (0 if scenario=='normal' else 1)
    assert capsys.readouterr().out == ('observed_fulfilled\n' if result==0 else 'pending\n')
    assert all(child.poll() is not None for child in children)
    parent_closed()
    assert all(child.returncode not in (2, 3) for child in children)
    if scenario == 'normal':
        endpoints = [(info.st_dev, info.st_ino) for _, info in ends]
        assert endpoints[0] != endpoints[1]
        for mode, endpoint in zip(calls, endpoints, strict=True):
            assert tuple(json.loads((tmp_path / mode).read_text())) == endpoint


@pytest.mark.parametrize("mode", ["issue", "receive"])
def test_start_executes_actual_consumer(mode, tmp_path, monkeypatch, channel_probe):
    keys = launcher.ISSUER if mode == "issue" else launcher.RECEIVER
    config = {key: str(tmp_path / key) for key in keys}
    config["profile"] = "synthetic"
    original = subprocess.Popen
    channel, peer = socket.socketpair()
    with channel, peer:
        expected = [
            sys.executable, "-I", "-B", "-c", launcher.BOOT,
            str(Path(launcher.__file__).resolve().parents[1]), mode,
            "--profile", "synthetic", "--channel-fd", str(channel.fileno()),
        ]
        for key in keys:
            expected.extend(("--" + key, config[key]))

        def transparent(args, **kwargs):
            assert args == expected
            return original([channel_probe, str(channel.fileno()), *args], **kwargs)

        monkeypatch.setattr(subprocess, "Popen", transparent)
        with launcher._start(mode, config, channel) as proc:
            output, _ = proc.communicate(timeout=10)
            assert (proc.returncode, output) == (1, b"pending\n")


def test_issue_receive_business_handoff(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from nexloop_eios import task_consumer
    from nexloop_eios.delivery_tasks import TaskScope

    profile = 'a' * 64
    tasks = Mock(scope=TaskScope('tenant', 'real', 'executor', 'generation', profile))
    auth = SimpleNamespace(tenant_id='tenant', subject_principal_id='executor')
    ledger = Mock(_session=SimpleNamespace(authentication=auth, world='real'))
    ledger.claim_effect.return_value = dict(stage='fresh', action='nexloop.service.request', intent_id='intent')
    tasks.issue.return_value = ('s' * 43, dict(provider_payload_digest='digest', parameters={'value': 5}))
    provider = Mock(profile_digest=profile)
    provider.dispatch.return_value = SimpleNamespace(state='fulfilled')
    factory = Mock(return_value=provider)
    monkeypatch.setattr(task_consumer, 'HttpEffectProvider', factory)

    sender, receiver = socket.socketpair()
    with sender, receiver:
        assert task_consumer.issue_one(ledger, tasks, sender) == 'queued_for_receiver'
        assert task_consumer.receive_one(receiver, 'https://127.0.0.1', tmp_path/'ca', profile) == 'observed_fulfilled'
    assert factory.call_args.args[0].task_token == 's' * 43
    provider.dispatch.assert_called_once_with(intent_id='intent', payload_digest='digest', parameters={'value': 5})
    provider.query.assert_not_called()
