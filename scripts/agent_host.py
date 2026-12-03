"""Acquire the kernel runtime-directory lock, then exec the Node Agent Host.

The inherited descriptor stays in the actual Host process. No PID lock, helper
process or lease timeout can release it while the Host is alive. This launcher
is not a RuntimeAdapter and grants no business or Run execution authority.
"""
import argparse
import fcntl
import json
import re
import os
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
OWNER_HEADER = b'NexLoop runtime owner v1\n'


class Refused(ValueError):
    """A startup refusal whose reason names only uids, modes and kinds - never a path's content or a secret - and is printed."""


def acquire_owner(root):
    root = Path(root).absolute()
    if root.is_symlink():
        raise Refused('runtime root refused: a symbolic link')
    try:
        root = root.resolve(strict=True)
        info = root.stat()
    except FileNotFoundError:
        raise Refused('runtime root refused: missing') from None
    except PermissionError:
        raise Refused(f'runtime root refused: not accessible to uid {os.getuid()}') from None
    # Stage finding 2026-10-22: a runtime root of another owner made the simulation Host restart without saying why.
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise Refused(f'private runtime root required: a directory of uid {os.getuid()} with mode 0700 (found uid {info.st_uid}, mode '
                      f'{stat.S_IMODE(info.st_mode):04o}{"" if stat.S_ISDIR(info.st_mode) else ", not a directory"})')
    fd = os.open(root / '.nexloop-owner.lock', os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
            raise ValueError('owner descriptor refused')
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        content = os.read(fd, len(OWNER_HEADER) + 1)
        if content not in (b'', OWNER_HEADER):
            raise ValueError('foreign owner file refused')
        if not content:
            os.write(fd, OWNER_HEADER)
            os.fsync(fd)
            directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        os.set_inheritable(fd, True)
        return root, fd
    except BaseException:
        os.close(fd)
        raise


def _private_json(path):
    descriptor=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
    try:
        info=os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1 or not 0<info.st_size<=32768:raise ValueError()
        raw=os.read(descriptor,32769)
        if len(raw)>32768:raise ValueError()
        def pairs(items):
            out={}
            for name,value in items:
                if name in out:raise ValueError()
                out[name]=value
            return out
        def constant(unused):raise ValueError()
        value=json.loads(raw,object_pairs_hook=pairs,parse_constant=constant)
        if type(value) is not dict:raise ValueError()
        return value
    finally:os.close(descriptor)


def local_model_environment(runtime_config_file):
    # Local opt-in is bound to actual private Host model configuration. Stage
    # can never inherit a model key, even when a mounted file would win.
    if runtime_config_file is None:raise ValueError()
    runtime=_private_json(runtime_config_file)
    if runtime.get('runtime_profile')!='deepseek-flash' or type(runtime.get('model_configuration_file')) is not str:raise ValueError()
    model_path=Path(runtime['model_configuration_file'])
    if not model_path.is_absolute():raise ValueError()
    model=_private_json(model_path)
    if model.get('stage') is not False:raise ValueError()
    key=os.environ.get('MODEL_API_KEY','').strip()
    if key and (len(key)>8192 or re.fullmatch(r'[\x21-\x7e]+',key) is None):raise ValueError()
    return {'MODEL_API_KEY':key} if key else {}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', type=Path, required=True)
    parser.add_argument('--runtime-root', type=Path, required=True)
    parser.add_argument('--internal-key-file', type=Path, required=True)
    parser.add_argument('--port', type=int, required=True)
    parser.add_argument('--tls-certificate-file', type=Path, required=True)
    parser.add_argument('--tls-key-file', type=Path, required=True)
    parser.add_argument('--runtime-config-file', type=Path)
    parser.add_argument('--purge-socket', type=Path)
    parser.add_argument('--allow-local-model-key', action='store_true', help='Explicit local-only MODEL_API_KEY inheritance; requires private stage=false model configuration')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error('unprivileged local port required')
    if args.purge_socket is not None and (args.runtime_config_file is None or not args.purge_socket.is_absolute()):
        parser.error('the purge socket needs an absolute path and a runtime config')
    fd = None
    try:
        node = args.node.resolve(strict=True)
        if node.name != 'node' or not node.is_file() or not os.access(node, os.X_OK):
            raise ValueError('Node executable refused')
        entry = ROOT / 'apps/agent-host/dist/main.js'
        if entry.is_symlink() or not entry.is_file():
            raise ValueError('built Agent Host required')
        root, fd = acquire_owner(args.runtime_root)
        if args.purge_socket is not None:
            directory = args.purge_socket.parent.lstat()
            if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.getuid() or stat.S_IMODE(directory.st_mode) != 0o710:
                raise Refused('purge socket directory must be owned by the Host with mode 0710')
            try:
                socket_info = args.purge_socket.lstat()
            except FileNotFoundError:
                pass
            else:
                if not stat.S_ISSOCK(socket_info.st_mode) or socket_info.st_uid != os.getuid():
                    raise Refused('purge socket path refused')
                args.purge_socket.unlink()
        # No broad inheritance: optional local model key is the sole secret
        # exception, scoped to private stage=false Host model configuration.
        env = {key: os.environ[key] for key in ('PATH', 'LANG', 'LC_ALL', 'TMPDIR') if key in os.environ}
        if args.allow_local_model_key:env.update(local_model_environment(args.runtime_config_file))
        os.execve(node, [str(node), str(entry), str(root), str(fd),
                        str(args.internal_key_file.absolute()), str(args.port),
                        str(args.tls_certificate_file.absolute()), str(args.tls_key_file.absolute()),
                        *([str(args.runtime_config_file.absolute())] if args.runtime_config_file else []),
                        *([str(args.purge_socket)] if args.purge_socket else [])], env)
    except Exception as error:
        if fd is not None:
            os.close(fd)
        # Only the launcher's own refusals carry a reason (uids, modes, kinds); any other error stays without detail.
        print('Agent Host startup refused or unavailable' + (f': {error}' if isinstance(error, Refused) else ''), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
