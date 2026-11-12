"""Reversible owned Core/Worker/Studio upgrade with a separate networkless browser broker."""
import datetime,hashlib,json,os,pathlib,pwd,secrets,shutil,sqlite3,subprocess,sys,tarfile
ROOT=pathlib.Path('/opt/yitong-uap/full');SOURCE=pathlib.Path(sys.argv[1]);STATE=ROOT/'shared';PRIVATE=STATE/'private'
if not SOURCE.is_relative_to(ROOT/'releases'):raise RuntimeError('Source escaped platform root')
def command(*args):return subprocess.run(args,check=True,capture_output=True,text=True,timeout=40)
if 'DESIGN_BUILD_PASS' not in (ROOT/'incoming/design-build.log').read_text():raise RuntimeError('Build gate not complete')
now=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');backup=PRIVATE/'design-upgrades'/now;backup.mkdir(parents=True,mode=0o700)
user=pwd.getpwnam('yitong-uap-full');jobs=STATE/'data/browser-jobs';jobs.mkdir(exist_ok=True);os.chown(jobs,user.pw_uid,user.pw_gid);jobs.chmod(0o700)
image='sha256:c091b21d9fae78c76e85cd4356431e9b018402f172a214fc7d7a5e9a7e29d8ac';command('docker','image','inspect',image)
env=PRIVATE/'full.env';shutil.copyfile(env,backup/'full.env');os.chmod(backup/'full.env',0o600)
values=dict(l.split('=',1) for l in env.read_text().splitlines() if '=' in l);token=values.get('UAP_BROWSER_TOKEN') or secrets.token_hex(32)
values.update(UAP_BROWSER_URL='http://127.0.0.1:19449',UAP_BROWSER_JOBS=str(jobs),UAP_BROWSER_TOKEN=token,UAP_DESIGN_PUBLIC_PREFIX='/platform')
units={name:pathlib.Path('/etc/systemd/system/yitong-uap-full-'+name+'.service') for name in ['core','worker']}
for name,p in units.items():shutil.copyfile(p,backup/(name+'.service'))
gateway=pathlib.Path('/opt/yitong-uap/shared/gateway/compose.yaml');shutil.copyfile(gateway,backup/'gateway-compose.json')
# Online backups preserve original plugin/catalog/credentials state; no unrelated directory is read.
for original in (STATE/'data/worker').rglob('*.sqlite3'):
 if original.is_symlink():raise RuntimeError('Linked runtime database')
 dest=backup/'sqlite'/original.relative_to(STATE/'data/worker');dest.parent.mkdir(parents=True,exist_ok=True)
 with sqlite3.connect('file:'+str(original)+'?mode=ro',uri=True) as source,sqlite3.connect(dest) as target:source.backup(target)
 dest.chmod(0o600)
core=SOURCE/'platform/core/target/core-1.0.0.jar';digest=hashlib.sha256(core.read_bytes()).hexdigest();jar=ROOT/'artifacts'/digest/core.name;jar.parent.mkdir(parents=True,exist_ok=True)
if not jar.exists():shutil.copyfile(core,jar)
originals={k:p.read_text() for k,p in units.items()};new={}
for name,text in originals.items():
 lines=[]
 for line in text.splitlines():
  if line.startswith('WorkingDirectory='):line='WorkingDirectory='+str(SOURCE/'platform'/name)
  if line.startswith('Environment=PYTHONPATH='):line='Environment=PYTHONPATH='+str(SOURCE/'platform/worker')
  if name=='core' and line.startswith('ExecStart='):line=line.split(' -jar ')[0]+' -jar '+str(jar)
  lines.append(line)
 new[name]='\n'.join(lines)+'\n'
broker_env={'UAP_BROWSER_JOBS':str(jobs),'UAP_BROWSER_IMAGE':image,'UAP_BROWSER_CHECKER':str(SOURCE/'platform/worker/integration_mvp/web_demo_check.mjs'),'UAP_BROWSER_DEPS':str(ROOT/'runtime/design-browser-deps'),'UAP_BROWSER_TOKEN':token,'UAP_BROWSER_UID':str(user.pw_uid)+':'+str(user.pw_gid)}
broker_file=PRIVATE/'design-browser.env';broker_file.write_text('\n'.join(k+'='+v for k,v in broker_env.items())+'\n');broker_file.chmod(0o600)
unit=f'''[Unit]
Description=Yitong UAP owned design browser job broker
After=docker.service network-online.target
[Service]
Type=simple
User=root
EnvironmentFile={broker_file}
ExecStart=/usr/bin/python3 -B {SOURCE}/server/design_browser_broker.py
Restart=on-failure
RestartSec=4
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths={jobs} /run/docker.sock
MemoryMax=128M
CPUQuota=25%
TasksMax=64
[Install]
WantedBy=multi-user.target
'''
broker_unit=pathlib.Path('/etc/systemd/system/yitong-uap-design-browser.service');broker_unit.write_text(unit);broker_unit.chmod(0o644)
try:
 env.write_text('\n'.join(k+'='+str(v) for k,v in values.items())+'\n');env.chmod(0o600)
 for name,p in units.items():p.write_text(new[name])
 command('systemctl','daemon-reload');command('systemctl','enable','--now','yitong-uap-design-browser.service')
 command('systemctl','restart','yitong-uap-full-worker.service','yitong-uap-full-core.service')
 compose=json.loads(gateway.read_text());gateway_service=compose['services']['gateway'];gateway_service['volumes']=[str(SOURCE/'platform/studio/dist')+':/srv/platform:ro' if v.endswith(':/srv/platform:ro') else v for v in gateway_service['volumes']];gateway.write_text(json.dumps(compose,indent=2))
 container=json.loads(command('docker','inspect','yitong-uap-gateway').stdout)[0];project=container['Config']['Labels']['com.docker.compose.project']
 command('docker','compose','-p',project,'-f',str(gateway),'config','--quiet');command('docker','compose','-p',project,'-f',str(gateway),'up','-d','--no-deps','--pull','never','gateway')
except BaseException:
 shutil.copyfile(backup/'full.env',env)
 for name,p in units.items():p.write_text(originals[name])
 shutil.copyfile(backup/'gateway-compose.json',gateway);command('systemctl','daemon-reload');command('systemctl','restart','yitong-uap-full-worker.service','yitong-uap-full-core.service');raise
receipt={'status':'ACTIVATED_REQUIRES_ACCEPTANCE','source':str(SOURCE),'backup':str(backup),'coreJar':str(jar),'browserImage':image,'changedServices':['yitong-uap-full-core','yitong-uap-full-worker','yitong-uap-gateway','yitong-uap-design-browser'],'productStudioTouched':False,'legacyApiServiceTouched':False,'credentialsPrinted':False}
(STATE/'design-release.json').write_text(json.dumps(receipt,indent=2));print(json.dumps(receipt))
