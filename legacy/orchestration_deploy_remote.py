"""Server side of tools/deploy_orchestration.py. Runs as root on the platform host; prints one JSON object.

  inspect  --manifest M                         read-only: services, releases, legacy runtime, overlay baseline, active runs
  stage    --manifest M --overlay T --name N    copy the release the Worker runs, overlay the listed files, verify
  install  --name N                             install the runtime the release pins; contract + Worker Harness tests; no switch
  switch   --name N --confirm N                 maintenance window: back up, adopt, release drop-ins, flip pointer, restart, health
  rollback --name N --confirm N                 restore the backup taken by switch

Only UAP-owned paths and the three full-platform Harness services are touched. The legacy product API
(yitong-uap-api), runtime/dsh and runtime/upstream are left as they are.
"""
from __future__ import annotations
import argparse, hashlib, importlib.util, io, json, os, re, shutil, subprocess, sys, tarfile, time, urllib.request
from pathlib import Path, PurePosixPath

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location('orchestration_runtime', HERE / 'orchestration-runtime.py')
ort = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(ort)

UNITS = ort.CONSUMERS['full']['units']
WORKER, TEMPORAL, DSH = UNITS
NAME = re.compile(r'^\d{8}T\d{6,12}Z-orchestration-v\d+$')
ACTIVE_SQL = ("SELECT (SELECT count(*) FROM execution_jobs WHERE state='ACTIVE')+(SELECT count(*) FROM agent_runs "
              "WHERE status IN ('CREATED','RUNNING','APPROVED','CANCEL_REQUESTED'))")


def sha(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def sh(*args, check=True, timeout=120, **kw) -> str:
    return subprocess.run(args, check=check, capture_output=True, text=True, timeout=timeout, **kw).stdout


class Remote:
    def __init__(self, args):
        self.root: Path = args.root
        self.units_dir: Path = args.units
        self.systemctl = not args.no_systemctl
        self.tool = ort.Tool(self.root, systemctl=self.systemctl, units=self.units_dir, unit_source=args.unit_source)
        self.health = args.health_url
        self.health_seconds = args.health_seconds
        self.work = self.root / 'incoming' / 'orchestration'
        self.private = self.root / 'shared' / 'private'

    # ---------- shared ----------
    def releases(self) -> dict:
        return {unit: self.tool.units.show(unit) | {'release': str(ort.release_of(self.tool.units.show(unit).get('WorkingDirectory')))}
                for unit in UNITS}

    def active_runs(self) -> int:
        out = sh('docker', 'exec', 'yitong-uap-full-live-postgres-1', 'psql', '-U', 'uap_admin', '-d', 'uap', '-t', '-A', '-c', ACTIVE_SQL, timeout=30)
        return int(out.strip())

    def receipt(self, name: str, kind: str) -> Path:
        return self.work / f'{name}.{kind}.json'

    def save(self, name: str, kind: str, value: dict) -> dict:
        self.work.mkdir(parents=True, exist_ok=True)
        path = self.receipt(name, kind); path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n'); path.chmod(0o600)
        return value

    @staticmethod
    def manifest(path: Path) -> dict:
        value = json.loads(path.read_text())
        for item in value['files']:
            rel = PurePosixPath(item['path'])
            if rel.is_absolute() or '..' in rel.parts or item['operation'] not in ('add', 'modify'):
                raise SystemExit(f'invalid manifest entry {item}')
        return value

    def baseline(self, base: Path, manifest: dict) -> list[dict]:
        rows = []
        for item in manifest['files']:
            live = sha(base / item['path'])
            if item['operation'] == 'modify':
                ok = live == item['baseSha256'] or live == item['sha256']
            else:
                ok = live is None or live == item['sha256']
            rows.append({'path': item['path'], 'operation': item['operation'], 'live': live, 'expectedBase': item.get('baseSha256'),
                         'new': item['sha256'], 'alreadyNew': live == item['sha256'], 'ok': ok})
        return rows

    # ---------- inspect ----------
    def inspect(self, manifest_path: Path) -> dict:
        manifest = self.manifest(manifest_path)
        units = self.releases()
        base = Path(units[WORKER]['release'])
        legacy = self.root / 'runtime' / 'dsh'
        npm_ls = None
        if legacy.is_dir():
            node = Path(self.tool.node); npm = node.with_name('npm')
            try:
                npm_ls = json.loads(sh(str(npm) if npm.exists() else 'npm', 'ls', '--json', '--all', '--prefix', str(legacy),
                                       '@deepseek-ai/dsh-subagent-spawn-in-process', '@deepseek-ai/dsh-subagent-fork-in-process', check=False,
                                       env=dict(os.environ, PATH=str(node.parent) + os.pathsep + os.environ.get('PATH', ''))) or '{}')
            except (json.JSONDecodeError, OSError, subprocess.SubprocessError) as error:
                npm_ls = {'error': str(error)[:300]}
        collaboration = sorted({i['path'] for i in manifest['files'] if i['path'].startswith('platform/collaboration/')})
        dsh_release = Path(units[DSH]['release'])
        try:
            active = self.active_runs()
        except (OSError, subprocess.SubprocessError, ValueError) as error:
            active = f'UNAVAILABLE: {str(error)[:200]}'
        rows = self.baseline(base, manifest)
        return {'command': 'inspect', 'changesNothing': True, 'units': units,
                'sameRelease': len({u['release'] for u in units.values()}) == 1, 'baseRelease': str(base),
                'baseline': rows, 'baselineOk': all(r['ok'] for r in rows),
                'dshReleaseCollaborationDiffers': [p for p in collaboration if sha(dsh_release / p) != sha(base / p)],
                'legacyRuntime': {'path': str(legacy), 'exists': legacy.is_dir(), 'packageLockSha256': sha(legacy / 'package-lock.json'),
                                  'spawnForkNpmLs': npm_ls},
                'activeRuns': active, 'orchestration': self.tool.status()}

    # ---------- stage ----------
    def stage(self, manifest_path: Path, overlay: Path, name: str) -> dict:
        if not NAME.match(name):
            raise SystemExit(f'release name must look like <stamp>-orchestration-v1, got {name}')
        manifest = self.manifest(manifest_path)
        target = self.root / 'releases' / name
        if target.exists():
            raise SystemExit(f'{target} already exists; releases are immutable')
        base = Path(self.releases()[WORKER]['release'])
        rows = self.baseline(base, manifest)
        if not all(r['ok'] for r in rows):
            raise SystemExit('live release differs from the expected baseline; nothing staged: ' +
                             json.dumps([r for r in rows if not r['ok']], ensure_ascii=False))
        with tarfile.open(overlay) as archive:
            members = {m.name: m for m in archive.getmembers() if m.isfile()}
            if set(members) != {i['path'] for i in manifest['files']}:
                raise SystemExit('overlay archive does not contain exactly the manifest files')
            contents = {n: archive.extractfile(m).read() for n, m in members.items()}
        for item in manifest['files']:
            if hashlib.sha256(contents[item['path']]).hexdigest() != item['sha256']:
                raise SystemExit(f'overlay file {item["path"]} does not match the manifest')
        partial = target.with_name(name + '.partial')
        if partial.exists():
            shutil.rmtree(partial)
        sh('cp', '-a', '--reflink=auto', str(base), str(partial), timeout=900)
        for item in manifest['files']:
            path = partial / item['path']; path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(contents[item['path']])
            path.chmod(0o755 if item['path'].endswith('.sh') else 0o644)
        problems = [i['path'] for i in manifest['files'] if sha(partial / i['path']) != i['sha256']]
        if problems:
            shutil.rmtree(partial); raise SystemExit(f'read-back mismatch: {problems}')
        os.replace(partial, target)
        return self.save(name, 'stage', {'command': 'stage', 'release': str(target), 'base': str(base), 'files': len(manifest['files']),
                                         'manifestRevision': manifest.get('revisionId'), 'lockDigest': self.tool.digest_of(target)})

    # ---------- install ----------
    def install(self, name: str) -> dict:
        staged = json.loads(self.receipt(name, 'stage').read_text())
        release = Path(staged['release'])
        digest = self.tool.install(release)
        receipt = json.loads((self.tool.base / digest / 'RECEIPT.json').read_text())
        python = self.worker_python()
        tests = {'status': 'NOT_RUN', 'reason': 'Worker python not found from the unit ExecStart'}
        if python:
            env = dict(os.environ, PYTHONPATH=str(release / 'platform/worker'), UAP_HARNESS_NODE=self.tool.node,
                       UAP_DSH_ROOT=str(self.tool.base / digest / 'dsh'))
            result = subprocess.run([python, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', 'integration_mvp/tests/test_harness_runtime.py',
                                     'integration_mvp/tests/test_direct_capabilities.py'], cwd=release / 'platform/worker', env=env,
                                    capture_output=True, text=True, timeout=600)
            log = result.stdout + result.stderr
            (self.work / f'{name}.worker-tests.log').write_text(log)
            summary = (log.strip().splitlines() or [''])[-1]
            tests = {'status': 'PASSED' if result.returncode == 0 and ' skipped' not in summary else 'FAILED', 'summary': summary,
                     'python': python, 'note': 'Real pinned Harness SDK; TEST_ONLY model replies; no vendor call'}
            if 'No module named pytest' in log:
                tests['reason'] = 'pytest is not installed in the Worker environment; install it there or run these tests another way before switching'
        value = {'command': 'install', 'release': str(release), 'digest': digest, 'contractTests': receipt['contractTests'],
                 'previousStateDbChecked': receipt.get('previousStateDbChecked'), 'workerHarnessTests': tests,
                 'switchable': receipt['contractTests'] == 'PASSED' and tests['status'] == 'PASSED'}
        return self.save(name, 'install', value)

    def worker_python(self) -> str | None:
        """The interpreter the Worker service runs (ExecStart may start python, uvicorn or another venv entry point)."""
        argv = self.tool.units.show(WORKER).get('ExecStart') or []
        if not argv:
            return None
        first = Path(argv[0])
        if first.name.startswith('python') and first.exists():
            return str(first)
        for candidate in (first.with_name('python3'), first.with_name('python')):
            if candidate.exists():
                return str(candidate)
        return None

    # ---------- switch / restore ----------
    def systemd(self, *args) -> None:
        if self.systemctl:
            sh('systemctl', *args, timeout=120)

    def wait_healthy(self, since: str) -> dict:
        deadline = time.monotonic() + self.health_seconds; state = {}
        while time.monotonic() < deadline:
            state = {'units': {}, 'http': {}, 'dshReady': False}
            for unit in UNITS:
                state['units'][unit] = sh('systemctl', 'is-active', unit + '.service', check=False).strip() if self.systemctl else 'active'
            for url in self.health:
                try:
                    with urllib.request.urlopen(url, timeout=3) as response:
                        state['http'][url] = response.status
                except Exception as error:  # noqa: BLE001 - recorded, retried until deadline
                    state['http'][url] = str(error)[:120]
            journal = sh('journalctl', '-u', DSH + '.service', '--since', since, '--no-pager', '-o', 'cat', check=False, timeout=30)
            state['dshReady'] = 'UAP_SUPERAGENT_HOST_READY' in journal
            state['adapterIncompatible'] = 'ADAPTER_INCOMPATIBLE' in journal
            if state['adapterIncompatible']:
                break
            if all(v == 'active' for v in state['units'].values()) and all(v == 200 for v in state['http'].values()) and state['dshReady']:
                state['healthy'] = True
                return state
            time.sleep(2)
        state['healthy'] = False
        return state

    def switch(self, name: str, confirm: str) -> dict:
        if confirm != name:
            raise SystemExit('--confirm must repeat the release name exactly')
        installed = json.loads(self.receipt(name, 'install').read_text())
        if not installed['switchable']:
            raise SystemExit(f'install receipt is not switchable: {installed}')
        release, digest = Path(installed['release']), installed['digest']
        if self.tool.digest_of(release) != digest:
            raise SystemExit('release lock no longer matches the installed runtime')
        active = self.active_runs()
        if active:
            raise SystemExit(f'{active} runs or jobs are active; switch only in an idle maintenance window')
        stamp = ort.now().replace(':', '')
        saved = self.private / f'orchestration-before-{stamp}'
        saved.mkdir(mode=0o700, parents=True)
        env = self.root / ort.CONSUMERS['full']['env']
        shutil.copy2(env, saved / 'full.env')
        state_db = self.root / 'shared' / 'data' / 'dsh' / 'superagent.sqlite'
        if state_db.exists():
            shutil.copy2(state_db, saved / 'superagent.sqlite')
        before = {'current': self.tool.current(), 'units': self.releases(), 'written': [], 'env': str(saved / 'full.env')}
        self.save(name, 'backup', before | {'backup': str(saved)})
        try:
            self.tool.adopt_env(stamp)  # env now follows runtime/orchestration/current; services restart below
            host = str(release / 'platform/collaboration/host.mjs')
            for unit in UNITS:
                path = self.tool.units.next_dropin(unit, 'orchestration-v1-release'); path.parent.mkdir(exist_ok=True)
                if unit == DSH:
                    text = (f'[Service]\nWorkingDirectory={release}/platform/collaboration\nExecStart=\n'
                            f'ExecStart={self.tool.dsh_execstart(host)}\n')
                else:
                    text = f'[Service]\nWorkingDirectory={release}/platform/worker\nEnvironment=PYTHONPATH={release}/platform/worker\n'
                path.write_text(text); before['written'].append(str(path))
                self.save(name, 'backup', before | {'backup': str(saved)})
            self.systemd('daemon-reload')
            since = time.strftime('%Y-%m-%d %H:%M:%S')
            self.tool.switch(digest, restart=False, reason=f'deploy {name}')
            for unit in UNITS:
                self.systemd('restart', unit + '.service')
            health = self.wait_healthy(since)
            if not health.get('healthy'):
                raise RuntimeError('health check failed: ' + json.dumps(health))
            return self.save(name, 'switch', {'command': 'switch', 'status': 'SWITCHED', 'release': str(release), 'digest': digest,
                                              'previous': before['current'], 'backup': str(saved), 'health': health})
        except BaseException as error:
            restored = self.restore(name)
            self.save(name, 'switch', {'command': 'switch', 'status': 'RESTORED_AFTER_FAILURE', 'error': str(error)[:2000], 'restore': restored})
            raise SystemExit(f'switch failed and was restored: {error}')

    def restore(self, name: str) -> dict:
        before = json.loads(self.receipt(name, 'backup').read_text())
        for path in before['written']:
            Path(path).unlink(missing_ok=True)
        shutil.copy2(before['env'], self.root / ort.CONSUMERS['full']['env'])
        (self.root / ort.CONSUMERS['full']['env']).chmod(0o600)
        if self.tool.current() != before['current']:
            self.tool.record({'at': ort.now(), 'from': self.tool.current(), 'to': before['current'], 'reason': f'restore {name}', 'consumers': ['full']})
            self.tool.set_current(before['current'])
        self.systemd('daemon-reload')
        since = time.strftime('%Y-%m-%d %H:%M:%S')
        for unit in UNITS:
            self.systemd('restart', unit + '.service')
        after = self.releases()
        return {'units': {u: after[u]['release'] for u in UNITS},
                'matchesBefore': all(after[u]['release'] == before['units'][u]['release'] for u in UNITS),
                'current': self.tool.current(), 'health': self.wait_healthy(since)}

    def rollback(self, name: str, confirm: str) -> dict:
        if confirm != name:
            raise SystemExit('--confirm must repeat the release name exactly')
        active = self.active_runs()
        if active:
            raise SystemExit(f'{active} runs or jobs are active; roll back only in an idle maintenance window')
        restored = self.restore(name)
        return self.save(name, 'rollback', {'command': 'rollback', 'status': 'ROLLED_BACK' if restored['matchesBefore'] else 'CHECK_REQUIRED',
                                            'restore': restored})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, default=Path('/opt/yitong-uap/full'))
    parser.add_argument('--units', type=Path, default=Path('/etc/systemd/system'))
    parser.add_argument('--unit-source', choices=['systemd', 'files'], default='systemd')
    parser.add_argument('--no-systemctl', action='store_true')
    parser.add_argument('--health-url', action='append', default=None)
    parser.add_argument('--health-seconds', type=int, default=90)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('inspect'); p.add_argument('--manifest', type=Path, required=True)
    p = sub.add_parser('stage'); p.add_argument('--manifest', type=Path, required=True); p.add_argument('--overlay', type=Path, required=True); p.add_argument('--name', required=True)
    p = sub.add_parser('install'); p.add_argument('--name', required=True)
    p = sub.add_parser('switch'); p.add_argument('--name', required=True); p.add_argument('--confirm', required=True)
    p = sub.add_parser('rollback'); p.add_argument('--name', required=True); p.add_argument('--confirm', required=True)
    args = parser.parse_args(argv)
    args.health_url = args.health_url or ['http://127.0.0.1:19443/api/health', 'http://127.0.0.1:19444/health']
    remote = Remote(args)
    if args.command == 'inspect':
        result = remote.inspect(args.manifest)
    elif args.command == 'stage':
        result = remote.stage(args.manifest, args.overlay, args.name)
    elif args.command == 'install':
        result = remote.install(args.name)
    elif args.command == 'switch':
        result = remote.switch(args.name, args.confirm)
    else:
        result = remote.rollback(args.name, args.confirm)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    sys.exit(main())
