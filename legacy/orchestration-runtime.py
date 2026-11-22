"""Immutable, digest-addressed Harness / Super-agent runtimes with pointer switch and rollback.

Layout (under --root, default /opt/yitong-uap/full):
  runtime/orchestration/<digest>/dsh/            npm ci of platform/collaboration/dsh-runtime (read-only)
  runtime/orchestration/<digest>/superagent/     pinned Super-agent source; node_modules -> ../dsh/node_modules
  runtime/orchestration/<digest>/RECEIPT.json    lock, versions, contract-test result
  runtime/orchestration/current -> <digest>      the only thing a switch changes
  runtime/orchestration/history.json             every switch, for rollback

Commands:
  install --source <release>      build the runtime the release's orchestration.lock.json pins; run contract tests
  status                          current digest, installed runtimes, consumers and the releases they run
  adopt full|api                  one-time: point a consumer at runtime/orchestration/current (backs up files)
  switch <digest> [--no-restart]  verify adopted consumers' code pins the same lock, flip pointer, restart them
  rollback [--no-restart]         switch back to the previous digest in history

A consumer's release is read from the effective systemd configuration (base unit plus drop-ins). The legacy
runtime/dsh and runtime/upstream directories are never modified; a consumer keeps using them until adopted.
Adapters refuse to start when code and runtime pins differ; nothing degrades silently.
"""
from __future__ import annotations
import argparse, datetime, hashlib, json, os, re, shlex, shutil, subprocess, sys, tarfile, tempfile
from pathlib import Path

NODE_REL = 'toolchain/node-v24.11.1-linux-x64/bin/node'
# Every service that runs Harness or Super-agent code. All units of a consumer must run the same release.
CONSUMERS = {
    'full': {'env': 'shared/private/full.env', 'dsh': 'yitong-uap-full-dsh',
             'units': ['yitong-uap-full-worker', 'yitong-uap-full-temporal-worker', 'yitong-uap-full-dsh']},
    'api': {'units': ['yitong-uap-api']},
}
DIGEST = re.compile(r'^[0-9a-f]{16}$')


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def backup(path: Path, stamp: str) -> Path:
    target = path.with_name(path.name + '.bak-' + stamp)
    shutil.copy2(path, target)
    return target


def release_of(path: str | Path | None) -> Path | None:
    """Release directory for a working directory such as <root>/releases/<name>/platform/worker."""
    if not path:
        return None
    path = Path(path)
    for candidate in [path, *path.parents]:
        if candidate.parent.name == 'releases':
            return candidate
    parts = path.parts
    if 'platform' in parts:
        return Path(*parts[:parts.index('platform')])
    return path


class Units:
    """Effective unit configuration: from systemd (production) or from unit files and drop-ins (rehearsal)."""

    def __init__(self, directory: Path, source: str):
        self.directory, self.source = directory, source

    def files(self, unit: str) -> list[Path]:
        base = self.directory / f'{unit}.service'
        drop = self.directory / f'{unit}.service.d'
        return ([base] if base.exists() else []) + (sorted(drop.glob('*.conf')) if drop.is_dir() else [])

    def show(self, unit: str) -> dict:
        if self.source == 'systemd':
            out = subprocess.run(['systemctl', 'show', f'{unit}.service', '-p', 'WorkingDirectory', '-p', 'ExecStart',
                                  '-p', 'Environment', '-p', 'DropInPaths', '-p', 'LoadState'],
                                 capture_output=True, text=True, check=True).stdout
            raw = dict(line.split('=', 1) for line in out.splitlines() if '=' in line)
            if raw.get('LoadState') == 'not-found':
                return {'exists': False}
            argv = re.search(r'argv\[\]=([^;]*);', raw.get('ExecStart', ''))
            return {'exists': True, 'WorkingDirectory': raw.get('WorkingDirectory') or None,
                    'ExecStart': shlex.split(argv.group(1)) if argv else [],
                    'Environment': dict(item.split('=', 1) for item in shlex.split(raw.get('Environment', '')) if '=' in item),
                    'DropIns': raw.get('DropInPaths', '').split()}
        files = self.files(unit)
        if not files:
            return {'exists': False}
        state = {'exists': True, 'WorkingDirectory': None, 'ExecStart': [], 'Environment': {}, 'DropIns': [str(f) for f in files[1:]]}
        for path in files:
            for line in path.read_text().splitlines():
                key, _, value = line.partition('=')
                if key == 'WorkingDirectory':
                    state['WorkingDirectory'] = value
                elif key == 'ExecStart':
                    state['ExecStart'] = shlex.split(value) if value else []
                elif key == 'Environment':
                    state['Environment'].update(item.split('=', 1) for item in shlex.split(value) if '=' in item)
        return state

    def next_dropin(self, unit: str, label: str) -> Path:
        """A drop-in name that sorts after every existing one, following the release drop-in convention."""
        drop = self.directory / f'{unit}.service.d'
        longest = max([len(re.match(r'z*', p.name).group(0)) for p in drop.glob('*.conf')] + [0]) if drop.is_dir() else 0
        return drop / ('z' * (longest + 1) + '-' + label + '.conf')


class Tool:
    def __init__(self, root: Path, systemctl: bool, units: Path = Path('/etc/systemd/system'), unit_source: str = 'systemd'):
        self.root = root
        self.units = Units(units, unit_source)
        self.base = root / 'runtime' / 'orchestration'
        self.systemctl = systemctl
        self.node = os.environ.get('UAP_ORCHESTRATION_NODE') or str(root / NODE_REL)

    # ---------- helpers ----------
    def run(self, args, **kw):
        print('+', ' '.join(map(str, args)), flush=True, file=sys.stderr)
        return subprocess.run(args, check=True, **kw)

    def history(self) -> list:
        path = self.base / 'history.json'
        return json.loads(path.read_text()) if path.exists() else []

    def record(self, entry) -> None:
        items = self.history() + [entry]
        tmp = self.base / 'history.json.tmp'
        tmp.write_text(json.dumps(items, indent=2) + '\n'); os.replace(tmp, self.base / 'history.json')

    def current(self) -> str | None:
        link = self.base / 'current'
        return os.readlink(link) if link.is_symlink() else None

    def set_current(self, digest: str | None) -> None:
        link = self.base / 'current'
        if digest is None:
            if link.is_symlink():
                link.unlink()
            return
        tmp = self.base / 'current.tmp'
        if tmp.is_symlink() or tmp.exists():
            tmp.unlink()
        tmp.symlink_to(digest, target_is_directory=True); os.replace(tmp, link)

    @staticmethod
    def lock_files(source: Path):
        collab = source / 'platform' / 'collaboration'
        lock_path, npm_lock = collab / 'orchestration.lock.json', collab / 'dsh-runtime' / 'package-lock.json'
        if not lock_path.is_file() or not npm_lock.is_file():
            raise SystemExit(f'{source} has no orchestration.lock.json / dsh-runtime/package-lock.json; it predates the lock')
        return collab, lock_path, npm_lock

    @classmethod
    def digest_of(cls, source: Path) -> str:
        _, lock_path, npm_lock = cls.lock_files(source)
        return hashlib.sha256(lock_path.read_bytes() + b'\0' + npm_lock.read_bytes()).hexdigest()[:16]

    @classmethod
    def digest_or_none(cls, source: Path | None) -> str | None:
        try:
            return cls.digest_of(source) if source else None
        except SystemExit:
            return None

    def superagent_tarball(self, lock) -> Path:
        commit = lock['superagent']['commit']; repo = lock['superagent']['repo']
        cache = self.root / 'cache' / f'superagent-{commit[:7]}.tar.gz'
        if not cache.exists():
            url = f'https://codeload.github.com/{repo}/tar.gz/{commit}'
            tmp = cache.with_suffix('.partial')
            # Same direct fetch as full-platform-bootstrap.py; the extracted top directory is then checked against the commit.
            self.run(['curl', '--noproxy', '*', '--fail', '-L', '--connect-timeout', '15', '--max-time', '300', '-sS', url, '-o', str(tmp)])
            os.replace(tmp, cache)
        return cache

    @staticmethod
    def extract_superagent(tarball: Path, destination: Path, commit: str) -> None:
        with tarfile.open(tarball) as archive:
            members = archive.getmembers()
            tops = {m.name.split('/', 1)[0] for m in members}
            # codeload names the top directory <repo>-<full commit>; this binds the bytes to the pinned commit.
            if len(tops) != 1 or not next(iter(tops)).endswith('-' + commit):
                raise SystemExit(f'{tarball} does not contain commit {commit} (top directory {sorted(tops)})')
            for member in members:
                parts = member.name.split('/', 1)
                if len(parts) < 2 or not parts[1]:
                    continue
                member.name = parts[1]
                archive.extract(member, destination, filter='data')

    # ---------- consumers ----------
    def consumer_releases(self, name: str) -> dict:
        return {unit: release_of(self.units.show(unit).get('WorkingDirectory')) for unit in CONSUMERS[name]['units']}

    def adopted(self) -> dict:
        current = str(self.base / 'current')
        state = {}
        env = self.root / CONSUMERS['full']['env']
        if env.exists():
            state['full'] = f'UAP_DSH_ROOT={current}/dsh' in env.read_text().splitlines()
        api = self.units.show('yitong-uap-api')
        if api.get('exists'):
            state['api'] = api['Environment'].get('UAP_DSH_ROOT') == f'{current}/dsh'
        return state

    def adopt_env(self, stamp: str) -> Path:
        """Point full.env at runtime/orchestration/current. Returns the backup file."""
        current = self.base / 'current'
        env = self.root / CONSUMERS['full']['env']
        saved = backup(env, stamp)
        values = [l for l in env.read_text().splitlines() if not l.startswith(('UAP_DSH_ROOT=', 'UAP_SUPERAGENT_ROOT='))]
        values += [f'UAP_DSH_ROOT={current}/dsh', f'UAP_SUPERAGENT_ROOT={current}/superagent']
        env.write_text('\n'.join(values) + '\n'); env.chmod(0o600)
        return saved

    def dsh_execstart(self, host: str) -> str:
        loader = self.base / 'current' / 'dsh' / 'node_modules' / 'tsx' / 'dist' / 'loader.mjs'
        return shlex.join([self.node, '--import', str(loader), host])

    def adopt(self, name: str) -> list[Path]:
        if not (self.base / 'current').is_symlink():
            raise SystemExit('switch to an installed runtime first (no current pointer yet)')
        stamp = now().replace(':', ''); written = []
        if name == 'full':
            self.adopt_env(stamp)
            unit = CONSUMERS['full']['dsh']; state = self.units.show(unit)
            host = next((a for a in state.get('ExecStart', []) if a.endswith('host.mjs')), None)
            if not host:
                raise SystemExit(f'cannot find host.mjs in the effective ExecStart of {unit}')
            path = self.units.next_dropin(unit, 'orchestration-runtime'); path.parent.mkdir(exist_ok=True)
            path.write_text(f'[Service]\nExecStart=\nExecStart={self.dsh_execstart(host)}\n'); written.append(path)
        else:
            path = self.units.next_dropin('yitong-uap-api', 'orchestration-runtime'); path.parent.mkdir(exist_ok=True)
            path.write_text(f'[Service]\nEnvironment=UAP_DSH_ROOT={self.base / "current"}/dsh\n'); written.append(path)
        if self.systemctl:
            self.run(['systemctl', 'daemon-reload'])
        print(f'{name} now follows {self.base / "current"}; restart it (or run switch) to take effect', file=sys.stderr)
        return written

    def check_consumers(self, digest: str) -> list[str]:
        consumers = [name for name, on in self.adopted().items() if on]
        for name in consumers:  # refuse instead of starting code against a runtime it does not pin
            for unit, release in self.consumer_releases(name).items():
                if self.digest_or_none(release) != digest:
                    raise SystemExit(f'{unit} runs {release}, whose lock does not match {digest}; activate the matching release first')
        return consumers

    # ---------- commands ----------
    def install(self, source: Path) -> str:
        collab, lock_path, npm_lock = self.lock_files(source)
        lock = json.loads(lock_path.read_text())
        digest = self.digest_of(source)
        target = self.base / digest
        if (target / 'RECEIPT.json').exists():
            receipt = json.loads((target / 'RECEIPT.json').read_text())
            print(f'runtime {digest} already installed (contract tests {receipt["contractTests"]})', file=sys.stderr)
            return digest
        self.base.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=digest + '.', dir=self.base))
        staging.chmod(0o755)  # mkdtemp creates 0700; service users must be able to read the runtime
        try:
            dsh = staging / 'dsh'; dsh.mkdir()
            shutil.copy2(collab / 'dsh-runtime' / 'package.json', dsh / 'package.json')
            shutil.copy2(npm_lock, dsh / 'package-lock.json')
            npm = str(Path(self.node).with_name('npm'))
            env = dict(os.environ, PATH=str(Path(self.node).parent) + os.pathsep + os.environ.get('PATH', ''),
                       npm_config_cache=str(self.root / 'cache' / 'npm'), npm_config_audit='false', npm_config_fund='false')
            self.run([npm if Path(npm).exists() else 'npm', 'ci', '--ignore-scripts'], cwd=dsh, env=env, stdout=sys.stderr)
            superagent = staging / 'superagent'; superagent.mkdir()
            self.extract_superagent(self.superagent_tarball(lock), superagent, lock['superagent']['commit'])
            (superagent / 'node_modules').symlink_to('../dsh/node_modules', target_is_directory=True)
            test_env = dict(env, UAP_DSH_ROOT=str(dsh), UAP_SUPERAGENT_ROOT=str(superagent))
            state = self.root / 'shared' / 'data' / 'dsh' / 'superagent.sqlite'
            if state.exists():
                test_env['UAP_PREVIOUS_STATE_DB'] = str(state)  # the test opens a copy only
            loader = dsh / 'node_modules' / 'tsx' / 'dist' / 'loader.mjs'
            result = subprocess.run([self.node, '--import', str(loader), '--test', str(collab / 'tests' / 'orchestration.contract.test.mjs')],
                                    cwd=collab, env=test_env, capture_output=True, text=True, timeout=600)
            (staging / 'contract-tests.log').write_text(result.stdout + result.stderr)
            passed = result.returncode == 0
            receipt = {'digest': digest, 'installedAt': now(), 'source': str(source), 'lock': lock,
                       'lockSha256': hashlib.sha256(lock_path.read_bytes()).hexdigest(),
                       'packageLockSha256': hashlib.sha256(npm_lock.read_bytes()).hexdigest(),
                       'previousStateDbChecked': 'UAP_PREVIOUS_STATE_DB' in test_env,
                       'contractTests': 'PASSED' if passed else 'FAILED', 'contractTestLog': 'contract-tests.log'}
            (staging / 'RECEIPT.json').write_text(json.dumps(receipt, indent=2) + '\n')
            if not passed:
                failed = self.base / ('failed-' + digest + '-' + now().replace(':', ''))
                os.replace(staging, failed)
                print(result.stdout[-4000:], result.stderr[-2000:], file=sys.stderr)
                raise SystemExit(f'contract tests failed; kept for inspection at {failed}; nothing was switched')
            for path in staging.rglob('*'):  # read-only once verified
                if not path.is_symlink():
                    path.chmod(path.stat().st_mode & ~0o222)
            os.replace(staging, target)
        except BaseException:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            raise
        print(f'installed runtime {digest}; contract tests PASSED; not switched', file=sys.stderr)
        return digest

    def switch(self, digest: str, restart: bool, reason: str = 'switch') -> list[str]:
        if not DIGEST.match(digest):
            raise SystemExit('digest must be 16 hex characters')
        target = self.base / digest
        receipt = json.loads((target / 'RECEIPT.json').read_text()) if (target / 'RECEIPT.json').exists() else None
        if not receipt or receipt.get('contractTests') != 'PASSED':
            raise SystemExit(f'runtime {digest} is not installed with passing contract tests')
        consumers = self.check_consumers(digest)
        state = self.root / 'shared' / 'data' / 'dsh' / 'superagent.sqlite'
        if state.exists():
            (self.base / 'backups').mkdir(exist_ok=True)
            shutil.copy2(state, self.base / 'backups' / f'{now().replace(":", "")}-superagent.sqlite')
        previous = self.current()
        self.set_current(digest)
        self.record({'at': now(), 'from': previous, 'to': digest, 'reason': reason, 'consumers': consumers})
        print(f'current: {previous} -> {digest}', file=sys.stderr)
        if restart and self.systemctl:
            for name in consumers:
                for unit in CONSUMERS[name]['units']:
                    self.run(['systemctl', 'restart', unit + '.service'])
        elif consumers:
            print('restart skipped; restart', ', '.join(u for n in consumers for u in CONSUMERS[n]['units']), file=sys.stderr)
        return consumers

    def rollback(self, restart: bool) -> None:
        current = self.current()
        for entry in reversed(self.history()):
            if entry['to'] == current and entry['from']:
                self.switch(entry['from'], restart, reason='rollback')
                return
        raise SystemExit('no previous runtime in history')

    def status(self) -> dict:
        items = []
        for path in sorted(self.base.iterdir()) if self.base.exists() else []:
            if DIGEST.match(path.name) and (path / 'RECEIPT.json').exists():
                receipt = json.loads((path / 'RECEIPT.json').read_text())
                items.append({'digest': path.name, 'contractTests': receipt['contractTests'], 'installedAt': receipt['installedAt'],
                              'runtimeId': receipt['lock']['runtimeId'], 'superagent': receipt['lock']['superagent']['commit'][:7]})
        consumers = {}
        for name in CONSUMERS:
            consumers[name] = {unit: {'release': str(release) if release else None, 'lockDigest': self.digest_or_none(release)}
                               for unit, release in self.consumer_releases(name).items()}
        return {'current': self.current(), 'runtimes': items, 'adopted': self.adopted(), 'consumers': consumers}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, default=Path('/opt/yitong-uap/full'))
    parser.add_argument('--no-systemctl', action='store_true', help='never call systemctl (local rehearsal)')
    parser.add_argument('--units', type=Path, default=Path('/etc/systemd/system'), help='systemd unit directory')
    parser.add_argument('--unit-source', choices=['systemd', 'files'], default='systemd',
                        help='read effective unit settings from systemd (default) or from unit files and drop-ins (rehearsal)')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('install'); p.add_argument('--source', type=Path, required=True)
    sub.add_parser('status')
    p = sub.add_parser('adopt'); p.add_argument('consumer', choices=sorted(CONSUMERS))
    p = sub.add_parser('switch'); p.add_argument('digest'); p.add_argument('--no-restart', action='store_true')
    p = sub.add_parser('rollback'); p.add_argument('--no-restart', action='store_true')
    args = parser.parse_args(argv)
    tool = Tool(args.root, systemctl=not args.no_systemctl, units=args.units, unit_source=args.unit_source)
    if args.command == 'install':
        print(tool.install(args.source.resolve()))
    elif args.command == 'status':
        print(json.dumps(tool.status(), indent=2))
    elif args.command == 'adopt':
        tool.adopt(args.consumer)
    elif args.command == 'switch':
        tool.switch(args.digest, restart=not args.no_restart)
    elif args.command == 'rollback':
        tool.rollback(restart=not args.no_restart)
    return 0


if __name__ == '__main__':
    sys.exit(main())
