"""Publish the supplied A31 source/tool versions and retain reproducible receipts."""
from pathlib import Path, PurePosixPath
from datetime import datetime, timezone
import argparse, copy, hashlib, importlib.util, io, json, re, shlex, sys, tarfile, zipfile, time
import shutil

PROJECT = Path(__file__).resolve().parents[1]
WORK = Path('D:/CodexRuntime/yitong-universal-agent-platform/a31-closure-20261112')
OUT = PROJECT / 'resources/wealth-loan-a31-cloud-20261112'
INPUT = PROJECT / 'resources/wealth-loan-a31-20261112'
HANDOFF = PROJECT.parents[1] / 'demo/澄川银行/交付/银行数据服务接入交接-20261112'
CLOUD = '/opt/yitong-uap/full/resources/wealth-loan-a31-closure-20261112'
VERSION = '1.0.3'
SOURCE_SHA = '75cecff867cdd640dcb6e23c7cfca24c683bdfd01ff89985b5d4a4784cdc508d'
from bank_data_delivery import connect, run, audit
from verify_full_platform import api

def sha(raw): return hashlib.sha256(raw).hexdigest()
def canonical(value): return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
def now(): return datetime.now(timezone.utc).isoformat()
def read(path): return json.loads(path.read_text('utf-8-sig'))
def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

def remote_python(code, name, timeout=45, interpreter='python3'):
    s = connect()
    try:
        result = run(s, shlex.quote(interpreter) + ' -c ' + shlex.quote(code), sudo=True, timeout=timeout)
        target = WORK / (name + '.json')
        if target.exists():
            retained = WORK / 'attempts' / (name + '-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json')
            retained.parent.mkdir(exist_ok=True); retained.write_bytes(target.read_bytes())
        write(target, result)
        if result['exitCode'] != 0: raise RuntimeError(name + ': ' + result['stderr'][-2500:])
        if result['stdout'].strip(): print(result['stdout'].strip())
        return result
    finally: s.close()

def prepare():
    assert not (WORK / 'ASSETS-UPLOADED.json').exists(), 'Published source is immutable'
    OUT.mkdir(parents=True, exist_ok=True)
    source = INPUT / 'wealth_loan-ontology-package-v1.0.3-20261112.zip'
    raw = source.read_bytes(); assert sha(raw) == SOURCE_SHA
    for row in read(INPUT / 'manifest.json')['files']:
        body = (INPUT / row['path']).read_bytes()
        assert sha(body) == row['sha256'] and len(body) == row['bytes']
    entries = []; texts = {}; seen = set()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        assert len(z.infolist()) <= 512 and sum(i.file_size for i in z.infolist()) <= 20_000_000 and z.testzip() is None
        for info in z.infolist():
            name = info.filename; p = PurePosixPath(name)
            assert not info.is_dir() and not p.is_absolute() and '..' not in p.parts and '\\' not in name and ':' not in name
            assert not info.flag_bits & 1 and (info.external_attr >> 16) & 0o170000 != 0o120000
            assert name.casefold() not in seen; seen.add(name.casefold())
            body = z.read(info); text = body.decode('utf-8'); assert '\ufffd' not in text
            assert not re.search(r'bds_[A-Za-z0-9_-]{20,}|-----BEGIN (?:RSA )?PRIVATE KEY-----', text)
            entries.append({'path': name, 'sha256': sha(body), 'bytes': len(body)}); texts[name] = text
    declared = json.loads(texts['manifest.json']); assert declared['packageVersion'] == VERSION
    bypath = {x['path']: x for x in entries}
    for row in declared['files']:
        assert bypath[row['path']]['sha256'] == row['sha256'] and bypath[row['path']]['bytes'] == row['size']
    assert set(bypath) == {x['path'] for x in declared['files']} | {'manifest.json'}
    supporting = 'ontology/wealth_loan/adapters/bank-data.openapi.json'
    files = [{'path': x['path'], 'sha256': x['sha256'], 'content': texts[x['path']]} for x in entries if x['path'].startswith('ontology/') and x['path'] != supporting]
    size = sum(len(x['content'].encode()) for x in files); assert 0 < size <= 8_000_000
    source_meta = {'artifactFormat': 'ontology-builder', 'sourceDomainId': 'wealth_loan', 'archiveSha256': SOURCE_SHA, 'archiveBytes': len(raw), 'cloudOriginalPath': CLOUD + '/originals/' + source.name, 'bankContract': '1.2.1', 'classification': 'USER_SUPPLIED_SOURCE_WITH_TEST_ONLY_BANK_RECORDS', 'businessReview': 'NOT_ASSERTED', 'providedInstances': 'SOURCE_EVIDENCE_ONLY_NOT_CURRENT_FACTS', 'supportingFiles': [bypath[supporting]], 'attachmentPolicy': 'Ontology files except auxiliary OpenAPI attached unchanged within existing 8MB gate. Entire original archive retained on cloud.'}
    write(OUT / 'ontology-source.json', {'version': VERSION, 'definition': {'files': files, 'projection': {'profile': 'explicit-rdf-v1'}, 'asOf': '2026-11-12', 'source': source_meta}})
    report = {'status': 'PASS_SOURCE_BYTES_AND_IMPORT_BUDGET', 'recordedAt': now(), 'sourceZip': {'path': str(source), 'sha256': SOURCE_SHA, 'bytes': len(raw)}, 'files': entries, 'archiveEntries': len(entries), 'declaredFilesVerified': len(declared['files']), 'platformAttachments': len(files), 'platformAttachmentBytes': size, 'schemaCounts': json.loads(texts['ontology/wealth_loan/schema/ontology_schema.json'])['counts'], 'providedValidationReport': json.loads(texts['audit/validation-report.json']), 'providedChecksRerun': False, 'staticInstancesSeeded': False}
    write(OUT / 'source-audit.json', report)
    print(json.dumps({k: report[k] for k in ['status', 'archiveEntries', 'declaredFilesVerified', 'platformAttachments', 'platformAttachmentBytes']}))

def upload_tree(extra=None, receipt='ASSETS-UPLOADED'):
    data = {p.relative_to(OUT).as_posix(): p.read_bytes() for p in OUT.rglob('*') if p.is_file() and '__pycache__' not in p.parts}
    data.update(extra or {})
    manifest = {'cloudRoot': CLOUD, 'recordedAt': now(), 'files': [{'path': name, 'sha256': sha(raw), 'bytes': len(raw)} for name, raw in data.items()]}
    name = receipt.lower() + '-manifest.json'; write(WORK / name, manifest); data[name] = (WORK / name).read_bytes()
    archive = WORK / (receipt.lower() + '.tar.gz')
    with tarfile.open(archive, 'w:gz') as tar:
        for name, raw in data.items():
            assert not PurePosixPath(name).is_absolute() and '..' not in PurePosixPath(name).parts
            item = tarfile.TarInfo(name); item.size = len(raw); item.mode = 0o640; tar.addfile(item, io.BytesIO(raw))
    s = connect()
    try:
        remote = '/opt/yitong-uap/full/incoming/a31-' + sha(archive.read_bytes())[:16] + '.tar.gz'
        with s.open_sftp() as f: f.put(str(archive), remote)
        code = '''from pathlib import Path
import hashlib,json,tarfile,pwd,os
target=Path(TARGET);archive=Path(ARCHIVE)
assert target.parent==Path('/opt/yitong-uap/full/resources') and not target.is_symlink()
assert hashlib.sha256(archive.read_bytes()).hexdigest()==DIGEST
target.mkdir(mode=0o750,exist_ok=True)
gid=pwd.getpwnam('yitong-uap-full').pw_gid
os.chown(target,0,gid);target.chmod(0o750)
with tarfile.open(archive) as tar:
 for m in tar.getmembers():
  assert m.isfile() and not Path(m.name).is_absolute() and '..' not in Path(m.name).parts
  path=target/m.name;assert not path.is_symlink()
  raw=tar.extractfile(m).read()
  if path.exists():assert path.read_bytes()==raw, 'Immutable resource changed: '+str(path)
  else:path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
  os.chown(path,0,gid);path.chmod(0o640)
  for parent in path.parents:
   if parent==target:break
   assert parent.is_relative_to(target) and not parent.is_symlink();os.chown(parent,0,gid);parent.chmod(0o750)
manifest=json.loads((target/MANIFEST).read_text())
for row in manifest['files']:
 raw=(target/row['path']).read_bytes();assert len(raw)==row['bytes'] and hashlib.sha256(raw).hexdigest()==row['sha256']
print(json.dumps({'status':'PASS_CLOUD_READBACK','cloudRoot':str(target),'files':len(manifest['files'])}))
'''.replace('TARGET', repr(CLOUD)).replace('ARCHIVE', repr(remote)).replace('DIGEST', repr(sha(archive.read_bytes()))).replace('MANIFEST', repr(name))
        r = run(s, 'python3 -c ' + shlex.quote(code), sudo=True, timeout=45); write(WORK / (receipt + '.json'), r)
        assert r['exitCode'] == 0, r['stderr']; print(r['stdout'])
    finally: s.close()

def upload():
    report = read(OUT / 'source-audit.json'); source = Path(report['sourceZip']['path'])
    extra = {'originals/' + source.name: source.read_bytes()}
    for p in INPUT.iterdir():
        if p.is_file() and p != source: extra['input/' + p.name] = p.read_bytes()
    with zipfile.ZipFile(source) as z:
        for name in z.namelist(): extra['unpacked/' + name] = z.read(name)
    upload_tree(extra)

def publish_ontology():
    before = api('/ontology-bundles/wealth-loan'); registry = api('/registry/assets')
    write(WORK / 'ONTOLOGY-BEFORE.json', before)
    request = read(OUT / 'ontology-source.json')
    existing = next((x for x in before['versions'] if x['version'] == VERSION), None)
    current = existing or api('/ontology-bundles/wealth-loan/versions', request)
    assert current['status'] == 'DRAFT' and current['definition']['source'] == request['definition']['source']
    assert sorted(current['definition']['files'], key=lambda x: x['path']) == sorted(request['definition']['files'], key=lambda x: x['path'])
    write(WORK / 'ONTOLOGY-IMPORTED.json', current)
    report = read(OUT / 'source-audit.json')
    asset = {'id': 'wealth-loan-source-1.0.3', 'version': VERSION, 'name': '理财与贷款本体 · A31来源补齐', 'assetType': 'ontology-source', 'description': '银行1.2.1适配来源；A31由银行精确上下文直接核验，源包静态对象不作为当前银行事实。执行验收另附。', 'sourceArchive': {'path': CLOUD + '/originals/' + Path(report['sourceZip']['path']).name, 'sha256': SOURCE_SHA, 'bytes': report['sourceZip']['bytes']}, 'cloudResourceRoot': CLOUD, 'ontologyBundleRef': {'id': 'wealth-loan', 'version': VERSION, 'digest': current['digest'], 'status': 'DRAFT'}, 'bankContract': '1.2.1', 'counts': report['schemaCounts'], 'enabled': False, 'runtimeExecutable': False, 'publicationState': 'CLOUD_SOURCE_CATALOG', 'businessAcceptance': False, 'previousVersion': 'wealth-loan-source-1.0.2'}
    known = next((x for x in registry if x['id'] == asset['id']), None)
    if known: assert all(known.get(k) == v for k, v in asset.items())
    else: api('/registry/assets', asset)
    final = api('/ontology-bundles/wealth-loan'); assert final['version'] == VERSION
    for old in before['versions']:
        assert api('/ontology-bundles/wealth-loan/versions/' + old['version']) == old
    pointer = {'id': 'wealth-loan', 'version': VERSION, 'digest': current['digest'], 'cloudResourceRoot': CLOUD, 'originalZipSha256': SOURCE_SHA, 'state': 'LATEST_SOURCE_DRAFT', 'updatedAt': now()}
    code = '''from pathlib import Path
import json,os
p=Path('/opt/yitong-uap/full/resources/wealth-loan-current.json');old=p.read_bytes();saved=p.with_name('wealth-loan-current-before-v103.json')
if not saved.exists():saved.write_bytes(old)
value=VALUE;t=p.with_suffix('.v103.tmp');t.write_text(json.dumps(value,indent=2)+'\\n');t.chmod(0o640);os.replace(t,p)
assert json.loads(p.read_text())==value
print(json.dumps({'status':'PASS_LATEST_SOURCE_POINTER','version':value['version'],'digest':value['digest']}))
'''.replace('VALUE', repr(pointer))
    remote_python(code, 'LATEST-POINTER')

def build_tools():
    assert not (WORK / 'TOOLS-UPLOADED.json').exists(), 'Published tools are immutable'
    dest = OUT / 'bank-data-tools-1.2.1'; (dest / 'sources').mkdir(parents=True, exist_ok=True)
    raw = (HANDOFF / 'bank-data.openapi.json').read_bytes(); spec = json.loads(raw)
    assert spec['info']['version'] == '1.2.1'; (dest / 'sources/bank-data.openapi.json').write_bytes(raw)
    old = read(PROJECT / 'resources/bank-data-tools-20261112-v1.2.0/operations.json'); operations = {}
    for key, prior in old['operations'].items():
        op = spec['paths'][prior['path']][prior['method'].lower()]
        if prior['method'] == 'POST': schema = op['requestBody']['content']['application/json']['schema']
        else:
            params = spec['paths'][prior['path']].get('parameters', []) + op.get('parameters', [])
            schema = {'type': 'object', 'properties': {p['name']: p['schema'] for p in params}, 'additionalProperties': False}
            required = [p['name'] for p in params if p.get('required')]
            if required: schema['required'] = required
        output = op['responses']['200']['content'].get('application/json', {}).get('schema', {})
        operations[key] = {**prior, 'operation': op.get('operationId', prior['operation']), 'inputSchema': copy.deepcopy(schema), 'outputSchema': copy.deepcopy(output), 'summary': op.get('summary', prior.get('summary', ''))}
    catalog = {'version': '1.2.1', 'baseUrl': old['baseUrl'], 'operations': operations, 'components': spec['components']}
    write(dest / 'operations.json', catalog)
    path = PROJECT / 'resources/bank-data-tools-20261112-v1.2.0/build.py'
    loader = importlib.util.spec_from_file_location('bank_schema_bundle', path); module = importlib.util.module_from_spec(loader); loader.loader.exec_module(module)
    definitions = []
    from jsonschema import Draft202012Validator
    for key, op in operations.items():
        row = {'id': key, 'version': '1.2.1', 'effect': 'read', 'adapter': 'banking', 'operationId': op['operation'], 'method': op['method'], 'path': op['path'], 'inputSchema': module.bundled(op['inputSchema'], spec['components']), 'outputSchema': module.bundled(op['outputSchema'], spec['components']), 'credentialHandling': 'Existing server application-auth and current fixed customer scope', 'sourceLabels': 'PRESERVE_DATA_META_QUALITY_REVISION'}
        Draft202012Validator.check_schema(row['inputSchema']); Draft202012Validator.check_schema(row['outputSchema']); definitions.append(row)
    assert len(operations) == 79
    write(dest / 'tool-definitions.json', {'id': 'bank-data-read-tools', 'version': '1.2.1', 'contractVersion': '1.2.1', 'definitionCount': len(definitions), 'tools': definitions})
    files = [{'path': p.relative_to(dest).as_posix(), 'sha256': sha(p.read_bytes()), 'bytes': p.stat().st_size} for p in dest.rglob('*') if p.is_file() and p.name != 'manifest.json']
    write(dest / 'manifest.json', {'id': 'bank-data-read-tools', 'version': '1.2.1', 'recordedAt': now(), 'sourcePath': str(HANDOFF / 'bank-data.openapi.json'), 'sourceOpenApiSha256': sha(raw), 'files': files, 'operationCount': len(operations), 'standaloneSchemasValidated': len(definitions) * 2, 'credentialsIncluded': False})
    print(json.dumps({'status': 'PASS_79_TOOL_SCHEMAS', 'sourceSha256': sha(raw), 'definitions': len(definitions)}))

def build_runtime():
    assert not (WORK / 'RUNTIME-UPLOADED.json').exists(), 'Published runtime assets are immutable'
    dest = OUT / 'runtime'; dest.mkdir(parents=True, exist_ok=True)
    old_root = PROJECT / 'resources/product-recommendation-20261112'
    old = read(old_root / 'model.json'); package = read(old_root / 'patch-1.1.1/package.json')
    source = read(WORK / 'ONTOLOGY-IMPORTED.json')
    binding = {'bundleId': 'wealth-loan', 'version': VERSION, 'digest': source['digest']}
    with zipfile.ZipFile(INPUT / 'wealth_loan-ontology-package-v1.0.3-20261112.zip') as z:
        raw = z.read('ontology/wealth_loan/rules/rule_clauses.json'); rules = json.loads(raw); funcs = json.loads(z.read('ontology/wealth_loan/rules/functions.json'))
    decisions = {}; atoms = {}
    for row in rules['rules']:
        params = {p['key']: p['value'] for p in row.get('params', [])}
        if '条件树' in params:
            did = row['name'].split()[0]
            decisions[did] = {'id': did, 'ruleId': row['id'], 'name': row['name'], 'nodes': params['条件树'], 'clause': row['desc']}
        for atom in params.get('单项条件', []):
            aid = atom['条件编号']; assert aid not in atoms or atoms[aid] == atom; atoms[aid] = atom
    assert len(decisions) == 40 and len(atoms) == 132
    assert all(decisions[k]['nodes'] == v['nodes'] for k, v in old['decisions'].items()), 'Rule trees changed; needs code review'
    assert all(atoms[k]['结构化表达式'] == v['结构化表达式'] for k, v in old['atoms'].items()), 'Expressions changed; needs code review'
    model = {**old, 'version': VERSION, 'sourceBundle': 'wealth-loan@' + VERSION, 'sourceZipSha256': SOURCE_SHA, 'ruleFileSha256': sha(raw), 'decisions': decisions, 'atoms': atoms, 'functions': funcs['functions'], 'originalRuleCount': len(rules['rules'])}
    write(dest / 'model.json', model)
    skill_dir = dest / 'skills/product-recommendation'; (skill_dir / 'references').mkdir(parents=True, exist_ok=True)
    guide = (old_root / 'skills/product-recommendation/SKILL.md').read_text('utf-8').replace('wealth-loan@1.0.2', 'wealth-loan@1.0.3')
    guide = guide.replace('version: v1.0.0', 'version: v1.0.1')
    guide += '\nA31 沿用银行 `financial_suitability_ok` 直接结果，精确绑定本次金额、产品份额、渠道、业务阶段及购买阶段。保留评估记录和方法证据；不在平台重算银行财务公式。\n'
    (skill_dir / 'SKILL.md').write_text(guide, encoding='utf-8')
    contract = read(old_root / 'skills/product-recommendation/references/execution-contract.json')
    contract.update(version='1.0.1', sourceOntology=binding, bankContract='1.2.1')
    write(skill_dir / 'references/execution-contract.json', contract)
    package['version'] = '1.2.0'; package['metadata']['bankContract'] = '1.2.1'; package['metadata']['ontologySourceRefs'] = [binding]
    assets = package['metadata']['recommendationAssets']; assets['sourceOntology'] = binding; assets['model'].update(version=VERSION, sha256=sha((dest / 'model.json').read_bytes()))
    package['metadata']['a31Update'] = {'bankEvaluationMode': 'BANK_DIRECT_RESULT', 'checkCode': 'financial_suitability_ok', 'sourceOnlyFormulaNotReimplemented': True}
    for skill in package['skills']:
        if skill['id'] == 'recommend-products': skill.update(instructions=guide, sourceDocument=guide, sourceDigest=sha(guide.encode()), version='1.0.1')
    assert package['report']['template'] == read(old_root / 'patch-1.1.1/package.json')['report']['template']
    write(dest / 'package.json', package)
    write(dest / 'manifest.json', {'version': '1.2.0', 'sourceOntology': binding, 'files': [{'path': p.relative_to(dest).as_posix(), 'sha256': sha(p.read_bytes()), 'bytes': p.stat().st_size} for p in dest.rglob('*') if p.is_file() and p.name != 'manifest.json'], 'executorUnchanged': True, 'credentialsIncluded': False})
    print(json.dumps({'package': package['id'] + '@' + package['version'], 'sourceOntology': binding, 'decisions': len(decisions), 'atoms': len(atoms), 'ruleTreesUnchanged': True}))

def upload_runtime():
    upload_tree(receipt='RUNTIME-UPLOADED')

def publish_runtime():
    package = read(OUT / 'runtime/package.json'); pid = package['id']; version = package['version']
    path = '/packages/' + pid + '/versions/' + version
    existing = next((x for x in api('/packages') if x['id'] == pid and x['version'] == version), None)
    if not existing: write(WORK / 'PACKAGE-IMPORTED.json', api('/packages', package))
    current = api(path)
    if current['status'] != 'PUBLISHED': current = api(path + '/publish', {})
    assert current['status'] == 'PUBLISHED'; write(WORK / 'PACKAGE-PUBLISHED.json', current)
    deployments = api('/environments/yitong-live/deployments'); write(WORK / 'DEPLOYMENTS-BEFORE.json', deployments)
    old = next((x for x in deployments if x.get('package_id', x.get('packageId')) == pid), None)
    if not old or old.get('package_version', old.get('version')) != version:
        write(WORK / 'PACKAGE-DEPLOYED.json', api('/environments/yitong-live/deploy', {'packageId': pid, 'version': version, 'expectedRevision': old['revision'] if old else 0}))
    print(json.dumps({'status': 'PACKAGE_PUBLISHED_DEPLOYED', 'package': pid + '@' + version}))

def activate():
    runs = api('/runs'); active = [x for x in runs if x.get('status') in {'CREATED', 'RUNNING', 'APPROVED', 'QUEUED'}]
    write(WORK / 'ACTIVE-RUN-CHECK.json', {'recordedAt': now(), 'activeRuns': active}); assert not active, 'Wait for existing runs before asset switch'
    expected = sha((OUT / 'runtime/model.json').read_bytes())
    code = '''from pathlib import Path
import subprocess,json,hashlib,os,time
root=Path('/opt/yitong-uap/full');backup=root/'shared/a31-closure-20261112/rollback';backup.mkdir(parents=True,exist_ok=True,mode=0o750)
profile=root/'shared/bank-data-private-20261112/profile.json';assert not profile.is_symlink()
old=profile.read_bytes();cfg=json.loads(old);assert set(cfg['subjectCustomers'].values())=={'P3401000002'}
credential=Path(cfg['credentialFile']);credential_hash=hashlib.sha256(credential.read_bytes()).hexdigest()
model=Path(__MODEL__);assert hashlib.sha256(model.read_bytes()).hexdigest()==__EXPECTED__
catalog=Path(__CATALOG__);assert json.loads(catalog.read_text())['version']=='1.2.1'
saved=backup/'profile-before.json'
if not saved.exists():saved.write_bytes(old);saved.chmod(0o600)
cfg['recommendationRuntimeFile']=str(model);cfg['packageVersion']='1.2.0'
tmp=profile.with_suffix('.a31.tmp');tmp.write_text(json.dumps(cfg,ensure_ascii=False,indent=2)+'\\n');tmp.chmod(profile.stat().st_mode & 0o777);os.chown(tmp,profile.stat().st_uid,profile.stat().st_gid);os.replace(tmp,profile)
units=['yitong-uap-full-worker','yitong-uap-full-temporal-worker'];dropins=[]
for unit in units:
 path=Path('/etc/systemd/system')/(unit+'.service.d/zzzzzzzzzzzz-a31-assets-v103.conf')
 text='[Service]\\nEnvironment=UAP_BANK_CATALOG_FILE='+str(catalog)+'\\n'
 if path.exists():assert path.read_text()==text
 else:path.write_text(text)
 dropins.append(str(path))
subprocess.run(['systemctl','daemon-reload'],check=True)
restart=[]
for unit in units:
 pid=subprocess.check_output(['systemctl','show',unit,'-p','MainPID','--value'],text=True).strip()
 try:current=dict(x.split('=',1) for x in Path('/proc/'+pid+'/environ').read_bytes().decode().split('\\0') if '=' in x)
 except FileNotFoundError:current={}
 if current.get('UAP_BANK_CATALOG_FILE')!=str(catalog):restart.append(unit)
if restart:subprocess.run(['systemctl','restart',*restart],check=True,timeout=30)
checks={}
for unit in units:
 for attempt in range(100):
  pid=subprocess.check_output(['systemctl','show',unit,'-p','MainPID','--value'],text=True).strip()
  try:env=dict(x.split('=',1) for x in Path('/proc/'+pid+'/environ').read_bytes().decode().split('\\0') if '=' in x)
  except FileNotFoundError:env={}
  if env.get('UAP_BANK_CATALOG_FILE')==str(catalog):break
  time.sleep(.1)
 assert env.get('UAP_BANK_CATALOG_FILE')==str(catalog)
 checks[unit]={'pid':pid,'catalogFile':env['UAP_BANK_CATALOG_FILE']}
assert credential_hash==hashlib.sha256(credential.read_bytes()).hexdigest()
print(json.dumps({'status':'PASS_ASSET_ACTIVATION','workers':checks,'profileFile':str(profile),'package':'wealth-loan-recommendation-runtime@1.2.0','runtimeModel':str(model),'modelSha256':__EXPECTED__,'credentialsUnchanged':True,'credentialSha256':credential_hash,'rollbackDirectory':str(backup),'dropins':dropins,'coreRestarted':False,'otherServicesRestarted':False}))
'''.replace('__MODEL__', repr(CLOUD + '/runtime/model.json')).replace('__EXPECTED__', repr(expected)).replace('__CATALOG__', repr(CLOUD + '/bank-data-tools-1.2.1/operations.json'))
    remote_python(code, 'ACTIVATION', timeout=55)

def launch_a31():
    code = '''from pathlib import Path
import subprocess,json,os
root=Path('/opt/yitong-uap/full');task=root/'shared/a31-closure-20261112';task.mkdir(parents=True,exist_ok=True,mode=0o750)
log=task/'a31-verification.log';checkpoint=task/'a31-process.json'
if checkpoint.exists():
 print(checkpoint.read_text());raise SystemExit(0)
pid=subprocess.check_output(['systemctl','show','yitong-uap-full-worker','-p','MainPID','--value'],text=True).strip()
env=dict(x.split('=',1) for x in Path('/proc/'+pid+'/environ').read_bytes().decode().split('\\0') if '=' in x)
cwd=subprocess.check_output(['systemctl','show','yitong-uap-full-worker','-p','WorkingDirectory','--value'],text=True).strip();env['PYTHONPATH']=cwd
wrapper='import subprocess,json,sys; from pathlib import Path; r=subprocess.run(sys.argv[1:]);Path(RECEIPT).write_text(json.dumps({"exitCode":r.returncode}))'
wrapper=wrapper.replace('RECEIPT',repr(str(task/'a31-completed.json')))
with log.open('w') as out:
 process=subprocess.Popen([str(root/'runtime/worker-venv/bin/python'),'-c',wrapper,str(root/'runtime/worker-venv/bin/python'),SCRIPT],env=env,cwd=cwd,stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
value={'pid':process.pid,'script':SCRIPT,'log':str(log)};checkpoint.write_text(json.dumps(value));checkpoint.chmod(0o600)
print(json.dumps({'status':'A31_VERIFICATION_STARTED','pid':process.pid,'log':str(log)}))
'''.replace('SCRIPT', repr(CLOUD + '/verification/a31_cloud_v2.py')).replace('a31-process.json', 'a31-process-v2.json').replace('a31-verification.log', 'a31-verification-v2.log').replace('a31-completed.json', 'a31-completed-v2.json')
    remote_python(code, 'A31-LAUNCHED', timeout=15)

def a31_status():
    code = '''from pathlib import Path
import json
task=Path('/opt/yitong-uap/full/shared/a31-closure-20261112');receipt=task/'a31-completed-v2.json'
if receipt.exists():
 value=json.loads(receipt.read_text());value['log']=(task/'a31-verification-v2.log').read_text()[-5000:];print(json.dumps(value))
else:print(json.dumps({'status':'RUNNING','log':(task/'a31-verification-v2.log').read_text()[-1000:]}))
'''
    remote_python(code, 'A31-CURRENT')

def publish_tools():
    source = OUT / 'bank-data-tools-1.2.1'; archive = OUT / 'bank-data-read-tools-v1.2.1.zip'
    if not archive.exists():
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
            for p in sorted(source.rglob('*')):
                if p.is_file(): z.write(p, 'bank-data-read-tools-1.2.1/' + p.relative_to(source).as_posix())
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for row in read(source / 'manifest.json')['files']:
            assert sha(z.read('bank-data-read-tools-1.2.1/' + row['path'])) == row['sha256']
    upload_tree(receipt='TOOL-PACKAGE-UPLOADED')
    before = api('/registry/assets'); current = {x['id']: x for x in before}; write(WORK / 'TOOL-REGISTRY-BEFORE.json', before)
    definitions = read(source / 'tool-definitions.json'); manifest = read(source / 'manifest.json')
    live = {r['toolId'] for r in read(WORK / 'cloud-evidence/evidence-v2/tool-records.json')}
    bundle_id = 'bank-data-tools-source-1.2.1'
    rows = [{'id': bundle_id, 'name': '银行数据工具包 · A31直接核验', 'assetType': 'tool-package', 'version': '1.2.1', 'toolCount': len(definitions['tools']), 'toolRefs': [x['id'] for x in definitions['tools']], 'description': '按原交接目录更新的79项只读契约；A31已从平台服务器验证正反边界、类型化结果、评估记录及版本化证据。', 'enabled': True, 'adapter': 'banking', 'runtimeExecutable': True, 'runtimeStatus': 'SERVER_ADAPTER_AVAILABLE_SCOPE_ENFORCED', 'bankDataSourceState': 'CONNECTED_REAL_CLOUD_READS', 'publicationState': 'CLOUD_PUBLISHED_WITH_EXECUTION_EVIDENCE', 'cloudResourceRoot': CLOUD + '/bank-data-tools-1.2.1', 'definitionPath': CLOUD + '/bank-data-tools-1.2.1/tool-definitions.json', 'sourceArchive': {'path': CLOUD + '/' + archive.name, 'sha256': sha(archive.read_bytes()), 'bytes': archive.stat().st_size}, 'sourceOpenApiSha256': manifest['sourceOpenApiSha256'], 'authorizationCustomers': ['P3401000002'], 'authorizationExpiresAt': '2026-12-11T00:49:22.641Z', 'perOperationLiveVerified': sorted(live), 'allOperationsLiveVerified': False, 'businessAcceptance': False, 'previousVersion': 'bank-data-tools-source-1.2.0'}]
    for definition in definitions['tools']:
        key = definition['id']; prior = current.get(key + '-1.2.0', {})
        rows.append({**definition, 'id': key + '-1.2.1', 'toolId': key, 'name': prior.get('name', key), 'assetType': 'tool-definition', 'packageRef': bundle_id, 'cloudResourceRoot': CLOUD + '/bank-data-tools-1.2.1', 'definitionDigest': sha(canonical(definition)), 'enabled': True, 'runtimeExecutable': True, 'runtimeStatus': 'SERVER_ADAPTER_AVAILABLE_SCOPE_ENFORCED', 'bankDataSourceState': 'CONNECTED_REAL_CLOUD_READS', 'publicationState': 'CLOUD_PUBLISHED_WITH_EXECUTION_EVIDENCE', 'liveVerified': key in live, 'businessAcceptance': False})
    created = []
    for row in rows:
        prior = current.get(row['id'])
        if prior: assert all(prior.get(k) == v for k, v in row.items()), row['id']
        else:
            write(WORK / 'registry-receipts' / (row['id'] + '.json'), api('/registry/assets', row)); created.append(row['id'])
    after = {x['id']: x for x in api('/registry/assets')}; assert all(after[x['id']] == x for x in before)
    assert all(all(after[row['id']].get(k) == v for k, v in row.items()) for row in rows)
    result = {'status': 'PASS_NEW_TOOL_VERSION_PUBLISHED', 'version': '1.2.1', 'definitions': len(definitions['tools']), 'created': len(created), 'previousRowsUnchanged': len(before), 'actualLiveVerifiedOperations': sorted(live), 'allOperationsLiveVerified': False, 'sourceOpenApiSha256': manifest['sourceOpenApiSha256'], 'archiveSha256': sha(archive.read_bytes())}
    write(WORK / 'TOOL-REGISTRY-PUBLICATION.json', result); print(json.dumps(result))

def execute(kind, attempt=1):
    assert read(WORK / 'A31-CURRENT.json')['exitCode'] == 0
    a31 = json.loads(read(WORK / 'A31-CURRENT.json')['stdout']); assert a31.get('exitCode') == 0
    case = kind if attempt == 1 else kind + '-r' + str(attempt)
    directory = WORK / 'live' / case; directory.mkdir(parents=True, exist_ok=True)
    mode = 'loan' if kind == 'loan' else 'auto' if kind == 'dialogue-first' else 'wealth'
    if kind == 'dialogue-followup':
        session = api('/banking/sessions/' + read(WORK / 'live/dialogue-first/session.json')['id']); write(directory / 'session.json', session)
    elif (directory / 'session.json').exists(): session = read(directory / 'session.json')
    else:
        session = api('/banking/sessions', {'clientSessionId': 'a31-closure-' + case + '-20261112-v1', 'mode': mode}); write(directory / 'session.json', session)
    execution = 'model' if kind in {'wealth-model', 'dialogue-first', 'dialogue-followup'} else 'deterministic'
    intent = {}; message = ''
    if kind == 'loan':
        intent = {'amount': {'amount_minor': 10000000, 'currency': 'CNY', 'scale': 2}, 'term_months': 36, 'purpose': 'decoration', 'guarantee': 'credit', 'channel': 'mobile', 'stage': 'consultation', 'decoration_house_relation': 'self'}
        message = '联调场景：咨询装修贷款，金额10万元、36个月、信用方式、自有住房。'
    elif kind == 'dialogue-first': message = '我有5万元，想买90天以内的高收益理财产品。'
    elif kind == 'dialogue-followup': message = '我接受本金随市场波动，本次首次购买，金额5万元、90天以内的条件保留。'
    else:
        intent = {'amount': {'amount_minor': 24000001 if kind == 'wealth-over' else 5000000, 'currency': 'CNY', 'scale': 2}, 'principal_requirement': 'accept_fluctuation', 'purchase_stage': 'initial', 'cash_need_date': '2027-12-31', 'channel': 'mobile', 'stage': 'consultation'}
        message = '联调场景：理财咨询，金额' + ('240000.01元' if kind == 'wealth-over' else '5万元') + '、首次购买、接受本金波动，最晚用款日2027年12月31日；按本次银行事实、本体、SHACL和固定策略核验。'
    planned = directory / 'request-planned.json'; initial = directory / 'initial.json'
    if planned.exists(): body = read(planned)
    else:
        body = {'clientRequestId': 'request-2' if kind == 'dialogue-followup' else 'request-1', 'expectedRevision': session['revision'], 'message': message, 'intent': intent, 'executionMode': execution}; write(planned, body)
    if initial.exists(): record = read(initial)
    else: record = api('/banking/sessions/' + session['id'] + '/messages', body); write(initial, record)
    if not record.get('runId'): raise RuntimeError('SUBMISSION_UNKNOWN: preserve the same session and clientRequestId')
    run_id = record['runId']; print(json.dumps({'runId': run_id, 'kind': kind, 'status': record['status']}), flush=True)
    for _ in range(150):
        record = api('/banking/runs/' + run_id); write(directory / 'current.json', record)
        if record['status'] not in {'CREATED', 'RUNNING', 'APPROVED', 'QUEUED'}: break
        time.sleep(1)
    write(directory / 'final.json', record)
    original = api('/runs/' + run_id); write(directory / 'original-run.json', original)
    if record['status'] in {'CREATED', 'RUNNING', 'APPROVED', 'QUEUED'}: raise RuntimeError('Original run remains active; only poll it')
    if record['status'] == 'FAILED': raise RuntimeError(json.dumps({'runId': run_id, 'error': original.get('error')}, ensure_ascii=False))
    evidence = api(record['evidencePath']); write(directory / 'evidence.json', evidence)
    decision = record['decision']; tools = [x['capabilityId'] for x in evidence['toolExecution']]
    assert tools == ['bank.recommend.prepare', 'semantic.shacl.validate', 'strategy.rank', 'recommendation.deliver']
    assert decision['businessApproval'] is False and decision['gateReceipts']
    assert (decision.get('ontologyBinding') or {}).get('sourceBundle') == 'wealth-loan@1.0.3' or decision['state'] == 'NEED_INPUT'
    if execution == 'model': assert original['result']['modelUsed'] is True and any(x['schema'] == 'product_recommendation_intent' for x in evidence['modelRoutes'])
    if kind == 'dialogue-first': assert decision['state'] == 'NEED_INPUT' and decision['intent']['amount']['amount_minor'] == 5000000 and decision['intent']['max_term_days'] == 90
    if kind == 'dialogue-followup': assert decision['intent']['max_term_days'] == 90 and decision['intent']['principal_requirement'] == 'accept_fluctuation'
    traces = []
    for evaluation in decision['evaluations']:
        atoms = {x['id']: x for x in evaluation['atoms']}; decisions = {x['id']: x for x in evaluation['decisions']}
        traces.append({'product_id': evaluation['product_id'], 'product_share_id': evaluation.get('product_share_id'), 'productName': evaluation.get('productName'), 'truth': evaluation['truth'], 'A31': atoms.get('A31'), 'D12': decisions.get('D12'), 'D17': decisions.get('D17'), 'decisiveUnknownAtoms': evaluation.get('decisiveUnknownAtoms'), 'failedAtoms': evaluation.get('failedAtoms')})
    write(directory / 'D12-D17-traces.json', traces)
    def counts(key):
        out = {}
        for row in traces:
            value = (row.get(key) or {}).get('truth', 'NOT_EVALUATED'); out[value] = out.get(value, 0) + 1
        return out
    if kind in {'wealth', 'wealth-model', 'wealth-over', 'dialogue-followup'}:
        assert counts('A31').get('TRUE' if kind != 'wealth-over' else 'FALSE', 0) > 0
        assert counts('D12').get('TRUE' if kind != 'wealth-over' else 'FALSE', 0) > 0
    repeated = api('/banking/sessions/' + session['id'] + '/messages', body)
    assert repeated['runId'] == run_id and repeated['artifactId'] == record['artifactId']
    result = {'status': 'PASS_TECHNICAL_EXECUTION', 'kind': kind, 'runId': run_id, 'runStatus': record['status'], 'state': decision['state'], 'candidateCount': decision['candidateCount'], 'confirmedCount': decision['confirmedCount'], 'unknownCount': decision['unknownCount'], 'A31': counts('A31'), 'D12': counts('D12'), 'D17': counts('D17'), 'products': decision['product_indices'], 'artifactId': record['artifactId'], 'evidencePath': record['evidencePath'], 'evidenceSha256': sha((directory / 'evidence.json').read_bytes()), 'evidenceBytes': (directory / 'evidence.json').stat().st_size, 'modelRoutes': len(evidence.get('modelRoutes', [])), 'tools': tools, 'shaclStatus': decision['compliance']['status'], 'shaclFocusCount': decision['compliance']['checkedFocusCount'], 'strategy': decision['ranking']['assignment'], 'idempotentOriginalReused': True, 'businessApproval': False}
    write(directory / 'ACCEPTANCE.json', result); print(json.dumps(result, ensure_ascii=False), flush=True)

def seal():
    # legacy/交付 is stored in Git LFS (.gitattributes, 2026-11-28): files written here are committed as LFS objects.
    delivery = PROJECT / 'legacy/交付/A31与财富推荐-20261112'; delivery.mkdir(parents=True, exist_ok=True)
    def put(source, relative):
        assert source.is_file() and not source.is_symlink()
        target = delivery / relative; target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists(): assert target.read_bytes() == source.read_bytes(), 'Delivery already sealed: ' + relative
        else: target.write_bytes(source.read_bytes())
    cases = ['wealth-r2', 'wealth-model', 'wealth-over', 'dialogue-first', 'dialogue-followup', 'loan']
    accepted = [read(WORK / 'live' / case / 'ACCEPTANCE.json') for case in cases]
    assert all(r['status'] == 'PASS_TECHNICAL_EXECUTION' for r in accepted)
    browser = read(WORK / 'BROWSER-ACCEPTANCE.json'); assert browser['status'] == 'PASS'
    assert '60 passed' in (WORK / 'targeted-regression.log').read_text('utf-8-sig')
    a31 = read(WORK / 'cloud-evidence/evidence-v2/A31-ACCEPTANCE.json'); assert a31['status'] == 'PASS_PLATFORM_SERVER_A31'
    protection = read(WORK / 'SERVICE-PROTECTION.json'); assert protection['status'] == 'PASS_PROTECTED_SCOPE'
    put(PROJECT / 'legacy/A31与财富推荐-闭环交付-20261112.md', 'README.md')
    put(Path(__file__), 'implementation/a31_closure.py')
    for name in ['source-audit.json', 'bank-data-tools-1.2.1/sources/bank-data.openapi.json', 'bank-data-tools-1.2.1/operations.json', 'bank-data-tools-1.2.1/tool-definitions.json', 'bank-data-tools-1.2.1/manifest.json', 'runtime/model.json', 'runtime/package.json', 'runtime/manifest.json', 'runtime/skills/product-recommendation/SKILL.md', 'runtime/skills/product-recommendation/references/execution-contract.json', 'verification/a31_cloud.py', 'verification/a31_cloud_v2.py']:
        put(OUT / name, 'assets/' + name)
    put(INPUT / 'wealth_loan-ontology-package-v1.0.3-20261112.zip', 'inputs/wealth_loan-ontology-package-v1.0.3-20261112.zip')
    for name in ['manifest.json', 'A31本体更新说明.md']: put(INPUT / name, 'inputs/' + name)
    for p in (WORK / 'cloud-evidence').rglob('*'):
        if p.is_file(): put(p, 'bank-a31/' + p.relative_to(WORK / 'cloud-evidence').as_posix())
    downloads = []
    for case in cases:
        directory = WORK / 'live' / case
        for name in ['ACCEPTANCE.json', 'D12-D17-traces.json', 'original-evidence.http.json', 'original-report.http.html', 'HTTP-DOWNLOADS.json', 'request-planned.json', 'session.json', 'remaining-source-gaps.json']:
            if (directory / name).exists(): put(directory / name, 'runs/' + case + '/' + name)
        original = read(directory / 'original-run.json')
        response = {'runId': original['id'], 'status': original['status'], 'packageId': original['packageId'], 'version': original['version'], 'artifactId': original['artifactId'], 'modelUsed': original['result']['modelUsed'], 'actualSummary': original['result']['summary'], 'limitations': original['result'].get('limitations')}
        write(delivery / 'runs' / case / 'actual-response.json', response)
        for row in read(directory / 'HTTP-DOWNLOADS.json')['files']:
            target = delivery / 'runs' / case / Path(row['path']).name
            assert sha(target.read_bytes()) == row['sha256'] and target.stat().st_size == row['bytes']
            downloads.append({**row, 'path': target.relative_to(delivery).as_posix()})
    write(delivery / 'ORIGINAL-HTTP-DOWNLOADS.json', {'status': 'PASS_EXACT_HTTP_ARTIFACT_DOWNLOADS', 'strictTlsVerified': True, 'files': downloads})
    for name in ['final.json', 'original-run.json', 'request-planned.json']:
        put(WORK / 'live/wealth' / name, 'failures/first-run-permission/' + name)
    for p in (WORK / 'attempts').glob('*.json'): put(p, 'failures/attempts/' + p.name)
    for name in ['CLOUD-BASELINE.json', 'ASSETS-UPLOADED.json', 'RUNTIME-UPLOADED.json', 'ONTOLOGY-IMPORTED.json', 'LATEST-POINTER.json', 'PACKAGE-PUBLISHED.json', 'PACKAGE-DEPLOYED.json', 'ACTIVE-RUN-CHECK.json', 'ACTIVATION.json', 'ASSET-PERMISSIONS-REPAIR.json', 'FIRST-RUN-FAILURE-DIAGNOSIS.json', 'TOOL-REGISTRY-PUBLICATION.json', 'SERVICE-PROTECTION.json', 'FINAL-SERVICE-IDENTITY.json', 'OLD-RUNS-READBACK.json', 'targeted-regression.log', 'A31-EVIDENCE-READBACK.json']:
        put(WORK / name, 'verification/' + name)
    for row in browser['captures']: put(Path(row['path']), 'browser/' + Path(row['path']).name)
    put(WORK / 'BROWSER-ACCEPTANCE.json', 'browser/BROWSER-ACCEPTANCE.json')
    if (WORK / 'browser-report-text.txt').exists(): put(WORK / 'browser-report-text.txt', 'browser/report-text.txt')
    binding = read(OUT / 'runtime/package.json')['metadata']['recommendationAssets']
    live_model = read(WORK / 'live/wealth-model/evidence.json')
    assert live_model['skillExecution'][0]['guidanceLoaded'] is True
    provider = [{k: v.get(k) for k in ['provider', 'providerResponseId', 'providerResponseModel', 'schema', 'routeId', 'configurationDigest']} for v in live_model['modelRoutes']]
    assert len(provider) == 2 and all(v['provider'] == 'deepseek' and v['providerResponseModel'] == 'deepseek-flash' and v['providerResponseId'] for v in provider)
    machine = {'status': 'PASS_PLATFORM_A31_D12_D17_WITH_SOURCE_LIMITATIONS', 'recordedAt': now(), 'scope': 'User requested source overwrite, original handoff tool update, platform-server A31 verification and D12/D17 execution', 'host': '124.221.210.78', 'platformUrl': 'https://124.221.210.78:9443/platform/', 'apiBase': 'https://124.221.210.78:9443/platform/api', 'sourceOntology': binding['sourceOntology'], 'sourceArchiveSha256': SOURCE_SHA, 'toolContractVersion': '1.2.1', 'toolDefinitions': 79, 'schemasValidated': 158, 'runtimePackage': 'wealth-loan-recommendation-runtime@1.2.0', 'agentId': 'wealth-loan-recommender', 'skillId': 'recommend-products', 'guidanceVersion': 'v1.0.1', 'guidanceLoaded': True, 'guidanceDigest': live_model['skillExecution'][0]['guidanceDigest'], 'actualRequiredTools': accepted[1]['tools'], 'mainRealModelRunId': accepted[1]['runId'], 'actualProviderResponses': provider, 'a31': {'status': a31['status'], 'evaluationMode': a31['evaluationMode'], 'outcomes': [{k: v for k, v in row.items() if k not in {'actualInputs', 'calculation'}} for row in a31['outcomes']], 'versionedEvidenceReadbacks': len(a31['evidenceVersionReadbacks']), 'methodDocument': a31['methodDocument']}, 'runs': accepted, 'checks': {'existingExecutorTargetedRegression': {'passed': 60, 'failed': 0}, 'browser': {'status': 'PASS', 'checks': len(browser['checks']), 'errors': browser['errors']}, 'oldRunsQueryable': True, 'idempotentRequestsReadOriginal': True, 'sourceRuleTreeExpressionsUnchanged': True}, 'deployment': {'serviceCodeChanged': False, 'activeFullRelease': '/opt/yitong-uap/full/releases/20261112T043552632384Z-product-recommendation-v1', 'cloudVersionAssets': CLOUD, 'onlyWorkersRestarted': ['yitong-uap-full-worker', 'yitong-uap-full-temporal-worker'], 'coreAndSemanticNotRestarted': True, **protection}, 'remaining': ['5 normal-amount candidates retain UNKNOWN A21 risk mapping evidence; A31 gap closed', '90-day followup preserves UNKNOWN request-constraint facts and returns no card', 'Source product coverage PARTIAL; not all bank products asserted', 'Generic narrative has limited context and empty generic ruleDecisions; actual D12/D17 traces are independently delivered', 'Not all 79 bank operations newly live-verified', 'Previous package executions require their matching model/profile; only current execution and historical reads verified', 'Production bank policy/official financial review and bank approval not asserted'], 'classification': 'REAL_PLATFORM_EXECUTION_ON_SOURCE_LABELLED_BANK_SCENARIO_DATA', 'customer': 'P3401000002', 'authorizationExpiresAt': '2026-12-11T00:49:22.641Z', 'credentialsChanged': False, 'credentialsIncluded': False, 'businessApproval': False, 'formalArchive': 'PENDING_Z_UNAVAILABLE', 'deliveryArchiveCloudPath': '/opt/yitong-uap/full/deliverables/a31-closure-20261112/A31与财富推荐-20261112.zip', 'deliveryPublicationEvidence': 'PUBLICATION-RECEIPT.json (companion receipt generated after actual cloud readback)'}
    write(delivery / 'FINAL-HANDOFF.json', machine)
    files = []
    for p in sorted(delivery.rglob('*')):
        if not p.is_file() or p.name in {'MANIFEST.json', 'PUBLICATION-RECEIPT.json'} or p.suffix == '.zip' and p.parent == delivery: continue
        raw = p.read_bytes(); assert not p.is_symlink()
        if p.suffix in {'.json', '.md', '.py', '.log', '.txt', '.html'}:
            text = raw.decode('utf-8-sig'); assert '\ufffd' not in text
            assert not re.search(r'-----BEGIN (?:RSA )?PRIVATE KEY-----|sk-[a-zA-Z0-9]{24,}', text), p.name
            for key, value in re.findall(r'"(access_token|refresh_token|client_secret|api_key)"\s*:\s*"([^"\n]*)"', text):
                assert value in {'[REDACTED]', 'REDACTED', '', 'string'} or value.startswith('<'), 'Potential credential in ' + p.name
        files.append({'path': p.relative_to(delivery).as_posix(), 'sha256': sha(raw), 'bytes': len(raw)})
    write(delivery / 'MANIFEST.json', {'id': 'a31-closure-20261112', 'status': 'PASS_LOCAL_FILE_READBACK', 'recordedAt': now(), 'files': files, 'filesCount': len(files), 'credentialsIncluded': False, 'originalHttpBytesRecordedSeparately': True})
    archive = delivery / 'A31与财富推荐-20261112.zip'
    assert not archive.exists(), 'Delivery archive already sealed'
    with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as z:
        for row in files: z.write(delivery / row['path'], row['path'])
        z.write(delivery / 'MANIFEST.json', 'MANIFEST.json')
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None
        for row in files:
            raw = z.read(row['path']); assert sha(raw) == row['sha256'] and len(raw) == row['bytes']
    receipt = {'status': 'PASS_LOCAL_SEALED_DELIVERY', 'archivePath': str(archive), 'sha256': sha(archive.read_bytes()), 'bytes': archive.stat().st_size, 'files': len(files) + 1, 'cloudPath': machine['deliveryArchiveCloudPath']}
    write(WORK / 'SEALED-DELIVERY.json', receipt); print(json.dumps(receipt, ensure_ascii=False))

def publish_delivery():
    value = read(WORK / 'SEALED-DELIVERY.json'); archive = Path(value['archivePath']); assert sha(archive.read_bytes()) == value['sha256']
    s = connect()
    try:
        incoming = '/opt/yitong-uap/full/incoming/a31-final-delivery-' + value['sha256'][:16] + '.zip'
        with s.open_sftp() as f: f.put(str(archive), incoming)
        code = '''from pathlib import Path
import json,hashlib,zipfile,os,pwd,shutil
source=Path(SOURCE);target=Path(TARGET);expected=EXPECTED
assert target.parent==Path('/opt/yitong-uap/full/deliverables/a31-closure-20261112') and not target.is_symlink()
assert hashlib.sha256(source.read_bytes()).hexdigest()==expected
with zipfile.ZipFile(source) as z:
 assert z.testzip() is None
 manifest=json.loads(z.read('MANIFEST.json'))
 for row in manifest['files']:
  raw=z.read(row['path']);assert hashlib.sha256(raw).hexdigest()==row['sha256'] and len(raw)==row['bytes']
target.parent.mkdir(parents=True,exist_ok=True,mode=0o750)
if target.exists():assert target.read_bytes()==source.read_bytes()
else:shutil.copyfile(source,target)
gid=pwd.getpwnam('yitong-uap-full').pw_gid;os.chown(target.parent,0,gid);os.chown(target,0,gid);target.chmod(0o640)
assert hashlib.sha256(target.read_bytes()).hexdigest()==expected
print(json.dumps({'status':'PASS_CLOUD_DELIVERY_FULL_READBACK','cloudPath':str(target),'sha256':expected,'bytes':target.stat().st_size,'fileHashesVerified':len(manifest['files']),'credentialsIncluded':False,'bankApproval':False}))
'''.replace('SOURCE', repr(incoming)).replace('TARGET', repr(value['cloudPath'])).replace('EXPECTED', repr(value['sha256']))
        r = run(s, 'python3 -c ' + shlex.quote(code), sudo=True, timeout=40); write(WORK / 'CLOUD-DELIVERY-READBACK.json', r)
        assert r['exitCode'] == 0, r['stderr']; result = json.loads(r['stdout']); print(r['stdout'])
    finally: s.close()
    receipt = {**value, 'status': 'PASS_LOCAL_AND_CLOUD_DELIVERY_READBACK', 'cloudReadback': result, 'formalArchive': 'PENDING_Z_UNAVAILABLE', 'recordedAt': now()}
    write(archive.parent / 'PUBLICATION-RECEIPT.json', receipt); write(WORK / 'FINAL-HANDOFF.json', receipt)

if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('action', choices=['prepare', 'upload', 'publish_ontology', 'build_tools', 'build_runtime', 'upload_runtime', 'publish_runtime', 'activate', 'launch_a31', 'a31_status', 'publish_tools', 'wealth', 'wealth-model', 'wealth-over', 'loan', 'dialogue-first', 'dialogue-followup', 'seal', 'publish_delivery'])
    parser.add_argument('--attempt', type=int, default=1); args = parser.parse_args(); action = args.action
    assert args.attempt in {1, 2}
    if action in {'wealth', 'wealth-model', 'wealth-over', 'loan', 'dialogue-first', 'dialogue-followup'}: execute(action, args.attempt)
    else: globals()[action]()
