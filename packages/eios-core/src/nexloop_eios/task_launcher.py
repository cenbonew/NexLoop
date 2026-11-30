"""Explicit one-shot supervisor for the dedicated task_consumer entry points."""
import argparse
import json
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from nexloop_eios.private_configuration import read_private_text

ISSUER = ('database-url-file', 'artifact-root', 'signing-key-file', 'service-credential-file',
          'task-root', 'signing-key-id', 'tenant', 'executor', 'generation', 'task-root-identity')
RECEIVER = ('origin', 'ca-file')
BOOT = "import runpy,sys;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('nexloop_eios.task_consumer',run_name='__main__')"


def _start(mode, config, channel):
    keys = ISSUER if mode == 'issue' else RECEIVER
    args = [sys.executable, '-I', '-B', '-c', BOOT, str(Path(__file__).resolve().parents[1]),
            mode, '--profile', config['profile'], '--channel-fd', str(channel.fileno())]
    for key in keys:
        args.extend(('--' + key, config[key]))
    return subprocess.Popen(args, close_fds=True, pass_fds=(channel.fileno(),), env={}, cwd='/',
                            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)


def launch(config, stopped):
    if (type(config) is not dict or set(config) != {*ISSUER, *RECEIVER, 'profile'}
            or any(type(value) is not str or not value for value in config.values())):
        raise ValueError()
    children = []
    deadline = time.monotonic() + 60
    try:
        sender, receiver = socket.socketpair()
        with sender, receiver:
            for mode, channel in (('receive', receiver), ('issue', sender)):
                if stopped():
                    return 'pending'
                children.append(_start(mode, config, channel))
                channel.close()
        while any(child.poll() is None for child in children):
            if stopped() or time.monotonic() >= deadline or any(c.returncode not in (None, 0) for c in children):
                return 'pending'
            time.sleep(.02)
        if stopped() or any(child.returncode for child in children):
            return 'pending'
        received, issued = (child.stdout.read(64) for child in children)
        if received == b'observed_fulfilled\n' and issued == b'queued_for_receiver\n':
            return 'observed_fulfilled'
        return 'pending'
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=1)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            child.stdout.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-once', action='store_true')
    parser.add_argument('--config', type=Path)
    args = parser.parse_args(argv)
    if not args.run_once:
        print('disabled')
        return 0
    if args.config is None:
        parser.error('--run-once requires --config')
    interrupted = False

    def stop(*_):
        nonlocal interrupted
        interrupted = True

    previous = {sig:signal.signal(sig,stop) for sig in (signal.SIGTERM,signal.SIGINT)}
    try:
        config = json.loads(read_private_text(args.config, maximum=16384))
        status = launch(config, lambda: interrupted)
    except Exception:
        status = 'pending'
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    print(status)
    return 0 if status == 'observed_fulfilled' else 1


if __name__ == '__main__':
    raise SystemExit(main())
