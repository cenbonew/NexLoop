#!/usr/bin/env python3
"""Deployment registration (DEPLOY-REGISTRATION-DESIGN r2): the live projection the stage_release `register` step needs, read-only.

    registration_snapshot.py --project nexloop-app [--project nexloop-endpoint] --release-dir RELEASE_ROOT/releases/ID \
        --run-profile-mount /etc/nexloop/relay-run-profile.json --executor-service agent-host \
        [--queue-claimant-service SERVICE ...] [--ignore-service SERVICE ...] [--allowed-signers F]       on APP_HOST
    registration_snapshot.py --capture CAPTURE.json --release-dir ... (same selection options)               tests, review

What it reads: `docker ps` / `docker inspect` of the running containers of the given Compose projects (name, image ID, Compose
labels, mounts), the release's manifest.json (its signature first when --allowed-signers is given) and the bytes of the run profile
file the claimants mount (only to hash it, plus its `queue` key, which is not secret). No secret file, no container environment, no
database. With --capture the containers and the run profile come from a saved capture instead of docker and the host files.

What it prints (one JSON line, the shape stage_release's register step and registration.build take):
  {"running": [{"role", "instance", "image_id", "manifest_digest"}], "claimants": [{"role", "instance", "image_id"}],
   "run_profile_sha256", "queue", "ignored": [instance names]}
- role: the Compose service label; instance: the container name; image_id: the container's image ID (sha256:<64 hex>).
- running: every running container of the projects except --ignore-service ones; its image ID must be an image of the manifest
  (the release manifest's digest is the image ID), else the snapshot is refused - a stale or foreign image never reaches a
  registration.
- claimants (the lane's claimant set, design §5 / AT-048 C-A item 2), the union of:
    a. every running container mounting --run-profile-mount (the relays and the reply guarantor read the same lane run profile);
    b. every running container of each --executor-service (the Agent Host executes the lane's Runs);
    c. every running container of each --queue-claimant-service: services that claim from the lane queue without the run profile
       mount (e.g. plan-reevaluator when its read-back queue is the lane's), named explicitly - no queue value is built in.
  A named executor or queue-claimant service without a running container is refused (a listed claimant never silently drops out),
  and an ignored service can never be a claimant or a required role; an ignored container mounting the run profile is refused.
- run_profile_sha256: sha256 of the run profile file's bytes; every mounting container must mount the same host file.
- The four required roles (registration.REQUIRED_ROLES) must be in running and in claimants, else refused (before any register).
Exit 0 printed, 2 refused (with {"ok": false, "error", "detail"}). Standard library only (the signature check uses scripts/release).
"""
import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

PROJECT_LABEL = 'com.docker.compose.project'
SERVICE_LABEL = 'com.docker.compose.service'
REQUIRED_ROLES = ('message-relay', 'message-relay-2', 'agent-host', 'reply-guarantor')  # = registration.REQUIRED_ROLES (D4)
_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}')
_IMAGE = re.compile(r'sha256:[0-9a-f]{64}')


class Refused(ValueError):
    pass


def manifest_digests(release_dir, allowed_signers=None):
    """{digest} of the manifest's images (reference nexloop/<name>@<digest>), the signature verified first when asked."""
    release_dir = Path(release_dir)
    if allowed_signers is not None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'release'))
        import release  # noqa: E402  scripts/release/release.py
        try:
            release.verify_signature(release_dir, allowed_signers)
        except Exception as error:
            raise Refused('manifest signature: ' + type(error).__name__) from None
    manifest = json.loads((release_dir / 'manifest.json').read_text())
    digests = {i['reference'].split('@', 1)[1] for i in manifest.get('images') or [] if '@' in str(i.get('reference', ''))}
    if not digests:
        raise Refused('manifest names no image digests')
    return digests


def snapshot(containers, run_profiles, digests, *, run_profile_mount, executor_services, queue_claimant_services=(), ignore_services=()):
    """containers: [{name, image, state, labels, mounts: [{source, destination}]}]; run_profiles: {host source path: bytes}."""
    if set(ignore_services) & (set(REQUIRED_ROLES) | set(executor_services) | set(queue_claimant_services)):
        raise Refused('a required or claimant service cannot be ignored')
    live, ignored = [], []
    for c in containers:
        if str(c.get('state', '')).lower() != 'running':
            continue
        labels = c.get('labels') or {}
        role, name, image = labels.get(SERVICE_LABEL), str(c.get('name', '')).lstrip('/'), str(c.get('image', ''))
        if not role:
            raise Refused('a running container without a Compose service label: ' + name)
        if role in ignore_services:
            if any(m.get('destination') == run_profile_mount for m in c.get('mounts') or []):
                raise Refused('an ignored container mounts the run profile: ' + name)
            ignored.append(name)
            continue
        if not _NAME.fullmatch(role) or not _NAME.fullmatch(name) or not _IMAGE.fullmatch(image):
            raise Refused('container name, service or image ID malformed: ' + name)
        live.append({'role': role, 'instance': name, 'image_id': image, 'mounts': c.get('mounts') or []})
    if len({r['instance'] for r in live}) != len(live):
        raise Refused('duplicate container name')
    foreign = sorted(r['instance'] for r in live if r['image_id'] not in digests)
    if foreign:
        raise Refused('running image not in the signed manifest: ' + ', '.join(foreign))
    running = sorted(({'role': r['role'], 'instance': r['instance'], 'image_id': r['image_id'], 'manifest_digest': r['image_id']}
                      for r in live), key=lambda r: (r['role'], r['instance']))
    sources = {}
    for r in live:
        for m in r['mounts']:
            if m.get('destination') == run_profile_mount:
                sources.setdefault(str(m.get('source', '')), []).append(r)
    if len(sources) != 1:
        raise Refused('the run profile mount must come from exactly one host file (found %d)' % len(sources))
    (source, mounting), = sources.items()
    if source not in run_profiles:
        raise Refused('run profile file unreadable')
    data = run_profiles[source]
    try:
        queue = json.loads(data).get('queue')
    except (ValueError, AttributeError):
        raise Refused('run profile is not a JSON object') from None
    if not isinstance(queue, str) or not _NAME.fullmatch(queue):
        raise Refused('run profile queue missing or malformed')
    chosen = {r['instance']: r for r in mounting}
    for service in tuple(executor_services) + tuple(queue_claimant_services):
        found = [r for r in live if r['role'] == service]
        if not found:
            raise Refused('a named claimant service has no running container: ' + service)
        chosen.update({r['instance']: r for r in found})
    claimants = sorted(({'role': r['role'], 'instance': r['instance'], 'image_id': r['image_id']} for r in chosen.values()),
                       key=lambda r: (r['role'], r['instance']))
    for label, group in (('running', running), ('claimant', claimants)):
        missing = sorted(set(REQUIRED_ROLES) - {r['role'] for r in group})
        if missing:
            raise Refused(f'missing required {label} role: ' + ', '.join(missing))
    return {'running': running, 'claimants': claimants, 'run_profile_sha256': hashlib.sha256(data).hexdigest(), 'queue': queue,
            'ignored': sorted(ignored)}


def _docker(*args):
    result = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=60)
    if result.returncode != 0:
        raise Refused('docker ' + args[0] + ' failed')
    return result.stdout


def collect(projects):
    """The capture from the docker CLI: the running containers of the projects (inspect); no environment is kept."""
    containers = []
    for project in projects:
        ids = _docker('ps', '-q', '--filter', f'label={PROJECT_LABEL}={project}', '--filter', 'status=running').split()
        for info in json.loads(_docker('inspect', *ids)) if ids else []:
            labels = (info.get('Config') or {}).get('Labels') or {}
            if labels.get(PROJECT_LABEL) != project:
                continue
            containers.append({'name': info.get('Name', ''), 'image': info.get('Image', ''), 'state': (info.get('State') or {}).get('Status', ''),
                               'labels': {k: v for k, v in labels.items() if k in (PROJECT_LABEL, SERVICE_LABEL)},
                               'mounts': [{'source': m.get('Source'), 'destination': m.get('Destination')} for m in info.get('Mounts') or []]})
    return containers


def main(argv=None, out=sys.stdout):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--project', action='append', default=[])
    parser.add_argument('--capture', type=Path, help='a saved capture {containers, run_profiles: {source: text}} instead of docker')
    parser.add_argument('--release-dir', type=Path, required=True)
    parser.add_argument('--allowed-signers', type=Path)
    parser.add_argument('--run-profile-mount', required=True)
    parser.add_argument('--executor-service', action='append', default=[])
    parser.add_argument('--queue-claimant-service', action='append', default=[])
    parser.add_argument('--ignore-service', action='append', default=[])
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return 2
    try:
        digests = manifest_digests(args.release_dir, args.allowed_signers)
        if args.capture:
            capture = json.loads(args.capture.read_text())
            containers = capture['containers']
            profiles = {k: v.encode() for k, v in (capture.get('run_profiles') or {}).items()}
        else:
            if not args.project:
                raise Refused('--project required')
            containers = collect(args.project)
            profiles = {}
            for c in containers:
                for m in c['mounts']:
                    if m['destination'] == args.run_profile_mount and m['source'] and m['source'] not in profiles:
                        profiles[m['source']] = Path(m['source']).read_bytes()
        value = snapshot(containers, profiles, digests, run_profile_mount=args.run_profile_mount, executor_services=args.executor_service,
                         queue_claimant_services=args.queue_claimant_service, ignore_services=args.ignore_service)
    except (Refused, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as error:
        print(json.dumps({'ok': False, 'error': type(error).__name__, 'detail': str(error) if isinstance(error, Refused) else None}), file=out)
        return 2
    print(json.dumps(value, sort_keys=True), file=out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
