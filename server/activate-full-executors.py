"""Activate owned object storage, workflow worker, and project collaboration host."""
import json,os,pathlib,pwd,subprocess,sys,tarfile,time,urllib.parse
ROOT=pathlib.Path('/opt/yitong-uap/full');SOURCE=pathlib.Path(sys.argv[1]);PRIVATE=ROOT/'shared/private'
def cmd(args,env=None):
 r=subprocess.run(args,env=env,stdin=subprocess.DEVNULL,capture_output=True,text=True,timeout=20)
 if r.returncode:raise RuntimeError('Owned service operation failed: '+str(args[0])+' '+str(args[1])+' (details retained privately)')
 return r.stdout
def save(p,text,mode=0o644):p.write_text(text,encoding='utf-8');p.chmod(mode)
for name in ('minio','mc'):
 if not (ROOT/'toolchain/bin'/name).is_file():raise RuntimeError('Official source build not complete: '+name)
miniodata=ROOT/'shared/data/minio';miniodata.mkdir(exist_ok=True);u=pwd.getpwnam('yitong-uap-full');os.chown(miniodata,u.pw_uid,u.pw_gid)
cmd(['systemctl','enable','--now','yitong-uap-full-minio.service'])
secrets=json.loads((PRIVATE/'bootstrap.json').read_text());env=dict(os.environ,MC_CONFIG_DIR=str(PRIVATE/'mc'))
env['MC_HOST_uap']='http://uap_storage_admin:'+urllib.parse.quote(secrets['minio_root'],safe='')+'@127.0.0.1:19448'
mc=str(ROOT/'toolchain/bin/mc')
for _ in range(10):
 try:r=subprocess.run([mc,'ready','uap'],env=env,capture_output=True,timeout=3)
 except subprocess.TimeoutExpired:
  time.sleep(1);continue
 if r.returncode==0:break
 time.sleep(1)
else:raise RuntimeError('Owned object store did not become ready')
cmd([mc,'mb','--ignore-existing','uap/uap-assets'],env);cmd([mc,'version','enable','uap/uap-assets'],env)
policy={'Version':'2012-10-17','Statement':[{'Effect':'Allow','Action':['s3:ListBucket','s3:GetBucketLocation'],'Resource':['arn:aws:s3:::uap-assets']},{'Effect':'Allow','Action':['s3:GetObject','s3:PutObject'],'Resource':['arn:aws:s3:::uap-assets/*']}]}
save(PRIVATE/'s3-app-policy.json',json.dumps(policy),0o600)
cmd([mc,'admin','user','add','uap','uap-app',secrets['s3_app']],env)
cmd([mc,'admin','policy','create','uap','uap-assets-app',str(PRIVATE/'s3-app-policy.json')],env)
cmd([mc,'admin','policy','attach','uap','uap-assets-app','--user','uap-app'],env)
upstream=ROOT/'runtime/upstream';upstream.mkdir(exist_ok=True);destination=upstream/'superagent'
if not destination.exists():
 destination.mkdir()
 with tarfile.open(ROOT/'cache/superagent-8c32a9d.tar.gz') as archive:
  for member in archive.getmembers():
   parts=pathlib.PurePosixPath(member.name).parts[1:]
   if not parts:continue
   member.name='/'.join(parts);archive.extract(member,destination,filter='data')
modules=upstream/'node_modules';target=ROOT/'runtime/dsh/node_modules'
if modules.is_symlink():
 if modules.resolve()!=target.resolve():raise RuntimeError('Unexpected dependency link target')
elif modules.exists():raise RuntimeError('Dependency path is already occupied')
else:modules.symlink_to(target,target_is_directory=True)
node=ROOT/'toolchain/node-v24.11.1-linux-x64/bin/node';loader=ROOT/'runtime/dsh/node_modules/tsx/dist/loader.mjs'
unit=f'''[Unit]
Description=Yitong UAP Super-agent project Router and DSH Team executor
After=network-online.target yitong-uap-full-core.service yitong-uap-full-worker.service
[Service]
Type=simple
User=yitong-uap-full
Group=yitong-uap-full
WorkingDirectory={SOURCE}/platform/collaboration
EnvironmentFile={PRIVATE}/full.env
ExecStart={node} --import {loader} {SOURCE}/platform/collaboration/host.mjs
Restart=on-failure
RestartSec=5
TimeoutStopSec=60
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths={ROOT}/shared/data/dsh
MemoryMax=1100M
CPUQuota=150%
TasksMax=192
IPAddressDeny=any
IPAddressAllow=localhost
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6
[Install]
WantedBy=multi-user.target
'''
save(pathlib.Path('/etc/systemd/system/yitong-uap-full-dsh.service'),unit)
cmd(['systemctl','daemon-reload'])
for name in ('temporal-worker','dsh'):cmd(['systemctl','enable','--now','yitong-uap-full-'+name+'.service'])
print(json.dumps({'objectStore':'APP_IDENTITY_CONFIGURED','workflowWorker':'STARTED_REQUIRES_VERIFICATION','collaborationHost':'STARTED_REQUIRES_VERIFICATION','credentialsPrinted':False}))
