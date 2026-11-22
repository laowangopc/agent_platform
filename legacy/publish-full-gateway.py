"""Add complete-platform routes to the dedicated UAP gateway, preserving legacy routes."""
import datetime,hashlib,json,pathlib,subprocess,sys
ROOT=pathlib.Path('/opt/yitong-uap/full');SOURCE=pathlib.Path(sys.argv[1]);GATEWAY=pathlib.Path('/opt/yitong-uap/shared/gateway')
def run(args):
 result=subprocess.run(args,capture_output=True,text=True,timeout=45)
 if result.returncode:
  failure=ROOT/'shared'/('gateway-failure-'+datetime.datetime.now(datetime.timezone.utc).strftime('%H%M%S')+'.json')
  failure.write_text(json.dumps({'command':args,'exitCode':result.returncode,'stdout':result.stdout,'stderr':result.stderr}))
  raise RuntimeError('Gateway operation failed; evidence '+str(failure)+': '+result.stderr[-1000:])
 return result
config=GATEWAY/'Caddyfile';compose=GATEWAY/'compose.yaml'
if '/platform/' in config.read_text():raise RuntimeError('Full-platform route already installed; use the saved receipt')
if not (SOURCE/'platform/studio/dist/index.html').is_file():raise RuntimeError('Complete Studio artifact missing')
container=json.loads(run(['docker','inspect','yitong-uap-gateway']).stdout)[0]
project=container['Config']['Labels']['com.docker.compose.project'];user=container['Config']['User'];image=container['Image']
now=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ');backup=ROOT/'shared/gateway-backups'/now;backup.mkdir(parents=True)
for p in (config,compose):(backup/p.name).write_bytes(p.read_bytes())
text=config.read_text();tlsline=next(l for l in text.splitlines() if 'tls /etc/caddy/' in l)
start=text.index(tlsline)+len(tlsline)
prefix=text[:start];body=text[start:].rstrip();assert body.endswith('}')
body=body[:-1]
routes='''
    route {
      @platform_root {
        host 124.221.210.78
        path /
      }
      redir @platform_root /platform/ 302
      redir /platform /platform/ 308
      handle_path /legacy/* {
        reverse_proxy 127.0.0.1:18095
      }
      handle_path /platform/* {
        handle /api/* {
          reverse_proxy 127.0.0.1:19443
        }
        handle /config.json {
          root * /srv/platform-config
          header Cache-Control no-store
          file_server
        }
        handle {
          root * /srv/platform
          try_files {path} /index.html
          header X-Content-Type-Options nosniff
          header Referrer-Policy same-origin
          file_server
        }
      }
      handle /identity/* {
        reverse_proxy 127.0.0.1:19441 {
          header_up X-Forwarded-Proto https
          header_up X-Forwarded-Port 9443
        }
      }
      handle /t/* {
        reverse_proxy 127.0.0.1:19443
      }
'''
config.write_text(prefix+routes+body+'\n    }\n}\n');config.chmod(0o644)
d=json.loads(compose.read_text());gateway=d['services']['gateway'];gateway['user']=user
gateway['volumes']+= [str(SOURCE/'platform/studio/dist')+':/srv/platform:ro',str(ROOT/'shared/config.json')+':/srv/platform-config/config.json:ro']
compose.write_text(json.dumps(d,indent=2));compose.chmod(0o644)
try:
 check=run(['docker','run','--rm','--name','yitong-uap-full-gateway-validate','--network','none','--read-only','--cap-drop','ALL','--cap-add','NET_BIND_SERVICE','--user',user,'--security-opt','no-new-privileges:true','-v',str(GATEWAY)+':/etc/caddy:ro','-v',str(SOURCE/'platform/studio/dist')+':/srv/platform:ro','-v',str(ROOT/'shared/config.json')+':/srv/platform-config/config.json:ro',image,'caddy','validate','--config','/etc/caddy/Caddyfile'])
 run(['docker','compose','-p',project,'-f',str(compose),'config','--quiet'])
 published=run(['docker','compose','-p',project,'-f',str(compose),'up','-d','--no-deps','--pull','never','gateway'])
except BaseException:
 for p in (config,compose):p.write_bytes((backup/p.name).read_bytes())
 raise
receipt={'at':now,'url':'https://124.221.210.78:9443/platform/','legacyApiPreserved':True,'gatewayConfigSha256':hashlib.sha256(config.read_bytes()).hexdigest(),'backup':str(backup),'onlyGatewayRecreated':'yitong-uap-gateway','source':str(SOURCE)}
(ROOT/'shared/gateway-publish.json').write_text(json.dumps(receipt,indent=2));print(json.dumps(receipt))
