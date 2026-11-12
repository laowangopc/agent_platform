"""Reversible owned UAP release; bank source and other business services are protected."""
from pathlib import Path
import datetime,hashlib,json,shlex,shutil,subprocess,sys,time,urllib.request,zipfile
ROOT=Path('/opt/yitong-uap/full');SOURCE=Path(sys.argv[1]).resolve(strict=True);INCOMING=ROOT/'incoming'
assert SOURCE.parent==ROOT/'releases' and SOURCE.name.endswith('-product-recommendation-v1')
def cmd(*args,timeout=45):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=timeout)
corelog=(INCOMING/'product-recommendation-core.log').read_text();workerlog=(INCOMING/'product-recommendation-worker.log').read_text()
assert 'BUILD SUCCESS' in corelog and 'Failures: 0, Errors: 0' in corelog
assert 'passed, 1 skipped, 14 subtests passed' in workerlog and 'failed' not in workerlog
manifest=json.loads((INCOMING/'product-recommendation-source-final.json').read_text())
for row in manifest['files']:
    p=SOURCE/row['path'];assert p.is_file() and not p.is_symlink() and hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256'],row['path']
with zipfile.ZipFile(SOURCE/'platform/core/target/core-1.0.0.jar') as z:
    assert b'recommendationAssets' in z.read('BOOT-INF/classes/io/uap/core/RunService.class')
    assert b'recommendation.deliver' in z.read('BOOT-INF/classes/io/uap/core/BankingService.class')
pg='yitong-uap-full-live-postgres-1';active=cmd('docker','exec',pg,'psql','-U','uap_admin','-d','uap','-t','-A','-c',"SELECT (SELECT count(*) FROM execution_jobs WHERE state='ACTIVE')+(SELECT count(*) FROM agent_runs WHERE status IN ('CREATED','RUNNING','APPROVED','CANCEL_REQUESTED'))").strip();assert active=='0','Owned executions active; wait before activation'
units=['yitong-uap-full-core.service','yitong-uap-full-worker.service','yitong-uap-full-semantic.service','yitong-uap-full-temporal-worker.service'];before={}
for unit in units:
    before[unit]=dict(x.split('=',1) for x in cmd('systemctl','show',unit,'-p','MainPID','-p','WorkingDirectory','-p','ActiveState').splitlines());assert before[unit]['ActiveState']=='active' and before[unit]['WorkingDirectory'].startswith(str(ROOT/'releases')+'/')
stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');backup=ROOT/'shared/private'/('product-recommendation-before-'+stamp);backup.mkdir(mode=0o700)
gateway=Path('/opt/yitong-uap/shared/gateway/compose.yaml');shutil.copy2(gateway,backup/'gateway-compose.json')
profile=ROOT/'shared/bank-data-private-20261112/profile.json';shutil.copy2(profile,backup/'bank-profile.json');(backup/'bank-profile.json').chmod(0o600)
dump=backup/'core-uap.dump'
with dump.open('wb') as out:subprocess.run(['docker','exec',pg,'pg_dump','-U','uap_admin','-d','uap','-Fc'],stdout=out,check=True,timeout=55)
dump.chmod(0o600);toc=subprocess.run(['docker','exec','-i',pg,'pg_restore','--list'],input=dump.read_bytes(),capture_output=True,check=True,timeout=25);assert b'agent_runs' in toc.stdout
original=SOURCE/'platform/core/target/core-1.0.0.jar';core_sha=hashlib.sha256(original.read_bytes()).hexdigest();artifact=ROOT/'artifacts'/core_sha;artifact.mkdir(exist_ok=True);core=artifact/'core-1.0.0.jar'
if core.exists():assert core.read_bytes()==original.read_bytes()
else:shutil.copy2(original,core)
arguments=Path('/proc/'+before['yitong-uap-full-semantic.service']['MainPID']+'/cmdline').read_bytes().decode().strip('\0').split('\0');semantic=Path(arguments[arguments.index('-jar')+1])
gateway_config=json.loads(gateway.read_text());mounts=[x for x in gateway_config['services']['gateway']['volumes'] if x.endswith(':/srv/platform:ro')];assert len(mounts)==1
gateway_config['services']['gateway']['volumes']=[str(SOURCE/'platform/studio/dist')+':/srv/platform:ro' if x==mounts[0] else x for x in gateway_config['services']['gateway']['volumes']]
container=json.loads(cmd('docker','inspect','yitong-uap-gateway'))[0];compose=['docker','compose','-p',container['Config']['Labels']['com.docker.compose.project'],'-f',str(gateway)]
paths=[]
try:
    for unit in units:
        path=Path('/etc/systemd/system')/(unit+'.d')/'zzzzzzzzzzz-product-recommendation-v1-release.conf';assert not path.exists();paths.append(path)
        component='core' if 'core.' in unit else 'semantic' if 'semantic.' in unit else 'worker';text='[Service]\nWorkingDirectory='+str(SOURCE/'platform'/component)+'\n'
        if component=='worker':text+='Environment=PYTHONPATH='+str(SOURCE/'platform/worker')+'\n'
        else:
            argv=Path('/proc/'+before[unit]['MainPID']+'/cmdline').read_bytes().decode().strip('\0').split('\0');argv[argv.index('-jar')+1]=str(core if component=='core' else semantic);text+='ExecStart=\nExecStart='+shlex.join(argv)+'\n'
        path.write_text(text)
    value=json.loads(profile.read_text());value['recommendationRuntimeFile']=str(SOURCE/'resources/product-recommendation-20261112/model.json');profile.write_text(json.dumps(value,indent=2)+'\n');profile.chmod(0o600)
    cmd('systemctl','daemon-reload');cmd('systemctl','restart',*units,timeout=55)
    for i in range(55):
        try:
            with urllib.request.urlopen('http://127.0.0.1:19443/api/health',timeout=2) as response:
                if response.status==200:break
        except Exception:time.sleep(.5)
    else:raise RuntimeError('Core health did not recover')
    cmd('systemctl','is-active',*units);gateway.write_text(json.dumps(gateway_config,indent=2)+'\n');cmd(*compose,'config','--quiet');cmd(*compose,'up','-d','--no-deps','--pull','never','gateway',timeout=55)
except BaseException:
    for path in paths:
        if path.exists():path.unlink()
    shutil.copy2(backup/'bank-profile.json',profile);shutil.copy2(backup/'gateway-compose.json',gateway);cmd('systemctl','daemon-reload');cmd('systemctl','restart',*units,timeout=55);cmd(*compose,'up','-d','--no-deps','--pull','never','gateway',timeout=55);raise
receipt={'status':'ACTIVATED_PENDING_PACKAGE_PUBLICATION_AND_LIVE_ACCEPTANCE','source':str(SOURCE),'release':SOURCE.name,'backup':str(backup),'coreJarSha256':core_sha,'semanticJarUnchanged':str(semantic),'sourceFilesVerified':len(manifest['files']),'bankRuntimePackageStill':'wealth-loan-recommendation-runtime@1.0.0 until explicit verified package switch','changedServices':units+['yitong-uap-gateway'],'newPublicPorts':[],'bankCredentialChanged':False,'otherBusinessChanged':False,'rollback':'Restore recorded profile and gateway, remove only this task override, reload and restart only these four units and owned gateway. After package activation also use normal deployment rollback to original package version. Preserve new execution evidence; no automatic DB restore.'}
(ROOT/'shared/product-recommendation-release.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
