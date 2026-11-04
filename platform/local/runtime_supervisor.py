"""Keep the existing local preview alive independently of the editor session.

Only missing, recorded processes may restart. An occupied port, changed process
identity or a live but unhealthy process is never killed or replaced. No business
request or external write is replayed by this supervisor.
"""
from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.parse import urlsplit

SOURCE = Path(__file__).resolve().parents[1]
RUNTIME = SOURCE.parent
CONTROL = RUNTIME / 'runtime/service-supervisor'
ORDER = ('semantic', 'worker', 'mock', 'core', 'studio')
URLS = {'semantic': 'http://127.0.0.1:8091/health',
        'worker': 'http://127.0.0.1:8092/health',
        'mock': 'http://127.0.0.1:9009/health',
        'core': 'http://127.0.0.1:8088/api/health',
        'studio': 'http://127.0.0.1:5173/'}


def load_launcher():
    spec = importlib.util.spec_from_file_location('local_preview_launcher', SOURCE / 'local/dev.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def checked(path, root):
    path, root = Path(path), Path(root)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError('Path resolves outside the local runtime')
    for part in (path, *path.parents):
        if part.is_symlink() or (part.exists() and os.path.isjunction(part)):
            raise ValueError('Unexpected junction or symbolic link')
        if part == root:
            break
    return path


def save(path, value):
    checked(path, RUNTIME)
    pending = path.with_suffix('.pending')
    pending.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    pending.replace(path)


def occupied(url):
    parts = urlsplit(url)
    try:
        with socket.create_connection((parts.hostname, parts.port), timeout=.6):
            return True
    except OSError:
        return False


def process_matches(saved, info):
    if not saved or not info:
        return False
    command = str(info.get('CommandLine', '')).replace('\\', '/').lower()
    expected = [str(item).replace('\\', '/').lower() for item in saved.get('command', []) if len(str(item)) > 3]
    return (str(RUNTIME).replace('\\', '/').lower() in command
            and bool(expected) and all(item in command for item in expected)
            and (not saved.get('creationDate') or saved['creationDate'] == info.get('CreationDate')))


def restart_allowed(*, alive, healthy, port_occupied, uncertain, attempts, now):
    recent = [stamp for stamp in attempts if now - stamp < 600]
    return not any((alive, healthy, port_occupied, uncertain)) and len(recent) < 3


def start_mock(launcher):
    private = checked(RUNTIME / 'runtime/private/iteration-mock-20261027.json', RUNTIME)
    config = json.loads(private.read_text(encoding='utf-8'))
    if config.get('url') != 'http://127.0.0.1:9009' or not config.get('token'):
        raise ValueError('Expected existing loopback Mock configuration')
    database = checked(Path(config['data']), RUNTIME / 'data')
    if not database.is_file():
        raise ValueError('Existing Mock database is required; no fresh seed is created')
    command = [str(RUNTIME / 'venv/Scripts/python.exe'), '-m', 'uvicorn',
               'banking.mock.app:app', '--host', '127.0.0.1', '--port', '9009']
    env = dict(os.environ)
    env.update(BANKING_MOCK_DATA=str(database), BANKING_MOCK_TOKEN=config['token'],
               PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1', PYTHONPATH=str(SOURCE))
    with (launcher.LOGS / 'iteration-mock.out.log').open('ab') as out, (launcher.LOGS / 'iteration-mock.err.log').open('ab') as err:
        proc = subprocess.Popen(command, cwd=SOURCE, env=env, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=err,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
                                start_new_session=os.name != 'nt')
    info = launcher.process_info(proc.pid)
    save(RUNTIME / 'runtime/iteration-mock-process-20261027.json',
         {'pid': proc.pid, 'command': command, 'data': str(database),
          'startedAt': time.time(), 'creationDate': info.get('CreationDate') if info else None})
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if launcher.probe(URLS['mock']):
            return
        if proc.poll() is not None:
            break
        time.sleep(.5)
    raise RuntimeError('Mock did not become ready; original process record retained')


def run():
    checked(CONTROL, RUNTIME)
    CONTROL.mkdir(parents=True, exist_ok=True)
    sys.stdout = (CONTROL / 'supervisor.out.log').open('a', encoding='utf-8', buffering=1)
    sys.stderr = (CONTROL / 'supervisor.err.log').open('a', encoding='utf-8', buffering=1)
    lock = (CONTROL / 'owner.lock').open('a+b')
    lock.seek(0)
    if os.name == 'nt':
        import msvcrt
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return 2
    else:
        import fcntl
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 2
    # An explicit run after the previous owner has exited resumes monitoring.
    stop_file = checked(CONTROL / 'stop.request', RUNTIME)
    if stop_file.exists():
        stop_file.unlink()
    launcher = load_launcher()
    # Ignore a stale JAVA_HOME referring to the system's Java 11.
    java = checked(RUNTIME / 'toolchain/jdk-21.0.9+10/bin/java.exe', RUNTIME)
    if not java.is_file():
        raise RuntimeError('Pinned Java 21 runtime is unavailable')
    os.environ['UAP_JAVA'] = str(java)
    os.environ['PYTHONUTF8'] = '1'
    launcher.LOGS.mkdir(parents=True, exist_ok=True)
    histories = {name: deque(maxlen=3) for name in ORDER}
    latest = {}
    event_file = CONTROL / 'events.jsonl'

    def event(name, state, reason=None):
        if latest.get(name) == (state, reason):
            return
        latest[name] = (state, reason)
        with event_file.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'at': datetime.now(timezone.utc).isoformat(),
                                     'service': name, 'state': state, 'reason': reason}, ensure_ascii=False) + '\n')

    owner = launcher.process_info(os.getpid()) or {}
    save(CONTROL / 'owner.json', {'pid': os.getpid(), 'source': str(SOURCE),
                                'startedAt': datetime.now(timezone.utc).isoformat(),
                                'creationDate': owner.get('CreationDate'),
                                'scope': 'Existing local preview; no business writes or API replay'})
    while not (CONTROL / 'stop.request').exists():
        current = {}
        for name in ORDER:
            try:
                if name == 'mock':
                    path = RUNTIME / 'runtime/iteration-mock-process-20261027.json'
                    saved = json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
                else:
                    saved = launcher.read().get('processes', {}).get(name, {})
                info = launcher.process_info(saved['pid']) if saved.get('pid') else None
                healthy, port_busy = launcher.probe(URLS[name]), occupied(URLS[name])
                uncertain = info is not None and not process_matches(saved, info)
                if healthy:
                    state = 'READY' if process_matches(saved, info) else 'EXISTING_UNOWNED_SERVICE'
                elif restart_allowed(alive=info is not None, healthy=healthy, port_occupied=port_busy,
                                     uncertain=uncertain, attempts=histories[name], now=time.monotonic()):
                    histories[name].append(time.monotonic())
                    event(name, 'STARTING_MISSING_PROCESS')
                    try:
                        start_mock(launcher) if name == 'mock' else launcher.start([name])
                        state = 'READY' if launcher.probe(URLS[name]) else 'NOT_READY'
                    except (Exception, SystemExit) as exc:
                        # Exception text may contain configuration; log its type only.
                        event(name, 'START_FAILED', type(exc).__name__)
                        state = 'START_FAILED'
                else:
                    state = 'IDENTITY_CONFLICT' if uncertain else 'UNHEALTHY_RETAINED' if info or port_busy else 'RESTART_RATE_LIMITED'
                current[name] = state
                event(name, state)
            except Exception as exc:
                current[name] = 'CHECK_FAILED'
                event(name, 'CHECK_FAILED', type(exc).__name__)
        save(CONTROL / 'status.json', {'at': datetime.now(timezone.utc).isoformat(),
                                     'pid': os.getpid(), 'services': current,
                                     'restartPolicy': 'Only absent processes; at most 3 starts per 10 minutes; live or occupied services are retained'})
        for _ in range(15):
            if (CONTROL / 'stop.request').exists():
                break
            time.sleep(1)
    event('supervisor', 'STOPPED_KEEPING_SERVICES')
    return 0


def start_detached():
    if os.name != 'nt':
        raise RuntimeError('The detached local-preview launcher currently supports Windows only')
    launcher = load_launcher()
    owner_file = CONTROL / 'owner.json'
    if owner_file.exists():
        owner = json.loads(owner_file.read_text(encoding='utf-8'))
        info = launcher.process_info(owner['pid'])
        if info:
            command = str(info.get('CommandLine', '')).replace('\\', '/').lower()
            expected = str(SOURCE / 'local/runtime_supervisor.py').replace('\\', '/').lower()
            if expected not in command or owner.get('creationDate') != info.get('CreationDate'):
                raise RuntimeError('Supervisor PID is occupied by another process; it was retained')
            print('Existing supervisor is running; no duplicate process started.')
            return
    python = checked(RUNTIME / 'venv/Scripts/pythonw.exe', RUNTIME)
    if not python.is_file():
        raise RuntimeError('Existing windowless Python runtime is unavailable')
    command = subprocess.list2cmdline([str(python), str(SOURCE / 'local/runtime_supervisor.py'), 'run'])
    quote = lambda value: "'" + str(value).replace("'", "''") + "'"
    script = ("$previewStartup=New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ShowWindow=[uint16]0}; "
              "Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{CommandLine=" + quote(command) +
              ";CurrentDirectory=" + quote(SOURCE) + ";ProcessStartupInformation=$previewStartup} | "
              "Select-Object ReturnValue,ProcessId | ConvertTo-Json -Compress")
    result = subprocess.run(['powershell', '-NoProfile', '-Command', script], capture_output=True, text=True, timeout=20)
    if result.returncode or not result.stdout.strip():
        raise RuntimeError('Detached process could not be created; no alternate service was started')
    response = json.loads(result.stdout)
    if response.get('ReturnValue') != 0:
        raise RuntimeError('Windows rejected detached process creation')
    print('Independent background supervisor started; see local/runtime_supervisor.py status.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('start', 'run', 'status', 'stop'))
    args = parser.parse_args()
    if args.action == 'run':
        sys.exit(run())
    elif args.action == 'start':
        start_detached()
    elif args.action == 'stop':
        CONTROL.mkdir(parents=True, exist_ok=True)
        (CONTROL / 'stop.request').write_text('Stop monitoring; retain running services.\n', encoding='utf-8')
        print('Stop requested; service processes will remain running.')
    else:
        status = CONTROL / 'status.json'
        print(status.read_text(encoding='utf-8') if status.exists() else 'Supervisor has no status record.')
