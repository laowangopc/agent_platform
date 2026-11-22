from datetime import datetime, timezone
import json
from pathlib import Path
import re

from deploy_server import upload, execute
from remote_admin import connect

PROJECT = Path(__file__).resolve().parents[1]
RUNTIME = Path('D:/CodexRuntime/yitong-universal-agent-platform')


def main():
    release = (RUNTIME/'gap-completion-r3/current-release.txt').read_text().strip()
    manifest = json.loads((RUNTIME/'gap-completion-r3'/release/'package-manifest.json').read_text())
    previous = manifest['previousRelease']
    if release != manifest['release'] or not re.fullmatch(r'\d{8}T\d{6}Z-r3\.1', release):
        raise ValueError('Unexpected r3.1 release identifier')
    if not re.fullmatch(r'[A-Za-z0-9T.-]{8,80}', previous):
        raise ValueError('Invalid previous release identifier')
    result = {'release': release, 'previousRelease': previous,
              'status': 'PENDING', 'serviceActivationAttempted': False}
    ssh = None
    try:
        ssh, config, identity = connect(RUNTIME/'private/server-deploy.json')
        result['hostKeyFingerprint'] = identity
        check = execute(ssh, 'set -e\ntest -L /opt/yitong-uap/current\n'
                         'test "$(readlink -f /opt/yitong-uap/current)" = "/opt/yitong-uap/releases/' + previous + '/source"\n'
                         'systemctl is-active yitong-agent-api.service\n'
                         'systemctl is-active yitong-agent-gateway.service\n'
                         'systemctl is-active yitong-bank@bank-acceptance.service\n'
                         'systemctl is-active yitong-bank@small-loan.service\n'
                         'systemctl is-active yitong-product-studio.service\n')
        result['before'] = check
        if check['exitCode']: raise RuntimeError('Unexpected server deployment state; no activation attempted')
        with ssh.open_sftp() as transfer:
            upload(ssh, transfer, Path(manifest['releaseArchive']), '/opt/yitong-uap/incoming/gap-r3.1-release.tar.gz', manifest['releaseSha256'])
            upload(ssh, transfer, Path(manifest['privateArchive']), '/opt/yitong-uap/incoming/gap-r3.1-private.tar.gz', manifest['privateSha256'])
        result['serviceActivationAttempted'] = True
        installed = execute(ssh, (PROJECT/'legacy/upgrade-r3.1.sh').read_text(), timeout=240)
        result['installer'] = installed
        result['status'] = 'STARTED_REQUIRES_HTTP_VERIFICATION' if installed['exitCode'] == 0 else 'UPGRADE_FAILED'
    except Exception as exc:
        result.update(status='FAILED', failureType=type(exc).__name__, message=str(exc))
    finally:
        if ssh: ssh.close()
        output = RUNTIME/'gap-completion-r3'/('server-upgrade-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json')
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
        print(json.dumps({'status': result['status'], 'serviceActivationAttempted': result['serviceActivationAttempted'], 'evidence': str(output)}, ensure_ascii=False))
    return 0 if result['status'] == 'STARTED_REQUIRES_HTTP_VERIFICATION' else 1


if __name__ == '__main__': raise SystemExit(main())
