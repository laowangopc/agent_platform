"""Isolated synthetic banking acceptance runtime; no Keycloak qualification.

Import is side-effect free. `start` uses existing Java 21 JARs and the existing
Worker venv, creates an RSA fixture issuer, and never downloads dependencies.
All listeners bind to 127.0.0.1. Tokens/private keys stay in restricted runtime
state; status and error output never contain them. No local-launch file is read
or modified. This helper is intentionally separate from customer deployment.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

from model_config import load_model_config, ModelConfigError, MODEL_ENVIRONMENT_KEYS

SOURCE = Path(__file__).resolve().parents[1]


def strategy_verify_key(seed):
    """Ed25519 public key (Base64) of the strategy signing seed, for the Worker's UAP_STRATEGY_VERIFY_KEY; empty without a seed."""
    if not seed:
        return ''
    import importlib.util
    spec = importlib.util.spec_from_file_location('ed25519_stdlib', SOURCE / 'scripts' / 'ed25519_stdlib.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return base64.b64encode(module.public_key(base64.b64decode(seed, validate=True))).decode('ascii')


RUNTIME = SOURCE.parent
ROOT = RUNTIME/'data'/'banking-fixture'
STATE = ROOT/'state.json'
CLASSIFICATION = 'SYNTHETIC_RSA_ISSUER_NOT_KEYCLOAK_OR_CUSTOMER_ACCEPTANCE'
PORTS = {'issuer':8998,'semantic':8191,'worker':8192,'mock':8999,'core':8188}
URLS = {key:'http://127.0.0.1:'+str(port) for key,port in PORTS.items()}
TEMPORAL_ADDRESS = '127.0.0.1:7235'
TEMPORAL_PORTS = (7235,7236,7237)
START_ORDER = ('issuer','temporal','semantic','worker','mock','core','temporal-worker')
ALL_SERVICES = tuple(START_ORDER)
MODEL_SERVICES = frozenset({'worker', 'temporal-worker'})
_PRIVATE_ROOT_READY = False
SUBJECTS = {'builder':('bank-fixture',['ADMIN','BUILDER']),
            'operator':('bank-fixture',['OPERATOR']),
            'reviewer':('bank-fixture',['REVIEWER']),
            'second':('bank-fixture',['REVIEWER']),
            'otherorg':('bank-fixture',['OPERATOR']),
            'otherTenant':('bank-fixture-other',['OPERATOR'])}

PS_CRYPTO = r'''
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
$request=[Console]::In.ReadToEnd()|ConvertFrom-Json
if($request.operation -eq 'restrict') {
  $user=[System.Security.Principal.WindowsIdentity]::GetCurrent().User
  $system=[System.Security.Principal.SecurityIdentifier]::new('S-1-5-18')
  # Native DACL-only writes avoid Set-Acl requesting SeSecurityPrivilege.
  # Keep current-user and SYSTEM access before removing any other explicit ACE.
  $inherit=if($request.directory){'(OI)(CI)F'}else{'F'}
  $null=& icacls.exe $request.path /inheritance:r /grant:r ('*'+$user.Value+':'+$inherit) ('*'+$system.Value+':'+$inherit)
  if($LASTEXITCODE -ne 0){throw 'Fixture DACL grant failed'}
  $acl=Get-Acl -LiteralPath $request.path
  foreach($entry in @($acl.Access)) {
    $sid=$entry.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier])
    if($sid.Value -notin @($user.Value,$system.Value)) {
      $null=& icacls.exe $request.path /remove ('*'+$sid.Value)
      if($LASTEXITCODE -ne 0){throw 'Fixture DACL removal failed'}
    }
  }
  foreach($sid in @($user,$system)) {
    $null=& icacls.exe $request.path /remove:d ('*'+$sid.Value)
    if($LASTEXITCODE -ne 0){throw 'Fixture DACL deny removal failed'}
  }
  $acl=Get-Acl -LiteralPath $request.path
  foreach($entry in @($acl.Access)) {
    $sid=$entry.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier])
    if($sid.Value -notin @($user.Value,$system.Value) -or $entry.AccessControlType -ne 'Allow'){throw 'Fixture DACL verification failed'}
  }
  Write-Output '{"restricted":true}'
  exit 0
}
$rsa=[System.Security.Cryptography.RSA]::Create()
$rsa.KeySize=2048
if($rsa -is [System.Security.Cryptography.RSACryptoServiceProvider]){$rsa.PersistKeyInCsp=$false}
try {
  if($request.operation -eq 'generate') {
    $p=$rsa.ExportParameters($true)
    $value=@{}
    foreach($name in @('Modulus','Exponent','D','P','Q','DP','DQ','InverseQ')) {
      $value[$name]=[Convert]::ToBase64String($p.$name)
    }
    $value|ConvertTo-Json -Compress
  } elseif($request.operation -eq 'sign') {
    $p=[System.Security.Cryptography.RSAParameters]::new()
    foreach($name in @('Modulus','Exponent','D','P','Q','DP','DQ','InverseQ')) {
      $p.$name=[Convert]::FromBase64String($request.parameters.$name)
    }
    $rsa.ImportParameters($p)
    $bytes=[System.Text.Encoding]::ASCII.GetBytes($request.payload)
    $signature=$rsa.SignData($bytes,[System.Security.Cryptography.HashAlgorithmName]::SHA256,[System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
    @{signature=[Convert]::ToBase64String($signature)}|ConvertTo-Json -Compress
  } else {throw 'Unknown fixture RSA operation'}
} finally {$rsa.Dispose()}
'''


def b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b'=').decode('ascii')


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream,'sha256').hexdigest()


def path_guard(path):
    path = Path(path).absolute()
    for item in (path,*path.parents):
        if item.is_symlink() or hasattr(item,'is_junction') and item.is_junction():
            raise RuntimeError('Fixture paths must not traverse a link or reparse point')
    if not path.resolve().is_relative_to(RUNTIME.resolve()):
        raise RuntimeError('Fixture path escaped its isolated runtime')
    return path


def powershell(request):
    executable = shutil.which('pwsh') or shutil.which('powershell')
    if not executable:
        raise RuntimeError('Existing PowerShell/.NET RSA is required; no dependency was downloaded')
    script = base64.b64encode(PS_CRYPTO.encode('utf-16le')).decode('ascii')
    result = subprocess.run([executable,'-NoProfile','-NonInteractive','-EncodedCommand',script],
        input=json.dumps(request,ensure_ascii=True).encode('ascii'),capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,timeout=30)
    if result.returncode:
        raise RuntimeError('Fixture RSA/ACL operation failed; no key, token or subprocess payload was printed')
    return json.loads(result.stdout.decode('utf-8-sig'))


def restrict(path):
    global _PRIVATE_ROOT_READY
    path_guard(path)
    if os.name == 'nt':
        powershell({'operation':'restrict','path':str(path),'directory':Path(path).is_dir()})
    else:
        os.chmod(path,0o700 if Path(path).is_dir() else 0o600)
    if Path(path) == ROOT:
        _PRIVATE_ROOT_READY = True


def save(path, value):
    path_guard(path)
    temporary = path.with_name(path.name+'.pending-'+uuid.uuid4().hex)
    with temporary.open('x',encoding='utf-8',newline='\n') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2)
        stream.write('\n')
    # Fresh files in this verified Windows parent inherit only user/SYSTEM ACEs.
    # Avoid repeated Set-ACL subprocesses for each atomic state checkpoint.
    inherited_private = os.name == 'nt' and _PRIVATE_ROOT_READY and path.parent == ROOT
    if not inherited_private:
        restrict(temporary)
    temporary.replace(path)
    if not inherited_private:
        restrict(path)


def read():
    path_guard(ROOT)
    if not STATE.exists():
        return {}
    path_guard(STATE)
    state = json.loads(STATE.read_text(encoding='utf-8'))
    if state.get('root') != str(ROOT) or state.get('classification') != CLASSIFICATION:
        raise RuntimeError('Existing state belongs to another runtime; it was retained')
    return state


def process_info(pid):
    # The shared launcher only performs a process query here; it reads no state.
    from dev import process_info as query
    return query(pid)


def same_process(saved):
    info = process_info(int(saved['pid']))
    if not info:
        return False
    command = str(info.get('CommandLine','')).replace('\\','/').lower()
    expected = [str(arg).replace('\\','/').lower() for arg in saved['command'] if len(str(arg)) > 3]
    if not saved.get('creationDate') or saved['creationDate'] != info.get('CreationDate') or not all(arg in command for arg in expected):
        raise RuntimeError('Recorded process identity no longer matches; no process was terminated')
    return True


def health(name, state):
    if name in ('temporal','temporal-worker'):
        return temporal_health(name,state)
    url = URLS[name]+('/api/health' if name == 'core' else '/health')
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url,timeout=2) as response:
            value = json.loads(response.read(100000).decode('utf-8'))
            return response.status == 200 and (name != 'issuer' or value.get('instanceId') == state['instanceId'])
    except (OSError,ValueError,urllib.error.URLError):
        return False


def temporal_tool():
    root = RUNTIME/'toolchain'/'temporal'/'cli-1.9.1-windows-amd64'
    manifest = path_guard(root/'manifest.json')
    executable = path_guard(root/'bin'/'temporal.exe')
    data = json.loads(manifest.read_text(encoding='utf-8'))
    record = next((item for item in data.get('files',[]) if item['path'].replace('\\','/') == 'bin/temporal.exe'),{})
    if data.get('version') != '1.9.1' or data.get('status') != 'VERIFIED' or record.get('sha256') != sha(executable) or record.get('bytes') != executable.stat().st_size:
        raise RuntimeError('Existing locked Temporal CLI identity differs from its verified manifest; no download attempted')
    return executable,{'path':str(executable),'sha256':record['sha256'],'version':'1.9.1','manifestSha256':sha(manifest)}


def temporal_health(name,state):
    if not state.get('withTemporal'):
        return False
    try:
        executable,_ = temporal_tool()
        args = [str(executable),'--disable-config-env','--disable-config-file','--address',TEMPORAL_ADDRESS,
                '--namespace','default','--command-timeout','4s','--output','json']
        if name == 'temporal':
            args += ['operator','cluster','health']
        else:
            args += ['task-queue','describe','--legacy-mode','--task-queue','bank-fixture','--task-queue-type-legacy','workflow']
        result = subprocess.run(args,capture_output=True,timeout=7,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        if result.returncode:
            return False
        if name == 'temporal':
            return True
        saved = state.get('processes',{}).get('temporal-worker',{})
        worker_pids = {int(saved['pid'])} if saved.get('pid') else set()
        if os.name == 'nt' and saved.get('pid'):
            # A Windows venv python.exe can be a launcher whose Python runtime
            # child owns the SDK poller identity. Bind it to this recorded parent
            # and the exact random fixture instance, rather than another poller.
            query = 'Get-CimInstance Win32_Process -Filter "ParentProcessId='+str(int(saved['pid']))+'" | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress'
            children = subprocess.run(['powershell','-NoProfile','-NonInteractive','-Command',query],capture_output=True,text=True,
                creationflags=subprocess.CREATE_NO_WINDOW,timeout=5)
            if children.returncode == 0 and children.stdout.strip():
                values = json.loads(children.stdout)
                for child in values if isinstance(values,list) else [values]:
                    command = str(child.get('CommandLine',''))
                    if state['instanceId'] in command and 'temporal-worker' in command and 'banking_fixture.py' in command:
                        worker_pids.add(int(child['ProcessId']))
        expected = {str(pid)+'@'+socket.gethostname() for pid in worker_pids}
        value = json.loads(result.stdout.decode('utf-8-sig'))
        def identities(item):
            if isinstance(item,dict):
                return ([item['identity']] if isinstance(item.get('identity'),str) else []) + [value for child in item.values() for value in identities(child)]
            if isinstance(item,list):
                return [value for child in item for value in identities(child)]
            return []
        return bool(expected.intersection(identities(value)))
    except (OSError,RuntimeError,ValueError,subprocess.SubprocessError):
        return False


def issue(parameters, kid, subject, tenant, roles, expires, overrides=None):
    header = {'alg':'RS256','typ':'JWT','kid':kid}
    claims = {'iss':URLS['issuer'],'aud':['uap-core'],'sub':'fixture-'+subject,
              'tenant_id':tenant,'roles':roles,'iat':int(time.time()),'nbf':int(time.time())-5,
              'exp':expires,'jti':uuid.uuid4().hex,'fixture':True}
    claims.update(overrides or {})
    payload = b64(json.dumps(header,separators=(',',':')).encode())+'.'+b64(json.dumps(claims,separators=(',',':')).encode())
    signature = powershell({'operation':'sign','parameters':parameters,'payload':payload})['signature']
    return payload+'.'+b64(base64.b64decode(signature,validate=True))


def identity_readiness(state, parameters, kid):
    """Startup guard uses actual production JWT decoding, never dev-token auth."""
    state['directoryIdentities'] = register_directory(state, parameters, kid, state['tenantId'], state['tokens'])
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def request(token):
        req = urllib.request.Request(URLS['core']+'/api/me',headers={'Authorization':'Bearer '+token})
        try:
            with opener.open(req,timeout=5) as response:
                return response.status,json.loads(response.read(20000).decode('utf-8'))
        except urllib.error.HTTPError as error:
            return error.code,{}
    code, identity = request(state['tokens']['builder'])
    checks = {'validRsaIdentity':code == 200 and identity.get('tenantId') == state['tenantId']
              and identity.get('externalSubject') == 'fixture-builder' and bool(identity.get('subject'))
              and set(identity.get('roles',[])) == {'ADMIN','BUILDER'}}
    negative = {'expired':issue(parameters,kid,'builder',state['tenantId'],['ADMIN','BUILDER'],int(time.time())-300),
                'wrongIssuer':issue(parameters,kid,'builder',state['tenantId'],['ADMIN','BUILDER'],state['expiresAt'],{'iss':URLS['issuer']+'/wrong'}),
                'wrongAudience':issue(parameters,kid,'builder',state['tenantId'],['ADMIN','BUILDER'],state['expiresAt'],{'aud':['wrong-fixture-audience']})}
    original = state['tokens']['builder']
    header, payload, signature = original.split('.')
    negative['tamperedSignature'] = header+'.'+payload+'.'+('A' if signature[0] != 'A' else 'B')+signature[1:]
    for key, token in negative.items():
        checks[key+'Denied'] = request(token)[0] == 401
    if not all(checks.values()):
        raise RuntimeError('Production JWT identity readiness failed; fixture was not declared ready')
    return {'checks':checks,'scope':'Loopback synthetic RSA issuer and Core production decoder only; not Keycloak/TLS/customer identity qualification'}


def directory_request(token, method, path, body=None):
    """Use the normal local directory API; never print a JWT or server payload."""
    request = urllib.request.Request(URLS['core']+path, method=method,
        data=None if body is None else json.dumps(body).encode('utf-8'),
        headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=30) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        raise RuntimeError('Fixture directory API rejected the operation: HTTP '+str(error.code)) from None


def register_directory(state, parameters, kid, tenant, tokens):
    """Explicit test-user grants, independent of untrusted upstream role claims.

    A unique configured bootstrap principal can create new directory users. A
    later test run never restores changed/revoked roles on existing users.
    """
    bootstrap = state.get('bootstrapAdminSubject','')
    if not bootstrap or not re.fullmatch(r'bank-fixture(?:-r[1-9][0-9]*)?', tenant):
        raise RuntimeError('An explicit fixture bootstrap and isolated tenant are required')
    result = {}
    by_tenant = {}
    for role, token in tokens.items():
        if role not in SUBJECTS:
            raise RuntimeError('Unknown fixture identity role')
        target = tenant+'-other' if role == 'otherTenant' else tenant
        expected = set(SUBJECTS[role][1])
        if target not in by_tenant:
            admin = issue(parameters,kid,'bootstrap',target,[],state['expiresAt'],{'sub':bootstrap})
            current = directory_request(admin,'GET','/api/me')
            if current.get('tenantId') != target or current.get('externalSubject') != bootstrap or set(current.get('roles',[])) != {'ADMIN'}:
                raise RuntimeError('Explicit fixture bootstrap is not an enabled platform administrator')
            by_tenant[target] = (admin, directory_request(admin,'GET','/api/users'))
        admin, users = by_tenant[target]
        external = 'fixture-'+role
        linked = [user for user in users if any(link.get('issuer') == URLS['issuer'] and link.get('externalSubject') == external for link in user.get('identities',[]))]
        if not linked:
            user = directory_request(admin,'POST','/api/users',{'username':external,'displayName':external,
                'roles':sorted(expected),'identity':{'issuer':URLS['issuer'],'externalSubject':external}})
            users.append(user)
        elif len(linked) != 1 or not linked[0].get('enabled') or set(linked[0].get('roles',[])) != expected:
            raise RuntimeError('Existing fixture directory grants changed; they were not overwritten')
        identity = directory_request(token,'GET','/api/me')
        if identity.get('tenantId') != target or identity.get('externalSubject') != external or not identity.get('subject') or set(identity.get('roles',[])) != expected:
            raise RuntimeError('Fixture platform identity does not match its explicit directory grants')
        result[role] = {key:identity.get(key) for key in ('tenantId','subject','externalSubject','roles')}
    return result


def immutable_jar(name):
    source = SOURCE/name/'target'/('core-1.0.0.jar' if name == 'core' else 'semantic-service-1.0.0.jar')
    path_guard(source)
    path_guard(RUNTIME/'data'/'builds')
    if not source.is_file():
        raise RuntimeError('Build the existing 1.0.0 '+name+' JAR before fixture startup; no build was run')
    checksum = sha(source)
    cached = RUNTIME/'data'/'builds'/checksum/source.name
    if not cached.exists() and shutil.disk_usage(RUNTIME).free < 1024**3:
        raise RuntimeError('Less than 1 GiB available; immutable JAR copy was not started')
    from dev import immutable_jar as copy
    return copy(source)


def model_configuration(reference):
    # Credentials remain in a local private server file, outside export inputs
    # and evidence. The fixture state records only its absolute reference.
    return load_model_config(reference, forbidden_roots=(SOURCE, RUNTIME/'evidence'))


def model_diagnostic(state):
    reference = state.get('modelConfigReference')
    if not reference:
        return {'configured': False, 'status': 'NOT_CONFIGURED', 'source': 'NONE', 'apiKeyPresent': False}
    try:
        return model_configuration(reference).diagnostic()
    except ModelConfigError as error:
        return {'configured': False, 'status': str(error).split(':', 1)[0],
                'source': 'RESTRICTED_SERVER_FILE', 'apiKeyPresent': False}


def configure_child_model(service, state):
    # A direct child invocation must not accidentally enable an inherited model.
    # Only Worker entry points reread the validated server-side reference.
    for key in tuple(os.environ):
        if key.upper().startswith('UAP_MODEL_'):
            del os.environ[key]
    if service in MODEL_SERVICES and state.get('modelConfigReference'):
        os.environ.update(model_configuration(state['modelConfigReference']).environment())


def runtime_environment(state, service=None, model_environment=None):
    # Inherited developer tokens, model gateways, external data stores and cloud
    # tracing must not silently turn this fixture into a different environment.
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(('UAP_','BANKING_','SPRING_','LANGSMITH_','LANGCHAIN_','TEMPORAL_'))
           and k.upper() not in {'HTTP_PROXY','HTTPS_PROXY','ALL_PROXY','JAVA_TOOL_OPTIONS','JDK_JAVA_OPTIONS'}}
    env.update(PYTHONIOENCODING='utf-8',PYTHONUNBUFFERED='1',PYTHONDONTWRITEBYTECODE='1',
        LANGSMITH_TRACING='false',LANGCHAIN_TRACING_V2='false',
        SPRING_PROFILES_ACTIVE='production',UAP_DEV_TOKEN='',UAP_RELEASE_MODE='strict',UAP_DATA_MODE='mock',
        UAP_ENVIRONMENT_ID='bank-fixture-mock',UAP_ASYNC_ENABLED='true',UAP_MAX_ACTIVE_TASKS='4',
        UAP_SERVICE_TOKEN=state['serviceToken'],UAP_SECRET_KEY=state['secretKey'],UAP_STRATEGY_SIGNING_KEY=state.get('strategySigningKey',''),UAP_STRATEGY_VERIFY_KEY=strategy_verify_key(state.get('strategySigningKey','')),UAP_STRATEGY_RETIRED_VERIFY_KEYS='',UAP_LOCAL_MODE='false',
        UAP_EXTERNAL_WRITES_FROZEN='false',UAP_CORE_HOST='127.0.0.1',UAP_CORE_PORT=str(PORTS['core']),
        UAP_CORE_BASE_URL=URLS['core'],UAP_SEMANTIC_URL=URLS['semantic'],UAP_WORKER_URL=URLS['worker'],
        UAP_SEMANTIC_BASE_URL=URLS['semantic'],UAP_SEMANTIC_HOST='127.0.0.1',UAP_SEMANTIC_PORT=str(PORTS['semantic']),
        UAP_SEMANTIC_DATA=str(ROOT/'semantic'),UAP_WORKER_DATA=str(ROOT/'worker'),
        UAP_CAPABILITY_REGISTRY_FILE=str(ROOT/'capabilities.json'),
        UAP_DATABASE_URL='jdbc:h2:file:'+str(ROOT/'core').replace('\\','/')+';DB_CLOSE_ON_EXIT=FALSE',
        UAP_DATABASE_USER='sa',UAP_DATABASE_PASSWORD=state['databasePassword'],
        UAP_JWT_ISSUER=URLS['issuer'],UAP_JWT_AUDIENCE='uap-core',
        UAP_BOOTSTRAP_ADMIN_ISSUER=URLS['issuer'] if state.get('bootstrapAdminSubject') else '',
        UAP_BOOTSTRAP_ADMIN_SUBJECT=state.get('bootstrapAdminSubject',''),
        SPRING_SECURITY_OAUTH2_RESOURCESERVER_JWT_JWK_SET_URI=URLS['issuer']+'/jwks',
        UAP_ALLOWED_ORIGINS='http://127.0.0.1:5173',UAP_OPA_DECISION_URL='',
        UAP_CONNECTION_ALLOWED_HOSTS='127.0.0.1',UAP_CONNECTION_FILE_ROOTS='',UAP_MCP_ALLOWED_HOSTS='',
        # HTTP DNS pinning shares the private-address guard. Only the explicit
        # 127.0.0.1 connection host is approved; the empty MCP host list denies MCP.
        UAP_MCP_ALLOW_PRIVATE='true',UAP_OUTBOX_INITIAL_DELAY_MS='250',UAP_OUTBOX_DELAY_MS='500',
        BANKING_MOCK_DATA=str(ROOT/'mock'/'banking-mock.sqlite'),BANKING_MOCK_TOKEN=state['bankingMockToken'],
        BANKING_MOCK_FAULT_DELAY='5')
    if state.get('withTemporal'):
        env.update(UAP_TEMPORAL_ADDRESS=TEMPORAL_ADDRESS,UAP_TEMPORAL_NAMESPACE='default',UAP_TEMPORAL_TASK_QUEUE='bank-fixture')
    if service in MODEL_SERVICES and model_environment:
        env.update({key:value for key,value in model_environment.items() if key in MODEL_ENVIRONMENT_KEYS})
    return env


def commands_for(state):
    python = RUNTIME/'venv'/('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    java = RUNTIME/'toolchain'/'jdk-21.0.9+10'/'bin'/('java.exe' if os.name == 'nt' else 'java')
    helper = str(Path(__file__).resolve())
    core_heap = state.get('jvmMaxHeapMiB', {}).get('core', 512)
    if type(core_heap) is not int or not 512 <= core_heap <= 16384:
        raise RuntimeError('Core heap must be an integer from 512 to 16384 MiB')
    child = lambda service:[str(python),helper,'serve','--service',service,'--instance',state['instanceId']]
    commands = {'issuer':child('issuer'),'semantic':[str(java),'-Xmx512m','-Duap.fixture.id='+state['instanceId'],'-jar',state['inputs']['semantic']['path']],
                'worker':child('worker'),'mock':child('mock'),
                'core':[str(java),'-Xmx'+str(core_heap)+'m','-Duap.fixture.id='+state['instanceId'],'-jar',state['inputs']['core']['path']]}
    if state.get('withTemporal'):
        executable,locked = temporal_tool()
        state['inputs']['temporal'] = locked
        path_guard(ROOT/'temporal').mkdir(exist_ok=True)
        commands['temporal'] = [str(executable),'--disable-config-env','--disable-config-file','server','start-dev',
            '--ip','127.0.0.1','--port','7235','--http-port','7236','--metrics-port','7237','--headless',
            '--ui-disable-news-fetch','--db-filename',str(ROOT/'temporal'/'temporal.sqlite')]
        commands['temporal-worker'] = child('temporal-worker')
    return commands


def launch_services(state,names):
    commands = commands_for(state)
    config = model_configuration(state['modelConfigReference']) if state.get('modelConfigReference') and MODEL_SERVICES.intersection(names) else None
    for name in names:
        if name not in commands:
            raise RuntimeError('Temporal services require a full start with --with-temporal')
        saved = state.get('processes',{}).get(name)
        if saved and same_process(saved):
            raise RuntimeError('Selected fixture service is already running; it was not replaced')
        with (ROOT/'logs'/(state['instanceId']+'-'+name+'.out.log')).open('ab') as stdout, (ROOT/'logs'/(state['instanceId']+'-'+name+'.err.log')).open('ab') as stderr:
            env = runtime_environment(state,name,config.environment() if config else None)
            process = subprocess.Popen(commands[name],cwd=SOURCE,env=env,stdin=subprocess.DEVNULL,stdout=stdout,stderr=stderr,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,start_new_session=os.name != 'nt')
        state['processes'][name] = {'pid':process.pid,'command':commands[name],'startedAt':time.time()}
        save(STATE,state)
        info = process_info(process.pid)
        if info:
            state['processes'][name]['creationDate'] = info['CreationDate']
        save(STATE,state)
        deadline = time.monotonic()+90
        while time.monotonic() < deadline and process.poll() is None and not health(name,state):
            time.sleep(.5)
        if process.poll() is not None or not health(name,state):
            raise RuntimeError(name+' failed readiness; inspect restricted fixture logs, do not infer acceptance')
    state['lifecycle'] = 'RUNNING'
    save(STATE,state)


def start(with_temporal=None,names=None,model_config=None,tenant_id=None):
    state = read()
    tenant_id = tenant_id or state.get('tenantId') or 'bank-fixture'
    if not re.fullmatch(r'bank-fixture(?:-r[1-9][0-9]*)?', tenant_id):
        raise RuntimeError('Only an isolated synthetic bank-fixture or bank-fixture-rN tenant is supported')
    if names and tenant_id != state.get('tenantId',tenant_id):
        raise RuntimeError('A tenant change requires stopping and starting the complete fixture')
    model_reference = state.get('modelConfigReference')
    if model_config is not None:
        config = model_configuration(model_config)
        model_reference = config.reference
        required = MODEL_SERVICES if state.get('withTemporal') else {'worker'}
        if names and not required.issubset(names):
            raise RuntimeError('MODEL_CONFIG_RESTART: explicitly changing model configuration requires restarting all configured model-consuming fixture services together')
    if names:
        if not state:
            raise RuntimeError('Initialize the complete fixture once before independently restarting services')
        if with_temporal and not state.get('withTemporal'):
            raise RuntimeError('Stop the complete fixture and start --with-temporal before enabling Temporal routing')
        restrict(ROOT)
        names = [name for name in START_ORDER if name in names]
        if model_reference:
            state['modelConfigReference'] = model_reference
            state['modelsConfigured'] = True
        for name in names:
            if name in ('core','semantic'):
                artifact,checksum = immutable_jar(name)
                state['inputs'][name] = {'path':str(artifact),'sha256':checksum}
        launch_services(state,names)
        if not state.get('identityReadiness',{}).get('checks') and health('core',state):
            parameters = json.loads(path_guard(ROOT/'rsa-private.json').read_text(encoding='utf-8'))
            kid = json.loads(path_guard(ROOT/'jwks.json').read_text(encoding='utf-8'))['keys'][0]['kid']
            state['identityReadiness'] = identity_readiness(state,parameters,kid)
            save(STATE,state)
        print('Selected fixture services started; persisted data, keys, queue and identity retained.')
        return
    for saved in state.get('processes',{}).values():
        if same_process(saved):
            raise RuntimeError('Fixture processes are still running; use status/stop first, state was retained')
    with_temporal = bool(state.get('withTemporal') if with_temporal is None else with_temporal)
    for port in list(PORTS.values())+(list(TEMPORAL_PORTS) if with_temporal else []):
        with socket.socket() as listener:
            try:
                listener.bind(('127.0.0.1',port))
            except OSError:
                raise RuntimeError('A fixture port is occupied; no existing service was adopted') from None
    ROOT.mkdir(parents=True,exist_ok=True)
    restrict(ROOT)
    for folder in ('semantic','worker','mock','logs'):
        path_guard(ROOT/folder).mkdir(exist_ok=True)
    core, core_digest = immutable_jar('core')
    semantic, semantic_digest = immutable_jar('semantic')
    python = RUNTIME/'venv'/('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    java = RUNTIME/'toolchain'/'jdk-21.0.9+10'/'bin'/('java.exe' if os.name == 'nt' else 'java')
    if not python.is_file() or not java.is_file():
        raise RuntimeError('Existing fixture Java 21 and Worker venv must be installed first; nothing was downloaded')
    parameters = json.loads((ROOT/'rsa-private.json').read_text(encoding='utf-8')) if (ROOT/'rsa-private.json').exists() else powershell({'operation':'generate'})
    modulus = base64.b64decode(parameters['Modulus'],validate=True)
    kid = 'fixture-'+hashlib.sha256(modulus).hexdigest()[:24]
    save(ROOT/'rsa-private.json',parameters)
    save(ROOT/'jwks.json',{'keys':[{'kty':'RSA','use':'sig','alg':'RS256','kid':kid,'n':b64(modulus),'e':b64(base64.b64decode(parameters['Exponent'],validate=True))}]})
    expires = int(time.time())+12*3600
    tokens = {name:issue(parameters,kid,name,tenant_id+'-other' if name=='otherTenant' else tenant_id,roles,expires) for name,(_,roles) in SUBJECTS.items()}
    state = {**{key:state.get(key) or value for key,value in {
        'serviceToken':secrets.token_urlsafe(32),'secretKey':base64.b64encode(secrets.token_bytes(32)).decode(),'strategySigningKey':base64.b64encode(secrets.token_bytes(32)).decode(),
        'databasePassword':secrets.token_urlsafe(32),'bankingMockToken':secrets.token_urlsafe(32)}.items()},
        'formatVersion':1,'root':str(ROOT),'classification':CLASSIFICATION,'instanceId':uuid.uuid4().hex,
        'tenantId':tenant_id,'environmentId':'bank-fixture-mock','dataMode':'mock','issuer':URLS['issuer'],
        'bootstrapAdminSubject':state.get('bootstrapAdminSubject') or 'fixture-bootstrap-'+uuid.uuid4().hex,
        'audience':'uap-core','urls':URLS,'tokens':tokens,'expiresAt':expires,'createdAt':datetime.now(timezone.utc).isoformat(),
        'lifecycle':'STARTING','processes':{},'modelsConfigured':bool(model_reference),
        'withTemporal':with_temporal,'temporal':{'address':TEMPORAL_ADDRESS,'namespace':'default','taskQueue':'bank-fixture',
            'database':str(ROOT/'temporal'/'temporal.sqlite'),'uiEnabled':False,'classification':'LOCAL_DEV_SERVER_NOT_PRODUCTION_TEMPORAL'},
        'identityReadiness':{'status':'NOT_RUN'},
        'qualification':{'keycloak':'NOT_RUN','postgresql':'NOT_RUN','dockerOfflineRestore':'NOT_RUN','modelEvaluation':'NOT_RUN'},
        'inputs':{'core':{'path':str(core),'sha256':core_digest},'semantic':{'path':str(semantic),'sha256':semantic_digest}},
        'policyNotes':['Synthetic JWTs authenticate identities; roles are explicitly registered through the platform user directory. Organization scopes must be configured by the acceptance suite.',
                       'Core uses production RSA JWT verification and an isolated H2 database; this does not qualify Keycloak/PostgreSQL.']}
    if model_reference:
        state['modelConfigReference'] = model_reference
    save(ROOT/'capabilities.json',{'capabilities':{}})
    save(STATE,state)
    try:
        names = [name for name in START_ORDER if with_temporal or name not in ('temporal','temporal-worker')]
        launch_services(state,names)
        state['identityReadiness'] = identity_readiness(state,parameters,kid)
        state['lifecycle'] = 'RUNNING'
        save(STATE,state)
        print('Synthetic banking fixture started on loopback. Keycloak/customer qualification: NOT_RUN. Restricted state: '+str(STATE))
    except Exception:
        state['lifecycle'] = 'FAILED_RETAINED_FOR_DIAGNOSIS'
        save(STATE,state)
        raise


def stop(names=None):
    state = read()
    if state:
        restrict(ROOT)
    for name in reversed(START_ORDER):
        if names and name not in names:
            continue
        saved = state.get('processes',{}).get(name)
        if not saved:
            continue
        if same_process(saved):
            pid = int(saved['pid'])
            if os.name == 'nt':
                result = subprocess.run(['taskkill','/PID',str(pid),'/T','/F'],capture_output=True)
                if result.returncode and process_info(pid):
                    raise RuntimeError('Fixture process stop failed; record retained')
            else:
                os.killpg(pid,signal.SIGTERM)
            deadline = time.monotonic()+10
            while process_info(pid) and time.monotonic() < deadline:
                time.sleep(.2)
            if process_info(pid):
                raise RuntimeError('Fixture shutdown unconfirmed; process/state retained')
        del state['processes'][name]
        save(STATE,state)
    if state:
        state['lifecycle'] = 'PARTIALLY_STOPPED_DATA_RETAINED' if state['processes'] else 'STOPPED_DATA_RETAINED'
        save(STATE,state)
    print('Recorded fixture services stopped; databases, keys, logs and immutable inputs retained.')


def status(names=None):
    state = read()
    services = {}
    for name in (names or [value for value in START_ORDER if state.get('withTemporal') or value not in ('temporal','temporal-worker')]):
        saved = state.get('processes',{}).get(name)
        try:
            owned = bool(saved and same_process(saved))
            services[name] = 'READY' if owned and health(name,state) else 'RECORDED_NOT_READY' if owned else 'STOPPED'
        except RuntimeError:
            services[name] = 'IDENTITY_MISMATCH_NOT_ADOPTED'
    print(json.dumps({'classification':CLASSIFICATION,'lifecycle':state.get('lifecycle','NOT_STARTED'),
        'services':services,'urls':URLS,'tokensExpired':bool(state and time.time() >= state['expiresAt']),
        'withTemporal':state.get('withTemporal',False),'temporal':state.get('temporal',{}),
        'keycloakQualification':'NOT_RUN','modelQualification':'NOT_RUN','modelConfiguration':model_diagnostic(state)},ensure_ascii=False))


def serve(service, instance):
    state = read()
    if not instance or instance != state.get('instanceId'):
        raise RuntimeError('Child process does not match the isolated fixture instance')
    configure_child_model(service,state)
    if service == 'issuer':
        jwks = json.loads((ROOT/'jwks.json').read_text(encoding='utf-8'))
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):
                pass
            def do_GET(self):
                if self.headers.get('Host') != '127.0.0.1:'+str(PORTS['issuer']):
                    self.send_error(403)
                    return
                documents = {'/health':{'status':'UP','instanceId':instance,'classification':CLASSIFICATION},
                    '/jwks':jwks,'/.well-known/openid-configuration':{'issuer':URLS['issuer'],'jwks_uri':URLS['issuer']+'/jwks',
                        'id_token_signing_alg_values_supported':['RS256'],'grant_types_supported':[]}}
                if self.path not in documents:
                    self.send_error(404)
                    return
                body = json.dumps(documents[self.path]).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type','application/json')
                self.send_header('Cache-Control','no-store')
                self.send_header('Content-Length',str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        ThreadingHTTPServer(('127.0.0.1',PORTS['issuer']),Handler).serve_forever()
    elif service == 'temporal-worker':
        import asyncio
        sys.path.insert(0,str(SOURCE/'worker'))
        from uap_worker.temporal import run_worker
        asyncio.run(run_worker())
    else:
        # Child credentials come exclusively from the protected parent environment.
        import uvicorn
        sys.path.insert(0,str(SOURCE/'worker'))
        sys.path.insert(0,str(SOURCE))
        uvicorn.run('uap_worker.app:app' if service == 'worker' else 'banking.mock.app:app',
                    host='127.0.0.1',port=PORTS[service],access_log=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=('start','status','stop','serve'))
    parser.add_argument('services',nargs='*',help='Independently stop/start recorded services for recovery exercises')
    parser.add_argument('--with-temporal',action='store_true',default=None,help='Enable the existing pinned Temporal dev server and dedicated bank-fixture task Worker')
    parser.add_argument('--model-config',help='Explicit absolute local private JSON/.env model file; only Worker services receive its whitelisted values')
    parser.add_argument('--tenant-id',help='Explicit isolated bank-fixture-rN tenant; requires a complete start')
    parser.add_argument('--service',choices=('issuer','worker','mock','temporal-worker'),help=argparse.SUPPRESS)
    parser.add_argument('--instance',help=argparse.SUPPRESS)
    args = parser.parse_args()
    if set(args.services)-set(ALL_SERVICES):
        parser.error('Unknown fixture service')
    if args.model_config is not None and args.action != 'start':
        parser.error('--model-config is only valid with start')
    if args.tenant_id is not None and args.action != 'start':
        parser.error('--tenant-id is only valid with start')
    try:
        if args.action == 'serve':
            if not args.service:
                parser.error('A child fixture service is required')
            serve(args.service,args.instance)
        else:
            if args.action == 'start':
                start(args.with_temporal,args.services,args.model_config,args.tenant_id)
            elif args.action == 'stop':
                stop(args.services)
            else:
                status(args.services)
    except (RuntimeError,OSError,ValueError,KeyError,subprocess.SubprocessError) as error:
        print((str(error)+' ' if isinstance(error,RuntimeError) else '')+'Fixture operation failed. State/data retained; inspect restricted fixture logs. No secret or token was printed.',file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
