"""Fresh UAP deployment on the selected shared host; no existing business targets."""
from __future__ import annotations
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import tarfile
import time

from ipaddress import ip_address

PROJECT = Path(__file__).resolve().parents[1]
RUNTIME = Path('D:/CodexRuntime/yitong-universal-agent-platform')
WORK = RUNTIME/'shared-host-12422121078'
PRIVATE = RUNTIME/'private/shared-host-12422121078'
HOST = '124.221.210.78'
REMOTE = '/opt/yitong-uap'
IMAGE = 'caddy@sha256:4c6e91c6ed0e2fa03efd5b44747b625fec79bc9cd06ac5235a779726618e530d'
KEY_SOURCE = Path('D:/codex-home/sessions/2026/11/04/rollout-2026-11-04T08-52-23-01a1a40a-f1bb-7133-af20-3ac6f4ab9b1a.jsonl')

def stamp(): return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
def sha(raw): return hashlib.sha256(raw).hexdigest()
def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def authorized_pem_from_record(item):
    payload=item.get('payload',{})
    if item.get('type')=='response_item' and payload.get('type')=='message' and payload.get('role')=='user':
        message='\n'.join(c.get('text','') for c in payload.get('content',[]) if c.get('type')=='input_text')
    elif item.get('type')=='event_msg' and payload.get('type')=='user_message':
        message=payload.get('message','')
    else: return None
    if HOST not in message: return None
    match=re.search(r'-----BEGIN RSA PRIVATE KEY-----[\s\S]*?-----END RSA PRIVATE KEY-----',message)
    return match.group(0) if match else None

def connect():
    import paramiko
    pem = None
    for line in KEY_SOURCE.open(encoding='utf-8'):
        pem=authorized_pem_from_record(json.loads(line))
        if pem: break
    if pem is None: raise ValueError('Authorized key was not found in designated source chat')
    key=paramiko.RSAKey.from_private_key(io.StringIO(pem))
    client=paramiko.SSHClient()
    client.load_host_keys(str(Path('C:/Users/Xiaoniba/.ssh/known_hosts')))
    client.set_missing_host_key_policy(paramiko.RejectPolicy())
    client.connect(HOST,username='ubuntu',pkey=key,look_for_keys=False,allow_agent=False,
                   timeout=15,banner_timeout=15,auth_timeout=15)
    client.get_transport().set_keepalive(20)
    return client

def run(ssh, script, sudo=False, timeout=60):
    stdin,stdout,stderr=ssh.exec_command(('sudo -n ' if sudo else '')+'bash -s',timeout=timeout)
    stdin.write(script); stdin.channel.shutdown_write()
    channel=stdout.channel; out=bytearray(); err=bytearray(); started=time.monotonic()
    while True:
        while channel.recv_ready(): out.extend(channel.recv(65536))
        while channel.recv_stderr_ready(): err.extend(channel.recv_stderr(65536))
        if channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready(): break
        if time.monotonic()-started>timeout:
            channel.close(); raise TimeoutError('Remote operation timed out; preserve checkpoints')
        time.sleep(.03)
    return {'exitCode':channel.recv_exit_status(),'stdout':out.decode('utf-8','replace'),'stderr':err.decode('utf-8','replace')}

AUDIT = r'''
python3 - <<'PY'
import hashlib,json,pathlib,socket,subprocess
def command(args): return subprocess.check_output(args,text=True)
ids=command(['docker','ps','-aq']).split()
items=json.loads(command(['docker','inspect',*ids])) if ids else []
containers=[]; config=[]
for c in items:
    name=c['Name'].lstrip('/')
    if name.startswith('yitong-uap-'): continue
    containers.append({'id':c['Id'],'name':name,'image':c['Config']['Image'],'imageId':c['Image'],
        'state':c['State']['Status'],'startedAt':c['State']['StartedAt'],'restartCount':c['RestartCount'],
        'ports':c['NetworkSettings']['Ports'],'networks':sorted(c['NetworkSettings']['Networks']),
        'mounts':sorted([{'source':m['Source'],'destination':m['Destination'],'rw':m['RW']} for m in c['Mounts']],key=lambda m:m['destination'])})
    for m in c['Mounts']:
        if m['Destination']=='/etc/caddy/Caddyfile':
            p=pathlib.Path(m['Source'])
            if p.is_file(): config.append({'container':name,'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
ports={}
for port in (9443,18094,18095,18096,18097):
    try:
        with socket.socket() as probe: probe.bind(('0.0.0.0',port))
        ports[str(port)]=True
    except OSError: ports[str(port)]=False
print(json.dumps({'containers':sorted(containers,key=lambda c:c['name']),'configs':sorted(config,key=lambda c:c['container']),
    'portsAvailable':ports,'rootExists':pathlib.Path('/opt/yitong-uap').exists(),
    'meminfo':pathlib.Path('/proc/meminfo').read_text(),'disk':command(['df','-B1','/']),
    'cachedImage':json.loads(command(['docker','image','inspect','IMAGE_REF']))[0]['Id']}))
PY
'''.replace('IMAGE_REF',IMAGE)

def audit(ssh):
    result=run(ssh,AUDIT,sudo=True)
    if result['exitCode']: raise RuntimeError('Read-only metadata capture failed: '+result['stderr'][-500:])
    return json.loads(result['stdout'])

def add(package,name,raw,mode=0o644):
    rel=Path(name)
    if rel.is_absolute() or '..' in rel.parts or '\\' in name: raise ValueError('Invalid archive path')
    info=tarfile.TarInfo(name); info.size=len(raw); info.mode=mode
    package.addfile(info,io.BytesIO(raw))

def prepare():
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
    from verify_source import verify
    if (WORK/'current-release.txt').exists() or (PRIVATE/'tls-ca-key.pem').exists():
        raise ValueError('A prepared bootstrap already exists; preserve active credentials and reuse its manifest')
    source=verify()
    if source['status']!='PASS': raise ValueError('Product source verification failed')
    release=stamp()+'-shared-r1'
    work=WORK/release; work.mkdir(parents=True)
    PRIVATE.mkdir(parents=True,exist_ok=True)
    # Original inputs stay in the already protected, verified project bootstrap.
    old=RUNTIME/'gap-completion-r3/20261103T175457Z-r3.1/package-manifest.json'
    prior=json.loads(old.read_text())
    package=Path(prior['privateArchive'])
    if sha(package.read_bytes())!=prior['privateSha256']: raise ValueError('Original-input archive SHA mismatch')
    stage={}
    with tarfile.open(package) as archive:
        for member in archive.getmembers():
            if member.name.startswith('originals/') and member.isfile(): stage[member.name]=archive.extractfile(member).read()
    now=datetime.now(timezone.utc)
    ca_key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    server_key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    ca_name=x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,'Yitong UAP shared-host test CA')])
    ca=(x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now-timedelta(minutes=5))
        .not_valid_after(now+timedelta(days=3650)).add_extension(x509.BasicConstraints(ca=True,path_length=0),True)
        .add_extension(x509.KeyUsage(digital_signature=True,key_encipherment=False,content_commitment=False,
          data_encipherment=False,key_agreement=False,key_cert_sign=True,crl_sign=True,encipher_only=None,decipher_only=None),True)
        .sign(ca_key,hashes.SHA256()))
    names=['agent.yitong.test','acceptance.yitong.test','loan.yitong.test','localhost']
    cert=(x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME,HOST)]))
        .issuer_name(ca.subject).public_key(server_key.public_key()).serial_number(x509.random_serial_number())
        .not_valid_before(now-timedelta(minutes=5)).not_valid_after(now+timedelta(days=365))
        .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ip_address(HOST)),x509.IPAddress(ip_address('127.0.0.1')),
            *[x509.DNSName(n) for n in names]]),False)
        .add_extension(x509.BasicConstraints(ca=False,path_length=None),True)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]),False).sign(ca_key,hashes.SHA256()))
    pem=lambda key:key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
    (PRIVATE/'tls-ca-key.pem').write_bytes(pem(ca_key))
    ca_raw=ca.public_bytes(serialization.Encoding.PEM)
    (PRIVATE/'ca.pem').write_bytes(ca_raw)
    public_ca=PROJECT/'server/certs/124.221.210.78-ca.pem'; public_ca.write_bytes(ca_raw)
    stage['gateway/tls-server-key.pem']=pem(server_key)
    stage['gateway/tls-server-cert.pem']=cert.public_bytes(serialization.Encoding.PEM)+ca_raw
    secret_values=[]
    def secret(local_name,remote_name):
        value=secrets.token_urlsafe(36)
        (PRIVATE/local_name).write_text(value,encoding='utf-8')
        stage[remote_name]=value.encode(); secret_values.append(value.encode()); return value
    for name in ['admin-token','tool-token','fixture-model-token']:
        secret(name+'.txt','private/'+name+'.txt')
    model_key=(RUNTIME/'private/model-api-key.txt').read_bytes().strip()
    secret_values.append(model_key); stage['private/model-api-key.txt']=model_key
    old_settings=json.loads((RUNTIME/'private/server-settings.json').read_text())
    settings={k:old_settings[k] for k in ('model','modelBaseUrl','modelParameters') if k in old_settings}
    settings.update(release=release,sourceSha256=source['sourceSha256'],behindGateway=True,port=18095,fixturePort=18094,
        publicOrigin=f'https://{HOST}:9443',allowedHosts=[HOST,'127.0.0.1',*names],dataRoot=REMOTE+'/shared/data',
        modelApiKeyFile=REMOTE+'/shared/private/model-api-key.txt',adminTokenFile=REMOTE+'/shared/private/admin-token.txt',
        toolTokenFile=REMOTE+'/shared/private/tool-token.txt',fixtureModelTokenFile=REMOTE+'/shared/private/fixture-model-token.txt',
        mvpAssets={'originalRoot':REMOTE+'/shared/originals','businessOrigins':['http://127.0.0.1:18096','http://127.0.0.1:18097'],
                   'businessDataTokenFile':REMOTE+'/shared/private/acceptance-data-token.txt'})
    stage['private/settings.json']=json.dumps(settings,ensure_ascii=False).encode()
    for ident,domain,title,port in [('bank-acceptance','bank_acceptance','银承业务联调（TEST_ONLY 合成数据）',18096),
                                    ('small-loan','small_business_loan','小微贷款联调（TEST_ONLY 合成数据）',18097)]:
        base=REMOTE+'/shared/business/'+ident; prefix='business/'+ident+'/private/'
        token=secret(ident+'-data-token.txt',prefix+'data-token.txt')
        if ident=='bank-acceptance': stage['private/acceptance-data-token.txt']=token.encode()
        secret(ident+'-platform-token.txt',prefix+'platform-token.txt')
        secret(ident+'-admin-password.txt',prefix+'admin-password.txt')
        instance={'id':ident+'-mvp','domain':domain,'title':title,'runtime':base+'/data','port':port,
                  'version':'1.0.0','features':{'evaluation':True}}
        body={'instanceFile':base+'/private/instance.json','runtime':base+'/data','port':port,
              **{key:base+'/private/'+file for key,file in [('dataTokenFile','data-token.txt'),
                  ('platformTokenFile','platform-token.txt'),('adminPasswordFile','admin-password.txt'),
                  ('caFile','ca.pem'),('networkPolicyFile','network.json')]}}
        stage[prefix+'settings.json']=json.dumps(body).encode()
        stage[prefix+'instance.json']=json.dumps(instance,ensure_ascii=False).encode()
        stage[prefix+'ca.pem']=ca_raw
        stage[prefix+'network.json']=json.dumps({'id':ident+'-internal','version':'1',
            'internalOrigins':['http://127.0.0.1:18095'],'externalOrigins':[],'proxyUrl':''}).encode()
    caddy='''{
    admin off
    auto_https off
    servers {
        protocols h1 h2
    }
}
:9443 {
    tls /etc/caddy/tls-server-cert.pem /etc/caddy/tls-server-key.pem
    @agent host HOST_IP 127.0.0.1 localhost agent.yitong.test
    handle @agent {
        reverse_proxy 127.0.0.1:18095
    }
    @acceptance host acceptance.yitong.test
    handle @acceptance {
        reverse_proxy 127.0.0.1:18096
    }
    @loan host loan.yitong.test
    handle @loan {
        reverse_proxy 127.0.0.1:18097
    }
    handle {
        respond "Unregistered UAP hostname" 421
    }
}
'''.replace('HOST_IP',HOST)
    # Host networking reaches private loopback backends without joining a business network.
    compose={'services':{'gateway':{'image':IMAGE,'pull_policy':'never','container_name':'yitong-uap-gateway',
        'network_mode':'host','user':'${YITONG_GATEWAY_UID}:${YITONG_GATEWAY_GID}',
        'restart':'unless-stopped','read_only':True,'cap_drop':['ALL'],'cap_add':['NET_BIND_SERVICE'],
        'security_opt':['no-new-privileges:true'],
        'cpus':.25,'mem_limit':'256m','pids_limit':128,
        'volumes':[f'{REMOTE}/shared/gateway/{name}:/etc/caddy/{name}:ro' for name in ['Caddyfile','tls-server-cert.pem','tls-server-key.pem']],
        'tmpfs':['/tmp:rw,noexec,nosuid,mode=1777','/data:rw,noexec,nosuid,mode=1777','/config:rw,noexec,nosuid,mode=1777'],
        'logging':{'driver':'local','options':{'max-size':'10m','max-file':'2'}}}}}
    stage['gateway/Caddyfile']=caddy.encode()
    stage['gateway/compose.yaml']=json.dumps(compose,indent=2).encode()
    private_archive=PRIVATE/(release+'-bootstrap.tar.gz')
    with tarfile.open(private_archive,'w:gz') as archive:
        for name,raw in stage.items(): add(archive,name,raw,0o600)
    for path in PRIVATE.iterdir():
        if path.is_file(): path.chmod(0o600)
    files=[]
    with tarfile.open(work/'release.tar.gz','w:gz') as archive:
        def put(name,raw):
            if any(value and value in raw for value in secret_values): raise ValueError('Secret found in public source')
            add(archive,name,raw); files.append({'path':name,'bytes':len(raw),'sha256':sha(raw)})
        for folder,dirs,names2 in os.walk(PROJECT,followlinks=False):
            dirs[:]=sorted(n for n in dirs if n not in {'.git','__pycache__','.pytest_cache','node_modules'})
            for name in sorted(names2):
                path=Path(folder)/name
                if name in {'SESSION-MANIFEST.json','ARCHIVE-RECEIPT.json','SERVER-ARCHIVE-RECEIPT.json'}: continue
                if path.is_symlink() or getattr(path.lstat(),'st_file_attributes',0)&0x400: raise ValueError('Linked source input')
                put('source/'+path.relative_to(PROJECT).as_posix(),path.read_bytes())
        for path in sorted((RUNTIME/'deployment-tools/wheelhouse').glob('*.whl')): put('wheelhouse/'+path.name,path.read_bytes())
        import ensurepip
        pip_wheel=next((Path(ensurepip.__file__).parent/'_bundled').glob('pip-*.whl'))
        put('wheelhouse/'+pip_wheel.name,pip_wheel.read_bytes())
        release_record={'release':release,'sourceSha256':source['sourceSha256'],'host':HOST,
            'scope':'Agent API and two new TEST_ONLY business instances; proxy and real model deferred','files':files}
        add(archive,'RELEASE.json',json.dumps(release_record,ensure_ascii=False,indent=2).encode())
    manifest={'release':release,'host':HOST,'releaseSha256':sha((work/'release.tar.gz').read_bytes()),
        'privateSha256':sha(private_archive.read_bytes()),'privateArchive':str(private_archive),
        'sourceSha256':source['sourceSha256'],'privateArchiveNotForFormalArchive':True}
    write(work/'DEPLOYMENT.json',manifest)
    write(work/'RELEASE.json',release_record)
    (WORK/'current-release.txt').write_text(release)
    print(json.dumps({'release':release,'files':len(files),'archiveMiB':round((work/'release.tar.gz').stat().st_size/1024**2,2),'secretsPrinted':False}))

def deploy():
    from deploy_server import upload
    release=(WORK/'current-release.txt').read_text().strip(); work=WORK/release
    manifest=json.loads((work/'DEPLOYMENT.json').read_text())
    receipt={'release':release,'host':HOST,'status':'NOT_STARTED','serverMutationsPerformed':False}
    ssh=connect(); before=None
    try:
        before=audit(ssh); write(work/'before.json',before)
        if before['rootExists'] or not all(before['portsAvailable'].values()):
            raise ValueError('Fresh-install preflight failed; preserve existing resources')
        pre=run(ssh,'set -e\ninstall -d -m 0711 /opt/yitong-uap\ninstall -d -m 0700 -o ubuntu -g ubuntu /opt/yitong-uap/incoming\n',sudo=True)
        receipt['serverMutationsPerformed']=True
        if pre['exitCode']: raise RuntimeError('UAP directory preparation failed')
        with ssh.open_sftp() as sftp:
            for path,name,expected in [(work/'release.tar.gz','release.tar.gz',manifest['releaseSha256']),
                                       (Path(manifest['privateArchive']),'private.tar.gz',manifest['privateSha256'])]:
                if sha(path.read_bytes())!=expected: raise ValueError('Local archive SHA mismatch')
                upload(ssh,sftp,path,REMOTE+'/incoming/'+name,expected)
            with sftp.open(REMOTE+'/incoming/DEPLOYMENT.json','wx') as stream: stream.write(json.dumps(manifest))
            sftp.chmod(REMOTE+'/incoming/DEPLOYMENT.json',0o600)
        receipt['installation']=run(ssh,(PROJECT/'server/shared-host-install.sh').read_text(encoding='utf-8'),sudo=True,timeout=240)
        receipt['status']='STARTED_REQUIRES_VERIFICATION' if receipt['installation']['exitCode']==0 else 'INSTALL_FAILED'
    except Exception as exc:
        receipt.update(status='FAILED',failureType=type(exc).__name__,message=str(exc))
    finally:
        try:
            after=audit(ssh); write(work/'after.json',after)
            if before is not None:
                receipt['businessMetadataUnchanged']=before['containers']==after['containers'] and before['configs']==after['configs']
                receipt['protectedContainers']=len(before['containers'])
        finally:
            ssh.close(); write(work/('install-'+stamp()+'.json'),receipt)
    print(json.dumps({k:v for k,v in receipt.items() if k!='installation'},ensure_ascii=False))
    if receipt['status']!='STARTED_REQUIRES_VERIFICATION': raise SystemExit(1)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','deploy','audit'])
    action=parser.parse_args().action
    if action=='prepare': prepare()
    elif action=='deploy': deploy()
    else:
        ssh=connect()
        try:
            result=audit(ssh); output=WORK/('audit-'+stamp()+'.json'); write(output,result)
            print(json.dumps({'containers':len(result['containers']),'portsAvailable':result['portsAvailable'],
                'rootExists':result['rootExists'],'evidence':str(output)}))
        finally: ssh.close()
