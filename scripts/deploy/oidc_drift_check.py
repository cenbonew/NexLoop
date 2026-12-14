#!/usr/bin/env python3
"""Read-only workbench OIDC provider drift check. Run on APP_HOST against both running API replicas."""
import argparse
import json
import re
import socket
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'packages/eios-core/src'))
from nexloop_eios import stage_render


def output(*args):
    return subprocess.run(args, check=True, capture_output=True, text=True, timeout=30).stdout


def provider_file(command):
    flag = '--workbench-oidc-providers-file'
    for index in reversed(range(len(command))):
        arg = command[index]
        if arg == flag:
            return command[index + 1]
        if arg.startswith(flag + '='):
            return arg[len(flag) + 1:]
    return None


def destination_match(line, suffix):
    # nft prints singleton sets without braces.
    match = re.fullmatch(r'ip daddr (?:\{ ([\d., ]+) \}|([\d.]+)) ' + suffix, line)
    if not match:
        raise ValueError('oidc_rules_unexpected')
    return match


def addresses(match):
    return {s.strip() for s in (match[1] or match[2]).split(',')}


def loaded_rule(chain, env):
    prefix = f"ip saddr {env['APP_CONTAINER_CIDR']} "
    lines = [line.strip()[len(prefix):] for line in chain.splitlines() if line.strip().startswith(prefix)]
    if not lines or lines[-1] != 'ct state new drop':
        raise ValueError('oidc_rules_missing')
    if len(lines) not in (3, 4):
        raise ValueError('oidc_rules_unexpected')
    models = stage_render.derived(env)['MODEL_PROVIDER_ALLOWLIST_ALL'].split(',')
    ports = re.fullmatch(r'ip daddr (\S+) tcp dport \{ ([0-9, ]+) \} accept', lines[1])
    if (addresses(destination_match(lines[0], 'drop')) != set(models) or not ports or ports[1] != env['DATA_HOST_ADDR']
            or set(map(str.strip, ports[2].split(','))) != {env['PG_PORT'], env['VALKEY_PORT']}):
        raise ValueError('oidc_rules_unexpected')
    if len(lines) == 3:
        return set(), None
    match = destination_match(lines[2], r'tcp dport 443 counter packets ([0-9]+) bytes ([0-9]+) accept')
    return addresses(match), {'packets': int(match[3]), 'bytes': int(match[4])}


def drift(env, documents, chain, resolve):
    allowed = set(filter(None, env.get('OIDC_PROVIDER_ALLOWLIST', '').split(',')))
    configured = any(doc is not None for doc in documents)
    if configured and not allowed:
        return 'oidc_allowlist_empty'
    loaded, _ = loaded_rule(chain, env)
    if not configured:
        if allowed:
            return 'oidc_unused_allowlist'
        return 'oidc_loaded_allowlist_differs' if loaded else 'oidc_not_configured'
    if any(doc != documents[0] for doc in documents):
        return 'oidc_replica_configuration_differs'
    hosts = endpoint_hosts(documents[0])
    if hosts is None:
        return 'oidc_endpoint_invalid'
    for host in sorted(hosts):
        answers = resolve(host)
        if not answers:
            return 'oidc_provider_unresolved'
        if answers - allowed:
            return 'oidc_address_outside_allowlist'
    return 'oidc_no_drift' if loaded == allowed else 'oidc_loaded_allowlist_differs'


def endpoint_hosts(document):
    hosts = set()
    providers = document['providers']
    for provider in providers:
        for key in ('token_endpoint', 'jwks_uri'):
            endpoint = urlsplit(provider[key])
            if endpoint.scheme != 'https' or not endpoint.hostname or endpoint.port not in (None, 443):
                return None
            hosts.add(endpoint.hostname)
    return hosts


def replica_resolver(containers, host):
    # Resolve inside each replica, using its actual resolver configuration.
    script = ("import json,socket,sys; "
              "print(json.dumps([r[4][0] for r in socket.getaddrinfo(sys.argv[1],443,type=socket.SOCK_STREAM)]))")
    answers = set()
    for container in containers:
        try:
            addresses = json.loads(output('docker', 'exec', container, 'python', '-I', '-c', script, host))
        except subprocess.CalledProcessError:
            return set()
        if not addresses:
            return set()
        answers.update(addresses)
    return answers


def api_container(project, service):
    ids = output('docker', 'ps', '-q', '--filter', 'label=com.docker.compose.project=' + project,
                 '--filter', 'label=com.docker.compose.service=' + service).split()
    if len(ids) != 1:
        raise ValueError('oidc_api_replica_missing')
    return ids[0]


def read_document(container):
    command = json.loads(output('docker', 'inspect', '--format', '{{json .Config.Cmd}}', container))
    path = provider_file(command)
    if not path:
        return None
    document = json.loads(output('docker', 'exec', container, 'cat', '--', path))
    if not isinstance(document, dict) or not isinstance(document.get('providers'), list) or not document['providers']:
        raise ValueError('oidc_provider_file_invalid')
    return document


def read_sample(path):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(290)
        client.connect(path)
        with client.makefile('rb') as stream:
            try:
                sample = json.load(stream)
            except ValueError as error:
                raise OSError('invalid reader response') from error
    if not isinstance(sample, dict):
        raise OSError('invalid reader response')
    if 'error' in sample:
        raise ValueError(sample['error'])
    if not isinstance(sample.get('documents'), list) or len(sample['documents']) != 2:
        raise OSError('invalid replica count')
    return sample


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env', required=True)
    parser.add_argument('--project', default='nexloop-app')
    parser.add_argument('--counter', action='store_true', help='read only the loaded application OIDC counter')
    parser.add_argument('--reader-socket', help='receive a fresh stage sample instead of calling Docker and nft')
    args = parser.parse_args()
    if args.reader_socket and (args.counter or args.project != 'nexloop-app'):
        parser.error('reader requires the default project and a full check')
    status = 'oidc_configuration_invalid'
    try:
        env = stage_render.load_env(args.env)
        if args.reader_socket:
            sample = read_sample(args.reader_socket)
            status = drift(env, sample['documents'], sample['chain'], lambda host: set(sample['answers'][host]))
        else:
            chain = output('nft', '-n', 'list', 'chain', 'inet', 'nexloop_stage', 'forward')
            if args.counter:
                _, counter = loaded_rule(chain, env)
                print(json.dumps(counter if counter is not None else {'result': 'oidc_rule_not_loaded'}))
                return int(counter is None and bool(env.get('OIDC_PROVIDER_ALLOWLIST')))
            containers = [api_container(args.project, name) for name in ('api-1', 'api-2')]
            documents = [read_document(container) for container in containers]
            status = drift(env, documents, chain, lambda host: replica_resolver(containers, host))
    except ValueError as error:
        if str(error).startswith('oidc_') and re.fullmatch(r'oidc_[a-z_]+', str(error)):
            status = str(error)
    except (OSError, KeyError, TypeError, IndexError, subprocess.SubprocessError):
        status = 'oidc_inspection_failed'
    print(json.dumps({'result': status, 'message': status.removeprefix('oidc_').replace('_', ' ')}))
    return int(status not in {'oidc_no_drift', 'oidc_not_configured'})


if __name__ == '__main__':
    sys.exit(main())
