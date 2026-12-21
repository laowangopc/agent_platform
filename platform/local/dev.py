"""Local developer launcher. Credentials stay in runtime state, never source control."""
from __future__ import annotations
import argparse, base64, hashlib, json, os, re, secrets, shutil, signal, subprocess, sys, time, urllib.request
from pathlib import Path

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
STATE = RUNTIME / 'data' / 'local-launch.json'
LOGS = RUNTIME / 'evidence' / 'local-logs'
SERVICES = {'semantic': ('http://127.0.0.1:8091/health', SOURCE/'semantic'),
            'worker': ('http://127.0.0.1:8092/health', SOURCE/'worker'),
            'core': ('http://127.0.0.1:8088/api/health', SOURCE/'core'),
            'studio': ('http://127.0.0.1:5173', SOURCE/'studio')}

def read():
    return json.loads(STATE.read_text(encoding='utf-8')) if STATE.exists() else {}

def write(data):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(data, indent=2), encoding='utf-8')

def probe(url):
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=3) as r:
            return r.status == 200
    except Exception:
        return False

def immutable_jar(source):
    source=source.resolve(strict=True)
    expected=(SOURCE/source.relative_to(SOURCE)).resolve(strict=True)
    if source!=expected or not source.is_relative_to(SOURCE.resolve()):
        raise RuntimeError('Build artifact resolves outside the source directory')
    with source.open('rb') as stream:
        checksum=hashlib.file_digest(stream,'sha256').hexdigest()
    root=(RUNTIME/'data'/'builds').resolve()
    destination=root/checksum/source.name
    if not destination.resolve().is_relative_to(root):
        raise RuntimeError('Immutable build path escapes the runtime')
    destination.parent.mkdir(parents=True,exist_ok=True)
    if not destination.exists():
        temporary=destination.with_suffix('.partial')
        shutil.copyfile(source,temporary)
        with temporary.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=checksum:
                raise RuntimeError('Build copy digest mismatch')
        temporary.replace(destination)
    else:
        with destination.open('rb') as stream:
            if hashlib.file_digest(stream,'sha256').hexdigest()!=checksum:
                raise RuntimeError('Existing immutable build digest mismatch')
    return destination,checksum

def process_info(pid):
    if os.name=='nt':
        query='Get-CimInstance Win32_Process -Filter "ProcessId='+str(int(pid))+'" | Select-Object ProcessId,CommandLine,CreationDate | ConvertTo-Json -Compress'
        result=subprocess.run(['powershell','-NoProfile','-Command',query],capture_output=True,text=True)
        if result.returncode!=0:
            raise RuntimeError('Unable to query process identity; retain launch records')
        return json.loads(result.stdout) if result.stdout.strip() else None
    proc=Path('/proc')/str(pid)
    try:
        return {'CommandLine':proc.joinpath('cmdline').read_bytes().replace(bytes([0]),b' ').decode(),'CreationDate':proc.joinpath('stat').read_text().split()[21]}
    except FileNotFoundError:return None
    except (OSError,IndexError) as exc:raise RuntimeError('Unable to query process identity; retain launch records') from exc

def java_heap(variable, default):
    value=os.getenv(variable,default)
    if not re.fullmatch(r'[1-9][0-9]*[mMgG]',value):
        raise ValueError(variable+' must be a positive Java heap size, for example 2048m')
    return '-Xmx'+value

def start(names):
    state=read()
    state.setdefault('devToken',secrets.token_urlsafe(32))
    state.setdefault('serviceToken',secrets.token_urlsafe(32))
    state.setdefault('secretKey',base64.b64encode(secrets.token_bytes(32)).decode())
    state.setdefault('strategySigningKey',base64.b64encode(secrets.token_bytes(32)).decode())
    state.setdefault('processes',{})
    state['source']=str(SOURCE)
    state['classification']='LOCAL_DEVELOPER_VALIDATION'
    env=dict(os.environ)
    env.setdefault('LANGSMITH_TRACING', 'false')
    env.setdefault('LANGCHAIN_TRACING_V2', 'false')
    for k in ('HTTP_PROXY','HTTPS_PROXY','ALL_PROXY'):env.pop(k,None)
    env.update(UAP_DEV_TOKEN=state['devToken'],UAP_SERVICE_TOKEN=state['serviceToken'],UAP_SECRET_KEY=state['secretKey'],UAP_STRATEGY_SIGNING_KEY=state['strategySigningKey'],UAP_STRATEGY_VERIFY_KEY=strategy_verify_key(state['strategySigningKey']),UAP_STRATEGY_RETIRED_VERIFY_KEYS='',
               UAP_CORE_BASE_URL='http://127.0.0.1:8088',UAP_SEMANTIC_BASE_URL='http://127.0.0.1:8091',UAP_LOCAL_MODE='false',
               UAP_LOCAL_OIDC_ENABLED=os.getenv('UAP_LOCAL_OIDC_ENABLED','true'),
               UAP_LOCAL_OIDC_ISSUER=os.getenv('UAP_LOCAL_OIDC_ISSUER','http://localhost:8180/realms/uap'),
               UAP_WORKER_DATA=str(RUNTIME/'data'/'worker'),UAP_SEMANTIC_DATA=str(RUNTIME/'data'/'semantic'),
               UAP_DATABASE_URL='jdbc:h2:file:'+str(RUNTIME/'data'/'core').replace('\\','/')+';DB_CLOSE_ON_EXIT=FALSE',
               UAP_OUTBOX_INITIAL_DELAY_MS='60000',UAP_OUTBOX_DELAY_MS='60000',UAP_CORE_HOST='127.0.0.1',
               # The local developer stack includes the administrator-owned
               # banking Mock on loopback.  Keep the private-address exception
               # explicit and scoped to this launcher; production/Compose
               # defaults remain fail-closed until an administrator configures
               # approved egress.
               UAP_CONNECTION_ALLOWED_HOSTS=os.getenv('UAP_CONNECTION_ALLOWED_HOSTS','127.0.0.1'),
               UAP_MCP_ALLOW_PRIVATE=os.getenv('UAP_MCP_ALLOW_PRIVATE','true'))
    registry=RUNTIME/'data'/'capabilities.json'
    if registry.exists():env['UAP_CAPABILITY_REGISTRY_FILE']=str(registry)
    suffix='.exe' if os.name=='nt' else ''
    bundled_java=RUNTIME/'toolchain'/'jdk-21.0.9+10'/'bin'/('java'+suffix)
    java=os.getenv('UAP_JAVA') or (str(Path(os.environ['JAVA_HOME'])/'bin'/('java'+suffix)) if os.getenv('JAVA_HOME') else str(bundled_java) if bundled_java.is_file() else shutil.which('java'))
    bundled_python=RUNTIME/'venv'/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    python=os.getenv('UAP_PYTHON') or (str(bundled_python) if bundled_python.is_file() else sys.executable)
    node=os.getenv('UAP_NODE') or shutil.which('node')
    if any(name in names for name in ('core','semantic')) and not java:
        raise SystemExit('Java 21 is required; set JAVA_HOME or UAP_JAVA')
    if 'studio' in names and not node:
        raise SystemExit('Node.js is required; set UAP_NODE or add node to PATH')
    env['SPRING_PROFILES_ACTIVE']='local'
    env['UAP_RELEASE_MODE']='local'
    commands={'semantic':[str(java),java_heap('UAP_SEMANTIC_HEAP','384m'),'-jar',str(SOURCE/'semantic'/'target'/'semantic-service-1.0.0.jar')],
              'core':[str(java),java_heap('UAP_CORE_HEAP','2048m'),'-jar',str(SOURCE/'core'/'target'/'core-1.0.0.jar')],
              'worker':[str(python),'-m','uvicorn','uap_worker.app:app','--host','127.0.0.1','--port','8092'],
              'studio':[str(node),str(SOURCE/'studio'/'node_modules'/'vite'/'bin'/'vite.js'),'--host','127.0.0.1']}
    LOGS.mkdir(parents=True,exist_ok=True)
    write(state)
    for name in names:
        url,cwd=SERVICES[name]
        if probe(url):
            raise SystemExit(name+': port already responds; stop and verify the recorded service before starting a new build')
        build_digest=None
        if name in ('core','semantic'):
            artifact,build_digest=immutable_jar(Path(commands[name][-1]))
            commands[name][-1]=str(artifact)
        stdout=(LOGS/(name+'.out.log')).open('ab')
        stderr=(LOGS/(name+'.err.log')).open('ab')
        process=subprocess.Popen(commands[name],cwd=cwd,env=env,stdin=subprocess.DEVNULL,
            stdout=stdout,stderr=stderr,creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0,
            start_new_session=os.name!='nt')
        state['processes'][name]={'pid':process.pid,'command':commands[name],'cwd':str(cwd),'startedAt':time.time()}
        info=process_info(process.pid)
        if info:state['processes'][name]['creationDate']=info.get('CreationDate')
        if build_digest:state['processes'][name]['buildDigest']=build_digest
        write(state)
        stdout.close();stderr.close()
        for _ in range(40):
            if probe(url):break
            if process.poll() is not None:break
            time.sleep(.5)
        if not probe(url):
            raise SystemExit(name+' failed readiness; inspect '+str(LOGS))
        print(name+': READY '+url)
    print('Credential file (restricted local runtime; do not share): '+str(STATE))

def stop_supervisor():
    """Honor an intentional service stop instead of immediately resurrecting it."""
    control=RUNTIME/'runtime'/'service-supervisor'
    owner_file=control/'owner.json'
    if not owner_file.exists():return
    owner=json.loads(owner_file.read_text(encoding='utf-8'))
    info=process_info(owner['pid'])
    if not info:return
    command=str(info.get('CommandLine','')).replace(chr(92),'/').lower()
    expected=str(SOURCE/'local'/'runtime_supervisor.py').replace(chr(92),'/').lower()
    if expected not in command or owner.get('creationDate')!=info.get('CreationDate'):
        raise RuntimeError('Supervisor process identity changed; no service stopped')
    (control/'stop.request').write_text('Intentional local service stop; stop monitoring first.\n',encoding='utf-8')
    deadline=time.monotonic()+45
    while process_info(owner['pid']) and time.monotonic()<deadline:time.sleep(.25)
    if process_info(owner['pid']):
        raise RuntimeError('Supervisor stop is not confirmed; services retained to prevent restart races')


def stop(names):
    stop_supervisor()
    state=read()
    for name in names:
        saved=state.get('processes',{}).get(name)
        if not saved:continue
        pid=int(saved['pid'])
        info=process_info(pid)
        if info:
            command=str(info.get('CommandLine','')).replace(chr(92),'/').lower()
            expected=[str(v).replace(chr(92),'/').lower() for v in saved.get('command',[]) if len(str(v))>3]
            runtime=str(RUNTIME.resolve()).replace(chr(92),'/').lower()
            same_creation=not saved.get('creationDate') or saved['creationDate']==info.get('CreationDate')
            if runtime not in command or not all(v in command for v in expected) or not same_creation:
                print(name+': process identity differs; retained record, no termination')
                continue
            if os.name=='nt':subprocess.run(['taskkill','/PID',str(pid),'/T','/F'],capture_output=True,check=False)
            else:os.killpg(pid,signal.SIGTERM)
            deadline=time.monotonic()+10
            while process_info(pid) and time.monotonic()<deadline:time.sleep(.25)
            if process_info(pid):
                print(name+': shutdown not confirmed; retained record')
                continue
        state['processes'].pop(name,None)
        print(name+': stopped or recorded process no longer exists')
    write(state)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['start','stop','status'])
    parser.add_argument('services',nargs='*',choices=list(SERVICES))
    args=parser.parse_args()
    names=args.services or list(SERVICES)
    if args.action=='start':start(names)
    elif args.action=='stop':stop(list(reversed(names)))
    else:
        for n in names:print(n+': '+('READY' if probe(SERVICES[n][0]) else 'UNAVAILABLE'))
