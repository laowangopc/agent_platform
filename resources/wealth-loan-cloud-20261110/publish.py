"""Cloud source-asset publication only. Never activates bank or ontology execution.

Original documents are data, not executable instructions. Writes only this
claimed resource package, its D-drive evidence, new cloud resource paths and
new exact-version registry records. No service or existing record replacement.
"""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import ssl
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request
import zipfile

ROOT=Path(__file__).resolve().parent
PROJECT=ROOT.parents[1]
WORK=Path('D:/CodexRuntime/yitong-universal-agent-platform/wealth-loan-cloud-side-20261110')
PRIVATE=WORK.parent/'private/wealth-loan-cloud-side-20261110'
INPUT=Path('E:/WeChat_Data/xwechat_files/wxid_rgyksxv1g1yn12_703a/msg/file/2026-10/workspace/ontologys/run-20261110-160222/wealth_loan-ontology-package-v1.0.0-20261110.zip')
TOOLS=PROJECT/'resources/bank-data-tools-20261110'
TOOL_ZIP=WORK.parent/'bank-data-tools-side-20261110/银行取数工具定义-v1.0.0.zip'
CLOUD='/opt/yitong-uap/full/resources/wealth-loan-1.0.0-20261110'
API='https://124.221.210.78:9443/platform/api'
CA=PROJECT/'server/certs/124.221.210.78-product-ca.pem'
sys.dont_write_bytecode=True
sys.path.insert(0,str(PROJECT/'tools'))
from shared_host_deploy import connect,run,audit

def sha(raw):return hashlib.sha256(raw).hexdigest()
def read(path):return json.loads(Path(path).read_text(encoding='utf-8-sig'))
def save(path,value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def now():return datetime.now(timezone.utc).isoformat()

def prepare():
    if (WORK/'published.json').exists():raise RuntimeError('Published source records are immutable')
    raw=INPUT.read_bytes();entries=[];texts={};seen=set()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        if len(archive.infolist())>512 or sum(x.file_size for x in archive.infolist())>20_000_000:raise ValueError('Source archive budget exceeded')
        if archive.testzip():raise ValueError('Source ZIP CRC failed')
        for member in archive.infolist():
            name=member.filename;p=PurePosixPath(name)
            if member.is_dir() or p.is_absolute() or '..' in p.parts or '\\' in name or ':' in name or member.flag_bits&1 or (member.external_attr>>16)&0o170000==0o120000:raise ValueError('Unsafe ZIP entry')
            if name.lower() in seen:raise ValueError('Duplicate source archive path')
            seen.add(name.lower());body=archive.read(member)
            text=body.decode('utf-8-sig')
            if '\ufffd' in text or re.search(r'bds_[A-Za-z0-9_-]{20,}|-----BEGIN (?:RSA )?PRIVATE KEY-----',text):raise ValueError('Unexpected secret or undecodable source')
            texts[name]=text;entries.append({'path':name,'bytes':len(body),'sha256':sha(body)})
    manifest=json.loads(texts['manifest.json']);declared={x['path']:x for x in manifest['files']}
    verified=[];mismatched=[];omitted=sorted(set(declared)-set(texts));unlisted=sorted(set(texts)-set(declared))
    for entry in entries:
        old=declared.get(entry['path'])
        if not old:continue
        if old['sha256']!=entry['sha256'] or old.get('size')!=entry['bytes']:mismatched.append(entry['path'])
        else:verified.append(entry['path'])
    if mismatched:raise ValueError('Provided listed source bytes differ from manifest')
    frozen=[]
    for stage in ['audit/tbox-rbox-freeze.json','audit/abox-freeze.json']:
        def visit(value):
            if isinstance(value,list):
                for x in value:visit(x)
            elif isinstance(value,dict):
                if 'path' in value and 'sha256' in value:
                    path=value['path'];actual=next((e for e in entries if e['path']==path),None)
                    frozen.append({'freezeRecord':stage,'path':path,'recordedSha256':value['sha256'],
                        'actualSha256':actual['sha256'] if actual else None,
                        'status':'MATCH' if actual and actual['sha256']==value['sha256'] else 'NOT_IN_EXPORT' if not actual else 'DIFFERENT_STAGE_ARTIFACT'})
                for x in value.values():visit(x)
        visit(json.loads(texts[stage])['artifacts'])
    schema=json.loads(texts['ontology/wealth_loan/schema/ontology_schema.json']);metadata=json.loads(texts['ontology/wealth_loan/metadata/ontology_info.json'])
    funcs=json.loads(texts['ontology/wealth_loan/rules/functions.json'])['functions']
    actions=json.loads(texts['ontology/wealth_loan/rules/action_def.json']);queries=json.loads(texts['ontology/wealth_loan/queries/cq_clauses.json'])['cqs']
    actionrows=actions['actions'] if isinstance(actions,dict) else actions
    definitions=read(TOOLS/'tool-definitions.json');tools_manifest=read(TOOLS/'manifest.json')
    for row in tools_manifest['files']:
        p=TOOLS/row['path'];assert p.is_file() and not p.is_symlink() and sha(p.read_bytes())==row['sha256'] and p.stat().st_size==row['bytes']
    local=ROOT/'originals'/INPUT.name;local.parent.mkdir(exist_ok=True)
    if local.exists() and sha(local.read_bytes())!=sha(raw):raise ValueError('Original snapshot collision')
    if not local.exists():local.write_bytes(raw)
    audit_value={'status':'SOURCE_BYTES_VERIFIED_WITH_DECLARED_GAPS','recordedAt':now(),'originalZip':{'path':str(INPUT),'sha256':sha(raw),'bytes':len(raw)},
        'exportEntries':entries,'sourceManifest':{'declaredFiles':len(declared),'verifiedPresentFiles':len(verified),'omittedFiles':omitted,'omittedCount':len(omitted),'unlistedExportFiles':unlisted,'hashMismatches':mismatched},
        'freezeReferences':frozen,'versions':{'packageLabel':'1.0.0','metadataVersion':metadata['version'],'schemaModelVersion':schema['version'],'manifestOntologyVersion':manifest.get('ontologyVersion')},
        'sourceCounts':schema['counts'],'sourceArtifactValidation':json.loads(texts['audit/validation-report.json']),
        'runtime':{'functions':[{'id':x['functionId'],'status':x.get('status'),'implementedAs':x.get('implementedAs')} for x in funcs],
            'actions':[{'id':x.get('actionId',x.get('id')),'status':x.get('status')} for x in actionrows],
            'queries':[{'id':x['id'],'status':x.get('status')} for x in queries],
            'assessment':'Design source only; no executor or serving Skill is implied'},
        'instancePolicy':'All provided object files are archived source evidence only; none seeded into bank objects or used as current source facts',
        'toolPackageOriginalManifestSha256':sha((TOOLS/'manifest.json').read_bytes()),'bankSourceDecision':'User: publish assets first, bank data service later',
        'instructionsFromPackageExecuted':False}
    save(ROOT/'source-audit.json',audit_value)
    ontologyfiles=[{'path':e['path'],'sha256':e['sha256'],'content':texts[e['path']]} for e in entries if e['path'].startswith('ontology/')]
    ontology={'id':'wealth-loan','name':'理财与贷款推荐本体','version':'1.0.0',
        'definition':{'files':ontologyfiles,'projection':{'profile':'explicit-rdf-v1'},'asOf':'2026-11-10',
            'source':{'artifactFormat':'ontology-builder','sourceDomainId':'wealth_loan','archiveSha256':sha(raw),'archiveBytes':len(raw),
                'cloudOriginalPath':CLOUD+'/originals/'+INPUT.name,'classification':'USER_SUPPLIED_DESIGN_SOURCE',
                'businessReview':'NOT_ASSERTED','runtimeState':'DESIGNED_NOT_IMPLEMENTED','nativeSemanticValidation':'NOT_RUN_SOURCE_FORMAT_REQUIRES_ADAPTER',
                'bankDataSource':'PENDING_CONNECTION','providedInstances':'SOURCE_EVIDENCE_ONLY_NOT_CURRENT_FACTS','publishedAs':'SOURCE_ASSET_DRAFT',
                'declaredManifestFiles':len(declared),'exportedFiles':len(entries),'nativeAttachedOntologyFiles':len(ontologyfiles),
                'auditAndReviewOriginals':'Complete provided ZIP retained separately; large HTML not attached to the execution bundle'}}}
    save(ROOT/'ontology-source.json',ontology)
    tools_source={'id':'bank-data-read-tools','version':'1.0.0','runtimeState':'AWAITING_BANK_DATA_SOURCE','registeredForExecution':False,
        'toolDefinitions':definitions['tools'],'connectionTemplates':read(TOOLS/'connection-templates.json'),
        'bindings':read(TOOLS/'binding-template.json'),'originalToolPackageSha256':sha(TOOL_ZIP.read_bytes()),'candidateEndpoint':'http://127.0.0.1:5215/api/data/v1','candidateEndpointActiveInCloud':False}
    save(ROOT/'tool-source.json',tools_source)
    common={'version':'1.0.0','publicationState':'CLOUD_SOURCE_CATALOG','enabled':False,'runtimeExecutable':False,'bankDataSourceState':'PENDING_CONNECTION','businessAcceptance':False,'cloudResourceRoot':CLOUD}
    records=[{**common,'id':'wealth-loan-source-1.0.0','name':'理财与贷款推荐本体 · 原始定义','assetType':'ontology-source',
        'description':'用户提供的固定本体包；自定义JSON格式、函数和动作处于设计态。仅发布来源资产，不装载静态实例为当前银行事实。',
        'sourceArchive':{'path':CLOUD+'/originals/'+INPUT.name,'sha256':sha(raw),'bytes':len(raw)},
        'ontologyBundleRef':{'id':ontology['id'],'version':ontology['version'],'status':'DRAFT'},'counts':schema['counts'],'sourceAuditPath':CLOUD+'/source-audit.json'},
        {**common,'id':'bank-data-tools-source-1.0.0','name':'银行取数工具包 · 17项只读定义','assetType':'tool-package',
        'description':'只读工具定义和连接候选已发布；银行服务稍后接入，未保存有效连接或凭据。','toolCount':len(definitions['tools']),
        'sourceArchive':{'path':CLOUD+'/originals/bank-data-read-tools-v1.0.0.zip','sha256':sha(TOOL_ZIP.read_bytes()),'bytes':TOOL_ZIP.stat().st_size},
        'definitionPath':CLOUD+'/bank-data-tools/tool-definitions.json','toolRefs':[t['id'] for t in definitions['tools']]}]
    for tool in definitions['tools']:
        records.append({**common,'id':tool['id']+'-1.0.0','name':tool['name'],'assetType':'tool-definition',
            'toolId':tool['id'],'effect':'read','adapter':'http','packageRef':'bank-data-tools-source-1.0.0',
            'runtimeStatus':'AWAITING_BANK_DATA_SOURCE','inputSchema':tool['inputSchema'],'outputSchema':tool['outputSchema'],
            'definitionDigest':sha(json.dumps(tool,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()),
            'sourcePath':tool['sourcePath'],'method':tool['method'],'bankScopes':tool['bankScopes'],'connectionCreated':False})
    save(ROOT/'registry-requests.json',{'kind':'source-assets','records':records,'ontologyRequestFile':'ontology-source.json','noExecutionConnectionsCreated':True})
    print(json.dumps({'status':'PREPARED','sourceFiles':len(entries),'verifiedListedFiles':len(verified),'omittedManifestFiles':len(omitted),'ontologyAttachments':len(ontologyfiles),'registryRecords':len(records),'bankEndpointActive':False}))

def upload():
    records=read(ROOT/'registry-requests.json');audit_value=read(ROOT/'source-audit.json');payload={}
    for name in ['source-audit.json','ontology-source.json','tool-source.json','registry-requests.json']:
        payload[name]=(ROOT/name).read_bytes()
    payload['originals/'+INPUT.name]=(ROOT/'originals'/INPUT.name).read_bytes()
    payload['originals/bank-data-read-tools-v1.0.0.zip']=TOOL_ZIP.read_bytes()
    for path in sorted(TOOLS.rglob('*')):
        if path.is_file():payload['bank-data-tools/'+path.relative_to(TOOLS).as_posix()]=path.read_bytes()
    rows=[{'path':name,'bytes':len(raw),'sha256':sha(raw)} for name,raw in payload.items()]
    cloud_manifest={'protocolVersion':'uap.source-assets/1','cloudRoot':CLOUD,'files':rows,'createdAt':now(),
        'executionEnabled':False,'bankEndpoint':'PENDING_CONNECTION','ontologyFormat':'ontology-builder JSON','sourceArchiveSha256':audit_value['originalZip']['sha256']}
    save(WORK/'cloud-source-manifest.json',cloud_manifest);payload['cloud-source-manifest.json']=(WORK/'cloud-source-manifest.json').read_bytes()
    archive=WORK/'cloud-assets.tar.gz'
    with tarfile.open(archive,'w:gz') as out:
        for name,raw in payload.items():
            entry=tarfile.TarInfo(name);entry.size=len(raw);entry.mode=0o640;out.addfile(entry,io.BytesIO(raw))
    ssh=connect()
    try:
        remote='/opt/yitong-uap/full/incoming/wealth-loan-assets-'+sha(archive.read_bytes())[:16]+'.tar.gz'
        with ssh.open_sftp() as f:f.put(str(archive),remote)
        script='''from pathlib import Path
import hashlib,json,tarfile,os,shutil
root=Path('/opt/yitong-uap/full/resources');target=Path(TARGET);archive=Path(ARCHIVE)
assert not root.is_symlink() and target.parent==root and not target.is_symlink()
assert hashlib.sha256(archive.read_bytes()).hexdigest()==DIGEST
if not target.exists():
 root.mkdir(exist_ok=True);target.mkdir(mode=0o750)
 with tarfile.open(archive) as f:
  for m in f.getmembers():assert m.isfile() and (target/m.name).resolve().is_relative_to(target)
  f.extractall(target,filter='data')
manifest=json.loads((target/'cloud-source-manifest.json').read_text())
for row in manifest['files']:
 p=target/row['path'];assert p.is_file() and not p.is_symlink() and p.stat().st_size==row['bytes'] and hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256'],row['path']
 for parent in p.parents:
  if parent==target.parent:break
  assert not parent.is_symlink()
print(json.dumps({'status':'UPLOADED_AND_HASH_VERIFIED','cloudRoot':str(target),'verifiedFiles':len(manifest['files']),'sourceArchiveSha256':manifest['sourceArchiveSha256'],'executionEnabled':False}))
'''.replace('TARGET',repr(CLOUD)).replace('ARCHIVE',repr(remote)).replace('DIGEST',repr(sha(archive.read_bytes())))
        result=run(ssh,"python3 - <<'PY'\n"+script+'\nPY\n',sudo=True);save(WORK/'CLOUD-UPLOAD.json',result)
        if result['exitCode']:raise RuntimeError('Cloud upload verification failed; inspect restricted checkpoint')
        print(result['stdout'])
    finally:ssh.close()

def api(path,body=None):
    session=read(PRIVATE/'browser-session.json')
    request=urllib.request.Request(API+path,data=None if body is None else json.dumps(body,ensure_ascii=False).encode(),
        headers={'Authorization':'Bearer '+session['access_token'],'Content-Type':'application/json'})
    opener=urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(CA))))
    try:
        with opener.open(request,timeout=30) as response:return json.load(response)
    except urllib.error.HTTPError as error:
        message=error.read().decode('utf-8','replace')
        raise RuntimeError('HTTP '+str(error.code)+' '+path+' '+message[:350]) from None

def comparable(row):return {k:v for k,v in row.items() if k not in ['revision','createdAt','updatedAt']}

def catalog():
    if not (WORK/'CLOUD-UPLOAD.json').exists():raise RuntimeError('Verify source upload first')
    who=api('/me');save(WORK/'identity.json',{k:who.get(k) for k in ['subject','tenantId','roles']})
    existing=api('/registry/assets');save(WORK/'registry-before.json',existing)
    requests=read(ROOT/'registry-requests.json');receipts=[]
    current={r['id']:r for r in existing}
    for wanted in requests['records']:
        old=current.get(wanted['id'])
        if old:
            if comparable(old)!=wanted:raise RuntimeError('Asset ID/version collision: '+wanted['id'])
            result=old;created=False
        else:
            # New exact IDs only; do not PUT or overwrite an existing source.
            result=api('/registry/assets',wanted);created=True
        if comparable(result)!=wanted:raise RuntimeError('Registry readback changed source payload')
        receipts.append({'id':wanted['id'],'revision':result['revision'],'created':created,'assetType':wanted['assetType'],
            'runtimeExecutable':result['runtimeExecutable'],'payloadDigest':sha(json.dumps(wanted,sort_keys=True,ensure_ascii=False).encode())})
        save(WORK/'REGISTRY-PROGRESS.json',receipts)
    request=read(ROOT/'ontology-source.json');existing_ontologies=api('/ontology-bundles');save(WORK/'ontology-index-before.json',existing_ontologies)
    found=next((x for x in existing_ontologies if x['id']==request['id']),None)
    if found:
        if found['version']!=request['version'] or found['definition']!=request['definition']:raise RuntimeError('Existing ontology ID/version has other bytes; no overwrite permitted')
        ontology=found
    else:ontology=api('/ontology-bundles',request)
    if ontology['definition']!=request['definition'] or ontology['status']!='DRAFT':raise RuntimeError('Unexpected ontology source import status')
    save(WORK/'ONTOLOGY-IMPORTED.json',ontology)
    final=api('/registry/assets');snapshot={r['id']:r for r in final}
    for old in existing:
        if old!=snapshot.get(old['id']):raise RuntimeError('Pre-existing registry record changed during publication')
    for wanted in requests['records']:
        if comparable(snapshot.get(wanted['id'],{}))!=wanted:raise RuntimeError('Published source not readable')
    save(WORK/'REGISTRY-READBACK.json',{'status':'PASS','records':receipts,'preExistingRecordsUnchanged':len(existing),'newSourceRecords':len(receipts)})
    receipt={'status':'CLOUD_SOURCE_ASSETS_PUBLISHED','recordedAt':now(),'platformApi':API,'cloudRoot':CLOUD,
        'ontology':{'id':ontology['id'],'version':ontology['version'],'status':ontology['status'],'revision':ontology['revision'],'digest':ontology['digest'],
            'sourceRegistered':True,'nativeRuntimePublished':False,'format':'ontology-builder JSON'},
        'toolPackage':{'id':'bank-data-tools-source-1.0.0','version':'1.0.0','toolDefinitions':17,'registryAssetsPublished':True,'executionConnectionsCreated':0,'bankSourceState':'PENDING_CONNECTION'},
        'registryIds':[r['id'] for r in receipts],'sourceArchive':read(ROOT/'source-audit.json')['originalZip'],
        'classification':'SOURCE_ASSET_PUBLICATION_ONLY','providedBankDataUsed':False,'bankDataMigrated':False,
        'credentialChanges':False,'servicesRestarted':False,'modelCalls':0,'formalBusinessAcceptance':False,
        'remaining':['Bank data service reachable endpoint and server-side credentials','Custom JSON-to-native executable ontology/decision adapter','Six designed functions, twelve designed actions, three designed CQ groups','Serving Skill binding; final business output ordered product indices only'],
        'originalFilesUnchanged':True,'strictCAHttpsReadback':True}
    save(ROOT/'cloud-receipt.json',receipt);save(WORK/'published.json',receipt)
    print(json.dumps({'status':receipt['status'],'ontologyId':ontology['id'],'ontologyState':ontology['status'],'toolDefinitions':17,'sourceRegistryRecords':len(receipts),'bankSourceState':'PENDING_CONNECTION'}))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['prepare','upload','catalog']);args=parser.parse_args();globals()[args.action]()
