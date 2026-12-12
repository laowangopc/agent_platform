#!/usr/bin/env python3
"""Create the TEST_ONLY load users of a capacity measurement (Mock environments only).

  capacity-identities.py --env-file ENV --admin-username NAME --admin-password-file FILE --output DIR
                         [--count 100] [--prefix load] [--role BUSINESS_USER] [--compose-file F ...] [--core-url URL]

For each user: a Keycloak account in the `uap` realm (tenant of the administrator, random password, not temporary) and
a platform user with the given role bound to that account (POST /api/users as the administrator). Passwords go to
DIR/<username>.password (0600); DIR/identities.json lists {username, passwordFile} for capacity-check.py --identities.
Nothing secret is printed. Refuses live environments and existing usernames, so a second run cannot alter accounts.
"""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import urllib.parse

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from oidc_signin import sign_in  # noqa: E402
from release_common import Client  # noqa: E402

ROLES = {'BUSINESS_USER', 'OPERATOR'}


def env_values(path: Path) -> dict:
    values = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if line and not line.lstrip().startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip()
    return values


def private_file(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        stream.write(text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--env-file', required=True)
    parser.add_argument('--admin-username', required=True)
    parser.add_argument('--admin-password-file', required=True)
    parser.add_argument('--output', required=True, help='New directory for password files and identities.json')
    parser.add_argument('--count', type=int, default=100)
    parser.add_argument('--prefix', default='load')
    parser.add_argument('--role', default='BUSINESS_USER', choices=sorted(ROLES))
    parser.add_argument('--compose-file', action='append', help='Compose files in order (default: deploy/compose.yaml)')
    parser.add_argument('--core-url', help='Default: UAP_PUBLIC_STUDIO_URL (Core API through the gateway)')
    args = parser.parse_args(argv)
    if not 1 <= args.count <= 500 or not args.prefix.isascii() or not args.prefix.replace('-', '').isalnum() or len(args.prefix) > 20:
        parser.error('--count must be 1..500 and --prefix short alphanumeric')
    env_path = Path(args.env_file).resolve(strict=True)
    values = env_values(env_path)
    if values.get('UAP_DATA_MODE') != 'mock':
        parser.error('Load users are created only in Mock environments (UAP_DATA_MODE=mock)')
    studio = values.get('UAP_PUBLIC_STUDIO_URL', 'http://localhost:8080').rstrip('/')
    realm = values.get('UAP_PUBLIC_IDENTITY_URL', 'http://localhost:8180').rstrip('/') + '/realms/uap'
    output = Path(args.output)
    output.mkdir(mode=0o700, parents=False, exist_ok=False)
    admin_password = Path(args.admin_password_file).read_text(encoding='utf-8').strip()
    admin_token = sign_in(studio, realm, args.admin_username, admin_password)['token']
    core = Client(args.core_url or studio, timeout=60, token_source=lambda: admin_token)
    me = core.call('GET', '/api/me')
    if 'ADMIN' not in me.get('roles', []):
        parser.error('The administrator account must hold the platform ADMIN role')
    tenant = me['tenantId']
    names = [f'{args.prefix}-{n:03d}' for n in range(1, args.count + 1)]
    passwords = {name: secrets.token_urlsafe(18) for name in names}

    files = args.compose_file or ['deploy/compose.yaml']
    compose = ['docker', 'compose', '--env-file', str(env_path)] + [x for f in files for x in ('-f', str(ROOT / f))]
    kcadm, config = '/opt/keycloak/bin/kcadm.sh', '/tmp/uap-capacity-kcadm.config'
    # One shell in the Keycloak container: administrator password and user passwords arrive on stdin only.
    script = f'''set -eu
read -r admin
{kcadm} config credentials --config {config} --server http://127.0.0.1:8080 --realm master --user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$admin" >/dev/null
trap 'rm -f {config}' EXIT
while read -r name password; do
  if [ -n "$({kcadm} get users --config {config} -r uap -q exact=true -q username="$name" --fields id --format csv --noquotes)" ]; then
    echo "EXISTS $name"; exit 3
  fi
  printf '{{"username":"%s","enabled":true,"firstName":"TEST_ONLY","lastName":"%s","attributes":{{"tenant_id":["%s"]}}}}' "$name" "$name" "{tenant}" \\
    | {kcadm} create users --config {config} -r uap -f - >/dev/null 2>&1
  id=$({kcadm} get users --config {config} -r uap -q exact=true -q username="$name" --fields id --format csv --noquotes)
  {kcadm} set-password --config {config} -r uap --userid "$id" --new-password "$password"
  echo "CREATED $name $id"
done
'''
    if not all(c.isalnum() or c in '-_.' for c in tenant):
        parser.error('Unexpected tenant identifier')
    stdin = values.get('UAP_KEYCLOAK_ADMIN_PASSWORD', '') + '\n' + ''.join(f'{n} {passwords[n]}\n' for n in names)
    result = subprocess.run(compose + ['exec', '-T', 'keycloak', 'bash', '-c', script], input=stdin, capture_output=True, text=True)
    created = {}
    for line in result.stdout.splitlines():
        parts = line.split()
        if parts[:1] == ['CREATED'] and len(parts) == 3:
            created[parts[1]] = parts[2]
        elif parts[:1] == ['EXISTS']:
            raise SystemExit('Username already exists in the uap realm: ' + parts[1])
    if result.returncode or set(created) != set(names):
        raise SystemExit('Keycloak user creation failed: ' + (result.stderr.strip().splitlines() or ['unknown error'])[-1][:300])
    rows = []
    for name in names:
        core.call('POST', '/api/users', {'username': name, 'displayName': 'TEST_ONLY ' + name, 'roles': [args.role],
                                          'identity': {'issuer': realm, 'externalSubject': created[name]}})
        password_file = output / (name + '.password')
        private_file(password_file, passwords[name] + '\n')
        rows.append({'username': name, 'passwordFile': str(password_file)})
    private_file(output / 'identities.json', json.dumps(rows, indent=1) + '\n')
    print(json.dumps({'created': len(rows), 'role': args.role, 'identities': str(output / 'identities.json'),
                      'realm': urllib.parse.urlsplit(realm).netloc}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
