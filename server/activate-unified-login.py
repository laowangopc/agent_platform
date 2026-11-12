"""Publish only UAP's Studio entry and Keycloak theme; preserve identity data and other services."""
import datetime,hashlib,json,pathlib,shutil,subprocess,sys,time,urllib.request,urllib.parse,urllib.error

ROOT=pathlib.Path('/opt/yitong-uap/full');STATE=ROOT/'shared';SOURCE=pathlib.Path(sys.argv[1]).resolve(strict=True)
if not SOURCE.is_relative_to(ROOT/'releases') or not SOURCE.name.endswith('-unified-login-v1'):raise RuntimeError('Unexpected UI release scope')
if 'UNIFIED_LOGIN_BUILD_PASS' not in (ROOT/'incoming/login-build.log').read_text():raise RuntimeError('Studio build/tests must pass')
theme=SOURCE/'platform/identity/themes/uap-unified-v1'
assert (theme/'login/template.ftl').is_file() and (SOURCE/'platform/studio/dist/index.html').is_file()
private=STATE/'private';compose=STATE/'infrastructure/compose.json';gateway=pathlib.Path('/opt/yitong-uap/shared/gateway/compose.yaml')
date=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');backup=private/('unified-login-before-'+date);backup.mkdir(mode=0o700)
for label,p in [('infra-compose.json',compose),('gateway-compose.json',gateway),('uap-realm.json',private/'uap-realm.json')]:
    shutil.copyfile(p,backup/label);(backup/label).chmod(0o600)
base='http://127.0.0.1:19441/identity';opener=urllib.request.build_opener(urllib.request.ProxyHandler({}));admin_token=None
def command(*args):return subprocess.check_output(args,text=True)
def auth():
    global admin_token
    value=json.loads((private/'bootstrap.json').read_text())
    body=urllib.parse.urlencode({'grant_type':'password','client_id':'admin-cli','username':'uap-admin','password':value['oidc_admin_password']}).encode()
    with opener.open(urllib.request.Request(base+'/realms/master/protocol/openid-connect/token',data=body),timeout=10) as response:admin_token=json.load(response)['access_token']
def api(path='',value=None,method=None):
    request=urllib.request.Request(base+'/admin/realms/uap'+path,data=json.dumps(value).encode() if value is not None else None,headers={'Authorization':'Bearer '+admin_token,'Content-Type':'application/json'},method=method)
    with opener.open(request,timeout=10) as response:
        raw=response.read();return json.loads(raw) if raw else None
def identity_snapshot():
    users=api('/users?max=100');result=[]
    for u in users:
        result.append({k:u.get(k) for k in ['id','username','enabled','attributes','requiredActions']})
        result[-1]['roles']=sorted(x['name'] for x in api('/users/'+u['id']+'/role-mappings/realm'))
    client=next(c for c in api('/clients?clientId=uap-studio') if c['clientId']=='uap-studio')
    return {'users':result,'client':{k:client.get(k) for k in ['id','clientId','publicClient','standardFlowEnabled','directAccessGrantsEnabled','redirectUris','webOrigins','attributes']}}
auth();old_realm=api();before=identity_snapshot();(backup/'identity-before.json').write_text(json.dumps(before,indent=2));(backup/'identity-before.json').chmod(0o600)
(backup/'realm-flags.json').write_text(json.dumps({k:old_realm.get(k) for k in ['loginTheme','displayName','displayNameHtml','passwordPolicy','editUsernameAllowed']}));(backup/'realm-flags.json').chmod(0o600)
infra=json.loads(compose.read_text());old_infra=json.loads(compose.read_text());service=infra['services']['keycloak'];previous_image=service['image']
service['volumes']=[v for v in service.get('volumes',[]) if ':/opt/keycloak/themes/uap-unified-v1' not in v]
service['volumes'].append(str(theme)+':/opt/keycloak/themes/uap-unified-v1:ro')
for name,cfg in old_infra['services'].items():
    if name!='keycloak':assert cfg==infra['services'][name]
container=json.loads(command('docker','inspect','yitong-uap-full-live-keycloak-1'))[0]
project=container['Config']['Labels']['com.docker.compose.project'];gateway_container=json.loads(command('docker','inspect','yitong-uap-gateway'))[0];gateway_project=gateway_container['Config']['Labels']['com.docker.compose.project']
infra_args=['docker','compose','--env-file',str(private/'infra.env'),'-p',project,'-f',str(compose)]
gateway_args=['docker','compose','-p',gateway_project,'-f',str(gateway)]
try:
    compose.write_text(json.dumps(infra,indent=2)+'\n');command(*infra_args,'config','--quiet')
    # Recreate only this platform's identity container, using the same image and DB.
    command(*infra_args,'up','-d','--no-deps','--pull','never','keycloak')
    ready=False
    for attempt in range(75):
        try:auth();ready=True;break
        except (urllib.error.URLError,TimeoutError,ConnectionError):time.sleep(1)
    if not ready:raise RuntimeError('Owned identity server did not become ready')
    api(value={'loginTheme':'uap-unified-v1'},method='PUT')
    assert api().get('loginTheme')=='uap-unified-v1'
    assert before==identity_snapshot()
    params=urllib.parse.urlencode({'client_id':'uap-studio','redirect_uri':'https://124.221.210.78:9443/platform/','response_type':'code','scope':'openid profile','state':'uap-theme-render-check','code_challenge':'B'*43,'code_challenge_method':'S256','ui_locales':'zh-CN'})
    with opener.open(base+'/realms/uap/protocol/openid-connect/auth?'+params,timeout=10) as response:
        rendered=response.read()
        if response.status!=200 or b'uap-home-title' not in rendered or b'id="username"' not in rendered:raise RuntimeError('Unified theme did not render the inherited account form')
    import_file=private/'uap-realm.json';config=json.loads(import_file.read_text());config['loginTheme']='uap-unified-v1'
    with import_file.open('w') as f:f.write(json.dumps(config,ensure_ascii=False,indent=2)+'\n')
    config=json.loads(gateway.read_text());config['services']['gateway']['volumes']=[str(SOURCE/'platform/studio/dist')+':/srv/platform:ro' if v.endswith(':/srv/platform:ro') else v for v in config['services']['gateway']['volumes']]
    gateway.write_text(json.dumps(config,indent=2)+'\n');command(*gateway_args,'config','--quiet');command(*gateway_args,'up','-d','--no-deps','--pull','never','gateway')
except BaseException:
    # Return the same product origin, theme config and identity deployment to its prior state.
    try:
        auth();api(value={'loginTheme':old_realm.get('loginTheme','keycloak')},method='PUT')
    except Exception:pass
    shutil.copyfile(backup/'uap-realm.json',private/'uap-realm.json');shutil.copyfile(backup/'infra-compose.json',compose);shutil.copyfile(backup/'gateway-compose.json',gateway)
    command(*infra_args,'up','-d','--no-deps','--pull','never','keycloak');command(*gateway_args,'up','-d','--no-deps','--pull','never','gateway')
    raise
receipt={'status':'ACTIVATED_REQUIRES_BROWSER_QA','source':str(SOURCE),'rollbackBackup':str(backup),'theme':'uap-unified-v1','keycloakImage':previous_image,
    'identitySnapshotPreserved':before==identity_snapshot(),'clientPasswordGrantEnabled':False,'affectedContainers':['yitong-uap-full-live-keycloak-1','yitong-uap-gateway'],
    'backendRuntimeServicesRestarted':False,'otherBusinessServicesChanged':False,'credentialValuesPrinted':False}
(STATE/'unified-login-release.json').write_text(json.dumps(receipt,indent=2)+'\n');print(json.dumps(receipt))
