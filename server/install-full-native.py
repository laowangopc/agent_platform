"""Install only explicitly named UAP units; leave all existing business units untouched."""
import hashlib, json, os, pathlib, pwd, shutil, subprocess, sys
ROOT=pathlib.Path('/opt/yitong-uap/full');STATE=ROOT/'shared';PRIVATE=STATE/'private';SOURCE=pathlib.Path(sys.argv[1])
if not SOURCE.is_relative_to(ROOT/'releases'):raise RuntimeError('Unexpected source root')
def command(*args):return subprocess.run(args,check=True,capture_output=True,text=True)
def save(path,value,mode=0o600):path.write_text(value,encoding='utf-8');path.chmod(mode)
try:user=pwd.getpwnam('yitong-uap-full')
except KeyError:
 command('useradd','--system','--no-create-home','--home-dir',str(STATE),'--shell','/usr/sbin/nologin','yitong-uap-full');user=pwd.getpwnam('yitong-uap-full')
for folder,dirs,files in os.walk(STATE/'data'):
 os.chown(folder,user.pw_uid,user.pw_gid)
 for name in files:os.chown(pathlib.Path(folder)/name,user.pw_uid,user.pw_gid)
env=dict(line.split('=',1) for line in (PRIVATE/'full.env').read_text().splitlines() if '=' in line)
env.update(UAP_BOOTSTRAP_ADMIN_ISSUER='https://124.221.210.78:9443/identity/realms/uap',UAP_BOOTSTRAP_ADMIN_SUBJECT='2f11b7df-af7f-45fc-8325-116df45f9a09',UAP_WORKBENCH_LEGACY_TENANT='yitong',UAP_WORKBENCH_LEGACY_ROOT=str(STATE/'data/worker/workbench-primary'),UAP_WORKBENCH_DATA_ROOT=str(STATE/'data/worker/tenants'),UAP_WORKBENCH_PUBLIC_ORIGIN='https://124.221.210.78:9443')
save(PRIVATE/'full.env','\n'.join(k+'='+str(v) for k,v in env.items())+'\n')
key=json.loads((PRIVATE/'bootstrap.json').read_text())
save(PRIVATE/'minio.env','MINIO_ROOT_USER=uap_storage_admin\nMINIO_ROOT_PASSWORD='+key['minio_root']+'\nMINIO_BROWSER=off\n')
jdk=next((ROOT/'toolchain').glob('jdk-21*'))
def jar(name):
 source=SOURCE/'platform'/name/'target'/('core-1.0.0.jar' if name=='core' else 'semantic-service-1.0.0.jar')
 digest=hashlib.sha256(source.read_bytes()).hexdigest();destination=ROOT/'artifacts'/digest/source.name;destination.parent.mkdir(parents=True,exist_ok=True)
 if destination.exists():
  if hashlib.sha256(destination.read_bytes()).hexdigest()!=digest:raise RuntimeError('Immutable build artifact mismatch')
 else:shutil.copyfile(source,destination)
 return destination
corejar=jar('core');semanticjar=jar('semantic')
commands={
 'core':(SOURCE/'platform/core',f'{jdk}/bin/java -Xms128m -Xmx768m -Dfile.encoding=UTF-8 -jar {corejar}','1400M'),
 'semantic':(SOURCE/'platform/semantic',f'{jdk}/bin/java -Xms64m -Xmx512m -Dfile.encoding=UTF-8 -jar {semanticjar}','1000M'),
 'worker':(SOURCE/'platform/worker',f'{ROOT}/runtime/worker-venv/bin/python -B -m uvicorn uap_worker.app:app --host 127.0.0.1 --port 19444','900M'),
 'temporal-worker':(SOURCE/'platform/worker',f'{ROOT}/runtime/worker-venv/bin/python -B -m uap_worker.temporal','768M'),
 'minio':(STATE/'data',f'{ROOT}/toolchain/bin/minio server {STATE}/data/minio --address 127.0.0.1:19448','768M'),
}
for name,(cwd,exe,memory) in commands.items():
 unit=f'''[Unit]
Description=Yitong UAP complete platform {name}
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
User=yitong-uap-full
Group=yitong-uap-full
WorkingDirectory={cwd}
EnvironmentFile={PRIVATE}/full.env
Environment=PYTHONDONTWRITEBYTECODE=1
Environment=PYTHONPATH={SOURCE}/platform/worker
'''
 if name=='minio':unit+=f'EnvironmentFile={PRIVATE}/minio.env\n'
 unit+=f'''ExecStart={exe}
Restart=on-failure
RestartSec=5
TimeoutStopSec=45
KillSignal=SIGTERM
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths={STATE}/data
MemoryMax={memory}
CPUQuota=100%
TasksMax=160
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6{' AF_NETLINK' if name=='minio' else ''}
StandardOutput=journal
StandardError=journal
[Install]
WantedBy=multi-user.target
'''
 save(pathlib.Path('/etc/systemd/system')/f'yitong-uap-full-{name}.service',unit,0o644)
command('systemctl','daemon-reload')
for name in ('core','worker'):
 command('systemctl','enable','--now',f'yitong-uap-full-{name}.service')
if (SOURCE/'platform/semantic/target/semantic-service-1.0.0.jar').exists():command('systemctl','enable','--now','yitong-uap-full-semantic.service')
print(json.dumps({'installedUnits':list(commands),'credentialsPrinted':False}))
