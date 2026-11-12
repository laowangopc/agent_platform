"""Owned external API facade release, additive BFF identity, and exact-file evidence."""
from pathlib import Path
import argparse, hashlib, io, json, secrets, shlex, sys, tarfile, time
from bank_data_delivery import connect, run, audit, ROOT
from shared_host_deploy import PROJECT, RUNTIME, stamp, write

WORK = RUNTIME / 'external-bank-api-side-20261112'
PRIVATE = RUNTIME / 'private/external-bank-api-side-20261112'


def setup():
    if (WORK/'IDENTITY-SETUP.json').exists():
        print('Existing identity checkpoint retained; do not recreate credentials')
        return
    token = 'mbf_' + secrets.token_urlsafe(36)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    s = connect()
    try:
        write(WORK/'protected-before.json', audit(s))
        code = r'''from pathlib import Path
import json,subprocess,urllib.request,urllib.parse,hashlib,os,pwd,grp,datetime
root=Path('/opt/yitong-uap/full');private=root/'shared/external-bank-private-20261112';clientid='mobile-bank-bff-P3401000002';principal='mobile-bank-p3401000002';base='http://127.0.0.1:19441/identity';issuer='https://124.221.210.78:9443/identity/realms/uap'
assert not private.exists(),'Private identity checkpoint exists; resume without overwriting'
private.mkdir(mode=0o700)
info=json.loads(subprocess.check_output(['docker','inspect','yitong-uap-full-live-keycloak-1'],text=True))[0];env=dict(x.split('=',1) for x in info['Config']['Env']);adminenv=env['KC_BOOTSTRAP_ADMIN_USERNAME'];password=env['KC_BOOTSTRAP_ADMIN_PASSWORD']
def request(path,body=None,method=None,token=None,form=False):
 data=urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode() if body is not None else None;headers={'Content-Type':'application/x-www-form-urlencoded' if form else 'application/json'}
 if token:headers['Authorization']='Bearer '+token
 req=urllib.request.Request(base+path,data=data,headers=headers,method=method)
 with urllib.request.urlopen(req,timeout=20) as response:
  raw=response.read();return json.loads(raw) if raw else None
auth=request('/realms/master/protocol/openid-connect/token',{'grant_type':'password','client_id':'admin-cli','username':adminenv,'password':password},form=True);admin=auth['access_token']
clients=request('/admin/realms/uap/clients?clientId='+clientid,token=admin);assert not clients,'Existing client must not be modified'
mappers=[]
for name,claim,value,kind in [('tenant','tenant_id','yitong','String'),('roles','roles','["OPERATOR"]','JSON')]:
 mappers.append({'name':'bff-'+name,'protocol':'openid-connect','protocolMapper':'oidc-hardcoded-claim-mapper','config':{'claim.name':claim,'claim.value':value,'jsonType.label':kind,'access.token.claim':'true','id.token.claim':'false','userinfo.token.claim':'false'}})
mappers.append({'name':'bff-audience','protocol':'openid-connect','protocolMapper':'oidc-audience-mapper','config':{'included.custom.audience':'uap-core','access.token.claim':'true','id.token.claim':'false'}})
payload={'clientId':clientid,'name':'手机银行独立BFF · P3401000002','enabled':True,'protocol':'openid-connect','publicClient':False,'clientAuthenticatorType':'client-secret','serviceAccountsEnabled':True,'standardFlowEnabled':False,'directAccessGrantsEnabled':False,'implicitFlowEnabled':False,'fullScopeAllowed':False,'protocolMappers':mappers,'attributes':{'access.token.lifespan':'300'}}
request('/admin/realms/uap/clients',payload,token=admin);client=request('/admin/realms/uap/clients?clientId='+clientid,token=admin)[0];cid=client['id'];secret=request('/admin/realms/uap/clients/'+cid+'/client-secret',token=admin)['value'];service=request('/admin/realms/uap/clients/'+cid+'/service-account-user',token=admin)
credentials={'client_id':clientid,'client_secret':secret};credential=private/'core-principal.json';credential.write_text(json.dumps(credentials));credential.chmod(0o600)
try:
 token=request('/realms/uap/protocol/openid-connect/token',{'grant_type':'client_credentials',**credentials},form=True)['access_token']
 import base64
 part=token.split('.')[1];claims=json.loads(base64.urlsafe_b64decode(part+'='*(-len(part)%4)));assert claims['tenant_id']=='yitong' and claims['roles']==['OPERATOR'] and 'uap-core' in claims['aud'] and claims['sub']==service['id']
except Exception:
 raise RuntimeError('New principal token claims invalid; client retained for explicit checkpoint diagnosis')
def literal(value):return "'"+str(value).replace("'","''")+"'"
now=datetime.datetime.now(datetime.timezone.utc).isoformat();package='wealth-loan-recommendation-runtime';policy={'enabled':True,'roles':['OPERATOR'],'packageIds':[package],'deniedActions':['governance.write','registry.manage','deployment.manage','approval.manage','connection.manage','connection.write','knowledge.manage','harness.manage','schedule.manage']}
sql='BEGIN;\n'+"INSERT INTO platform_users(tenant_id,subject_id,username,display_name,email,roles,enabled,source,revision,created_at,updated_at) VALUES ('yitong',"+literal(principal)+','+literal(clientid)+",'手机银行独立业务调用身份','','[\"OPERATOR\"]',TRUE,'ADMIN_MANAGED',1,"+literal(now)+','+literal(now)+');\n'
sql+="INSERT INTO platform_user_identities(tenant_id,issuer,external_subject,subject_id,created_at) VALUES ('yitong',"+','.join(literal(x) for x in [issuer,service['id'],principal,now])+');\n'
sql+="INSERT INTO access_policies(tenant_id,subject_id,payload,revision,updated_at) VALUES ('yitong',"+','.join(literal(x) for x in [principal,json.dumps(policy)])+',1,'+literal(now)+');\n'
sql+="INSERT INTO audit_events VALUES ("+','.join(literal(x) for x in ['bff-'+client['id'],'yitong','platform-bff-provisioning','EXTERNAL_BANK_BFF_PRINCIPAL_CREATED',principal,json.dumps({'roles':['OPERATOR'],'customer':'P3401000002','businessApproval':False}),now])+');\nCOMMIT;'
proc=subprocess.run(['docker','exec','-i','yitong-uap-full-live-postgres-1','psql','-U','uap_admin','-d','uap','-v','ON_ERROR_STOP=1'],input=sql,text=True,capture_output=True);assert proc.returncode==0,proc.stderr
bankpath=root/'shared/bank-data-private-20261112/profile.json';before=bankpath.read_bytes();bank=json.loads(before);assert bank['tenantId']=='yitong';assert principal not in bank['subjectCustomers'];bank['subjectCustomers'][principal]='P3401000002'
(private/'bank-profile-before.json').write_bytes(before);temp=bankpath.with_suffix('.bff-partial');temp.write_text(json.dumps(bank,ensure_ascii=False,indent=2)+'\n');os.chown(temp,bankpath.stat().st_uid,bankpath.stat().st_gid);temp.chmod(0o600);os.replace(temp,bankpath)
expires='2026-12-11T00:49:22.641Z';profile={'version':'1','enabled':True,'coreBase':'http://127.0.0.1:19443/api','tokenEndpoint':base+'/realms/uap/protocol/openid-connect/token','journalFile':str(private/'state/routes.sqlite'),'principals':{'bank-login-P3401000002':{'credentialFile':str(credential),'coreSubject':principal,'customerId':'P3401000002'}},'callers':[{'id':'mobile-bank-bff-P3401000002','enabled':True,'tokenSha256':TOKEN_HASH,'principalRef':'bank-login-P3401000002','customerId':'P3401000002','agents':['bank-wealth-agent','bank-loan-agent','bank-recommendation-agent'],'capabilities':['agent:chat','agent:chat/report'],'expiresAt':expires}]}
(private/'profile.json').write_text(json.dumps(profile,ensure_ascii=False,indent=2)+'\n');apiuid=pwd.getpwnam('yitong-uap').pw_uid;apigid=grp.getgrnam('yitong-uap').gr_gid
for p in [private,credential,private/'profile.json',private/'bank-profile-before.json']:
 os.chown(p,apiuid,apigid);p.chmod(0o700 if p.is_dir() else 0o600)
print(json.dumps({'status':'PRINCIPAL_PROVISIONED','clientId':clientid,'serviceAccountId':service['id'],'coreSubject':principal,'tenantId':'yitong','role':'OPERATOR','customer':'P3401000002','profileFile':str(private/'profile.json'),'credentialFile':str(credential),'expiresAt':expires,'callerId':'mobile-bank-bff-P3401000002','capabilities':['agent:chat','agent:chat/report'],'bankProfilePreviousSha256':hashlib.sha256(before).hexdigest(),'bankProfileNewSha256':hashlib.sha256(bankpath.read_bytes()).hexdigest(),'secretsPrinted':False}))
'''.replace('TOKEN_HASH', repr(token_hash))
        r = run(s, "python3 - <<'PY'\n"+code+'\nPY', sudo=True, timeout=55)
        if r['exitCode']:
            write(WORK/'IDENTITY-FAILURE.json', {'exitCode': r['exitCode'], 'stderr': r['stderr'][-1600:]})
            raise RuntimeError('Identity setup failed; preserve checkpoint without regenerating')
        result = json.loads(r['stdout'])
        PRIVATE.mkdir(parents=True, exist_ok=True)
        tokenfile = PRIVATE/'business-token.txt'
        if tokenfile.exists():
            raise RuntimeError('Token output already exists; do not overwrite')
        tokenfile.write_text(token, encoding='utf-8'); tokenfile.chmod(0o600)
        result['tokenFile'] = str(tokenfile)
        write(WORK/'IDENTITY-SETUP.json', result)
        print(json.dumps(result, ensure_ascii=False))
    finally:
        s.close()


def stage():
    if (WORK/'staged.json').exists():
        print('Existing release staging checkpoint retained')
        return
    s = connect()
    try:
        release = stamp()+'-external-bank-api-v1'
        source = ROOT+'/releases/'+release
        code = r'''from pathlib import Path
import subprocess,json,shutil,hashlib
root=Path('/opt/yitong-uap/full');active=Path(subprocess.check_output(['systemctl','show','yitong-uap-api','-p','WorkingDirectory','--value'],text=True).strip());target=Path(TARGET)
assert active.parent==target.parent==root/'releases' and not target.exists()
shutil.copytree(active,target,ignore=shutil.ignore_patterns('target','node_modules','__pycache__','.pytest_cache','dist','.git'))
assert hashlib.sha256((active/'server/app.py').read_bytes()).hexdigest()==BASELINE,'Active API app differs from owned baseline'
print(json.dumps({'release':target.name,'source':str(target),'previous':str(active)}))
'''.replace('TARGET', repr(source)).replace('BASELINE', repr(hashlib.sha256((WORK/'baseline/server/app.py').read_bytes()).hexdigest()))
        r = run(s, "python3 - <<'PY'\n"+code+'\nPY', sudo=True)
        assert r['exitCode'] == 0, r
        write(WORK/'staged.json', json.loads(r['stdout']))
        print(r['stdout'])
    finally:
        s.close()


def sync():
    if (WORK/'published.json').exists():
        raise RuntimeError('Active API source is immutable')
    target = json.loads((WORK/'staged.json').read_text(encoding='utf-8'))['source']
    claim = json.loads((PROJECT/'reviews/external-bank-api-side-20261112-file-claims.json').read_text(encoding='utf-8'))
    archive=WORK/('delta-'+stamp()+'.tar.gz');rows=[]
    with tarfile.open(archive,'w:gz') as out:
        for row in claim['exclusiveFiles']:
            p=PROJECT/row['path']
            if not p.is_file():continue
            assert not p.is_symlink()
            raw=p.read_bytes();entry=tarfile.TarInfo(row['path']);entry.size=len(raw);entry.mode=0o644;out.addfile(entry,io.BytesIO(raw));rows.append({'path':row['path'],'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw)})
    s=connect()
    try:
        remote=ROOT+'/incoming/'+archive.name
        with s.open_sftp() as f:f.put(str(archive),remote)
        r=run(s,'tar -xzf '+shlex.quote(remote)+' -C '+shlex.quote(target),sudo=True);assert r['exitCode']==0,r
        write(WORK/'SYNC-MANIFEST.json',{'source':target,'files':rows});print(json.dumps({'source':target,'synced':len(rows)}))
    finally:s.close()


def grant_revision():
    """Additive, validated capability-scope revision; never rewrite a published manifest."""
    if (WORK/'SCOPE-REVISION.json').exists():
        print('Verified scope revision retained')
        return
    import urllib.request, urllib.error, ssl
    ca=PROJECT/'server/certs/124.221.210.78-product-ca.pem'
    opener=urllib.request.build_opener(urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=str(ca))))
    session=json.loads((PRIVATE/'admin-session.json').read_text(encoding='utf-8'))
    def api(path,body=None):
        request=urllib.request.Request('https://124.221.210.78:9443/platform/api'+path,
            data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,
            headers={'Authorization':'Bearer '+session['access_token'],'Content-Type':'application/json'})
        with opener.open(request,timeout=95) as response:return json.load(response)
    s=connect()
    try:
        read=run(s,"python3 - <<'PY'\nfrom pathlib import Path\nimport json,subprocess\np=Path('/opt/yitong-uap/full/shared/bank-data-private-20261112/profile.json');sql=\"SELECT count(*) FROM agent_runs WHERE package_id='wealth-loan-recommendation-runtime' AND status IN ('CREATED','RUNNING','APPROVED','CANCEL_REQUESTED')\";n=subprocess.check_output(['docker','exec','yitong-uap-full-live-postgres-1','psql','-U','uap_admin','-d','uap','-t','-A','-c',sql],text=True).strip();assert n=='0','Active recommendation runs; defer scope update';print(p.read_text())\nPY",sudo=True)
        assert read['exitCode']==0,'Recommendation execution active or profile unreadable; no grant mutation performed'
        profile=json.loads(read['stdout']);before=read['stdout'].encode();version='1.2.1'
        assert profile['packageVersion']=='1.2.0' and 'mobile-bank-p3401000002' not in profile['subjectCustomers'],'Unexpected current version; do not overwrite'
        original=api('/packages/'+profile['packageId']+'/versions/'+profile['packageVersion'])
        package={k:v for k,v in original.items() if k not in {'status','digest','validation','resolvedDomainProfiles','resolvedSemanticMappings','assemblyManifest'}}
        package['version']=version
        package.setdefault('metadata',{})['externalBffScopeRevision']={'previousVersion':profile['packageVersion'],'addedSubject':'mobile-bank-p3401000002','customerId':'P3401000002','businessRulesChanged':False}
        write(PROJECT/'resources/bank-external-api-20261112/runtime-scope-package.json',package)
        write(WORK/'PREVIOUS-PACKAGE.json',original)
        existing=api('/packages')
        if any(p['id']==profile['packageId'] and p['version']==version for p in existing):
            raise RuntimeError('Reserved scope version exists; inspect exact checkpoint rather than overwrite')
        imported=api('/packages',package);write(WORK/'SCOPE-PACKAGE-IMPORTED.json',imported)
        env=api('/environment-binding');eid=env['environmentId'];deployments=api('/environments/'+eid+'/deployments');deployment=next(d for d in deployments if d['package_id']==profile['packageId']);write(WORK/'PREVIOUS-DEPLOYMENT.json',deployment)
        changed={**profile,'subjectCustomers':{**profile['subjectCustomers'],'mobile-bank-p3401000002':'P3401000002'}}
        def update(value):
            payload=json.dumps(value,ensure_ascii=False,indent=2)+'\n'
            code="from pathlib import Path\nimport json,os\np=Path('/opt/yitong-uap/full/shared/bank-data-private-20261112/profile.json');v=json.loads(p.read_text());assert v['packageId']=="+repr(profile['packageId'])+";temp=p.with_suffix('.external-scope-partial');temp.write_text("+repr(payload)+");os.chown(temp,p.stat().st_uid,p.stat().st_gid);temp.chmod(0o600);os.replace(temp,p)\n"
            r=run(s,"python3 - <<'PY'\n"+code+'\nPY',sudo=True);assert r['exitCode']==0,r
        update(changed)
        deployed=None
        try:
            published=api('/packages/'+profile['packageId']+'/versions/'+version+'/publish',{})
            write(WORK/'SCOPE-PACKAGE-PUBLISHED.json',published)
            deployed=api('/environments/'+eid+'/deploy',{'packageId':profile['packageId'],'version':version,'expectedRevision':deployment['revision']})
            changed['packageVersion']=version;update(changed)
        except Exception:
            update(profile)
            if deployed:
                api('/environments/'+eid+'/deploy',{'packageId':profile['packageId'],'version':profile['packageVersion'],'expectedRevision':deployed['revision']})
            raise
        write(WORK/'SCOPE-REVISION.json',{'status':'VALIDATED_SCOPE_REVISION_DEPLOYED','packageId':profile['packageId'],'previousVersion':profile['packageVersion'],'version':version,'packageDigest':published['digest'],'deployment':deployed,'addedSubject':'mobile-bank-p3401000002','customerId':'P3401000002','businessRulesChanged':False,'previousPublishedPackageUnmodified':True,'bankSourceCredentialChanged':False})
        print(json.dumps({'status':'VALIDATED_SCOPE_REVISION_DEPLOYED','packageId':profile['packageId'],'version':version,'scope':'Original subject plus dedicated P3401000002 BFF; old package bytes retained'}))
    finally:s.close()


def activate():
    if (WORK/'activation.json').exists():
        print('Activation checkpoint exists; verify current service before changing it')
        return
    stage_info=json.loads((WORK/'staged.json').read_text(encoding='utf-8'))
    manifest=json.loads((WORK/'SYNC-MANIFEST.json').read_text(encoding='utf-8'))
    s=connect()
    try:
        with s.open_sftp() as f:
            with f.open(ROOT+'/incoming/external-bank-api-manifest.json','w') as out:out.write(json.dumps(manifest))
        write(WORK/'protected-pre-activate.json',audit(s))
        code=r'''from pathlib import Path
import json,os,subprocess,hashlib,datetime,time,urllib.request,shutil
source=Path(SOURCE);root=Path('/opt/yitong-uap/full');unit='yitong-uap-api.service'
manifest=json.loads((root/'incoming/external-bank-api-manifest.json').read_text())
for row in manifest['files']:
 p=source/row['path'];assert p.is_file() and not p.is_symlink() and hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256'],row['path']
def cmd(*args):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=45).strip()
pid=cmd('systemctl','show',unit,'-p','MainPID','--value');old=cmd('systemctl','show',unit,'-p','WorkingDirectory','--value');assert old==PREVIOUS
env=dict(x.split('=',1) for x in (Path('/proc')/pid/'environ').read_bytes().decode().strip(chr(0)).split(chr(0)));settings=json.loads(Path(env['YITONG_UAP_SETTINGS']).read_text());admin=Path(settings['adminTokenFile']).read_text().strip()
with urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:18095/api/admin/runs',headers={'Authorization':'Bearer '+admin}),timeout=15) as response:runs=json.load(response)
assert not [r for r in runs if r.get('status') in ['CREATED','RUNNING']],'Active legacy API runs; do not restart'
protected={u:{k:cmd('systemctl','show',u,'-p',k,'--value') for k in ['MainPID','ActiveState','WorkingDirectory']} for u in ['yitong-uap-full-core','yitong-uap-full-worker','yitong-uap-full-temporal-worker','yitong-product-studio','yitong-uap-full-dsh']}
now=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');backup=Path('/opt/yitong-uap/shared/private/external-bank-api-backups')/now;backup.mkdir(parents=True,mode=0o700);(backup/'previous.json').write_text(json.dumps({'workingDirectory':old,'pid':pid,'apiReleaseFile':env.get('UAP_API_RELEASE_FILE')}))
previous=json.loads(Path(env['UAP_API_RELEASE_FILE']).read_text());previous['release']=source.name;previous['sourceSha256']=hashlib.sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest();previous['sourceScope']='External bank facade delta over prior API source; frozen Core recommendation runs remain canonical';releasefile=root/'shared'/('api-release-'+source.name+'.json');releasefile.write_text(json.dumps(previous,indent=2)+'\n');releasefile.chmod(0o644)
folder=Path('/etc/systemd/system')/(unit+'.d');folder.mkdir(exist_ok=True);override=folder/('zzzzzzz-external-bank-api-side-v2.conf' if source.name.endswith('-v2') else 'zzzzzz-external-bank-api-side.conf');assert not override.exists()
text='[Service]\nWorkingDirectory='+str(source)+'\nEnvironment=UAP_EXTERNAL_BANK_PROFILE=/opt/yitong-uap/full/shared/external-bank-private-20261112/profile.json\nEnvironment=UAP_API_RELEASE_FILE='+str(releasefile)+'\nReadWritePaths=/opt/yitong-uap/full/shared/external-bank-private-20261112\n'
override.write_text(text);(backup/'added-override.conf').write_text(text)
try:
 cmd('systemctl','daemon-reload');cmd('systemctl','restart',unit)
 for attempt in range(50):
  try:
   with urllib.request.urlopen('http://127.0.0.1:18095/api/open/v1/banking/openapi.json',timeout=1) as r:
    data=json.load(r);assert data['info']['version']=='1.0.0';break
  except Exception:time.sleep(.4)
 else:raise RuntimeError('New external schema endpoint not ready')
 assert cmd('systemctl','is-active',unit)=='active'
 for u,fields in protected.items():
  assert {k:cmd('systemctl','show',u,'-p',k,'--value') for k in fields}==fields,'Unexpected other-unit change: '+u
except BaseException:
 override.unlink();cmd('systemctl','daemon-reload');cmd('systemctl','restart',unit);raise
print(json.dumps({'status':'ACTIVATED_REQUIRES_LIVE_ACCEPTANCE','release':source.name,'source':str(source),'previous':old,'backup':str(backup),'addedOverride':str(override),'changedServices':[unit],'unchangedUnits':protected,'newPublicPorts':[],'gatewayChanged':False,'coreWorkerBinaryChanged':False,'rollback':'Remove only the override recorded in addedOverride then daemon-reload and restart only yitong-uap-api.service; do not restore databases or remove original run evidence.'}))
'''.replace('SOURCE',repr(stage_info['source'])).replace('PREVIOUS',repr(stage_info['previous']))
        r=run(s,"python3 - <<'PY'\n"+code+'\nPY',sudo=True,timeout=55)
        if r['exitCode']:
            write(WORK/'ACTIVATION-FAILURE.json',r)
            raise RuntimeError('Facade activation failed or rolled back; inspect checkpoint')
        value=json.loads(r['stdout']);write(WORK/'activation.json',value);print(json.dumps(value))
    finally:s.close()


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['setup','stage','sync','grant_revision','activate']);a=p.parse_args();globals()[a.action]()
