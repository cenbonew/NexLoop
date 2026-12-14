"""One fixed APP_HOST sample on the connected systemd socket. No request body or command options."""
import json
import subprocess
import sys
from pathlib import Path

# Install this file and its imports together in the root-owned /opt tree. Run with -ISB.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'scripts/deploy'))
import oidc_drift_check as check  # noqa: E402


def sample():
    chain = check.output('nft', '-n', 'list', 'chain', 'inet', 'nexloop_stage', 'forward')
    containers = [check.api_container('nexloop-app', name) for name in ('api-1', 'api-2')]
    documents = [check.read_document(container) for container in containers]
    answers = {}
    if documents[0] and documents[0] == documents[1]:
        # The analyzer decides error precedence (empty allowlist, loaded rules, invalid endpoint).
        try:
            hosts = check.endpoint_hosts(documents[0]) or ()
        except (ValueError, TypeError, KeyError):
            hosts = ()
        for host in sorted(hosts):
            try:
                answers[host] = sorted(check.replica_resolver(containers, host))
            except (OSError, subprocess.SubprocessError, TypeError):
                # A missing answer raises KeyError only if analysis reaches this host.
                break
            if not answers[host]:
                break
    return {'chain': chain, 'documents': documents, 'answers': answers}


def main():
    try:
        result = sample()
    except ValueError as error:
        result = {'error': str(error) if str(error).startswith('oidc_') else 'oidc_configuration_invalid'}
    except (OSError, KeyError, TypeError, IndexError, subprocess.SubprocessError):
        result = {'error': 'oidc_inspection_failed'}
    print(json.dumps(result))


if __name__ == '__main__':
    main()
