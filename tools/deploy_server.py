"""Resume the prepared server deployment using pinned SSH identity and verified artifacts."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shlex
import stat
import sys

from remote_admin import connect

PROJECT = Path(__file__).resolve().parents[1]
RUNTIME = Path('D:/CodexRuntime/yitong-universal-agent-platform')
REMOTE = '/opt/yitong-uap'


def digest(path, count=None):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        while count is None or count > 0:
            block = stream.read(1024 * 1024 if count is None else min(count, 1024 * 1024))
            if not block:
                break
            value.update(block)
            if count is not None:
                count -= len(block)
    return value.hexdigest()


def execute(ssh, text, timeout=90):
    stdin, stdout, stderr = ssh.exec_command('bash -s', timeout=timeout)
    stdin.write(text)
    stdin.channel.shutdown_write()
    output, errors = stdout.read().decode('utf-8', 'replace'), stderr.read().decode('utf-8', 'replace')
    code = stdout.channel.recv_exit_status()
    return {'exitCode': code, 'stdout': output, 'stderr': errors}


def remote_sha(ssh, path):
    result = execute(ssh, 'sha256sum -- ' + shlex.quote(path) + '\n', 30)
    if result['exitCode']:
        raise RuntimeError('Unable to read the remote artifact digest')
    return result['stdout'].split()[0]


def upload(ssh, sftp, source, destination, expected_sha):
    try:
        existing = sftp.lstat(destination)
    except FileNotFoundError:
        existing = None
    if existing:
        if not stat.S_ISREG(existing.st_mode):
            raise RuntimeError('Remote artifact is not an ordinary file')
        if remote_sha(ssh, destination) == expected_sha:
            return
        failed_input = source.with_name('release-first-upload-failed.tar.gz')
        if source.name != 'release.tar.gz' or not failed_input.exists() or existing.st_size > failed_input.stat().st_size:
            raise RuntimeError('An unexpected remote artifact was preserved without overwrite')
        if remote_sha(ssh, destination) != digest(failed_input, existing.st_size):
            raise RuntimeError('The remote fragment does not match the retained failed upload')
        previous = destination + '.first-upload-fragment-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        sftp.rename(destination, previous)
    partial = destination + '.' + expected_sha[:16] + '.partial'
    try:
        partial_info = sftp.lstat(partial)
        offset = partial_info.st_size
        if not stat.S_ISREG(partial_info.st_mode) or offset > source.stat().st_size or remote_sha(ssh, partial) != digest(source, offset):
            raise RuntimeError('Remote partial file failed prefix verification')
    except FileNotFoundError:
        offset = 0
    with source.open('rb') as local, sftp.open(partial, 'r+b' if offset else 'wb') as remote:
        local.seek(offset)
        remote.seek(offset)
        remote.set_pipelined(False)
        while block := local.read(64 * 1024):
            remote.write(block)
    sftp.chmod(partial, 0o600)
    if remote_sha(ssh, partial) != expected_sha:
        raise RuntimeError('Uploaded artifact failed full SHA256 verification')
    sftp.rename(partial, destination)


def main():
    release = (RUNTIME / 'deployment-tools/current-release.txt').read_text(encoding='utf-8').strip()
    artifacts = RUNTIME / 'deployment-tools' / release
    manifest = json.loads((artifacts / 'package-manifest.json').read_text(encoding='utf-8'))
    receipt = {'recordedAt': datetime.now(timezone.utc).isoformat(), 'release': release,
               'status': 'NOT_COMPLETED', 'activationAttempted': False}
    ssh = None
    try:
        ssh, config, fingerprint = connect(RUNTIME / 'private/server-deploy.json')
        receipt.update(host=config['host'], hostKeyFingerprint=fingerprint)
        check = execute(ssh, 'set -e\ntest -d /opt/yitong-uap/incoming\ntest ! -L /opt/yitong-uap\n'
                        'test ! -e /opt/yitong-uap/current\ntest ! -e /etc/systemd/system/yitong-agent-api.service\n')
        if check['exitCode']:
            receipt['preflight'] = check
            raise RuntimeError('Server checkpoint is not the expected initial deployment state')
        with ssh.open_sftp() as sftp:
            for name, key in [('release.tar.gz', 'releaseArchiveSha256'), ('private-bootstrap.tar.gz', 'privateArchiveSha256')]:
                source = artifacts / name
                if digest(source) != manifest[key]:
                    raise RuntimeError('Local artifact digest does not match its manifest')
                upload(ssh, sftp, source, REMOTE + '/incoming/' + name, manifest[key])
        receipt['artifactsVerified'] = True
        receipt['activationAttempted'] = True
        result = execute(ssh, (PROJECT / 'legacy/install-offline.sh').read_text(encoding='utf-8'), 120)
        receipt['installer'] = result
        receipt['status'] = 'SERVICE_STARTED_VERIFY_API_NEXT' if result['exitCode'] == 0 else 'INSTALLER_FAILED'
    except Exception as exc:
        receipt['failureType'] = type(exc).__name__
        receipt['message'] = str(exc)
    finally:
        if ssh:
            ssh.close()
        output = RUNTIME / 'evidence' / ('deployment-attempt-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json')
        output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print(json.dumps({'status': receipt['status'], 'activationAttempted': receipt['activationAttempted'],
                          'failureType': receipt.get('failureType'), 'evidence': str(output)}, ensure_ascii=False))
    return 0 if receipt['status'] == 'SERVICE_STARTED_VERIFY_API_NEXT' else 1


if __name__ == '__main__':
    raise SystemExit(main())
