"""Deployment registration: scripts/deploy/registration_snapshot.py builds the stage_release register step's live projection
(running, claimants, run_profile_sha256) from the Compose projects' running containers and the signed release manifest. Fed with a
capture shaped like `docker inspect`, it refuses a missing required role, an image outside the signed manifest and every claimant
edge case (no or two run profile sources, a named claimant service without a container, an ignored claimant), and its output is what
registration.build accepts."""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/deploy'))
sys.path.insert(0, str(ROOT / 'scripts/release'))
import registration  # noqa: E402
import registration_snapshot as S  # noqa: E402

BACKEND, HOST, GATEWAY, ENDPOINT, OLD = ('sha256:' + c * 64 for c in '1234f')
MOUNT = '/etc/nexloop/relay-run-profile.json'
SOURCE = '/srv/x/config/relay-run-profile.json'
PROFILE = json.dumps({'queue': 'operations', 'role_ref': 'r', 'context_manifest_ref': 'c', 'runtime_profile': 'p', 'budget': {},
                      'runtime_owner_epoch': 1}, sort_keys=True)
OPTIONS = dict(run_profile_mount=MOUNT, executor_services=('agent-host',))


def container(service, image=BACKEND, *, project='nexloop-app', index=1, state='running', profile=False, source=SOURCE):
    return {'name': f'/{project}-{service}-{index}', 'image': image, 'state': state,
            'labels': {S.PROJECT_LABEL: project, S.SERVICE_LABEL: service},
            'mounts': [{'source': source, 'destination': MOUNT}] if profile else [{'source': '/srv/x/data', 'destination': '/var/lib/x'}]}


def stage(**changes):
    """The stage layout: two relays and the reply guarantor mount the lane run profile; the Agent Host; the rest of the backend."""
    items = {
        'message-relay': container('message-relay', profile=True), 'message-relay-2': container('message-relay-2', profile=True),
        'reply-guarantor': container('reply-guarantor', profile=True), 'agent-host': container('agent-host', HOST),
        'gateway': container('gateway', GATEWAY), 'plan-reevaluator': container('plan-reevaluator'), 'api': container('api'),
        'api-2': container('api', index=2), 'endpoint': container('endpoint', ENDPOINT, project='nexloop-endpoint'),
    }
    items.update(changes)
    return [c for c in items.values() if c is not None]


def run(containers=None, profiles=None, **options):
    return S.snapshot(stage() if containers is None else containers, {SOURCE: PROFILE.encode()} if profiles is None else profiles,
                      {BACKEND, HOST, GATEWAY, ENDPOINT}, **{**OPTIONS, **options})


def roles(rows):
    return sorted(r['role'] for r in rows)


def test_stage_projection():
    value = run()
    assert roles(value['claimants']) == ['agent-host', 'message-relay', 'message-relay-2', 'reply-guarantor']
    assert roles(value['running']) == ['agent-host', 'api', 'api', 'endpoint', 'gateway', 'message-relay', 'message-relay-2',
                                       'plan-reevaluator', 'reply-guarantor']
    assert all(r['manifest_digest'] == r['image_id'] for r in value['running'])
    assert value['run_profile_sha256'] == hashlib.sha256(PROFILE.encode()).hexdigest() and value['queue'] == 'operations'
    assert {r['instance'] for r in value['running']} >= {'nexloop-app-message-relay-1', 'nexloop-endpoint-endpoint-1'}
    assert set(value['claimants'][0]) == {'role', 'instance', 'image_id'}


def test_required_roles_match_registration():
    assert S.REQUIRED_ROLES == registration.REQUIRED_ROLES


@pytest.mark.parametrize('role', S.REQUIRED_ROLES)
def test_missing_required_role(role):
    with pytest.raises(S.Refused, match='missing required|no running container'):
        run(stage(**{role: None}))


def test_stopped_required_role_is_missing():
    with pytest.raises(S.Refused, match='missing required running role: message-relay-2'):
        run(stage(**{'message-relay-2': container('message-relay-2', profile=True, state='exited')}))


def test_required_role_running_but_not_a_claimant():
    # The reply guarantor runs but does not mount the lane run profile: it is not a claimant, so the snapshot is refused.
    with pytest.raises(S.Refused, match='missing required claimant role: reply-guarantor'):
        run(stage(**{'reply-guarantor': container('reply-guarantor')}))


def test_image_outside_the_signed_manifest():
    with pytest.raises(S.Refused, match='not in the signed manifest: nexloop-app-api-2'):
        run(stage(**{'api-2': container('api', OLD, index=2)}))


def test_unlabelled_container_refused():
    stray = container('api', index=3)
    stray['labels'] = {S.PROJECT_LABEL: 'nexloop-app'}
    with pytest.raises(S.Refused, match='without a Compose service label'):
        run(stage(stray=stray))


def test_ignored_service_leaves_running_and_is_reported():
    value = run(stage(valkey=container('valkey', OLD)), ignore_services=('valkey',))
    assert value['ignored'] == ['nexloop-app-valkey-1'] and 'valkey' not in roles(value['running'])


def test_ignored_container_mounting_the_run_profile_refused():
    # An ignored service whose container mounts the lane run profile would claim from the lane unregistered: refused, not dropped.
    with pytest.raises(S.Refused, match='ignored container mounts the run profile: nexloop-app-api-4'):
        run(stage(extra=container('api', index=4, profile=True)), ignore_services=('api',))


@pytest.mark.parametrize('ignore', ['message-relay', 'agent-host', 'plan-reevaluator'])
def test_required_or_claimant_service_cannot_be_ignored(ignore):
    with pytest.raises(S.Refused, match='cannot be ignored'):
        run(ignore_services=(ignore,), queue_claimant_services=('plan-reevaluator',))


def test_queue_claimant_service_joins_the_claimants():
    # plan-reevaluator claims from the lane queue when its read-back queue is the lane's: named explicitly, it is a claimant.
    value = run(queue_claimant_services=('plan-reevaluator',))
    assert 'plan-reevaluator' in roles(value['claimants'])
    assert 'plan-reevaluator' not in roles(run()['claimants'])


def test_queue_claimant_service_counts_every_instance_once():
    value = run(stage(**{'plan-2': container('plan-reevaluator', index=2)}), queue_claimant_services=('plan-reevaluator', 'plan-reevaluator'))
    assert [r['instance'] for r in value['claimants'] if r['role'] == 'plan-reevaluator'] == \
        ['nexloop-app-plan-reevaluator-1', 'nexloop-app-plan-reevaluator-2']


def test_named_claimant_service_without_container_refused():
    with pytest.raises(S.Refused, match='no running container: plan-reevaluator'):
        run(stage(**{'plan-reevaluator': None}), queue_claimant_services=('plan-reevaluator',))
    with pytest.raises(S.Refused, match='no running container: agent-host'):
        run(stage(**{'agent-host': container('agent-host', HOST, state='exited')}))


def test_mount_and_named_service_overlap_is_one_claimant():
    value = run(queue_claimant_services=('message-relay',))
    assert roles(value['claimants']).count('message-relay') == 1


def test_any_container_mounting_the_profile_is_a_claimant():
    # A container that mounts the lane run profile claims, whatever its service: it cannot be left out of the claimant set.
    value = run(stage(extra=container('api', index=4, profile=True)))
    assert 'nexloop-app-api-4' in {r['instance'] for r in value['claimants']}


def test_run_profile_sources_must_be_one_file():
    with pytest.raises(S.Refused, match='exactly one host file \\(found 2\\)'):
        run(stage(**{'message-relay-2': container('message-relay-2', profile=True, source='/srv/y/relay-run-profile.json')}))
    with pytest.raises(S.Refused, match='found 0'):
        run(stage(**{k: container(k) for k in ('message-relay', 'message-relay-2', 'reply-guarantor')}))


@pytest.mark.parametrize('profiles,match', [({}, 'unreadable'), ({SOURCE: b'[1]'}, 'not a JSON object'),
                                            ({SOURCE: b'{"queue": ""}'}, 'queue missing'), ({SOURCE: b'not json'}, 'not a JSON object')])
def test_run_profile_content(profiles, match):
    with pytest.raises(S.Refused, match=match):
        run(profiles=profiles)


def test_output_is_accepted_by_registration_build(tmp_path):
    """The snapshot's running/claimants pass registration.build's shape checks and its manifest digest check."""
    value = run()
    for group in (value['claimants'], value['running']):
        for item in group:
            assert registration._NAME.fullmatch(item['role']) and registration._NAME.fullmatch(item['instance'])
            assert registration._IMAGE.fullmatch(item['image_id'])
    assert not [p for p in registration._role_problems({'release': {'running': value['running']}, 'lane': {'claimants': value['claimants']}})]


def manifest(directory, images):
    directory.mkdir(parents=True)
    (directory / 'manifest.json').write_text(json.dumps({'images': [{'name': n, 'reference': f'nexloop/{n}@{d}', 'digest': d}
                                                                    for n, d in images.items()]}))
    return directory


def cli(tmp_path, release_dir, *extra, containers=None):
    capture = tmp_path / 'capture.json'
    capture.write_text(json.dumps({'containers': stage() if containers is None else containers, 'run_profiles': {SOURCE: PROFILE}}))
    out = []

    class Out:
        def write(self, text):
            out.append(text)

        def flush(self):
            pass
    code = S.main(['--capture', str(capture), '--release-dir', str(release_dir), '--run-profile-mount', MOUNT,
                   '--executor-service', 'agent-host', *extra], out=Out())
    return code, json.loads(''.join(out))


def test_cli_capture(tmp_path):
    release_dir = manifest(tmp_path / 'r', {'backend': BACKEND, 'agent-host': HOST, 'gateway': GATEWAY, 'reference-endpoint': ENDPOINT})
    code, value = cli(tmp_path, release_dir, '--queue-claimant-service', 'plan-reevaluator')
    assert code == 0 and set(value) == {'running', 'claimants', 'run_profile_sha256', 'queue', 'ignored'}
    assert 'plan-reevaluator' in roles(value['claimants'])


def test_cli_manifest_without_the_image(tmp_path):
    release_dir = manifest(tmp_path / 'r', {'backend': BACKEND, 'agent-host': HOST, 'gateway': GATEWAY})  # no reference-endpoint
    code, value = cli(tmp_path, release_dir)
    assert code == 2 and value['ok'] is False and 'nexloop-endpoint-endpoint-1' in value['detail']


def test_cli_manifest_signature(tmp_path):
    assert shutil.which('ssh-keygen'), 'ssh-keygen required (no skip: CI counts a skip as suite_not_clean)'
    release_dir = manifest(tmp_path / 'r', {'backend': BACKEND, 'agent-host': HOST, 'gateway': GATEWAY, 'reference-endpoint': ENDPOINT})
    key = tmp_path / 'key'
    subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-f', str(key)], check=True)
    subprocess.run(['ssh-keygen', '-q', '-Y', 'sign', '-f', str(key), '-n', 'nexloop-release', str(release_dir / 'manifest.json')], check=True)
    signers = tmp_path / 'allowed_signers'
    signers.write_text('nexloop-release namespaces="nexloop-release" ' + (tmp_path / 'key.pub').read_text())
    code, _ = cli(tmp_path, release_dir, '--allowed-signers', str(signers))
    assert code == 0
    data = json.loads((release_dir / 'manifest.json').read_text())
    data['images'].append({'name': 'extra', 'reference': 'nexloop/extra@' + OLD, 'digest': OLD})
    (release_dir / 'manifest.json').write_text(json.dumps(data))  # the signature no longer covers the manifest
    code, value = cli(tmp_path, release_dir, '--allowed-signers', str(signers))
    assert code == 2 and 'manifest signature' in value['detail']


def test_cli_refuses_without_project_or_capture(tmp_path):
    release_dir = manifest(tmp_path / 'r', {'backend': BACKEND})
    out = []

    class Out:
        def write(self, text):
            out.append(text)
    assert S.main(['--release-dir', str(release_dir), '--run-profile-mount', MOUNT], out=Out()) == 2
    assert json.loads(''.join(out))['detail'] == '--project required'
