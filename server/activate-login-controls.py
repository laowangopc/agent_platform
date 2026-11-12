"""Rebind only the owned UAP login theme, preserving identity data and every other service."""
from pathlib import Path
import datetime,hashlib,json,shutil,subprocess,sys,time,urllib.request,urllib.parse,urllib.error

ROOT=Path('/opt/yitong-uap/full');source=Path(sys.argv[1]).resolve(strict=True)
assert source.parent==ROOT/'releases' and source.name.endswith('-login-controls-v1')
theme=source/'platform/identity/themes/uap-unified-v1';manifest=json.loads((source/'THEME-MANIFEST.json').read_text());assert manifest['status']=='PASS'
for row in manifest['files']:
 p=theme/row['path'];assert p.is_file() and not p.is_symlink() and p.stat().st_size==row['bytes'] and hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256']
private=ROOT/'shared/private';compose=ROOT/'shared/infrastructure/compose.json';gateway=Path('/opt/yitong-uap/shared/gateway/compose.yaml')
backup=private/('login-controls-before-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ'));backup.mkdir(mode=0o700)
shutil.copyfile(compose,backup/'infra-compose.json');(backup/'infra-compose.json').chmod(0o600)
gateway_sha=hashlib.sha256(gateway.read_bytes()).hexdigest();original=json.loads(compose.read_text());next_config=json.loads(compose.read_text());volumes=next_config['services']['keycloak'].get('volumes',[]);mounts=[v for v in volumes if ':/opt/keycloak/themes/uap-unified-v1:' in v];assert len(mounts)==1
next_config['services']['keycloak']['volumes']=[str(theme)+':/opt/keycloak/themes/uap-unified-v1:ro' if v==mounts[0] else v for v in volumes]
for name,item in original['services'].items():
 if name!='keycloak':assert item==next_config['services'][name]
old_service=dict(original['services']['keycloak']);new_service=dict(next_config['services']['keycloak']);old_service.pop('volumes');new_service.pop('volumes');assert old_service==new_service

def command(*args):return subprocess.check_output(args,text=True,stderr=subprocess.PIPE,timeout=45)
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));base='http://127.0.0.1:19441/identity';token=None
def authenticate():
 global token
 cfg=json.loads((private/'bootstrap.json').read_text());body=urllib.parse.urlencode({'grant_type':'password','client_id':'admin-cli','username':'uap-admin','password':cfg['oidc_admin_password']}).encode()
 with opener.open(urllib.request.Request(base+'/realms/master/protocol/openid-connect/token',data=body),timeout=5) as response:token=json.load(response)['access_token']
def api(path):
 with opener.open(urllib.request.Request(base+'/admin/realms/uap'+path,headers={'Authorization':'Bearer '+token}),timeout=8) as response:return json.load(response)
def identity_snapshot():
 users=[];first=0
 while True:
  batch=api('/users?first='+str(first)+'&max=100')
  for item in batch:
   row={k:item.get(k) for k in ['id','username','enabled','attributes','requiredActions']};row['roles']=sorted(r['name'] for r in api('/users/'+item['id']+'/role-mappings/realm'));row['credentials']=sorted([{k:c.get(k) for k in ['id','type','userLabel','createdDate','temporary','priority']} for c in api('/users/'+item['id']+'/credentials')],key=lambda x:x['id']);users.append(row)
  first+=len(batch)
  if len(batch)<100:break
  assert first<10000
 client=next(c for c in api('/clients?clientId=uap-studio') if c['clientId']=='uap-studio');realm=api('')
 return {'users':sorted(users,key=lambda x:x['id']),'client':{k:client.get(k) for k in ['id','clientId','publicClient','standardFlowEnabled','directAccessGrantsEnabled','redirectUris','webOrigins','attributes']},'realm':{k:realm.get(k) for k in ['id','realm','enabled','loginTheme','passwordPolicy','internationalizationEnabled','supportedLocales','defaultLocale']}}
def wait_ready():
 for attempt in range(90):
  try:authenticate();return
  except (urllib.error.URLError,TimeoutError,ConnectionError):time.sleep(1)
 raise RuntimeError('Owned identity server did not recover within bounded readiness window')

authenticate();before=identity_snapshot();assert before['realm']['loginTheme']=='uap-unified-v1';assert before['client']['standardFlowEnabled'] and not before['client']['directAccessGrantsEnabled']
(backup/'identity-before.json').write_text(json.dumps(before,ensure_ascii=False,indent=2));(backup/'identity-before.json').chmod(0o600)
container=json.loads(command('docker','inspect','yitong-uap-full-live-keycloak-1'))[0];project=container['Config']['Labels']['com.docker.compose.project'];args=['docker','compose','--env-file',str(private/'infra.env'),'-p',project,'-f',str(compose)]
try:
 compose.write_text(json.dumps(next_config,indent=2)+'\n');command(*args,'config','--quiet');command(*args,'up','-d','--no-deps','--pull','never','keycloak');wait_ready();after=identity_snapshot();assert after==before,'Existing users, credentials, roles or identity settings changed'
 params=urllib.parse.urlencode({'client_id':'uap-studio','redirect_uri':'https://124.221.210.78:9443/platform/','response_type':'code','scope':'openid profile','state':'login-controls-render-probe','code_challenge':'B'*43,'code_challenge_method':'S256','ui_locales':'zh-CN'})
 with opener.open(base+'/realms/uap/protocol/openid-connect/auth?'+params,timeout=10) as response:
  body=response.read().decode('utf-8');assert response.status==200 and '简体中文' in body and 'login-controls-v1.css' in body and 'id="password"' in body and '中文 (简体) (中文 (简体))' not in body
 assert hashlib.sha256(gateway.read_bytes()).hexdigest()==gateway_sha,'Gateway configuration must remain unchanged'
except BaseException:
 shutil.copyfile(backup/'infra-compose.json',compose);command(*args,'up','-d','--no-deps','--pull','never','keycloak');wait_ready();raise
receipt={'status':'ACTIVATED_REQUIRES_BROWSER_QA','source':str(source),'themeSource':str(theme),'previousThemeMount':mounts[0],'rollbackBackup':str(backup),'identitySnapshotPreserved':before==after,'userCount':len(before['users']),'affectedContainers':['yitong-uap-full-live-keycloak-1'],'sameKeycloakImage':container['Config']['Image']==original['services']['keycloak']['image'],'gatewayChanged':False,'backendRestarted':False,'otherBusinessChanged':False,'newPasswordGrantEnabled':False,'modelCalls':0,'credentialsPrinted':False,'themeFiles':len(manifest['files'])}
(ROOT/'shared/login-controls-release.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
