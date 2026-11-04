"""Project-scoped SSH transport. Credentials stay in the designated local private file."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
import time

import paramiko


def connect(path):
    config = json.loads(path.read_text(encoding='utf-8'))
    known_hosts = path.parent / 'server-known-hosts'
    client = paramiko.SSHClient()
    if known_hosts.exists():
        client.load_host_keys(str(known_hosts))

    class PinFirstUse(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, ssh, hostname, key):
            ssh.get_host_keys().add(hostname, key.get_name(), key)
            ssh.save_host_keys(str(known_hosts))

    client.set_missing_host_key_policy(PinFirstUse())
    client.connect(config['host'], port=int(config.get('port', 22)), username=config['username'],
                   password=config['password'], look_for_keys=False, allow_agent=False,
                   timeout=15, banner_timeout=15, auth_timeout=15)
    client.get_transport().set_keepalive(20)
    key = client.get_transport().get_remote_server_key()
    fingerprint = 'SHA256:' + base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip('=')
    return client, config, fingerprint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--connection', type=Path, default=Path('D:/CodexRuntime/yitong-universal-agent-platform/private/server-deploy.json'))
    parser.add_argument('--output', type=Path)
    sub = parser.add_subparsers(dest='action', required=True)
    command = sub.add_parser('exec')
    command.add_argument('script', type=Path)
    command.add_argument('--timeout', type=int, default=60)
    upload = sub.add_parser('upload')
    upload.add_argument('local', type=Path)
    upload.add_argument('remote')
    download = sub.add_parser('download')
    download.add_argument('remote')
    download.add_argument('local', type=Path)
    args = parser.parse_args()
    client, config, fingerprint = connect(args.connection)
    try:
        if args.action == 'exec':
            script = args.script.read_text(encoding='utf-8-sig')
            stdin, stdout, stderr = client.exec_command('bash -s', timeout=args.timeout)
            stdin.write(script)
            stdin.channel.shutdown_write()
            result = {'host': config['host'], 'hostKeyFingerprint': fingerprint,
                      'stdout': stdout.read().decode('utf-8', errors='replace'),
                      'stderr': stderr.read().decode('utf-8', errors='replace')}
            result['exitCode'] = stdout.channel.recv_exit_status()
        else:
            with client.open_sftp() as sftp:
                if args.action == 'upload':
                    sftp.put(str(args.local), args.remote, confirm=True)
                    size = args.local.stat().st_size
                else:
                    args.local.parent.mkdir(parents=True, exist_ok=True)
                    sftp.get(args.remote, str(args.local))
                    size = args.local.stat().st_size
            result = {'host': config['host'], 'hostKeyFingerprint': fingerprint, 'action': args.action,
                      'remote': args.remote, 'bytes': size, 'exitCode': 0}
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print(json.dumps(result, ensure_ascii=False))
        return result['exitCode']
    finally:
        client.close()


if __name__ == '__main__':
    raise SystemExit(main())
