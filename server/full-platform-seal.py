"""Read back release digests and capture UAP-only, restricted database backups."""
import datetime,hashlib,json,os,pathlib,sqlite3,subprocess,sys,tarfile,xml.etree.ElementTree as E
ROOT=pathlib.Path('/opt/yitong-uap/full');SOURCE=pathlib.Path(sys.argv[1]);STATE=ROOT/'shared';PRIVATE=STATE/'private'
now=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');output=STATE/'release-evidence'/now;output.mkdir(parents=True)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def command(*args):return subprocess.check_output(args,text=True)
tests={}
for name in ('core','semantic'):
 reports=list((SOURCE/'platform'/name/'target/surefire-reports').glob('TEST-*.xml'))
 tests[name]={k:sum(int(E.parse(p).getroot().get(k,'0')) for p in reports) for k in ('tests','failures','errors','skipped')}
 with tarfile.open(output/(name+'-test-reports.tar.gz'),'w:gz') as tar:
  for p in reports:tar.add(p,arcname=p.name)
 if not reports or tests[name]['failures'] or tests[name]['errors']:raise RuntimeError('Failed or absent release tests')
for name in ['worker-tests-final.log','studio-build-final-2.log','superagent-upstream-final.log','core-build-last.log','semantic-build-2.log','object-store-build-2.log']:
 p=ROOT/'incoming'/name
 if p.exists():(output/name).write_bytes(p.read_bytes())
for name,p in {'dsh-package-lock.json':(ROOT/'runtime/orchestration/current/dsh/package-lock.json' if (ROOT/'runtime/orchestration/current').exists() else ROOT/'runtime/dsh/package-lock.json'),'build-input-manifest.json':ROOT/'cache/input-manifest.json','minio-build-manifest.txt':ROOT/'cache/minio-build-manifest.txt','mc-build-manifest.txt':ROOT/'cache/mc-build-manifest.txt','middleware-verification.json':STATE/'middleware-verification.json','runtime-services.json':STATE/'runtime-services.json'}.items():
 if p.exists():(output/name).write_bytes(p.read_bytes())
files=[]
for folder,dirs,names in os.walk(SOURCE):
 dirs[:]=sorted(n for n in dirs if n not in {'node_modules','target','dist','.venv','.git','__pycache__','.pytest_cache'})
 for name in sorted(names):
  p=pathlib.Path(folder)/name
  if p.is_symlink():raise RuntimeError('Source link refused')
  if p.suffix in {'.pyc','.tsbuildinfo'}:continue
  files.append({'path':p.relative_to(SOURCE).as_posix(),'sha256':sha(p),'bytes':p.stat().st_size})
artifact=[]
for p in sorted((SOURCE/'platform/studio/dist').rglob('*')):
 if p.is_file():artifact.append({'path':p.relative_to(SOURCE).as_posix(),'sha256':sha(p),'bytes':p.stat().st_size})
for name in ['core','semantic']:
 unit=pathlib.Path('/etc/systemd/system/yitong-uap-full-'+name+'.service').read_text();jar=pathlib.Path(next(l for l in unit.splitlines() if l.startswith('ExecStart=')).split(' -jar ')[1]);artifact.append({'component':name,'path':str(jar),'sha256':sha(jar),'bytes':jar.stat().st_size})
for name in ('minio','mc'):
 p=ROOT/'toolchain/bin'/name;artifact.append({'component':name,'path':str(p),'sha256':sha(p),'bytes':p.stat().st_size})
containers=json.loads(command('docker','inspect',*command('docker','ps','-aq','--filter','label=com.docker.compose.project=yitong-uap-full-live').split()))
imageRows=[{'name':c['Name'],'image':c['Image'],'status':c['State']['Status'],'ports':c['NetworkSettings']['Ports']} for c in containers]
backup=PRIVATE/'backups'/now;backup.mkdir(parents=True,mode=0o700)
dump=backup/'uap-full-postgres.sql'
with dump.open('wb') as stream:subprocess.run(['docker','exec','yitong-uap-full-live-postgres-1','pg_dumpall','-U','uap_admin'],stdout=stream,stderr=subprocess.PIPE,check=True)
dump.chmod(0o600)
sqliteFiles=[]
for original in (STATE/'data').rglob('*.sqlite*'):
 if original.suffix not in {'.sqlite','.sqlite3'} or not original.is_file():continue
 target=backup/'sqlite'/original.relative_to(STATE/'data');target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
 source=sqlite3.connect('file:'+str(original)+'?mode=ro',uri=True);destination=sqlite3.connect(target)
 try:source.backup(destination)
 finally:destination.close();source.close()
 target.chmod(0o600);sqliteFiles.append({'path':str(target),'sha256':sha(target),'bytes':target.stat().st_size})
manifest={'recordedAt':now,'source':str(SOURCE),'scope':['Core','Studio','Worker','Semantic','Temporal worker','DSH Team','Super-agent Engine','owned infrastructure'],'sourceFiles':files,'artifacts':artifact,'tests':tests,'ownedContainers':imageRows,'publicUrl':'https://124.221.210.78:9443/platform/','coreApi':'https://124.221.210.78:9443/platform/api','legacyApi':'https://124.221.210.78:9443/api/open/v1','gatewaySha256':sha(pathlib.Path('/opt/yitong-uap/shared/gateway/Caddyfile')),'backup':{'scope':'Dedicated UAP PostgreSQL logical dump and SQLite online backups; no restore exercise claimed','restrictedPath':str(backup),'postgresSha256':sha(dump),'sqlite':sqliteFiles},'sizeMiB':command('du','-sm',*[str(ROOT/n) for n in ['cache','runtime','toolchain','shared','releases','artifacts']]),'formalBankAcceptance':False,'formalArchive':'PENDING_Z_NOT_MOUNTED'}
(output/'release-manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
(STATE/'release-evidence-current.json').write_text(json.dumps({'path':str(output),'manifestSha256':sha(output/'release-manifest.json')}))
print(json.dumps({'status':'SEALED','evidencePath':str(output),'manifestSha256':sha(output/'release-manifest.json'),'sourceFiles':len(files),'tests':tests,'backupPath':str(backup),'credentialsPrinted':False}))
