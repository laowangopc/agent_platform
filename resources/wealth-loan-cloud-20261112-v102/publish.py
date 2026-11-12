"""Publish the user-supplied 1.0.2 source as current; do not rewrite historical runs."""
from pathlib import Path,PurePosixPath
from datetime import datetime,timezone
import hashlib,io,json,re,shlex,sys,tarfile,zipfile

ROOT=Path(__file__).resolve().parent;PROJECT=ROOT.parents[1]
WORK=Path('D:/CodexRuntime/yitong-universal-agent-platform/wealth-loan-update-20261112-v102')
INPUT=PROJECT/'resources/wealth-loan-bank12-20261112'
CLOUD='/opt/yitong-uap/full/resources/wealth-loan-1.0.2-20261112'
VERSION='1.0.2';EXPECTED='8017a7584e0410385d4f4b7a4235cb1edcc72a20f9f14a715229bbe6d317879f'
sys.path.insert(0,str(PROJECT/'tools'))
from bank_data_delivery import connect,run,audit
from verify_full_platform import api

def digest(raw):return hashlib.sha256(raw).hexdigest()
def write(p,v):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def now():return datetime.now(timezone.utc).isoformat()

def prepare():
    if (WORK/'published.json').exists():raise RuntimeError('Published source is immutable')
    package=INPUT/'wealth_loan-ontology-package-v1.0.2-20261112.zip';raw=package.read_bytes();assert digest(raw)==EXPECTED
    outer=json.loads((INPUT/'manifest.json').read_text('utf-8'))
    for row in outer['files']:
        data=(INPUT/row['path']).read_bytes();assert digest(data)==row['sha256'] and len(data)==row['bytes']
    entries=[];texts={};seen=set()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert len(z.infolist())<=512 and sum(i.file_size for i in z.infolist())<=20_000_000 and z.testzip() is None
        for info in z.infolist():
            name=info.filename;p=PurePosixPath(name)
            assert not info.is_dir() and not p.is_absolute() and '..' not in p.parts and '\\' not in name and ':' not in name and not info.flag_bits&1 and (info.external_attr>>16)&0o170000!=0o120000
            assert name.casefold() not in seen;seen.add(name.casefold());body=z.read(info);text=body.decode('utf-8');assert '\ufffd' not in text
            assert not re.search(r'bds_[A-Za-z0-9_-]{20,}|-----BEGIN (?:RSA )?PRIVATE KEY-----',text)
            entries.append({'path':name,'sha256':digest(body),'bytes':len(body)});texts[name]=text
    declared=json.loads(texts['manifest.json']);assert declared['packageVersion']==VERSION
    bypath={x['path']:x for x in entries}
    for row in declared['files']:
        actual=bypath[row['path']];assert row['sha256']==actual['sha256'] and row['size']==actual['bytes']
    assert set(bypath)=={x['path'] for x in declared['files']}|{'manifest.json'}
    supporting='ontology/wealth_loan/adapters/bank-data.openapi.json'
    files=[{'path':x['path'],'sha256':x['sha256'],'content':texts[x['path']]} for x in entries if x['path'].startswith('ontology/') and x['path']!=supporting]
    attached_bytes=sum(len(x['content'].encode('utf-8')) for x in files);assert 0<attached_bytes<=8_000_000
    source={'artifactFormat':'ontology-builder','sourceDomainId':'wealth_loan','archiveSha256':EXPECTED,'archiveBytes':len(raw),'cloudOriginalPath':CLOUD+'/originals/'+package.name,'bankContract':'1.2.0','classification':'USER_SUPPLIED_SOURCE_WITH_TEST_ONLY_BANK_RECORDS','businessReview':'NOT_ASSERTED','nativeSemanticValidation':'NOT_RUN_CUSTOM_JSON_SOURCE','runtimeState':'SOURCE_UPLOAD_ONLY_EXECUTOR_NOT_SWITCHED','providedInstances':'SOURCE_EVIDENCE_ONLY_NOT_CURRENT_FACTS','supportingFiles':[{'path':supporting,'sha256':bypath[supporting]['sha256'],'bytes':bypath[supporting]['bytes'],'cloudPath':CLOUD+'/unpacked/'+supporting}],'attachmentPolicy':'All ontology source files except auxiliary OpenAPI are attached byte-for-byte within existing 8 MB gate. Full 87-file archive and auxiliary OpenAPI are retained and verified on cloud.'}
    request={'version':VERSION,'definition':{'files':files,'projection':{'profile':'explicit-rdf-v1'},'asOf':'2026-11-12','source':source}}
    write(ROOT/'ontology-source.json',request)
    report={'status':'PASS_SOURCE_BYTES_AND_IMPORT_BUDGET','recordedAt':now(),'sourceZip':{'path':str(package),'sha256':EXPECTED,'bytes':len(raw)},'files':entries,'declaredFilesVerified':len(declared['files']),'archiveEntries':len(entries),'platformAttachments':len(files),'platformAttachmentBytes':attached_bytes,'supportingFiles':source['supportingFiles'],'providedValidationReport':json.loads(texts['audit/validation-report.json']),'providedChecksRerun':False,'schemaCounts':json.loads(texts['ontology/wealth_loan/schema/ontology_schema.json'])['counts'],'runtimeSwitched':False,'staticInstancesSeeded':False}
    write(ROOT/'source-audit.json',report);print(json.dumps({k:report[k] for k in ['status','archiveEntries','declaredFilesVerified','platformAttachments','platformAttachmentBytes']}))

def upload():
    report=json.loads((ROOT/'source-audit.json').read_text('utf-8'));data={}
    package=Path(report['sourceZip']['path']);data['originals/'+package.name]=package.read_bytes()
    for name in ['manifest.json','银行数据更新与本体适配说明.md']:data['input/'+name]=(INPUT/name).read_bytes()
    for name in ['ontology-source.json','source-audit.json']:data[name]=(ROOT/name).read_bytes()
    with zipfile.ZipFile(package) as z:
        for name in z.namelist():data['unpacked/'+name]=z.read(name)
    manifest={'version':VERSION,'cloudRoot':CLOUD,'sourceArchiveSha256':EXPECTED,'files':[{'path':name,'sha256':digest(raw),'bytes':len(raw)} for name,raw in data.items()],'runtimeSwitched':False,'recordedAt':now()}
    write(ROOT/'cloud-source-manifest.json',manifest);data['cloud-source-manifest.json']=(ROOT/'cloud-source-manifest.json').read_bytes()
    archive=WORK/'cloud-source.tar.gz'
    with tarfile.open(archive,'w:gz') as tar:
        for name,raw in data.items():
            item=tarfile.TarInfo(name);item.size=len(raw);item.mode=0o640;tar.addfile(item,io.BytesIO(raw))
    s=connect()
    try:
        before=audit(s);write(WORK/'protected-before.json',before)
        remote='/opt/yitong-uap/full/incoming/wealth-loan-v102-'+digest(archive.read_bytes())[:16]+'.tar.gz'
        with s.open_sftp() as f:f.put(str(archive),remote)
        code='''from pathlib import Path
import json,tarfile,hashlib
root=Path('/opt/yitong-uap/full/resources');target=Path(TARGET);archive=Path(ARCHIVE)
assert target.parent==root and not target.is_symlink() and hashlib.sha256(archive.read_bytes()).hexdigest()==DIGEST
if not target.exists():
 target.mkdir(mode=0o750)
 with tarfile.open(archive) as tar:
  for m in tar.getmembers():assert m.isfile() and not Path(m.name).is_absolute() and '..' not in Path(m.name).parts
  for m in tar.getmembers():
   p=target/m.name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(tar.extractfile(m).read());p.chmod(0o640)
manifest=json.loads((target/'cloud-source-manifest.json').read_text())
for row in manifest['files']:
 p=target/row['path'];assert not p.is_symlink() and len(p.read_bytes())==row['bytes'] and hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256']
print(json.dumps({'status':'PASS_FULL_CLOUD_READBACK','cloudRoot':str(target),'files':len(manifest['files']),'originalZipSha256':manifest['sourceArchiveSha256']}))
'''.replace('TARGET',repr(CLOUD)).replace('ARCHIVE',repr(remote)).replace('DIGEST',repr(digest(archive.read_bytes())))
        r=run(s,'python3 -c '+shlex.quote(code),sudo=True,timeout=30);write(WORK/'CLOUD-UPLOAD.json',r);assert r['exitCode']==0,r;print(r['stdout'])
    finally:s.close()

def publish():
    assert json.loads((WORK/'CLOUD-UPLOAD.json').read_text('utf-8'))['exitCode']==0
    original=api('/ontology-bundles/wealth-loan/versions/1.0.0');write(WORK/'OLD-ONTOLOGY-BEFORE.json',original)
    before=api('/registry/assets');write(WORK/'REGISTRY-BEFORE.json',before)
    request=json.loads((ROOT/'ontology-source.json').read_text('utf-8'));latest=api('/ontology-bundles/wealth-loan');found=next((x for x in latest['versions'] if x['version']==VERSION),None)
    if found:
        assert found['definition']['source']==request['definition']['source'] and sorted(found['definition']['files'],key=lambda x:x['path'])==sorted(request['definition']['files'],key=lambda x:x['path'])
        result=found
    else:result=api('/ontology-bundles/wealth-loan/versions',request)
    write(WORK/'ONTOLOGY-IMPORTED.json',result)
    assert result['status']=='DRAFT' and result['version']==VERSION
    assert sorted(result['definition']['files'],key=lambda x:x['path'])==sorted(request['definition']['files'],key=lambda x:x['path'])
    report=json.loads((ROOT/'source-audit.json').read_text('utf-8'));wanted={'id':'wealth-loan-source-1.0.2','version':VERSION,'name':'理财与贷款推荐本体 · 银行1.2适配','assetType':'ontology-source','description':'用户提供的1.0.2本体原件及授权银行场景来源；已上传最新来源版本。原件保留，静态实例未作为当前银行事实载入，推荐执行器未切换。','sourceArchive':{'path':CLOUD+'/originals/'+Path(report['sourceZip']['path']).name,'sha256':EXPECTED,'bytes':report['sourceZip']['bytes']},'cloudResourceRoot':CLOUD,'ontologyBundleRef':{'id':'wealth-loan','version':VERSION,'digest':result['digest'],'status':'DRAFT'},'counts':report['schemaCounts'],'bankContract':'1.2.0','bankDataSourceState':'CONNECTED_BY_EXISTING_TOOLKIT','publicationState':'CLOUD_SOURCE_CATALOG','enabled':False,'runtimeExecutable':False,'businessAcceptance':False,'sourceValidation':{'providedReportPassed':88,'sourceHashesVerifiedThisTask':86,'fullRecommendationEvaluatedThisTask':False},'previousVersion':'wealth-loan-source-1.0.0','sourceAuditPath':CLOUD+'/source-audit.json'}
    prior=next((x for x in before if x['id']==wanted['id']),None)
    if prior:assert all(prior.get(k)==v for k,v in wanted.items())
    else:api('/registry/assets',wanted)
    final=api('/ontology-bundles/wealth-loan');assert final['version']==VERSION
    old=api('/ontology-bundles/wealth-loan/versions/1.0.0');assert old==original
    registry=api('/registry/assets');index={x['id']:x for x in registry};assert all(index[x['id']]==x for x in before);assert all(index[wanted['id']].get(k)==v for k,v in wanted.items())
    pointer={'id':'wealth-loan','version':VERSION,'digest':result['digest'],'cloudResourceRoot':CLOUD,'originalZipSha256':EXPECTED,'state':'LATEST_SOURCE_DRAFT','runtimePackageUnchanged':'wealth-loan-recommendation-runtime@1.0.0','updatedAt':now()}
    s=connect()
    try:
        code='''from pathlib import Path
import json,os
pointer=Path('/opt/yitong-uap/full/resources/wealth-loan-current.json');value=VALUE
if pointer.exists():
 old=json.loads(pointer.read_text());assert old.get('id')=='wealth-loan';saved=pointer.with_name('wealth-loan-current-before-v102.json')
 if not saved.exists():saved.write_bytes(pointer.read_bytes())
temporary=pointer.with_suffix('.v102.tmp');temporary.write_text(json.dumps(value,indent=2)+'\\n');temporary.chmod(0o640);os.replace(temporary,pointer);assert json.loads(pointer.read_text())==value
print(json.dumps({'status':'PASS_LATEST_SOURCE_POINTER','pointer':str(pointer),'version':value['version']}))
'''.replace('VALUE',repr(pointer))
        r=run(s,'python3 -c '+shlex.quote(code),sudo=True,timeout=15);write(WORK/'LATEST-POINTER.json',r);assert r['exitCode']==0,r
        after=audit(s);write(WORK/'protected-after.json',after);baseline=json.loads((WORK/'protected-before.json').read_text('utf-8'));assert baseline['containers']==after['containers'] and baseline['configs']==after['configs']
    finally:s.close()
    receipt={'status':'CLOUD_LATEST_ONTOLOGY_SOURCE_UPDATED','recordedAt':now(),'id':'wealth-loan','version':VERSION,'state':'DRAFT','digest':result['digest'],'cloudRoot':CLOUD,'cloudCurrentPointer':'/opt/yitong-uap/full/resources/wealth-loan-current.json','originalZipSha256':EXPECTED,'archiveEntriesVerified':87,'manifestFileHashesVerified':86,'attachedFiles':report['platformAttachments'],'attachedBytes':report['platformAttachmentBytes'],'auxiliaryOpenApiRetainedSeparately':True,'previousOntologyUnchanged':True,'existingRegistryRowsUnchanged':len(before),'nonUapContainersUnchanged':len(after['containers']),'businessGatewayConfigsUnchanged':len(after['configs']),'runtimeExecutorSwitched':False,'currentRuntimePackage':'wealth-loan-recommendation-runtime@1.0.0','modelCalls':0,'bankDataCalls':0,'credentialsChanged':False,'servicesRestarted':False,'providedValidationReportPassed':88,'providedChecksRerun':False,'businessAcceptance':False,'formalArchive':'PENDING_Z_UNAVAILABLE'}
    write(ROOT/'cloud-receipt.json',receipt);write(WORK/'published.json',receipt);print(json.dumps(receipt,ensure_ascii=False))

if __name__=='__main__':
    action=sys.argv[1];assert action in {'prepare','upload','publish'};globals()[action]()
