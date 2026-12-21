"""Single loopback controller. G: is source authority; D: holds builds/deps/data.

Build never activates services. Start requires the completed, tested source gate.
Identity and Temporal servers are external, preserved prerequisites.
"""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
from contextlib import contextmanager
from datetime import datetime, timezone
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from urllib.request import build_opener, ProxyHandler
import webbrowser

from freeze_unified_source import source_state, ROOT as SOURCE


def strategy_verify_key(seed):
    """Ed25519 public key (Base64) of the strategy signing seed, for the Worker's UAP_STRATEGY_VERIFY_KEY; empty without a seed."""
    if not seed:
        return ''
    import importlib.util
    spec = importlib.util.spec_from_file_location('ed25519_stdlib', SOURCE / 'scripts' / 'ed25519_stdlib.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return base64.b64encode(module.public_key(base64.b64decode(seed, validate=True))).decode('ascii')


PROJECT = SOURCE.parent
RUNTIME = Path(r'D:\CodexRuntime\PRJ-202611-001\platform')
DATA = RUNTIME / 'data/verification/generic-integration-01'
PRIVATE = RUNTIME / 'runtime/private/generic-integration-01'
LEGACY = RUNTIME.parent / 'integration-mvp-20261102'
CONTROL = RUNTIME / 'runtime/unified-stack'
STATE = CONTROL / 'processes.json'
CURRENT = CONTROL / 'current.json'
BUILDS = RUNTIME / 'build/unified'
RELEASES = RUNTIME / 'releases/unified'
DEPENDENCIES = RUNTIME / 'dependencies/studio'
DEFAULT_GATE = PROJECT / 'development/unification-20261103/UNIFIED_GATE.json'
JAVA_HOME = RUNTIME / 'toolchain/jdk-21.0.9+10'
PYTHON = RUNTIME / 'venv/Scripts/python.exe'
NODE = RUNTIME / 'toolchain/node/node.exe'
MAVEN = RUNTIME / 'toolchain/apache-maven-3.9.9/bin/mvn.cmd'
ISSUER = 'http://localhost:8180/realms/uap'
CLIENT = 'uap-studio-generic'
QUEUE = 'uap-generic-prj-202611-001'
PRIMARY_TENANT = 'local'  # Existing OIDC receipt and authorized Core /api/me, not a guessed username.
SERVICES = ['semantic', 'worker', 'core', 'studio', 'temporal-worker']
PORTS = {'semantic': 18091, 'worker': 18092, 'core': 18088, 'studio': 15173}
URLS = {'semantic': 'http://127.0.0.1:18091/health', 'worker': 'http://127.0.0.1:18092/health',
        'core': 'http://127.0.0.1:18088/api/health', 'studio': 'http://127.0.0.1:15173/'}
OPENER = build_opener(ProxyHandler({}))


def utc():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def load(path, default=None):
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else default


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.partial')
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def protect_directory(path):
    path.mkdir(parents=True, exist_ok=True)
    user = subprocess.check_output(['whoami'], text=True).strip()
    subprocess.run(['icacls', str(path), '/inheritance:r', '/grant:r',
                    user + ':(OI)(CI)F', 'SYSTEM:(OI)(CI)F'], capture_output=True, check=True)


@contextmanager
def controller_lock():
    protect_directory(CONTROL)
    path = CONTROL / 'controller.lock'
    try:
        stream = path.open('x', encoding='utf-8')
    except FileExistsError:
        raise RuntimeError('Another controller operation is active; inspect the recorded lock before retrying') from None
    try:
        stream.write(json.dumps({'pid': os.getpid(), 'startedAt': utc()})); stream.close()
        yield
    finally:
        path.unlink(missing_ok=True)


def healthy(url):
    try:
        with OPENER.open(url, timeout=3) as response:
            return response.status == 200
    except Exception:
        return False


def listening(port):
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=1):
            return True
    except OSError:
        return False


def process_info(pid):
    code = "Get-CimInstance Win32_Process -Filter 'ProcessId=" + str(int(pid)) + "' | Select-Object ProcessId,CreationDate,CommandLine | ConvertTo-Json -Compress"
    value = subprocess.run(['powershell.exe', '-NoProfile', '-Command', code], capture_output=True, text=True)
    return json.loads(value.stdout) if value.returncode == 0 and value.stdout.strip() else None


def owned(record):
    info = process_info(record['pid'])
    if not info:
        return False
    command = str(info.get('CommandLine', '')).replace('\\', '/').lower()
    expected = subprocess.list2cmdline(record['command']).replace('\\', '/').lower()
    if record.get('creationDate') != info.get('CreationDate') or command != expected:
        raise RuntimeError('Recorded process identity changed; refusing to control PID ' + str(record['pid']))
    return True


def gate(path, current, *, tested):
    path = Path(path).resolve(strict=True)
    if not path.is_relative_to((PROJECT / 'development').resolve()):
        raise ValueError('Release gate must be under this project development directory')
    value = load(path)
    if value.get('sourceComplete') is not True or value.get('sourceSha256') != current['sourceSha256']:
        raise RuntimeError('Canonical source differs from its completed source gate')
    if tested and value.get('testsPassed') is not True:
        raise RuntimeError('Unified source tests have not passed; build is allowed, activation is blocked')
    return value


def build_env():
    inherited_options = {'http_proxy', 'https_proxy', 'all_proxy', 'maven_opts', 'maven_args',
                         'maven_config', 'java_tool_options', 'jdk_java_options', '_java_options'}
    env = {k: v for k, v in os.environ.items() if not k.startswith('UAP_') and k.lower() not in inherited_options}
    env.update(JAVA_HOME=str(JAVA_HOME), PATH=str(JAVA_HOME / 'bin') + os.pathsep + str(NODE.parent) + os.pathsep + env.get('PATH', ''),
               PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1', PYTHONIOENCODING='utf-8')
    return env


def studio_dependencies(log):
    lock = SOURCE / 'studio/package-lock.json'
    checksum = sha(lock)
    target = DEPENDENCIES / checksum
    complete = target / 'DEPENDENCIES.json'
    if complete.exists():
        if load(complete).get('packageLockSha256') != checksum or not (target / 'node_modules/vite/bin/vite.js').is_file():
            raise RuntimeError('Dependency cache is incomplete or changed')
        return target / 'node_modules'
    # Initial cache transfer only. No network/package installation is hidden in start.
    old = RUNTIME / 'src/studio'
    if not (old / 'package-lock.json').is_file() or sha(old / 'package-lock.json') != checksum:
        raise RuntimeError('No matching local Studio dependencies; provision the fixed D: dependency cache explicitly')
    if not (old / 'node_modules/vite/bin/vite.js').is_file():
        raise RuntimeError('Local Studio dependency source is missing')
    target.mkdir(parents=True, exist_ok=True)
    command = ['robocopy', str(old / 'node_modules'), str(target / 'node_modules'), '/E', '/XJ', '/R:1', '/W:1', '/NFL', '/NDL', '/NJH', '/NJS', '/NP']
    result = subprocess.run(command, stdout=log, stderr=log)
    if result.returncode > 7:
        raise RuntimeError('Studio dependency preservation failed; old dependency source was not changed')
    save(complete, {'packageLockSha256': checksum, 'createdAt': utc(), 'source': str(old / 'node_modules')})
    return target / 'node_modules'


def checked_run(command, cwd, env, log):
    result = subprocess.run(command, cwd=cwd, env=env, stdout=log, stderr=log)
    if result.returncode:
        raise RuntimeError('Build failed; inspect the retained D: build log')


def build(gate_path):
    current = source_state()
    gate(gate_path, current, tested=False)
    release = RELEASES / current['sourceSha256']
    manifest = release / 'release.json'
    if manifest.exists():
        verify_release(load(manifest), current)
        print(json.dumps({'status': 'BUILT', 'release': str(release), 'sourceSha256': current['sourceSha256']}))
        return
    if release.exists():
        raise RuntimeError('Incomplete immutable release exists; retain it as failure evidence and select an explicit recovery action')
    # Short staging basename keeps bank package paths below Win32/JVM limits.
    work = BUILDS / (current['sourceSha256'][:16] + '-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))
    work.mkdir(parents=True)
    tree = work / 'source'
    for entry in current['files']:
        source, target = SOURCE / entry['path'], tree / entry['path']
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        if sha(target) != entry['sha256']:
            raise RuntimeError('Source changed while build inputs were copied')
    env = build_env()
    temporary = work / 'tmp'
    temporary.mkdir()
    env.update(TEMP=str(temporary), TMP=str(temporary))
    with (work / 'build.log').open('ab') as log:
        dependencies = studio_dependencies(log)
        # Junction points only into the fixed dependencies area, never into retired D: source.
        junction = tree / 'studio/node_modules'
        checked_run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(junction), str(dependencies)], work, env, log)
        for component in ['semantic', 'core']:
            cache = RUNTIME / ('cache/maven-core' if component == 'core' else 'cache/maven')
            checked_run([str(MAVEN), '-B', '-ntp', '-Dmaven.repo.local=' + str(cache),
                         '--offline', '-DskipTests', 'package'], tree / component, env, log)
        checked_run([str(NODE), str(dependencies / 'typescript/bin/tsc'), '-b'], tree / 'studio', env, log)
        checked_run([str(NODE), str(dependencies / 'vite/bin/vite.js'), 'build'], tree / 'studio', env, log)
    # Source gate is checked again after build; a concurrent edit cannot be promoted.
    if source_state()['sourceSha256'] != current['sourceSha256']:
        raise RuntimeError('Canonical source changed during build; unpromoted build evidence retained')
    artifacts = {}
    for name, relative in {'core': 'core/target/core-1.0.0.jar', 'semantic': 'semantic/target/semantic-service-1.0.0.jar'}.items():
        path = tree / relative
        artifacts[name] = {'path': relative, 'sha256': sha(path)}
    ui_files = []
    for path in sorted((tree / 'studio/dist').rglob('*')):
        if path.is_file():
            ui_files.append({'path': path.relative_to(tree).as_posix(), 'sha256': sha(path)})
    if not ui_files:
        raise RuntimeError('Studio build produced no files')
    value = {**current, 'artifacts': artifacts, 'studioFiles': ui_files, 'builtAt': utc(),
             'releaseRoot': str(release), 'dependencyRoot': str(dependencies), 'gate': str(Path(gate_path).resolve()),
             'sourceAuthority': str(SOURCE), 'testsExecutedByBuild': False, 'activated': False}
    # Promote by copying only the declared immutable inputs and required build products.
    # Never move/delete a tree containing a dependency junction recursively.
    release.mkdir(parents=True)
    for entry in current['files'] + ui_files:
        source, target = tree / entry['path'], release / 'source' / entry['path']
        target.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(source, target)
    for entry in artifacts.values():
        target = release / 'source' / entry['path']; target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(tree / entry['path'], target)
    save(manifest, value)
    verify_release(value, current)
    print(json.dumps({'status': 'BUILT_NOT_ACTIVATED', 'release': str(release), 'sourceSha256': current['sourceSha256']}))


def verify_release(value, current):
    release = Path(value['releaseRoot']).resolve(strict=True)
    if release != (RELEASES / current['sourceSha256']).resolve() or value['sourceSha256'] != current['sourceSha256']:
        raise RuntimeError('Release/source mismatch')
    for entry in value['files'] + value['studioFiles'] + list(value['artifacts'].values()):
        path = release / 'source' / entry['path']
        if not path.resolve(strict=True).is_relative_to(release) or sha(path) != entry['sha256']:
            raise RuntimeError('Immutable release content changed')
    dependency = Path(value['dependencyRoot']).resolve(strict=True)
    if not dependency.is_relative_to(DEPENDENCIES.resolve()) or not (dependency / 'vite/bin/vite.js').is_file():
        raise RuntimeError('Release dependencies escaped the fixed D: cache')
    return release / 'source'


def runtime_environment(tree, source_digest):
    # Keys are preserved in their old protected directory and passed only in env.
    path = PRIVATE / 'config.json'
    if not path.is_file():
        raise RuntimeError('Existing protected identity/encryption configuration is missing; no replacement keys generated')
    config = load(path)
    if not all(isinstance(config.get(k), str) and config[k] for k in ['devToken', 'serviceToken', 'secretKey']):
        raise RuntimeError('Existing protected configuration is incomplete')
    if not (DATA / 'core.mv.db').is_file() or not (LEGACY / 'state.sqlite3').is_file() or not (LEGACY / 'private/credential-key.bin').is_file():
        raise RuntimeError('Preserved database/key roots are incomplete; no empty replacement created')
    env = build_env()
    env.update(UAP_DEV_TOKEN=config['devToken'], UAP_SERVICE_TOKEN=config['serviceToken'], UAP_SECRET_KEY=config['secretKey'], UAP_STRATEGY_SIGNING_KEY=config.get('strategySigningKey', ''), UAP_STRATEGY_VERIFY_KEY=strategy_verify_key(config.get('strategySigningKey', '')), UAP_STRATEGY_RETIRED_VERIFY_KEYS='',
               SPRING_PROFILES_ACTIVE='local', UAP_RELEASE_MODE='local', UAP_LOCAL_MODE='false',
               UAP_LOCAL_OIDC_ENABLED='true', UAP_LOCAL_OIDC_ISSUER=ISSUER, UAP_JWT_AUDIENCE='uap-core',
               UAP_CORE_HOST='127.0.0.1', UAP_CORE_PORT='18088', UAP_SEMANTIC_PORT='18091',
               UAP_CORE_BASE_URL='http://127.0.0.1:18088', UAP_SEMANTIC_BASE_URL='http://127.0.0.1:18091',
               UAP_SEMANTIC_URL='http://127.0.0.1:18091', UAP_WORKER_URL='http://127.0.0.1:18092',
               UAP_WORKER_DATA=str(DATA / 'worker'), UAP_SEMANTIC_DATA=str(DATA / 'semantic'),
               UAP_DATABASE_URL='jdbc:h2:file:' + str(DATA / 'core').replace('\\', '/') + ';DB_CLOSE_ON_EXIT=FALSE',
               UAP_ALLOWED_ORIGINS='http://127.0.0.1:15173,http://localhost:15173',
               UAP_ASYNC_ENABLED='true', UAP_MAX_ACTIVE_TASKS='2', UAP_OUTBOX_INITIAL_DELAY_MS='60000', UAP_OUTBOX_DELAY_MS='60000',
               UAP_CONNECTION_ALLOWED_HOSTS='127.0.0.1', UAP_MCP_ALLOWED_HOSTS='127.0.0.1',
               UAP_CONNECTION_FILE_ROOTS=str(DATA / 'synthetic-sources'), UAP_MCP_ALLOW_PRIVATE='true',
               UAP_TEMPORAL_ADDRESS='127.0.0.1:7233', UAP_TEMPORAL_NAMESPACE='default', UAP_TEMPORAL_TASK_QUEUE=QUEUE,
               UAP_PDF_BROWSER_CHANNEL='chrome', PYTHONPATH=os.pathsep.join([str(tree / 'worker'), str(tree)]),
               LANGSMITH_TRACING='false', LANGCHAIN_TRACING_V2='false', PYTHONUNBUFFERED='1',
               UAP_WORKBENCH_ENABLED='true', UAP_WORKBENCH_LEGACY_TENANT=PRIMARY_TENANT,
               UAP_WORKBENCH_LEGACY_ROOT=str(LEGACY), UAP_WORKBENCH_DATA_ROOT=str(RUNTIME / 'data/workbench'),
               UAP_WORKBENCH_PUBLIC_ORIGIN='http://127.0.0.1:15173', TEMP=str(DATA / 'tmp'), TMP=str(DATA / 'tmp'))
    env.update(UAP_RELEASE_SOURCE_SHA256=source_digest, UAP_CANONICAL_SOURCE_ROOT=str(SOURCE))
    if config.get('bootstrapAdminSubject'):
        env.update(UAP_BOOTSTRAP_ADMIN_ISSUER=ISSUER, UAP_BOOTSTRAP_ADMIN_SUBJECT=config['bootstrapAdminSubject'])
    for directory in ['worker', 'semantic', 'synthetic-sources', 'tmp', 'logs']:
        (DATA / directory).mkdir(parents=True, exist_ok=True)
    return env


def frontend_config(tree):
    public = {'authMode': 'oidc', 'issuer': ISSUER, 'clientId': CLIENT, 'redirectUri': 'http://127.0.0.1:15173/'}
    path = CONTROL / 'vite.unified.config.mjs'
    value = "export default {root:" + json.dumps(str(tree / 'studio')) + ",build:{outDir:" + json.dumps(str(tree / 'studio/dist')) + "},preview:{host:'127.0.0.1',port:15173,strictPort:true,proxy:{'/api':{target:'http://127.0.0.1:18088',changeOrigin:false},'/open':{target:'http://127.0.0.1:18088',changeOrigin:false},'/a2a':{target:'http://127.0.0.1:18088',changeOrigin:false},'/t':{target:'http://127.0.0.1:18088',changeOrigin:false}}},plugins:[{name:'unified-local-auth',configurePreviewServer(server){server.middlewares.use((req,res,next)=>{if(req.url?.split('?')[0]==='/config.json'){res.setHeader('Content-Type','application/json');res.setHeader('Cache-Control','no-store');res.end(" + json.dumps(json.dumps(public, separators=(',', ':'))) + ");return;}next();});}}]};\n"
    path.write_text(value, encoding='utf-8')
    return path


def start(gate_path, open_browser=False):
    current = source_state(); gate(gate_path, current, tested=True)
    value = load(RELEASES / current['sourceSha256'] / 'release.json')
    if not value:
        raise RuntimeError('Build this source before starting it')
    tree = verify_release(value, current)
    if listening(18196):
        raise RuntimeError('Standalone 18196 is still running; stop its verified owner before opening the shared legacy Store in Worker')
    if not healthy(ISSUER + '/.well-known/openid-configuration') or not listening(7233):
        raise RuntimeError('Preserved local identity/Temporal prerequisite unavailable; no dependency reset attempted')
    env = runtime_environment(tree, current['sourceSha256'])
    state = load(STATE, {'processes': {}})
    if state.get('sourceSha256') not in {None, current['sourceSha256']} and state['processes']:
        raise RuntimeError('Another unified release is recorded; stop it before switching release')
    # Validate all endpoints before changing any process.
    for name, port in PORTS.items():
        record = state['processes'].get(name)
        if record and owned(record):
            if not healthy(URLS[name]):
                raise RuntimeError('Owned ' + name + ' is unhealthy; inspect retained logs')
        elif listening(port):
            raise RuntimeError('Port ' + str(port) + ' belongs to another controller; no process was stopped or adopted')
    commands = {
        'semantic': [str(JAVA_HOME / 'bin/java.exe'), '-Xmx384m', '-jar', str(tree / value['artifacts']['semantic']['path'])],
        'worker': [str(PYTHON), '-m', 'uvicorn', 'uap_worker.app:app', '--host', '127.0.0.1', '--port', '18092'],
        'core': [str(JAVA_HOME / 'bin/java.exe'), '-Xmx768m', '-jar', str(tree / value['artifacts']['core']['path'])],
        'studio': [str(NODE), str(Path(value['dependencyRoot']) / 'vite/bin/vite.js'), 'preview', '--config', str(frontend_config(tree))],
        'temporal-worker': [str(PYTHON), '-m', 'uap_worker.temporal'],
    }
    state.update(sourceSha256=current['sourceSha256'], sourceAuthority=str(SOURCE), releaseRoot=value['releaseRoot'],
                 primaryTenant=PRIMARY_TENANT, legacyRoot=str(LEGACY), dataRoot=str(DATA), updatedAt=utc())
    for name in SERVICES:
        if state['processes'].get(name) and owned(state['processes'][name]):
            continue
        with (DATA / 'logs' / ('unified-' + name + '.out.log')).open('ab') as out, (DATA / 'logs' / ('unified-' + name + '.err.log')).open('ab') as err:
            process = subprocess.Popen(commands[name], cwd=tree / ('studio' if name == 'studio' else 'worker') if name in {'studio', 'worker', 'temporal-worker'} else DATA,
                                       env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        info = process_info(process.pid)
        if not info:
            raise RuntimeError(name + ' exited before ownership was recorded; retained logs contain details')
        state['processes'][name] = {'pid': process.pid, 'creationDate': info['CreationDate'], 'command': commands[name], 'startedAt': utc()}
        save(STATE, state)
        deadline, began = time.monotonic() + 150, time.monotonic()
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise RuntimeError(name + ' exited; inspect retained logs (earlier owned services remain recorded)')
            if name in URLS and healthy(URLS[name]):
                break
            if name == 'temporal-worker' and time.monotonic() - began >= 10:
                break
            time.sleep(.5)
        else:
            raise RuntimeError(name + ' readiness timed out; use status/stop, no duplicate process started')
        print(name + ': ' + ('PROCESS_RUNNING' if name == 'temporal-worker' else 'READY'), flush=True)
    save(CURRENT, {'sourceSha256': current['sourceSha256'], 'releaseRoot': value['releaseRoot'], 'activatedAt': utc(), 'gate': str(Path(gate_path).resolve())})
    if open_browser:
        webbrowser.open('http://127.0.0.1:15173/')
    print('统一平台已就绪：http://127.0.0.1:15173/；配置、密钥和历史数据沿用原位置。')


def stop():
    state = load(STATE, {'processes': {}})
    for name in reversed(SERVICES):
        record = state['processes'].get(name)
        if not record:
            continue
        if owned(record):
            subprocess.run(['taskkill', '/PID', str(record['pid']), '/T', '/F'], capture_output=True, check=True)
            deadline = time.monotonic() + 20
            while process_info(record['pid']) and time.monotonic() < deadline:
                time.sleep(.25)
            if process_info(record['pid']):
                raise RuntimeError('Shutdown not confirmed for ' + name)
        state['processes'].pop(name, None); save(STATE, state)
        print(name + ': STOPPED (all data and external dependencies retained)', flush=True)


def filetime_stamp(pid):
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, pid)
    if not handle:
        return None
    try:
        values = [wintypes.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *[ctypes.byref(value) for value in values]):
            return None
        return str((values[0].dwHighDateTime << 32) | values[0].dwLowDateTime)
    finally:
        kernel.CloseHandle(handle)


def stop_legacy():
    """Explicit one-way cutover step; never adopt unknown listeners or dependencies."""
    old_path = DATA / 'processes.json'
    previous = load(old_path, {'processes': {}})
    old_mvp = load(LEGACY / 'controller.json', {})
    live = {}
    for name in SERVICES:
        record = previous.get('processes', {}).get(name)
        live[name] = bool(record and owned(record))
        if name in PORTS and listening(PORTS[name]) and not live[name]:
            raise RuntimeError('Old port owner is not verified; cutover was not started')
    mvp_alive = bool(old_mvp.get('pid') and filetime_stamp(old_mvp['pid']) == old_mvp.get('processStamp'))
    if listening(18196) and not mvp_alive:
        raise RuntimeError('18196 belongs to an unverified process; cutover was not started')
    if mvp_alive:
        info = process_info(old_mvp['pid'])
        expected = subprocess.list2cmdline([str(PYTHON), '-m', 'uvicorn', 'integration_mvp.app:application', '--factory', '--host', '127.0.0.1', '--port', '18196', '--no-access-log'])
        if not info or str(info.get('CommandLine', '')).replace('\\', '/').lower() != expected.replace('\\', '/').lower():
            raise RuntimeError('Standalone process command differs; cutover was not started')
    for name in reversed(SERVICES):
        record = previous.get('processes', {}).get(name)
        if not record:
            continue
        if live[name]:
            subprocess.run(['taskkill', '/PID', str(record['pid']), '/T', '/F'], capture_output=True, check=True)
            if process_info(record['pid']):
                raise RuntimeError('Old process shutdown not confirmed: ' + name)
        previous['processes'].pop(name, None); save(old_path, previous)
        print('legacy ' + name + ': STOPPED (data retained)', flush=True)
    if mvp_alive:
        subprocess.run(['taskkill', '/PID', str(old_mvp['pid']), '/T', '/F'], capture_output=True, check=True)
        if filetime_stamp(old_mvp['pid']) == old_mvp.get('processStamp'):
            raise RuntimeError('Standalone shutdown was not confirmed')
    if any(listening(port) for port in [*PORTS.values(), 18196]):
        raise RuntimeError('A former listener remains; snapshot/start must not continue')
    print('旧控制器已停止。请先完成 snapshot-stopped 私密备份校验，再启动统一平台。')


def status():
    state = load(STATE, {'processes': {}})
    services = {}
    for name in SERVICES:
        record = state['processes'].get(name)
        try:
            live = bool(record and owned(record))
            identity = 'OWNED' if live else 'NOT_RUNNING'
        except RuntimeError:
            live, identity = False, 'IDENTITY_MISMATCH_NO_CONTROL'
        services[name] = {'identity': identity, 'pid': record.get('pid') if record else None,
                          'healthy': healthy(URLS[name]) if name in URLS else None}
        if name in PORTS:
            services[name]['portOccupied'] = listening(PORTS[name])
    print(json.dumps({'url': 'http://127.0.0.1:15173/', 'sourceAuthority': str(SOURCE), 'current': load(CURRENT),
                      'dataRoot': str(DATA), 'legacyRoot': str(LEGACY), 'services': services,
                      'dependencies': {'identity': healthy(ISSUER + '/.well-known/openid-configuration'), 'temporal': listening(7233)},
                      'standalone18196Running': listening(18196)}, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['build', 'start', 'stop', 'stop-legacy', 'status', 'source-state'])
    parser.add_argument('--gate', default=str(DEFAULT_GATE))
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    if args.action == 'source-state':
        current = source_state(); print(json.dumps({k: current[k] for k in ['sourceSha256', 'fileCount']})); return
    if args.action == 'status':
        status(); return
    with controller_lock():
        if args.action == 'build': build(args.gate)
        elif args.action == 'start': start(args.gate, args.open)
        elif args.action == 'stop-legacy': stop_legacy()
        else: stop()


if __name__ == '__main__':
    main()
