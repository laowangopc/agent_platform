"""Reversible full UAP upgrade. No other business unit, gateway, account or DB is changed."""
from pathlib import Path
import datetime,hashlib,json,os,shlex,shutil,subprocess,sys,time,urllib.request

ROOT=Path('/opt/yitong-uap/full');SOURCE=Path(sys.argv[1]).resolve(strict=True)
if SOURCE.parent!=ROOT/'releases' or not SOURCE.name.endswith('-bank-data-v7'):raise RuntimeError('Unexpected owned release root')
incoming=ROOT/'incoming'
for name,required in [('bank-data-core-verified.log','BUILD SUCCESS'),('bank-data-worker-v7.log','686 passed')]:
    if required not in (incoming/name).read_text():raise RuntimeError('Verification gate incomplete: '+name)
for name in ['bank-data-targeted.json','bank-data-cloud-probe.json']:
    if json.loads((incoming/name).read_text())['status']!='PASS':raise RuntimeError('Bank integration candidate gate failed')
source_manifest=json.loads((incoming/'bank-data-final-source.json').read_text())
for row in source_manifest['files']:
    path=SOURCE/row['path']
    if path.is_symlink() or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest()!=row['sha256']:raise RuntimeError('Frozen release source changed: '+row['path'])

import zipfile
with zipfile.ZipFile(SOURCE/'platform/core/target/core-1.0.0.jar') as z:
    coreClass=z.read('BOOT-INF/classes/io/uap/core/RunService.class')
    if b'sourceOntologyBindings' not in coreClass or b'PARTIAL' not in coreClass:raise RuntimeError('Actual binary lacks source binding or partial outcome support')

def command(*args,timeout=45):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=timeout)
postgres='yitong-uap-full-live-postgres-1'
sql="SELECT (SELECT count(*) FROM execution_jobs WHERE state='ACTIVE') + (SELECT count(*) FROM agent_runs WHERE status IN ('CREATED','RUNNING','APPROVED','CANCEL_REQUESTED'));"
if command('docker','exec',postgres,'psql','-U','uap_admin','-d','uap','-t','-A','-v','ON_ERROR_STOP=1','-c',sql).strip()!='0':raise RuntimeError('Owned production executions are active; activation must wait')
units=['yitong-uap-full-core.service','yitong-uap-full-semantic.service','yitong-uap-full-worker.service','yitong-uap-full-temporal-worker.service']
old={}
for unit in units:
    data=dict(line.split('=',1) for line in command('systemctl','show',unit,'-p','MainPID','-p','WorkingDirectory','-p','ActiveState','-p','FragmentPath').splitlines())
    if data['ActiveState']!='active' or not data['WorkingDirectory'].startswith(str(ROOT/'releases')+'/'):raise RuntimeError('Unexpected unit ownership/state: '+unit)
    old[unit]=data

now=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
backup=ROOT/'shared/private'/('bank-data-before-'+now);backup.mkdir(mode=0o700)
gateway=Path('/opt/yitong-uap/shared/gateway/compose.yaml');shutil.copy2(gateway,backup/'gateway-compose.json')
schema=command('docker','exec',postgres,'psql','-U','uap_admin','-d','uap','-t','-A','-c',"SELECT version FROM flyway_schema_history WHERE success ORDER BY installed_rank DESC LIMIT 1").strip()
dump=backup/'core-uap.dump'
with dump.open('wb') as target:subprocess.run(['docker','exec',postgres,'pg_dump','-U','uap_admin','-d','uap','-Fc'],stdout=target,check=True,timeout=55)
dump.chmod(0o600)
table_of_contents=subprocess.run(['docker','exec','-i',postgres,'pg_restore','--list'],input=dump.read_bytes(),capture_output=True,check=True,timeout=25)
if b'agent_runs' not in table_of_contents.stdout:raise RuntimeError('Owned backup is not readable')
dropins={}
for unit in units:
    folder=Path('/etc/systemd/system')/(unit+'.d');path=folder/'zzzzzzzzzz-bank-data-v7-release.conf'
    if path.exists():raise RuntimeError('An existing ontology override needs explicit continuation')
    shutil.copy2(old[unit]['FragmentPath'],backup/unit);(backup/unit).chmod(0o600)
    dropins[unit]=path

def artifact(component,filename):
    original=SOURCE/'platform'/component/'target'/filename;digest=hashlib.sha256(original.read_bytes()).hexdigest();folder=ROOT/'artifacts'/digest;folder.mkdir(exist_ok=True);target=folder/filename
    if target.exists() and target.read_bytes()!=original.read_bytes():raise RuntimeError('Immutable artifact collision')
    if not target.exists():shutil.copy2(original,target)
    if component=='semantic':
        libs=folder/'lib';libs.mkdir(exist_ok=True)
        for file in (original.parent/'lib').glob('*.jar'):
            output=libs/file.name
            if output.exists() and output.read_bytes()!=file.read_bytes():raise RuntimeError('Immutable dependency collision')
            if not output.exists():shutil.copy2(file,output)
    return target,digest

core,core_sha=artifact('core','core-1.0.0.jar');oldargs=Path('/proc/'+old['yitong-uap-full-semantic.service']['MainPID']+'/cmdline').read_bytes().decode().strip('\0').split('\0');semantic=Path(oldargs[oldargs.index('-jar')+1]);semantic_sha=hashlib.sha256(semantic.read_bytes()).hexdigest()
original=json.loads(gateway.read_text());config=json.loads(gateway.read_text());mounts=[v for v in config['services']['gateway']['volumes'] if v.endswith(':/srv/platform:ro')]
if len(mounts)!=1:raise RuntimeError('Unexpected owned static mount')
config['services']['gateway']['volumes']=[str(SOURCE/'platform/studio/dist')+':/srv/platform:ro' if v==mounts[0] else v for v in config['services']['gateway']['volumes']]
container=json.loads(command('docker','inspect','yitong-uap-gateway'))[0];compose=['docker','compose','-p',container['Config']['Labels']['com.docker.compose.project'],'-f',str(gateway)]
worker_defaults=json.loads((SOURCE/'platform/studio/dist/form-defaults.json').read_text())
if not worker_defaults.get('agentBudget'):raise RuntimeError('Missing verified Worker defaults')
try:
    for unit,path in dropins.items():
        path.parent.mkdir(exist_ok=True)
        component='core' if 'core.' in unit else 'semantic' if 'semantic.' in unit else 'worker'
        text='[Service]\nWorkingDirectory='+str(SOURCE/'platform'/component)+'\n'
        if component in {'core','worker'}:text+='Environment=UAP_BANK_PROFILE_FILE=/opt/yitong-uap/full/shared/bank-data-private-20261112/profile.json\nEnvironment=UAP_BANK_CATALOG_FILE='+str(SOURCE/'resources/bank-data-tools-20261112-v1.2.0/operations.json')+'\n'
        if component=='worker':text+='Environment=PYTHONPATH='+str(SOURCE/'platform/worker')+'\n'
        else:
            args=Path('/proc/'+old[unit]['MainPID']+'/cmdline').read_bytes().decode().strip('\0').split('\0');index=args.index('-jar');args[index+1]=str(core if component=='core' else semantic)
            text+='ExecStart=\nExecStart='+shlex.join(args)+'\n'
        path.write_text(text)
    command('systemctl','daemon-reload')
    command('systemctl','restart','yitong-uap-full-semantic.service','yitong-uap-full-worker.service','yitong-uap-full-temporal-worker.service','yitong-uap-full-core.service',timeout=55)
    for attempt in range(50):
        try:
            with urllib.request.urlopen('http://127.0.0.1:19443/api/health',timeout=2) as response:
                if response.status==200:break
        except Exception:time.sleep(.5)
    else:raise RuntimeError('Owned Core health did not recover')
    command('systemctl','is-active',*units)
    gateway.write_text(json.dumps(config,indent=2)+'\n');command(*compose,'config','--quiet');command(*compose,'up','-d','--no-deps','--pull','never','gateway',timeout=55)
except BaseException:
    for path in dropins.values():
        if path.exists():path.unlink()
    shutil.copy2(backup/'gateway-compose.json',gateway);command('systemctl','daemon-reload');command('systemctl','restart',*units,timeout=55);command(*compose,'up','-d','--no-deps','--pull','never','gateway',timeout=55)
    raise

receipt={'status':'ACTIVATED_REQUIRES_LIVE_ACCEPTANCE','release':SOURCE.name,'source':str(SOURCE),'backup':str(backup),'coreBackupSha256':hashlib.sha256(dump.read_bytes()).hexdigest(),'databaseVersionBefore':schema,'coreJar':str(core),'coreJarSha256':core_sha,'semanticJar':str(semantic),'semanticJarSha256':semantic_sha,'changedServices':units+['yitong-uap-gateway'],'previousStaticMount':mounts[0],'newPublicPorts':[],'credentialsChanged':False,'otherBusinessChanged':False,'rollback':'Remove only the recorded zzzzzzzzzz-bank-data-v7-release.conf overrides, restore gateway-compose.json, daemon-reload and restart only the four owned units and owned gateway. Preserve new evidence; no automatic database restore.'}
(ROOT/'shared/bank-data-release.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
