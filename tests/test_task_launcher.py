import json
import os
import subprocess
import sys

import pytest

from nexloop_eios import task_launcher as launcher

# Only the business child is substituted. Keep the supervisor's actual Popen
# kwargs, stream inheritance, child exit, signal handling and reaping.
FD3_PROBE = """
def fd3_object():
    try:
        info = os.fstat(3)
    except OSError:
        return None
    return [info.st_dev, info.st_ino, info.st_mode, info.st_rdev]
"""

CHILD = "import os\n" + FD3_PROBE + """
early_fd3 = fd3_object()
import json,signal,socket,sys,time
from pathlib import Path
root, mode, fd, scenario = sys.argv[1:]
fd = int(fd)
extra = []
for candidate in range(3, 256):
    try: os.fstat(candidate)
    except OSError: continue
    extra.append(candidate)
Path(root,mode).write_text(json.dumps([os.getpid(),fd,extra,early_fd3,fd3_object()]))
with socket.socket(fileno=fd) as channel:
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


@pytest.mark.parametrize('scenario', ['normal','failure','interrupt','spawn_error'])
def test_one_shot_real_pipes(tmp_path, monkeypatch, capsys, scenario):
    config = dict.fromkeys((*launcher.ISSUER,*launcher.RECEIVER,'profile'),'synthetic')
    path = tmp_path/'config'
    path.write_text(json.dumps(config))
    path.chmod(0o600)
    original = subprocess.Popen
    calls = []
    ends = []
    children = []
    parent_fd3 = {}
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
        # The stdlib-only probe enumerates FDs after interpreter startup.
        # Skip site hooks so their process-local opens do not count as inherited.
        try:
            info = os.fstat(3)
        except OSError:
            parent_fd3[mode] = None
        else:
            parent_fd3[mode] = [info.st_dev, info.st_ino, info.st_mode, info.st_rdev]
        child = original([sys.executable,'-I','-S','-c',CHILD,str(tmp_path),mode,str(fd),scenario], **kwargs)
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
    if scenario=='normal':
        for mode in calls:
            _, own, inherited, early_fd3, late_fd3 = json.loads((tmp_path/mode).read_text())
            assert inherited == [own], (
                f"{mode} fd3 parent={parent_fd3[mode]} before_imports={early_fd3} "
                f"after_imports={late_fd3} observed={inherited} expected={[own]}"
            )
