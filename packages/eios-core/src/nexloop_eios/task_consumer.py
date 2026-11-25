"""Single-use dedicated issuer and WebChat consumer, connected by an inherited private Unix stream."""
import argparse
import json
import re
import socket
import time
from pathlib import Path
from urllib.parse import urlsplit

from nexloop_eios.delivery_tasks import DeliveryTasks
from nexloop_eios.effect_provider import EffectProviderConfiguration, EffectProviderUnknown, HttpEffectProvider
from nexloop_eios.postgres_artifacts import canonical_payload
from nexloop_eios.private_configuration import read_private_text

LIMIT = 256 * 1024


def issue_one(ledger, tasks, stream):
    session = ledger._session
    if (session.authentication.tenant_id, session.world, session.authentication.subject_principal_id) != tasks.scope[:3]:
        raise PermissionError()
    if not re.fullmatch('[a-f0-9]{64}', tasks.scope.profile):
        raise ValueError()
    tasks.check_store()
    job = ledger.claim_effect(lease_seconds=9)
    if not job:
        return 'idle'
    if job['stage'] != 'fresh' or job['action'] != 'nexloop.service.request':
        return 'pending'
    # Admission commits before token creation. Any later failure is uncertain.
    token, admitted = tasks.issue(ledger, job, expires=int(time.time()) + 60)
    message = canonical_payload({'token':token, 'intent':job['intent_id'], 'digest':admitted['provider_payload_digest'],
                                 'parameters':admitted['parameters'], 'profile':tasks.scope.profile}).encode()
    if len(message) > LIMIT:
        raise ValueError()
    stream.sendall(message)
    stream.shutdown(socket.SHUT_WR)
    return 'queued_for_receiver'


def receive_one(stream, origin, ca, profile):
    if urlsplit(origin).hostname != '127.0.0.1':
        raise ValueError()
    data = bytearray()
    deadline = time.monotonic() + 5
    while len(data) <= LIMIT:
        stream.settimeout(max(0, deadline - time.monotonic()))
        chunk = stream.recv(min(16384, LIMIT + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
    if len(data) > LIMIT:
        raise ValueError()
    message = json.loads(data)
    if set(message) != {'token','intent','digest','parameters','profile'}:
        raise ValueError()
    provider = HttpEffectProvider(EffectProviderConfiguration(origin, ca_file=str(ca), task_token=message['token']))
    if provider.profile_digest != profile or message['profile'] != profile:
        raise PermissionError()
    identity = dict(intent_id=message['intent'], payload_digest=message['digest'])
    try:
        receipt = provider.dispatch(**identity, parameters=message['parameters'])
    except EffectProviderUnknown:
        receipt = provider.query(**identity)
    # Only the keeper may record a governed business result.
    return 'observed_fulfilled' if receipt.state == 'fulfilled' else 'pending'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode', required=True)
    issuer = modes.add_parser('issue')
    receiver = modes.add_parser('receive')
    for mode in (issuer, receiver):
        mode.add_argument('--channel-fd', required=True, type=int)
        mode.add_argument('--profile', required=True)
    for name in ('database-url-file','artifact-root','signing-key-file','service-credential-file','task-root'):
        issuer.add_argument('--'+name, type=Path, required=True)
    for name in ('signing-key-id','tenant','executor','generation','task-root-identity'):
        issuer.add_argument('--'+name, required=True)
    receiver.add_argument('--origin', required=True)
    receiver.add_argument('--ca-file', required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        if args.channel_fd < 3:
            raise ValueError()
        with socket.socket(fileno=args.channel_fd) as stream:
            if stream.family != socket.AF_UNIX or stream.type != socket.SOCK_STREAM or stream.getsockname() or stream.getpeername():
                raise ValueError()
            stream.settimeout(5)
            if args.mode == 'receive':
                status = receive_one(stream, args.origin, args.ca_file, args.profile)
            else:
                from nexloop_eios.backend import open_backend
                tasks = DeliveryTasks(args.task_root, tenant=args.tenant, executor=args.executor, generation=args.generation,
                                      profile=args.profile, root_identity=args.task_root_identity)
                with open_backend(database_url=read_private_text(args.database_url_file, maximum=8192),
                                  artifact_root=args.artifact_root, signing_key_file=args.signing_key_file,
                                  signing_key_id=args.signing_key_id,pool_max_size=2) as backend:
                    ledger = backend.authenticate(read_private_text(args.service_credential_file, maximum=4096),world='real')
                    status = issue_one(ledger,tasks,stream)
        print(status)
        return 0
    except Exception:
        print('pending')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
