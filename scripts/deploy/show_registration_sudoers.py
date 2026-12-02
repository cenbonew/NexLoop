#!/usr/bin/env python3
"""Render, check and parse the sudoers rule of the restricted registration read entry (deploy/release/show-registration.sudoers.template).

    show_registration_sudoers.py render --caller USER --tenant TENANT_ID --reader NAME              print the rule (install it as is)
    show_registration_sudoers.py check  --caller USER --tenant TENANT_ID --reader NAME --installed F   exit 0 when F's sha256 equals the
                                                                                                    render's, else 1

The template fixes everything but three deployment values: the calling Unix user, the tenant and the reader (the reader named in the
registration's `readers`). Each value must be one token sudoers reads literally (no space, comma, colon, equals sign, backslash,
wildcard or quote), so the rendered rule is still one fixed argv. Standard library only.
"""
import argparse
import hashlib
import re
import shlex
import sys
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[2] / 'deploy/release/show-registration.sudoers.template'
RUNAS = 'nexloop-release'
TOOLS = '/usr/local/lib/nexloop-release-tools'
ARGV = ('/usr/bin/python3', '-I', TOOLS + '/scripts/release/archive.py', 'show-registration', '--root', '/srv/nexloop/releases',
        '--allowed-signers', TOOLS + '/deploy/release/allowed_signers', '--tenant', '@TENANT_ID@', '--lane', 'operations', '--at', 'now',
        '--reader', '@READER@')
VALUES = {'caller': ('@CALLER@', re.compile(r'[a-z_][a-z0-9_-]{0,31}')),
          'tenant': ('@TENANT_ID@', re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}')),
          'reader': ('@READER@', re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}'))}
_ALIAS = re.compile(r'Cmnd_Alias (NEXLOOP_SHOW_REGISTRATION) = (.+)')
_SPEC = re.compile(r'(\S+) ALL = \(([^)]*)\) (NOPASSWD:) (NEXLOOP_SHOW_REGISTRATION)')


class Invalid(ValueError):
    pass


def render(*, caller, tenant, reader, template=None):
    text = (template if template is not None else TEMPLATE.read_text())
    for name, value in (('caller', caller), ('tenant', tenant), ('reader', reader)):
        token, pattern = VALUES[name]
        if not isinstance(value, str) or not pattern.fullmatch(value):
            raise Invalid(f'{name}: one literal token ({pattern.pattern})')
        if text.count(token) != 1:
            raise Invalid('template: ' + token + ' must appear exactly once')
        text = text.replace(token, value)
    return text


def parse(text):
    """{aliases: {name: argv}, specs: [(user, runas, tag, alias)], other: [lines]}: the rule's structure for review and tests."""
    aliases, specs, other = {}, [], []
    for line in text.splitlines():
        if not line.strip() or line.startswith('#'):
            continue
        if m := _ALIAS.fullmatch(line):
            aliases[m.group(1)] = shlex.split(m.group(2))
        elif m := _SPEC.fullmatch(line):
            specs.append(m.groups())
        else:
            other.append(line)
    return {'aliases': aliases, 'specs': specs, 'other': other}


def sha256(text):
    return hashlib.sha256(text.encode()).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('render', 'check'):
        p = sub.add_parser(name)
        for value in VALUES:
            p.add_argument('--' + value, required=True)
        if name == 'check':
            p.add_argument('--installed', required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        text = render(caller=args.caller, tenant=args.tenant, reader=args.reader)
    except Invalid as error:
        print('refused: ' + str(error), file=sys.stderr)
        return 2
    if args.command == 'render':
        sys.stdout.write(text)
        return 0
    installed = sha256(args.installed.read_text())
    print(f'rendered {sha256(text)} installed {installed}')
    return 0 if installed == sha256(text) else 1


if __name__ == '__main__':
    sys.exit(main())
