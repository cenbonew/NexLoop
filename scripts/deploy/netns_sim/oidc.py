#!/usr/bin/env python3
"""Run with unshare --net on a disposable Linux runner with iproute2 and nft. No Docker or external traffic."""
import ipaddress
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'packages/eios-core/src'))
sys.path.insert(0, str(ROOT / 'scripts/deploy'))
from oidc_drift_check import loaded_rule
from nexloop_eios import stage_render


def run(*args, **kwargs):
    return subprocess.run(args, check=True, text=True, capture_output=True, **kwargs).stdout


LANES = {'app': 'APP_CONTAINER_CIDR', 'agent': 'AGENT_EGRESS_CIDR', 'effect': 'EFFECT_EGRESS_CIDR',
         'claim': 'CLAIM_EGRESS_CIDR', 'synth': 'SYNTH_LANE_CIDR'}
PROVIDER, OTHER = (str(ipaddress.IPv4Address(bytes((192, 0, 3, last)))) for last in (110, 111))


def cases(env, enabled):
    for lane in LANES:
        yield lane, PROVIDER, 443, enabled and lane == 'app'
    yield 'app', PROVIDER, 8443, False
    for model in stage_render.derived(env)['MODEL_PROVIDER_ALLOWLIST_ALL'].split(','):
        yield 'app', model, 443, False
    yield 'app', OTHER, 443, False


def read_counter(env):
    chain = run('nft', '-n', 'list', 'chain', 'inet', 'nexloop_stage', 'forward')
    return loaded_rule(chain, env)[1]


def simulate(peers, env):
    def enter(ns, *args, **kwargs):
        return run('nsenter', '-t', str(ns.pid), '-n', *args, **kwargs)

    def bridge(ns, name, network):
        hosts = network.hosts()
        gateway, peer = next(hosts), next(hosts)
        run('ip', 'link', 'add', name, 'type', 'veth', 'peer', 'name', name + 'p')
        run('ip', 'link', 'set', name + 'p', 'netns', str(ns.pid))
        run('ip', 'addr', 'add', f'{gateway}/{network.prefixlen}', 'dev', name)
        run('ip', 'link', 'set', name, 'up')
        enter(ns, 'ip', 'addr', 'add', f'{peer}/{network.prefixlen}', 'dev', name + 'p')
        enter(ns, 'ip', 'link', 'set', name + 'p', 'up')
        return {'Gateway': str(gateway), 'IPAddress': str(peer)}

    target = peers[-1]
    sources = {}
    for (lane, key), child in zip(LANES.items(), peers[:-1]):
        net = bridge(child, lane, ipaddress.ip_network(env[key]))
        enter(child, 'ip', 'route', 'add', 'default', 'via', net['Gateway'])
        sources[lane] = child, net['IPAddress']
    uplink = bridge(target, 'uplink', ipaddress.ip_network('192.0.2.224/29'))
    enter(target, 'ip', 'route', 'add', 'default', 'via', uplink['Gateway'])
    enter(target, 'ip', 'link', 'set', 'lo', 'up')
    for addr in sorted({addr for _, addr, _, _ in cases(env, False)}):
        enter(target, 'ip', 'addr', 'add', addr + '/32', 'dev', 'lo')
        run('ip', 'route', 'add', addr + '/32', 'via', uplink['IPAddress'])
    run('sysctl', '-qw', 'net.ipv4.ip_forward=1')
    # Listen on every tested destination/port. Return the peer address actually seen by the server.
    server = """
import select,socket,sys
listeners = []
for port in sys.argv[1:]:
    s = socket.socket()
    s.bind(('', int(port)))
    s.listen()
    listeners.append(s)
print('ready', flush=True)
while True:
    for listener in select.select(listeners, [], [])[0]:
        conn, addr = listener.accept()
        with conn:
            conn.sendall(addr[0].encode())
"""
    client = """
import socket,sys
with socket.socket() as s:
    s.settimeout(1)
    try:
        s.connect((sys.argv[1], int(sys.argv[2])))
    except TimeoutError:
        print('drop')
    else:
        print(s.recv(64).decode())
"""
    proc = subprocess.Popen(['nsenter', '-t', str(target.pid), '-n', sys.executable, '-c', server,
                             '443', '8443'], text=True, stdout=subprocess.PIPE)
    try:
        if proc.stdout.readline().strip() != 'ready':
            raise RuntimeError('listeners unavailable')
        template = (ROOT / 'deploy/stage/firewall/app-host.nft.template').read_text()
        for enabled in (None, True, False):
            if enabled is not None:
                values = {**env, 'OIDC_PROVIDER_ALLOWLIST': PROVIDER if enabled else ''}
                rules, _ = stage_render.render(template, values)
                if not enabled:
                    rules = 'delete table inet nexloop_stage\n' + rules
                run('nft', '-f', '-', input=rules)
                expected_counter = {'packets': 0, 'bytes': 0} if enabled else None
                if read_counter(values) != expected_counter:
                    raise RuntimeError('unexpected OIDC counter after reload')
            for lane, addr, port, accept in cases(env, enabled):
                child, source = sources[lane]
                expected = source if enabled is None or accept else 'drop'
                observed = enter(child, sys.executable, '-c', client, addr, str(port)).strip()
                if observed != expected:
                    raise RuntimeError(f'{lane} {addr}:{port} expected={expected} actual={observed}')
                if enabled:
                    current = read_counter(values)
                    if accept:
                        if not all(current[key] > expected_counter[key] for key in expected_counter):
                            raise RuntimeError('allowed probe did not increment the OIDC counter')
                    elif current != expected_counter:
                        raise RuntimeError('denied probe incremented the OIDC counter')
                    expected_counter = current
    finally:
        proc.terminate()
        proc.wait()


def main():
    # Refuse the initial or an occupied network namespace before changing any network state.
    if os.path.samefile('/proc/self/ns/net', '/proc/1/ns/net') or [
            link['ifname'] for link in json.loads(run('ip', '-j', 'link'))] != ['lo']:
        raise RuntimeError('fresh network namespace required')
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'stage.env'
        path.write_bytes((ROOT / 'deploy/stage/stage.env.example').read_bytes())
        path.chmod(0o600)
        peers = []
        try:
            for _ in range(len(LANES) + 1):
                child = subprocess.Popen(['unshare', '--net', sys.executable, '-c',
                                          "import signal;print('ready',flush=True);signal.pause()"],
                                         stdout=subprocess.PIPE, text=True)
                peers.append(child)
                if child.stdout.readline().strip() != 'ready':
                    raise RuntimeError('namespace unavailable')
            simulate(peers, stage_render.load_env(path))
        finally:
            for child in peers:
                child.terminate()
                child.wait()
    print('OIDC source and firewall probes passed')


if __name__ == '__main__':
    main()
