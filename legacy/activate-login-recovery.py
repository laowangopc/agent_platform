"""Publish the fixed UAP identity theme and complete Studio without changing identity data."""
import datetime,hashlib,json,pathlib,shutil,subprocess,sys,time,urllib.request,urllib.parse,urllib.error
ROOT=pathlib.Path('/opt/yitong-uap/full');STATE=ROOT/'shared';SOURCE=pathlib.Path(sys.argv[1]).resolve(strict=True)
assert SOURCE.is_relative_to(ROOT/'releases') and SOURCE.name.endswith('-login-recovery-v1')
assert 'LOGIN_RECOVERY_BUILD_PASS' in (ROOT/'incoming/recovery-build.log').read_text()
theme=SOURCE/'platform/identity/themes/uap-unified-v1'
assert (theme/'login/error.ftl').is_file() and (SOURCE/'platform/studio/dist/index.html').is_file()
private=STATE/'private';compose=STATE/'infrastructure/compose.json';gateway=pathlib.Path('/opt/yitong-uap/shared/gateway/compose.yaml')
ident=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');backup=private/('login-recovery-before-'+ident);backup.mkdir(mode=0o700)
for name,p in [('infra-compose.json',compose),('gateway-compose.json',gateway)]:shutil.copyfile(p,backup/name);(backup/name).chmod(0o600)
base='http://127.0.0.1:19441/identity';opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));token=None
def command(*args):return subprocess.check_output(args,text=True)
def authenticate():
 global token
 value=json.loads((private/'bootstrap.json').read_text());body=urllib.parse.urlencode({'grant_type':'password','client_id':'admin-cli','username':'uap-admin','password':value['oidc_admin_password']}).encode()
 with opener.open(urllib.request.Request(base+'/realms/master/protocol/openid-connect/token',data=body),timeout=6) as response:token=json.load(response)['access_token']
def api(path):
 with opener.open(urllib.request.Request(base+'/admin/realms/uap'+path,headers={'Authorization':'Bearer '+token}),timeout=8) as response:return json.load(response)
def snapshot():
 users=[]
 for u in api('/users?max=100'):
  row={k:u.get(k) for k in ['id','username','enabled','attributes','requiredActions']};row['roles']=sorted(x['name'] for x in api('/users/'+u['id']+'/role-mappings/realm'));users.append(row)
 client=next(c for c in api('/clients?clientId=uap-studio') if c['clientId']=='uap-studio');realm=api('')
 return {'users':users,'client':{k:client.get(k) for k in ['id','clientId','publicClient','standardFlowEnabled','directAccessGrantsEnabled','redirectUris','webOrigins','attributes']},'realm':{k:realm.get(k) for k in ['loginTheme','displayName','passwordPolicy','enabled','editUsernameAllowed']}}
authenticate();before=snapshot();assert before['realm']['loginTheme']=='uap-unified-v1'
(backup/'identity-before.json').write_text(json.dumps(before,indent=2));(backup/'identity-before.json').chmod(0o600)
infra=json.loads(compose.read_text());old_infra=json.loads(compose.read_text());service=infra['services']['keycloak']
existing=[v for v in service.get('volumes',[]) if ':/opt/keycloak/themes/uap-unified-v1:' in v];assert len(existing)==1
service['volumes']=[str(theme)+':/opt/keycloak/themes/uap-unified-v1:ro' if v in existing else v for v in service['volumes']]
for name,cfg in old_infra['services'].items():
 if name!='keycloak':assert cfg==infra['services'][name]
old_service=dict(old_infra['services']['keycloak']);new_service=dict(service);old_service.pop('volumes');new_service.pop('volumes');assert old_service==new_service
identity=json.loads(command('docker','inspect','yitong-uap-full-live-keycloak-1'))[0];owned_gateway=json.loads(command('docker','inspect','yitong-uap-gateway'))[0]
infra_args=['docker','compose','--env-file',str(private/'infra.env'),'-p',identity['Config']['Labels']['com.docker.compose.project'],'-f',str(compose)]
gateway_args=['docker','compose','-p',owned_gateway['Config']['Labels']['com.docker.compose.project'],'-f',str(gateway)]
try:
 compose.write_text(json.dumps(infra,indent=2)+'\n');command(*infra_args,'config','--quiet');command(*infra_args,'up','-d','--no-deps','--pull','never','keycloak')
 ready=False
 for attempt in range(75):
  try:authenticate();ready=True;break
  except (urllib.error.URLError,TimeoutError,ConnectionError):time.sleep(1)
 if not ready:raise RuntimeError('Owned identity failed bounded readiness check')
 assert before==snapshot(),'Account, role or identity client changed'
 params=urllib.parse.urlencode({'client_id':'uap-studio','redirect_uri':'https://124.221.210.78:9443/platform/','response_type':'code','scope':'openid profile','state':'recovery-release-probe','code_challenge':'B'*43,'code_challenge_method':'S256','ui_locales':'zh-CN'})
 with opener.open(base+'/realms/uap/protocol/openid-connect/auth?'+params,timeout=10) as response:
  body=response.read();assert response.status==200 and b'id="username"' in body and b'login-recovery-v1.css' in body
 config=json.loads(gateway.read_text());mounts=[v for v in config['services']['gateway']['volumes'] if v.endswith(':/srv/platform:ro')];assert len(mounts)==1
 config['services']['gateway']['volumes']=[str(SOURCE/'platform/studio/dist')+':/srv/platform:ro' if v in mounts else v for v in config['services']['gateway']['volumes']]
 gateway.write_text(json.dumps(config,indent=2)+'\n');command(*gateway_args,'config','--quiet');command(*gateway_args,'up','-d','--no-deps','--pull','never','gateway')
except BaseException:
 shutil.copyfile(backup/'infra-compose.json',compose);shutil.copyfile(backup/'gateway-compose.json',gateway)
 command(*infra_args,'up','-d','--no-deps','--pull','never','keycloak');command(*gateway_args,'up','-d','--no-deps','--pull','never','gateway');raise
receipt={'status':'ACTIVATED_REQUIRES_BROWSER_QA','source':str(SOURCE),'rollbackBackup':str(backup),'identityUserRolesClientPreserved':before==snapshot(),'previousThemeMount':existing[0],'previousStaticMount':mounts[0],'affectedContainers':['yitong-uap-full-live-keycloak-1','yitong-uap-gateway'],'backendRuntimeRestarted':False,'otherBusinessChanged':False,'passwordGrantEnabled':False,'modelCalls':0}
(STATE/'login-recovery-release.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
