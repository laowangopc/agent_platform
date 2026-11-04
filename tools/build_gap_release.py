"""Prepare the reproducible r3.1 source and separate private bootstrap archives."""
import argparse
from datetime import datetime, timezone, timedelta
from ipaddress import ip_address
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import sys
import tarfile

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.x509.oid import NameOID, ExtendedKeyUsageOID

PROJECT = Path(__file__).resolve().parents[1]
RUNTIME = Path('D:/CodexRuntime/yitong-universal-agent-platform')
PRIVATE = RUNTIME / 'private'


def add(package, name, raw, mode=0o644):
    entry = tarfile.TarInfo(name)
    entry.size, entry.mode = len(raw), mode
    package.addfile(entry, io.BytesIO(raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--previous-release', required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(PROJECT / 'tools'))
    from verify_source import verify
    source = verify()
    if source['status'] != 'PASS': raise ValueError('Current source verification failed')
    release = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-r3.1'
    work = RUNTIME / 'gap-completion-r3' / release
    work.mkdir()
    template = PROJECT / 'server/business_template'
    imported = json.loads((template / 'TEMPLATE-IMPORT.json').read_text(encoding='utf-8'))
    changed = []
    baseline = {item['path']: item['sha256'] for item in imported['files']}
    for path in sorted(template.rglob('*')):
        if not path.is_file() or '__pycache__' in path.parts or path.name in {'TEMPLATE-IMPORT.json', 'ADAPTER-CHANGES.json'}: continue
        name = path.relative_to(template).as_posix()
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if baseline.get(name) != digest:
            changed.append({'path': name, 'originalSha256': baseline.get(name), 'actualSha256': digest})
    (template / 'ADAPTER-CHANGES.json').write_text(json.dumps({'changes': changed,
        'reason': 'Explicit instance routing, CA and independent business administrator credentials; preserve platform partial state separately from original-report delivery',
        'originalTemplateModified': False}, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')

    roots = '/opt/yitong-uap'
    stage = {}
    for kind in ['acceptance-data', 'bank-platform', 'loan-data', 'loan-platform']:
        path = PRIVATE / ('r3-' + kind + '.txt')
        if not path.exists(): path.write_text('TEST_ONLY_' + secrets.token_urlsafe(32), encoding='utf-8')
    admin_passwords = {}
    for ident in ['bank-acceptance', 'small-loan']:
        path = PRIVATE / (ident + '-admin-password.txt')
        if not path.exists():
            try:
                with path.open('x', encoding='utf-8') as output:
                    output.write(secrets.token_urlsafe(36))
            except FileExistsError:
                pass
            path.chmod(0o600)
        password = path.read_text(encoding='utf-8-sig').strip()
        if len(password) < 24 or any(char.isspace() for char in password):
            raise ValueError('A per-instance administrator password file is empty or malformed')
        admin_passwords[ident] = password
    if admin_passwords['bank-acceptance'] == admin_passwords['small-loan']:
        raise ValueError('Business administrator passwords must be distinct')
    ca_key = serialization.load_pem_private_key((PRIVATE / 'tls-ca-key.pem').read_bytes(), password=None)
    ca = x509.load_pem_x509_certificate((PROJECT / 'server/certs/192.168.0.76-ca.pem').read_bytes())
    server_key = serialization.load_pem_private_key((PRIVATE / 'tls-server-key.pem').read_bytes(), password=None)
    now = datetime.now(timezone.utc)
    names = ['server02.dev.ares.ai.yitong', 'agent.yitong.test', 'acceptance.yitong.test', 'loan.yitong.test']
    certificate = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, '192.168.0.76')]))
        .issuer_name(ca.subject).public_key(server_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=10)).not_valid_after(now+timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address('192.168.0.76')), x509.IPAddress(ip_address('127.0.0.1')),
                                                  *[x509.DNSName(name) for name in names]]), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False).sign(ca_key, hashes.SHA256()))
    stage['gateway/tls-server-cert.pem'] = certificate.public_bytes(serialization.Encoding.PEM)+ca.public_bytes(serialization.Encoding.PEM)
    stage['gateway/tls-server-key.pem'] = (PRIVATE / 'tls-server-key.pem').read_bytes()
    stage['gateway/settings.json'] = json.dumps({'port': 8443, 'routes': {'192.168.0.76': 'http://127.0.0.1:18095',
        'server02.dev.ares.ai.yitong': 'http://127.0.0.1:18095', 'agent.yitong.test': 'http://127.0.0.1:18095',
        'acceptance.yitong.test': 'http://127.0.0.1:18096', 'loan.yitong.test': 'http://127.0.0.1:18097'},
        'tlsKeyFile': roots+'/shared/gateway/tls-server-key.pem', 'tlsCertFile': roots+'/shared/gateway/tls-server-cert.pem'}).encode()
    settings = json.loads((PRIVATE / 'server-settings.json').read_text(encoding='utf-8'))
    settings.update(port=18095, behindGateway=True, release=release, sourceSha256=source['sourceSha256'],
        publicOrigin='https://192.168.0.76:8443', allowedHosts=['192.168.0.76', '127.0.0.1', 'localhost', *names],
        mvpAssets={'originalRoot': roots+'/shared/originals', 'businessOrigins': ['http://127.0.0.1:18096', 'http://127.0.0.1:18097'],
                   'businessDataTokenFile': roots+'/shared/private/acceptance-data-token.txt'})
    stage['private/settings-r3.json'] = json.dumps(settings).encode()
    stage['private/acceptance-data-token.txt'] = (PRIVATE / 'r3-acceptance-data.txt').read_bytes()
    for ident, domain, label, port, prefix in [('bank-acceptance', 'bank_acceptance', '银承业务联调（合成数据）', 18096, 'bank'),
                                              ('small-loan', 'small_business_loan', '小微贷款技术样例（合成数据）', 18097, 'loan')]:
        base = roots+'/shared/business/'+ident
        stage['business/'+ident+'/private/instance.json'] = json.dumps({'id': ident+'-mvp', 'domain': domain,
            'title': label, 'runtime': base+'/data', 'port': port, 'version': '1.0.0', 'features': {'evaluation': True}}, ensure_ascii=False).encode()
        stage['business/'+ident+'/private/data-token.txt'] = (PRIVATE / ('r3-acceptance-data.txt' if prefix == 'bank' else 'r3-loan-data.txt')).read_bytes()
        stage['business/'+ident+'/private/platform-token.txt'] = (PRIVATE / ('r3-'+prefix+'-platform.txt')).read_bytes()
        stage['business/'+ident+'/private/admin-password.txt'] = (PRIVATE / (ident+'-admin-password.txt')).read_bytes()
        stage['business/'+ident+'/private/ca.pem'] = ca.public_bytes(serialization.Encoding.PEM)
        stage['business/'+ident+'/private/network.json'] = json.dumps({'id': ident+'-internal-network', 'version': '1',
            'internalOrigins': ['http://127.0.0.1:18095'], 'externalOrigins': [], 'proxyUrl': ''}).encode()
        stage['business/'+ident+'/private/settings.json'] = json.dumps({'instanceFile': base+'/private/instance.json',
            'runtime': base+'/data', 'port': port, 'dataTokenFile': base+'/private/data-token.txt',
            'platformTokenFile': base+'/private/platform-token.txt', 'caFile': base+'/private/ca.pem',
            'networkPolicyFile': base+'/private/network.json',
            'adminPasswordFile': base+'/private/admin-password.txt'}).encode()
    originals = Path('E:/WeChat_Data/xwechat_files/wxid_rgyksxv1g1yn12_703a/msg/file/2026-11/skills')
    for directory in ['bank-acceptance-review-v1-1', 'bank_acceptance-v1.1.0']:
        for path in sorted((originals / directory).rglob('*')):
            if not path.is_file(): continue
            if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0)&0x400: raise ValueError('Linked original input')
            stage['originals/'+path.relative_to(originals).as_posix()] = path.read_bytes()
    private_archive = PRIVATE / (release+'-bootstrap.tar.gz')
    with tarfile.open(private_archive, 'w:gz') as package:
        for name, raw in stage.items(): add(package, name, raw, 0o600)

    known = [(PRIVATE/name).read_bytes().strip() for name in ['model-api-key.txt', 'api-admin-token.txt', 'api-business-token.txt',
                                                              'bank-acceptance-admin-password.txt', 'small-loan-admin-password.txt']]
    files = []
    with tarfile.open(work / 'release.tar.gz', 'w:gz') as package:
        for directory, children, names in os.walk(PROJECT, followlinks=False):
            children[:] = sorted(name for name in children if name not in {'.git', '__pycache__', '.pytest_cache'})
            for name in sorted(names):
                path = Path(directory)/name
                if path.name in {'SESSION-MANIFEST.json', 'ARCHIVE-RECEIPT.json', 'SERVER-ARCHIVE-RECEIPT.json'}: continue
                raw = path.read_bytes()
                if any(secret and secret in raw for secret in known): raise ValueError('Credential found in source')
                relative = 'source/'+path.relative_to(PROJECT).as_posix()
                add(package, relative, raw)
                files.append({'path': relative, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
        for path in sorted((RUNTIME / 'deployment-tools/wheelhouse').glob('*.whl')):
            raw = path.read_bytes(); relative = 'wheelhouse/'+path.name; add(package, relative, raw)
            files.append({'path': relative, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
        record = {'release': release, 'previousRelease': args.previous_release,
                  'profile': 'MVP_GAP_COMPLETION_CANDIDATE', 'productSourceSha256': source['sourceSha256'],
                  'differences': ['Systemd replaces uninstalled Compose runtime', 'Enterprise DNS pending; .test host routes verifiable with explicit resolver map',
                                  'Real proxy configuration and cloud model validation pending', 'Missing business facts remain PARTIAL',
                                  'Business administrator passwords are independently provisioned in protected private files'], 'files': files}
        add(package, 'RELEASE.json', json.dumps(record, ensure_ascii=False, indent=2).encode())
    (work/'RELEASE.json').write_text(json.dumps(record, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    manifest = {'release': release, 'previousRelease': args.previous_release,
                'releaseArchive': str(work/'release.tar.gz'), 'privateArchive': str(private_archive),
                'releaseSha256': hashlib.sha256((work/'release.tar.gz').read_bytes()).hexdigest(),
                'privateSha256': hashlib.sha256(private_archive.read_bytes()).hexdigest(), 'privateArchiveNotForFormalArchive': True}
    (work/'package-manifest.json').write_text(json.dumps(manifest, indent=2)+'\n', encoding='utf-8')
    (RUNTIME/'gap-completion-r3/current-release.txt').write_text(release)
    print(json.dumps({'release': release, 'sourceAndWheelFiles': len(files), 'releaseMiB': round((work/'release.tar.gz').stat().st_size/1024**2, 2),
                      'privateOriginalsTransferredSeparately': True, 'credentialPrinted': False}))


if __name__ == '__main__': main()
