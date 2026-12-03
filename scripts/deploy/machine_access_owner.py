#!/usr/bin/env python3
"""Run one governed workbench machine access Action as the owner."""

import argparse
from datetime import datetime
import hashlib
import http.client
import json
import os
import re
import stat
import sys
from urllib.parse import urlsplit

from real_dispatch_switch import HttpsTransport, Refused, Workbench, read_private


CLIENT = r'[a-z][a-z0-9-]{2,62}'
CAPABILITY = r'[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+'
OBJECT_TYPE = r'[A-Z][A-Za-z0-9_]{0,63}'
KEY_ID = r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
KEY_PREFIX = r'[a-z2-7]{12}'
ISSUE = 'issue_machine_key'
REGISTER_OR_ACTIVATE = {'register_machine_client', 'activate_machine_client'}
AUTH = '/api/v1/workbench/auth'
NETWORK_ERRORS = (OSError, http.client.HTTPException, ValueError, RecursionError)
RESPONSE_LIMIT = 1048576


def matches(value, pattern):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def unique_list(value, pattern, limit):
    return (isinstance(value, list) and 1 <= len(value) <= limit
            and all(matches(item, pattern) for item in value) and len(set(value)) == len(value))


def valid_text(value, raw_limit, trimmed_limit):
    return isinstance(value, str) and len(value) <= raw_limit and 1 <= len(value.strip()) <= trimmed_limit


FIELDS = {
    'client_id': lambda v: matches(v, CLIENT),
    'capability': lambda v: matches(v, CAPABILITY),
    'object_types': lambda v: unique_list(v, OBJECT_TYPE, 32),
    'world': lambda v: v in ('real', 'test'),
    'scope': lambda v: unique_list(v, CAPABILITY, 64),
    'expires_in_days': lambda v: type(v) is int and 1 <= v <= 90,
    'key_id': lambda v: matches(v, KEY_ID),
    'reason': lambda v: valid_text(v, 500, 500),
    'display_name': lambda v: valid_text(v, 255, 120),
    'purpose': lambda v: valid_text(v, 500, 400),
}
# Keep in sync with workbench_actions_http.OPERATIONS and GoalGovernedActions.
OPERATIONS = {
    'grant_machine_capability': {'client_id', 'capability', 'object_types'},
    ISSUE: {'client_id', 'world', 'scope', 'expires_in_days'},
    'revoke_machine_grant': {'client_id', 'capability', 'reason'},
    'revoke_machine_key': {'key_id', 'reason'},
    'register_machine_client': {'client_id', 'display_name', 'purpose'},
    'activate_machine_client': {'client_id', 'reason'},
}


def unique_object(pairs):
    value = {}
    for name, item in pairs:
        if name in value:
            raise Refused('duplicate configuration field')
        value[name] = item
    return value


def load_config(path, allow_register):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.geteuid()):
            raise Refused('config must be a regular 0600 file owned by the caller')
        data = stream.read(65537)
    if len(data) > 65536:
        raise Refused('config too large')
    config = json.loads(data, object_pairs_hook=unique_object)
    if not isinstance(config, dict) or set(config) != {'operation', 'body'}:
        raise Refused('expected operation and body')
    operation, body = config['operation'], config['body']
    if not isinstance(operation, str) or operation not in OPERATIONS:
        raise Refused('unknown operation')
    if operation in REGISTER_OR_ACTIVATE and not allow_register:
        raise Refused('operation requires --allow-register')
    if not isinstance(body, dict) or set(body) != OPERATIONS[operation]:
        raise Refused('invalid Action fields')
    if not all(FIELDS[name](value) for name, value in body.items()) or len(json.dumps(body)) > 8192:
        raise Refused('invalid Action body')
    return operation, body


def idempotency_key(operation, body):
    # The workbench sets request_id to 'workbench-' + this header.
    intent = {'operation': operation, 'body': body, 'reason': body.get('reason', body.get('purpose'))}
    canonical = json.dumps(intent, sort_keys=True, separators=(',', ':'))
    return 'machine-owner-' + hashlib.sha256(canonical.encode()).hexdigest()


class OwnerTransport(HttpsTransport):
    def request(self, method, path, headers, body=None):
        connection = http.client.HTTPSConnection(self.host, self.port, timeout=self.timeout, context=self.context)
        try:
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            try:
                data = response.read(RESPONSE_LIMIT + 1)
            except (OSError, http.client.HTTPException):
                data = b''
            if response.length or len(data) > RESPONSE_LIMIT:
                data = b''
            # Preserve a login cookie even when its response body cannot be used.
            return response.status, response.getheaders(), data
        finally:
            connection.close()


class OwnerWorkbench(Workbench):
    def _call(self, method, path, body=None, extra=None):
        headers = {'Host': urlsplit(self.origin).netloc, **(extra or {})}
        return super()._call(method, path, body, headers)

    def login(self, username, password):
        status, body = self._call('POST', AUTH + '/login', {'username': username, 'password': password})
        if isinstance(body, dict) and matches(body.get('csrf_token'), r'[!-~]+'):
            self.csrf = body['csrf_token']
        return status, body

    def act(self, operation, body):
        return self._call('POST', '/api/v1/workbench/actions/' + operation, body,
                          {'X-CSRF-Token': self.csrf, 'Idempotency-Key': idempotency_key(operation, body)})

    def logout(self):
        if not self.cookie:
            return True
        try:
            if not self.csrf:
                # A truncated login response can leave a cookie without a CSRF token.
                try:
                    status, body = self._call('POST', AUTH + '/csrf')
                except NETWORK_ERRORS:
                    status, body = None, None
                if status == 200 and isinstance(body, dict) and matches(body.get('csrf_token'), r'[!-~]+'):
                    self.csrf = body['csrf_token']
            status, body = self._call('POST', AUTH + '/logout', extra={'X-CSRF-Token': self.csrf or ''})
            return status == 200 and isinstance(body, dict) and body.get('code') == 'logged_out'
        finally:
            self.cookie = self.csrf = None


def issued_metadata(result, body, status):
    prefix = result.get('key_prefix')
    scope = result.get('scope')
    expires = result.get('expires_at')
    if (result.get('replayed') is True or not matches(prefix, KEY_PREFIX) or not matches(result.get('key_id'), KEY_ID)
            or result.get('world') != body['world'] or not unique_list(scope, CAPABILITY, 64)
            or set(scope) != set(body['scope']) or not isinstance(expires, str)
            or datetime.fromisoformat(expires).tzinfo is None
            or not matches(result.get('key'), r'nxm_' + prefix + r'_[A-Za-z0-9_-]{43}')):
        raise ValueError('incomplete issuance response')
    return {'key_id': result['key_id'], 'prefix': prefix, 'expires_at': expires,
            'world': body['world'], 'scope': scope, 'status': status}


def run(workbench, username, password, operation, body, key_file):
    status, login = workbench.login(username, password)
    if status >= 500 or not isinstance(login, dict):
        return 'unknown', 1
    if status != 200 or login.get('restricted'):
        return {'status': status}, 1
    if not workbench.cookie or not workbench.csrf:
        return 'unknown', 1

    status, result = workbench.act(operation, body)
    if status >= 500 or not isinstance(result, dict):
        return 'unknown', 1
    if 400 <= status < 500:
        return {'status': status}, 1
    if status != 200:
        return 'unknown', 1
    if operation == ISSUE:
        # A replay cannot recover the one-time secret.
        metadata = issued_metadata(result, body, status)
        secret = result['key'].encode('ascii')
        if key_file.write(secret) != len(secret):
            raise OSError('short key output write')
        os.fsync(key_file.fileno())
        return metadata, 0
    field = 'key_id' if operation == 'revoke_machine_key' else 'client_id'
    replay = result.get('replayed') is True and result.get('operation') == operation
    if result.get(field) != body[field] and not replay:
        return 'unknown', 1
    return {'status': status}, 0


class ArgumentParser(argparse.ArgumentParser):
    def error(self, _message):
        # argparse normally echoes unrecognized arguments, including accidental secrets.
        raise Refused('invalid arguments (see --help)')


def main(argv=None, *, stdin=None):
    parser = ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--origin', required=True)
    parser.add_argument('--ca-file', required=True)
    parser.add_argument('--username-file', required=True)
    parser.add_argument('--password-stdin', action='store_true', required=True)
    parser.add_argument('--config', required=True)
    parser.add_argument('--key-out')
    parser.add_argument('--allow-register', action='store_true')

    key_file = None
    try:
        args = parser.parse_args(argv)
        operation, body = load_config(args.config, args.allow_register)
        if (operation == ISSUE) != (args.key_out is not None):
            raise Refused('--key-out is required for issue_machine_key and reserved for that operation')
        origin = urlsplit(args.origin)
        if origin.username is not None or origin.password is not None:
            raise Refused('origin must be an HTTPS origin without credentials')
        workbench = OwnerWorkbench(OwnerTransport(args.origin, args.ca_file), args.origin)
        username = read_private(args.username_file, 1024).strip()
        password = (sys.stdin if stdin is None else stdin).readline(1026).removesuffix('\n')
        if not 1 <= len(username) <= 1024 or not 1 <= len(password) <= 1024:
            raise Refused('username and stdin password must each be 1-1024 characters')
        if args.key_out is not None:
            # Reserve a new file before login so an existing path cannot cost a one-time secret.
            fd = os.open(args.key_out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            key_file = os.fdopen(fd, 'wb', buffering=0)
            os.fchmod(fd, 0o600)
    except (OSError, ValueError, RecursionError) as error:
        if key_file is not None:
            discard_output(key_file, args.key_out)
        if isinstance(error, Refused):
            detail = str(error)
        elif isinstance(error, FileExistsError):
            detail = 'key output already exists'
        else:
            detail = 'cannot read inputs or reserve key output'
        print(detail, file=sys.stderr)
        return 2

    stored = False
    try:
        output, code = run(workbench, username, password, operation, body, key_file)
        stored = key_file is not None and code == 0
    except NETWORK_ERRORS:
        output, code = 'unknown', 1
    finally:
        try:
            logged_out = workbench.logout()
        except NETWORK_ERRORS:
            logged_out = False
        if key_file is not None:
            if stored:
                key_file.close()
            else:
                discard_output(key_file, args.key_out)
    if not logged_out:
        print('logout failed', file=sys.stderr)
        code = 1
    print(output if isinstance(output, str) else json.dumps(output, sort_keys=True))
    return code


def discard_output(stream, path):
    """Remove the unused reservation if the path still names our file."""
    try:
        if os.path.samestat(os.fstat(stream.fileno()), os.lstat(path)):
            os.unlink(path)
    except OSError:
        print('could not remove unused key output', file=sys.stderr)
    finally:
        stream.close()


if __name__ == '__main__':
    sys.exit(main())
