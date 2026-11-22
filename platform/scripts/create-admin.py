#!/usr/bin/env python3
"""Create the first platform administrator of a fresh deployment.

  create-admin.py --env-file ENV --username NAME --tenant TENANT [--first-name N --last-name N] [--password-file FILE] [--compose-file F ...]

Steps (all against this deployment's own Keycloak and Core; nothing else is touched):
  1. create the user in the `uap` realm with the tenant attribute and a temporary password
     (the user must change it at first sign-in);
  2. write UAP_BOOTSTRAP_ADMIN_ISSUER / UAP_BOOTSTRAP_ADMIN_SUBJECT into the environment file;
  3. recreate Core so the first sign-in of exactly this identity becomes the platform administrator.

The temporary password is written to --password-file (mode 0600, default: next to the environment file) and is
never printed. Run it once; later administrators are assigned in the platform (治理 → 用户).
"""
from __future__ import annotations
import argparse, json, os, re, secrets, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fail(message):
    raise SystemExit(message)


def env_values(path: Path) -> dict:
    values = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if line and not line.lstrip().startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip()
    return values


def set_env(path: Path, updates: dict) -> None:
    lines, seen = [], set()
    for line in path.read_text(encoding='utf-8').splitlines():
        key = line.split('=', 1)[0].strip() if '=' in line and not line.lstrip().startswith('#') else None
        if key in updates:
            lines.append(f'{key}={updates[key]}'); seen.add(key)
        else:
            lines.append(line)
    lines += [f'{key}={value}' for key, value in updates.items() if key not in seen]
    temporary = path.with_name(path.name + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as stream:
        stream.write('\n'.join(lines) + '\n')
    os.replace(temporary, path)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--env-file', required=True, type=Path)
    parser.add_argument('--username', required=True)
    parser.add_argument('--tenant', required=True)
    parser.add_argument('--password-file', type=Path)
    parser.add_argument('--first-name', default='')
    parser.add_argument('--last-name', default='')
    parser.add_argument('--compose-file', action='append', help='Compose files in order (default: deploy/compose.yaml)')
    args = parser.parse_args(argv)
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.@-]{0,99}', args.username):
        fail('Username may contain letters, digits, dot, underscore, at sign and hyphen')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}', args.tenant):
        fail('Tenant may contain letters, digits, dot, underscore and hyphen')
    env_path = args.env_file.expanduser().resolve(strict=True)
    # Compose resolves the credential files from <env>.secrets (written by deploy_tool / uapctl from the same file).
    os.environ.setdefault('UAP_SECRETS_DIR', str(env_path) + '.secrets')
    values = env_values(env_path)
    if values.get('UAP_BOOTSTRAP_ADMIN_SUBJECT'):
        fail('A bootstrap administrator is already configured; assign further administrators in the platform')
    password_file = (args.password_file or env_path.with_name(env_path.name + '.admin-password')).expanduser().absolute()
    if password_file.exists():
        fail('Refusing to overwrite an existing password file')
    files = args.compose_file or ['deploy/compose.yaml']
    compose = ['docker', 'compose', '--env-file', str(env_path)] + [x for f in files for x in ('-f', str(ROOT / f))]

    def keycloak(*command, stdin=None):
        result = subprocess.run(compose + ['exec', '-T', 'keycloak', *command], input=stdin, capture_output=True, text=True)
        if result.returncode:
            fail('Keycloak command failed: ' + (result.stderr.strip().splitlines() or ['unknown error'])[-1][:300])
        return result.stdout

    kcadm, config = '/opt/keycloak/bin/kcadm.sh', '/tmp/uap-kcadm.config'
    admin_password = values.get('UAP_KEYCLOAK_ADMIN_PASSWORD') or fail('UAP_KEYCLOAK_ADMIN_PASSWORD is missing from the environment file')
    # The Keycloak administrator password is passed on stdin of a shell inside the container, never on a command line.
    keycloak('bash', '-c', f'read -r secret; {kcadm} config credentials --config {config} --server http://127.0.0.1:8080 --realm master '
             f'--user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$secret" >/dev/null', stdin=admin_password + '\n')
    try:
        existing = json.loads(keycloak(kcadm, 'get', 'users', '--config', config, '-r', 'uap', '-q', 'exact=true', '-q', 'username=' + args.username) or '[]')
        if existing:
            fail('A user with this username already exists in the uap realm')
        user = {'username': args.username, 'enabled': True, 'attributes': {'tenant_id': [args.tenant]},
                'requiredActions': ['UPDATE_PASSWORD']}
        if args.first_name:
            user['firstName'] = args.first_name
        if args.last_name:
            user['lastName'] = args.last_name
        keycloak(kcadm, 'create', 'users', '--config', config, '-r', 'uap', '-f', '-', stdin=json.dumps(user))
        created = json.loads(keycloak(kcadm, 'get', 'users', '--config', config, '-r', 'uap', '-q', 'exact=true', '-q', 'username=' + args.username))
        subject = created[0]['id']
        password = secrets.token_urlsafe(18)
        keycloak('bash', '-c', f'read -r secret; {kcadm} set-password --config {config} -r uap --userid {subject} --new-password "$secret" --temporary',
                 stdin=password + '\n')
    finally:
        subprocess.run(compose + ['exec', '-T', 'keycloak', 'rm', '-f', config], capture_output=True)
    fd = os.open(password_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        stream.write(password + '\n')
    issuer = values.get('UAP_PUBLIC_IDENTITY_URL', 'http://localhost:8180').rstrip('/') + '/realms/uap'
    set_env(env_path, {'UAP_BOOTSTRAP_ADMIN_ISSUER': issuer, 'UAP_BOOTSTRAP_ADMIN_SUBJECT': subject})
    result = subprocess.run(compose + ['up', '-d', '--no-build', '--no-deps', 'core'], capture_output=True, text=True)
    if result.returncode:
        fail('User created, but Core could not be recreated: ' + (result.stderr.strip().splitlines() or ['unknown error'])[-1][:300])
    print(json.dumps({'username': args.username, 'tenant': args.tenant, 'subject': subject, 'issuer': issuer,
                      'temporaryPasswordFile': str(password_file), 'passwordPrinted': False,
                      'next': 'Sign in once with the temporary password and set a new one; that sign-in becomes the platform administrator.'},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
