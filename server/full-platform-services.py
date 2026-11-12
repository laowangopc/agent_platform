"""Create only UAP-owned full-stack infrastructure and protected configuration."""
import base64, hashlib, json, os, pathlib, secrets, subprocess, shutil
ROOT=pathlib.Path('/opt/yitong-uap/full')
STATE=ROOT/'shared';PRIVATE=STATE/'private'
def save(path,body,mode=0o600):
 path.parent.mkdir(parents=True,exist_ok=True);path.write_text(body,encoding='utf-8');path.chmod(mode)
def envfile(path,values):save(path,'\n'.join(k+'='+str(v) for k,v in values.items())+'\n')
def prepare(source):
 if (PRIVATE/'infra.env').exists():raise RuntimeError('Full-stack configuration exists; preserve its identities and keys')
 PRIVATE.mkdir(parents=True,exist_ok=True);PRIVATE.chmod(0o700)
 for name in ('data/core','data/worker','data/semantic','data/dsh','logs','infrastructure'):(STATE/name).mkdir(parents=True,exist_ok=True)
 generated=json.loads((PRIVATE/'bootstrap.json').read_text()) if (PRIVATE/'bootstrap.json').exists() else {k:secrets.token_hex(32) for k in ['postgres_admin','core_db','keycloak_db','temporal_db','knowledge_db','service_token','gateway_secret','oidc_admin_password','user_password','minio_root','s3_app']}
 save(PRIVATE/'bootstrap.json',json.dumps(generated))
 public='https://124.221.210.78:9443';issuer=public+'/identity/realms/uap'
 env={'COMPOSE_PROJECT_NAME':'yitong-uap-full-live','UAP_ENVIRONMENT_ID':'yitong-live','UAP_DATA_MODE':'live','UAP_EXTERNAL_WRITES_FROZEN':'true','UAP_RELEASE_MODE':'strict','SPRING_PROFILES_ACTIVE':'production','UAP_DATABASE_URL':'jdbc:postgresql://127.0.0.1:19442/uap','UAP_DATABASE_USER':'uap_app','UAP_DATABASE_PASSWORD':generated['core_db'],'UAP_SERVICE_TOKEN':generated['service_token'],'UAP_SECRET_KEY':base64.b64encode(secrets.token_bytes(32)).decode(),'UAP_DSH_GATEWAY_SECRET':generated['gateway_secret'],'UAP_JWT_ISSUER':issuer,'SPRING_SECURITY_OAUTH2_RESOURCESERVER_JWT_JWK_SET_URI':'http://127.0.0.1:19441/identity/realms/uap/protocol/openid-connect/certs','UAP_CORE_PORT':19443,'UAP_CORE_HOST':'127.0.0.1','UAP_WORKER_URL':'http://127.0.0.1:19444','UAP_CORE_BASE_URL':'http://127.0.0.1:19443','UAP_SEMANTIC_URL':'http://127.0.0.1:19445','UAP_SEMANTIC_BASE_URL':'http://127.0.0.1:19445','UAP_SEMANTIC_HOST':'127.0.0.1','UAP_SEMANTIC_PORT':19445,'UAP_SEMANTIC_DATA':str(STATE/'data/semantic'),'UAP_WORKER_DATA':str(STATE/'data/worker'),'UAP_WORKBENCH_ENABLED':'true','UAP_LOCAL_MODE':'false','UAP_OPA_DECISION_URL':'http://127.0.0.1:19446/v1/data/uap/allow','UAP_ALLOWED_ORIGINS':public,'UAP_ASYNC_ENABLED':'true','UAP_MAX_ACTIVE_TASKS':2,'UAP_TEMPORAL_ADDRESS':'127.0.0.1:19447','UAP_TEMPORAL_NAMESPACE':'default','UAP_TEMPORAL_TASK_QUEUE':'uap-execution','UAP_KNOWLEDGE_DSN':'postgresql://knowledge_app:'+generated['knowledge_db']+'@127.0.0.1:19442/uap_knowledge','UAP_S3_ENDPOINT':'http://127.0.0.1:19448','UAP_S3_BUCKET':'uap-assets','UAP_S3_REGION':'us-east-1','UAP_S3_ACCESS_KEY':'uap-app','UAP_S3_SECRET_KEY':generated['s3_app'],'UAP_CONNECTION_ALLOWED_HOSTS':'','UAP_MCP_ALLOWED_HOSTS':'','UAP_MCP_ALLOW_PRIVATE':'false','UAP_CAPABILITY_REGISTRY_FILE':source+'/platform/deploy/capabilities.json','LANGSMITH_TRACING':'false','LANGCHAIN_TRACING_V2':'false','UAP_COLLABORATION_DATA':str(STATE/'data/dsh'),'UAP_DSH_GATEWAY_URL':'http://127.0.0.1:19444/collaboration/llm/v1','UAP_DSH_ROOT':str(ROOT/'runtime/dsh'),'UAP_SUPERAGENT_ROOT':str(ROOT/'runtime/upstream/superagent'),'UAP_HARNESS_ROOT':str(ROOT/'runtime/upstream/harness')}
 if (PRIVATE/'full.env').exists():
  previous=dict(line.split('=',1) for line in (PRIVATE/'full.env').read_text().splitlines() if '=' in line)
  env['UAP_SECRET_KEY']=previous['UAP_SECRET_KEY']
 envfile(PRIVATE/'full.env',env)
 save(STATE/'config.json',json.dumps({'authMode':'oidc','issuer':issuer,'clientId':'uap-studio','redirectUri':public+'/platform/'}),0o644)
 realm=json.loads((pathlib.Path(source)/'platform/deploy/keycloak/uap-realm.json').read_text())
 realm['users']=[{'id':'2f11b7df-af7f-45fc-8325-116df45f9a09','username':'admin','enabled':True,'emailVerified':True,'firstName':'平台','lastName':'管理员','attributes':{'tenant_id':['yitong']},'realmRoles':['ADMIN','BUILDER','OPERATOR','REVIEWER'],'credentials':[{'type':'password','value':generated['user_password'],'temporary':False}]}]
 text=json.dumps(realm,ensure_ascii=False).replace('${UAP_PUBLIC_STUDIO_URL}',public+'/platform')
 save(PRIVATE/'uap-realm.json',text,0o600)
 # Import uses an isolated realm/database in an independently named Keycloak container.
 infra=json.loads((pathlib.Path(source)/'platform/deploy/compose.yaml').read_text())
 services=infra['services'];keep=['postgres','keycloak','opa','minio','storage-init','temporal']
 infra['services']={k:services[k] for k in keep};infra['name']='yitong-uap-full-live'
 cached=json.loads((ROOT/'cache/input-manifest.json').read_text())
 images={r['image']:r.get('imageId') for r in cached.get('images',[]) if r['status']=='FETCHED'}
 kc=json.loads(subprocess.check_output(['docker','image','inspect','quay.tencentcloudcr.com/keycloak/keycloak:26.3'],text=True))[0]['Id']
 pg=infra['services']['postgres'];pg['image']=images['pgvector/pgvector:0.8.0-pg16'];pg['ports']=['127.0.0.1:19442:5432'];pg['mem_limit']='768m'
 kcservice=infra['services']['keycloak'];kcservice.update(image=kc,ports=['127.0.0.1:19441:8080'],command=['start','--import-realm','--http-enabled=true','--http-relative-path=/identity','--hostname='+public+'/identity','--proxy-headers=xforwarded','--health-enabled=true'],volumes=[str(PRIVATE/'uap-realm.json')+':/opt/keycloak/data/import/uap-realm.json:ro'],mem_limit='768m')
 kcservice['environment'].update(KC_HTTP_RELATIVE_PATH='/identity',KC_HOSTNAME=public+'/identity',JAVA_OPTS_APPEND='-Xms64m -Xmx384m')
 opa=infra['services']['opa'];opa.update(image=images['openpolicyagent/opa:1.4.2-static'],ports=['127.0.0.1:19446:8181'],mem_limit='96m')
 temporal=infra['services']['temporal'];temporal.update(image=images.get('temporalio/auto-setup:1.27.2','docker.m.daocloud.io/temporalio/auto-setup:1.27.2'),ports=['127.0.0.1:19447:7233'],mem_limit='768m')
 # The pinned upstream MinIO binaries now return HTTP 410 and registry mirrors refuse its images.
 # Build both official Go modules in isolated storage; do not substitute simulated S3.
 del infra['services']['minio'];del infra['services']['storage-init']
 # Compose paths resolve against a dedicated infrastructure root containing only UAP inputs.
 for service in infra['services'].values():
  service['restart']='unless-stopped'
  service['cpus']=1.0;service['pids_limit']=160;service['logging']={'driver':'local','options':{'max-size':'10m','max-file':'2'}}
  for label in ['io.uap.environment','io.uap.data-mode']:service.setdefault('labels',{})[label]='yitong-live' if label.endswith('environment') else 'live'
 # Native Core/Worker use loopback publications. Docker internal-only bridges suppress these publications.
 infra['networks']={'hostaccess':{'internal':False}}
 for service in infra['services'].values():service['networks']=['hostaccess']
 kcservice['environment']['KC_HTTP_MANAGEMENT_RELATIVE_PATH']='/'
 infra['volumes']={k:v for k,v in infra.get('volumes',{}).items() if k in ('postgres-data','minio-data')}
 for name in ('postgres','opa'):
  shutil.copytree(pathlib.Path(source)/'platform/deploy'/name,STATE/'infrastructure'/name,dirs_exist_ok=True)
 os.chown(PRIVATE/'uap-realm.json',1000,1000)
 save(STATE/'infrastructure/compose.json',json.dumps(infra,indent=2),0o600)
 values={'COMPOSE_PROJECT_NAME':'yitong-uap-full-live','UAP_ENVIRONMENT_ID':'yitong-live','UAP_DATA_MODE':'live','UAP_POSTGRES_ADMIN_PASSWORD':generated['postgres_admin'],'UAP_DATABASE_PASSWORD':generated['core_db'],'UAP_KEYCLOAK_DB_PASSWORD':generated['keycloak_db'],'UAP_TEMPORAL_DB_PASSWORD':generated['temporal_db'],'UAP_KNOWLEDGE_DB_PASSWORD':generated['knowledge_db'],'UAP_KEYCLOAK_ADMIN':'uap-admin','UAP_KEYCLOAK_ADMIN_PASSWORD':generated['oidc_admin_password'],'UAP_PUBLIC_STUDIO_URL':public+'/platform','UAP_PUBLIC_IDENTITY_URL':public+'/identity','UAP_MINIO_USER':'uap_storage_admin','UAP_MINIO_PASSWORD':generated['minio_root'],'UAP_S3_ACCESS_KEY':'uap-app','UAP_S3_SECRET_KEY':generated['s3_app'],'UAP_S3_BUCKET':'uap-assets'}
 envfile(PRIVATE/'infra.env',values)
 save(PRIVATE/'platform-login.json',json.dumps({'url':public+'/platform/','username':'admin','password':generated['user_password'],'tenantId':'yitong','roles':['ADMIN','BUILDER','OPERATOR','REVIEWER']}))
 print(json.dumps({'status':'CONFIGURED','credentialsPrinted':False,'credentialPath':str(PRIVATE/'platform-login.json')}))
if __name__=='__main__':
 import sys
 prepare(sys.argv[1])
