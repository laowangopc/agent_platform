"""Central verification runner; writing this file does not execute verification.

Run with an existing dependency environment, for example:
  python local/central_verify.py --java-home /opt/jdk-21 --maven mvn \
    --maven-cache /runtime/cache/maven --worker-python /runtime/venv/bin/python
  python local/central_verify.py --live --start-services

CLI overrides environment: JAVA_HOME, UAP_MAVEN, UAP_MAVEN_CACHE,
UAP_VERIFY_PYTHON, UAP_WORKER_PYTHON, UAP_NODE, UAP_NPM, UAP_TSC,
UAP_VERIFY_OUTPUT, UAP_VERIFY_TIMEOUT, UAP_CORE_MAVEN_CACHE,
UAP_SEMANTIC_MAVEN_CACHE. Repeat --command STEP=JSON_ARGV
to replace a command without shell interpolation. Never put credentials in argv.
No dependency installation, image pull or container build is performed. Maven
is offline unless --allow-dependency-downloads is explicitly selected.
--live checks current services; --start-services additionally invokes the local
launcher. It leaves those services running and records this in the summary.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
import uuid

SOURCE = Path(__file__).resolve().parents[1]
EXCLUDED_DIRS = {'.git', 'target', 'node_modules', 'dist', '.venv', 'venv',
                 '__pycache__', '.pytest_cache', '.mypy_cache', '.playwright-cli',
                 'data', 'evidence', 'cache', 'output'}
LOCAL_STEPS = ('contracts', 'core', 'core-banking', 'semantic', 'worker', 'banking', 'scripts', 'studio', 'sdk')
# The platform release gate (release-gate.py --profile platform) requires exactly these steps; the banking
# extension (core-banking Maven module, banking/ tests) and the TypeScript SDK check belong to the banking-mock profile.
PROFILE_STEPS = {'full': LOCAL_STEPS, 'platform': ('contracts', 'core', 'semantic', 'worker', 'scripts', 'studio')}


def utc():
    return datetime.now(timezone.utc).isoformat()


def source_state(root):
    records = []
    for directory, names, files in os.walk(root, followlinks=False):
        names[:] = sorted(n for n in names if n not in EXCLUDED_DIRS and
                          not Path(directory, n).is_symlink())
        for name in sorted(files):
            path = Path(directory, name)
            if (path.is_symlink() or name.startswith('.env') and name != '.env.example'
                    or name.endswith(('.pyc', '.tsbuildinfo', '.log', '.partial'))):
                continue
            relative = path.relative_to(root).as_posix()
            records.append((relative, hashlib.sha256(path.read_bytes()).hexdigest()))
    hasher = hashlib.sha256()
    for relative, digest in records:
        hasher.update(relative.encode('utf-8') + b'\0' + digest.encode('ascii') + b'\n')
    git = {'available': False, 'head': None, 'dirty': None, 'status': 'UNKNOWN_NO_GIT'}
    try:
        head = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'], capture_output=True, text=True, timeout=15)
        status = subprocess.run(['git', '-C', str(root), 'status', '--porcelain=v1', '--untracked-files=normal'], capture_output=True, text=True, timeout=15)
        if status.returncode == 0:
            git = {'available': True, 'head': head.stdout.strip() if head.returncode == 0 else None, 'dirty': bool(status.stdout.strip()),
                   'status': 'DIRTY' if status.stdout.strip() else 'CLEAN',
                   'changes': status.stdout.splitlines()}
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {'sha256': hasher.hexdigest(), 'fileCount': len(records), 'git': git,
            'scope': 'Source/config/docs excluding build products, environments, caches, runtime data and evidence'}


def executable(value):
    return shutil.which(value) or value


def write_summary(output, report):
    temporary = output / 'summary.json.partial'
    temporary.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    temporary.replace(output / 'summary.json')


def command_override(values):
    result = {}
    for item in values:
        name, separator, raw = item.partition('=')
        argv = json.loads(raw) if separator else None
        if name not in (*LOCAL_STEPS, 'live-start', 'live-check', 'live', 'eval-rules') or not isinstance(argv, list) or not argv or any(not isinstance(v, str) or not v for v in argv):
            raise ValueError('--command requires STEP=["executable","argument",...]')
        result[name] = argv
    return result


def run_step(name, argv, cwd, output, env, timeout):
    started = utc()
    before = time.monotonic()
    stdout = output / (name + '.stdout.log')
    stderr = output / (name + '.stderr.log')
    result = {'name': name, 'status': 'FAIL', 'startedAt': started, 'command': argv,
              'cwd': str(cwd), 'stdout': stdout.name, 'stderr': stderr.name, 'exitCode': None}
    print('RUN ' + name, flush=True)
    try:
        with stdout.open('wb') as out, stderr.open('wb') as err:
            process = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                       stdout=out, stderr=err,
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
                                       start_new_session=os.name != 'nt')
            try:
                result['exitCode'] = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                result['timedOut'] = True
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], capture_output=True, check=False)
                else:
                    os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=20)
                result['exitCode'] = process.returncode
            result['status'] = 'PASS' if result['exitCode'] == 0 and not result.get('timedOut') else 'FAIL'
    except (OSError, subprocess.SubprocessError) as exc:
        result['error'] = type(exc).__name__ + ': ' + str(exc)
        with stderr.open('a', encoding='utf-8') as stream:
            stream.write(result['error'] + '\n')
    result.update(endedAt=utc(), elapsedSeconds=round(time.monotonic() - before, 3))
    print(result['status'] + ' ' + name + ' (' + str(result['elapsedSeconds']) + 's)', flush=True)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--source-root', default=str(SOURCE))
    parser.add_argument('--output', default=os.getenv('UAP_VERIFY_OUTPUT'))
    parser.add_argument('--java-home', default=os.getenv('JAVA_HOME'))
    parser.add_argument('--maven', default=os.getenv('UAP_MAVEN', 'mvn.cmd' if os.name == 'nt' else 'mvn'))
    parser.add_argument('--maven-cache', default=os.getenv('UAP_MAVEN_CACHE'))
    parser.add_argument('--core-maven-cache', default=os.getenv('UAP_CORE_MAVEN_CACHE'), help='Override shared Maven cache for Core')
    parser.add_argument('--semantic-maven-cache', default=os.getenv('UAP_SEMANTIC_MAVEN_CACHE'), help='Override shared Maven cache for Semantic')
    parser.add_argument('--python', default=os.getenv('UAP_VERIFY_PYTHON', sys.executable))
    parser.add_argument('--worker-python', default=os.getenv('UAP_WORKER_PYTHON'))
    parser.add_argument('--node', default=os.getenv('UAP_NODE', 'node'))
    parser.add_argument('--npm', default=os.getenv('UAP_NPM', 'npm.cmd' if os.name == 'nt' else 'npm'))
    parser.add_argument('--tsc', default=os.getenv('UAP_TSC'), help='Path to installed tsc JavaScript entrypoint')
    parser.add_argument('--timeout', type=int, default=int(os.getenv('UAP_VERIFY_TIMEOUT', '1800')))
    parser.add_argument('--allow-dependency-downloads', action='store_true', help='Allow Maven repository access; never installs npm/Python packages or pulls images')
    parser.add_argument('--command', action='append', default=[], metavar='STEP=JSON_ARGV')
    parser.add_argument('--skip', action='append', choices=LOCAL_STEPS, default=[])
    parser.add_argument('--profile', choices=sorted(PROFILE_STEPS), default='full', help='platform: only the steps the platform release gate requires')
    parser.add_argument('--live', action='store_true', help='Check currently running real services, then execute local/verify.py all')
    parser.add_argument('--start-services', action='store_true', help='With --live, explicitly start services using local/dev.py; no build/download')
    parser.add_argument('--state-file', default=os.getenv('UAP_VERIFY_STATE_FILE'))
    parser.add_argument('--api-base', default=os.getenv('UAP_VERIFY_API_BASE', 'http://127.0.0.1:8088/api'))
    parser.add_argument('--semantic-base', default=os.getenv('UAP_VERIFY_SEMANTIC_BASE', 'http://127.0.0.1:8091'))
    parser.add_argument('--worker-base', default=os.getenv('UAP_VERIFY_WORKER_BASE', 'http://127.0.0.1:8092'))
    args = parser.parse_args(argv)
    if args.profile == 'platform' and args.live:
        parser.error('--profile platform verifies local scope; deployment behaviour is evidenced by delivery-drill.py')
    if args.start_services and not args.live:
        parser.error('--start-services requires --live')
    if args.timeout <= 0:
        parser.error('--timeout must be positive')
    root = Path(args.source_root).resolve(strict=True)
    runtime = root.parent
    output = Path(args.output).expanduser().absolute() if args.output else runtime / 'evidence' / ('central-' + time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8])
    if output.exists():
        parser.error('--output must be a new directory; previous evidence is never overwritten')
    if output.resolve().is_relative_to(root):
        parser.error('Keep verification output outside source to avoid mixing evidence and source digests')
    overrides = command_override(args.command)
    output.mkdir(parents=True, mode=0o700)
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1')
    if args.java_home:
        java_home = Path(args.java_home).expanduser().resolve(strict=True)
        env['JAVA_HOME'] = str(java_home)
        env['PATH'] = str(java_home / 'bin') + os.pathsep + env.get('PATH', '')
    cache = Path(args.maven_cache).expanduser().absolute() if args.maven_cache else runtime / 'cache' / 'maven-verification'
    cache.mkdir(parents=True, exist_ok=True)
    core_cache = Path(args.core_maven_cache).expanduser().absolute() if args.core_maven_cache else cache
    semantic_cache = Path(args.semantic_maven_cache).expanduser().absolute() if args.semantic_maven_cache else cache
    for selected_cache in {core_cache, semantic_cache}:
        selected_cache.mkdir(parents=True, exist_ok=True)
    def maven(selected_cache):
        command = [executable(args.maven), '-B', '-ntp', '-Dmaven.repo.local=' + str(selected_cache)]
        return command + ([] if args.allow_dependency_downloads else ['--offline'])
    python = executable(args.python)
    local_worker_python = runtime / 'venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')
    worker_python = executable(args.worker_python or (str(local_worker_python) if local_worker_python.is_file() else args.python))
    node = executable(args.node)
    tsc = str(Path(args.tsc).expanduser().absolute()) if args.tsc else str(root / 'studio/node_modules/typescript/bin/tsc')
    steps = [
        ('contracts', [worker_python, str(root / 'contracts/verify_schemas.py')], root),
        ('core', maven(core_cache) + ['verify'], root / 'core'),
        ('core-banking', maven(core_cache) + ['-pl', 'core-banking', '-am', 'verify'], root),
        ('semantic', maven(semantic_cache) + ['verify'], root / 'semantic'),
        ('worker', [worker_python, '-m', 'pytest', '-q', '--basetemp=' + str(output / 'pytest-temp'), '--junitxml=' + str(output / 'worker-junit.xml')], root / 'worker'),
        ('banking', [worker_python, '-m', 'pytest', '-q', 'banking/tests', '--basetemp=' + str(output / 'banking-pytest-temp'), '--junitxml=' + str(output / 'banking-junit.xml')], root),
        ('scripts', [worker_python, '-m', 'pytest', '-q', 'scripts/tests', '--basetemp=' + str(output / 'scripts-pytest-temp'), '--junitxml=' + str(output / 'scripts-junit.xml')], root),
        ('studio', [executable(args.npm), 'run', 'build'], root / 'studio'),
        ('sdk', [node, tsc, '--noEmit', '--strict', '--target', 'ES2022', '--module', 'ESNext', '--lib', 'ES2022,DOM', str(root / 'worker/sdk/typescript/uap.ts')], root),
    ]
    steps = [step for step in steps if step[0] in PROFILE_STEPS[args.profile]]
    report = {'formatVersion': 1, 'classification': 'CENTRAL_VERIFICATION_REQUESTED_SCOPE', 'profile': args.profile,
              'startedAt': utc(), 'sourceBefore': source_state(root), 'steps': [],
              'configuration': {'javaHome': env.get('JAVA_HOME'), 'coreMavenCache': str(core_cache), 'semanticMavenCache': str(semantic_cache),
                                'mavenOffline': not args.allow_dependency_downloads,
                                'liveRequested': args.live, 'servicesStartRequested': args.start_services},
              'limitations': ['Module checks include mocks/unit fixtures; live HTTP checks are recorded separately.',
                              'No image downloads/builds, production identity/TLS qualification or external-system acceptance is performed.']}
    write_summary(output, report)
    for name, command, cwd in steps:
        if name in args.skip:
            item = {'name': name, 'status': 'SKIP', 'reason': 'EXPLICITLY_SKIPPED', 'exitCode': None, 'elapsedSeconds': 0}
        else:
            item = run_step(name, overrides.get(name, command), cwd, output, env, args.timeout)
        report['steps'].append(item)
        write_summary(output, report)
    live_common = [worker_python, str(root / 'local/verify.py')]
    live_options = ['--api-base', args.api_base, '--semantic-base', args.semantic_base, '--worker-base', args.worker_base]
    if args.state_file:
        live_options += ['--state-file', args.state_file]
    if args.live:
        if args.start_services:
            report['steps'].append(run_step('live-start', overrides.get('live-start', [python, str(root / 'local/dev.py'), 'start']), root, output, env, args.timeout))
            write_summary(output, report)
        check = run_step('live-check', overrides.get('live-check', live_common + ['preflight'] + live_options + ['--output', str(output / 'live-preflight')]), root, output, env, args.timeout)
        report['steps'].append(check)
        write_summary(output, report)
        if check['status'] == 'PASS':
            live_result = run_step('live', overrides.get('live', live_common + ['all'] + live_options + ['--output', str(output / 'live')]), root, output, env, args.timeout)
            if live_result.get('exitCode') == 2 and not live_result.get('timedOut'):
                live_result.update(status='SKIP', reason='LIVE_SUITE_REPORTED_INCOMPLETE_SKIPPED_CHECKS')
            report['steps'].append(live_result)
        else:
            report['steps'].append({'name': 'live', 'status': 'SKIP', 'reason': 'REAL_SERVICE_PREFLIGHT_FAILED', 'exitCode': None, 'elapsedSeconds': 0})
        # Evaluation layer 1 (ci.yml job eval-rules): every checked-in rule golden case on the running semantic engine.
        if env.get('UAP_SERVICE_TOKEN') or 'eval-rules' in overrides:
            report['steps'].append(run_step('eval-rules', overrides.get('eval-rules', [python, str(root / 'scripts/eval_rules.py'), '--base-url', args.semantic_base,
                                                                                    '--output', str(output / 'eval-rules.json')]), root, output, env, args.timeout))
        else:
            report['steps'].append({'name': 'eval-rules', 'status': 'SKIP', 'reason': 'UAP_SERVICE_TOKEN_NOT_SET', 'exitCode': None, 'elapsedSeconds': 0})
        write_summary(output, report)
    else:
        report['steps'].append({'name': 'live', 'status': 'SKIP', 'reason': 'NOT_REQUESTED_USE_LIVE', 'exitCode': None, 'elapsedSeconds': 0})
    report['sourceAfter'] = source_state(root)
    report['sourceChangedDuringVerification'] = report['sourceBefore']['sha256'] != report['sourceAfter']['sha256']
    counts = {status: sum(item['status'] == status for item in report['steps']) for status in ('PASS', 'FAIL', 'SKIP')}
    required_skips = any(item['status'] == 'SKIP' and (item['name'] != 'live' or args.live) for item in report['steps'])
    report['counts'] = counts
    report['status'] = ('FAILED' if counts['FAIL'] else 'INCOMPLETE' if required_skips or report['sourceChangedDuringVerification'] else 'PASSED_REQUESTED_LOCAL_AND_LIVE_SCOPE' if args.live else 'PASSED_REQUESTED_LOCAL_SCOPE' if args.profile == 'platform' else 'LOCAL_PASSED_LIVE_NOT_RUN')
    report.update(endedAt=utc(), servicesLeftRunning=bool(args.start_services))
    write_summary(output, report)
    print(json.dumps({'status': report['status'], 'counts': counts, 'summary': str(output / 'summary.json')}, ensure_ascii=False))
    return 1 if counts['FAIL'] else 2 if required_skips or report['sourceChangedDuringVerification'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
