"""Username-based bootstrap identity; do not fabricate an email address."""
import json,pathlib,urllib.request,urllib.parse
PRIVATE=pathlib.Path('/opt/yitong-uap/full/shared/private');base='http://127.0.0.1:19441/identity'
opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
secret=json.loads((PRIVATE/'bootstrap.json').read_text())
request=urllib.request.Request(base+'/realms/master/protocol/openid-connect/token',data=urllib.parse.urlencode({'grant_type':'password','client_id':'admin-cli','username':'uap-admin','password':secret['oidc_admin_password']}).encode())
with opener.open(request,timeout=15) as response:token=json.load(response)['access_token']
url=base+'/admin/realms/uap/users/profile';headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'}
with opener.open(urllib.request.Request(url,headers=headers),timeout=10) as response:profile=json.load(response)
(PRIVATE/'user-profile-before.json').write_text(json.dumps(profile,indent=2));(PRIVATE/'user-profile-before.json').chmod(0o600)
for attribute in profile.get('attributes',[]):
 if attribute.get('name')=='email':attribute.pop('required',None)
request=urllib.request.Request(url,data=json.dumps(profile).encode(),headers=headers,method='PUT')
with opener.open(request,timeout=10) as response:assert response.status in (200,204)
print(json.dumps({'realm':'uap','emailRequired':False,'fabricatedEmail':False,'otherRealmsChanged':False}))
