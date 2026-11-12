"""Immutable, digest-addressed Harness / Super-agent runtimes with pointer switch and rollback.

Layout (under --root, default /opt/yitong-uap/full):
  runtime/orchestration/<digest>/dsh/            npm ci of platform/collaboration/dsh-runtime (read-only)
  runtime/orchestration/<digest>/superagent/     pinned Super-agent source; node_modules -> ../dsh/node_modules
  runtime/orchestration/<digest>/RECEIPT.json    lock, versions, contract-test result
  runtime/orchestration/current -> <digest>      the only thing a switch changes
  runtime/orchestration/history.json             every switch, for rollback

Commands:
  install --source <release>      build the runtime the release's orchestration.lock.json pins; run contract tests
  status                          current digest, installed runtimes, adopted consumers
  adopt full|api                  one-time: point a consumer at runtime/orchestration/current (backs up files)
  switch <digest> [--no-restart]  verify adopted consumers' code pins the same lock, flip pointer, restart them
  rollback [--no-restart]         switch back to the previous digest in history

The legacy runtime/dsh and runtime/upstream directories are never modified. A consumer keeps using them
until it is adopted. Adapters refuse to start when code and runtime pins differ; nothing degrades silently.
"""
from __future__ import annotations
import argparse, datetime, hashlib, json, os, re, shutil, subprocess, sys, tarfile, tempfile
from pathlib import Path

NODE_REL = 'toolchain/node-v24.11.1-linux-x64/bin/node'
UNITS = {
    'full': {'env': 'shared/private/full.env', 'dshUnit': 'yitong-uap-full-dsh.service',
             'restart': ['yitong-uap-full-worker', 'yitong-uap-full-temporal-worker', 'yitong-uap-full-dsh']},
    'api': {'unit': 'yitong-uap-api.service', 'restart': ['yitong-uap-api']},
}
DIGEST = re.compile(r'^[0-9a-f]{16}$')


class Tool:
    def __init__(self, root: Path, systemctl: bool, units: Path = Path('/etc/systemd/system')):
        self.root = root
        self.units = units
        self.base = root / 'runtime' / 'orchestration'
        self.systemctl = systemctl
        self.node = os.environ.get('UAP_ORCHESTRATION_NODE') or str(root / NODE_REL)

    # ---------- helpers ----------
    def run(self, args, **kw):
        print('+', ' '.join(map(str, args)), flush=True)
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

    def superagent_tarball(self, lock) -> Path:
        commit = lock['superagent']['commit']; repo = lock['superagent']['repo']
        cache = self.root / 'cache' / f'superagent-{commit[:7]}.tar.gz'
        if not cache.exists():
            url = f'https://codeload.github.com/{repo}/tar.gz/{commit}'
            print('download', url, flush=True)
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

    # ---------- commands ----------
    def install(self, source: Path) -> str:
        collab, lock_path, npm_lock = self.lock_files(source)
        lock = json.loads(lock_path.read_text())
        digest = self.digest_of(source)
        target = self.base / digest
        if (target / 'RECEIPT.json').exists():
            receipt = json.loads((target / 'RECEIPT.json').read_text())
            print(f'runtime {digest} already installed (contract tests {receipt["contractTests"]})')
            return digest
        self.base.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=digest + '.', dir=self.base))
        try:
            dsh = staging / 'dsh'; dsh.mkdir()
            shutil.copy2(collab / 'dsh-runtime' / 'package.json', dsh / 'package.json')
            shutil.copy2(npm_lock, dsh / 'package-lock.json')
            npm = str(Path(self.node).with_name('npm'))
            env = dict(os.environ, PATH=str(Path(self.node).parent) + os.pathsep + os.environ.get('PATH', ''),
                       npm_config_cache=str(self.root / 'cache' / 'npm'), npm_config_audit='false', npm_config_fund='false')
            self.run([npm if Path(npm).exists() else 'npm', 'ci', '--ignore-scripts'], cwd=dsh, env=env)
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
                       'contractTests': 'PASSED' if passed else 'FAILED', 'contractTestLog': 'contract-tests.log'}
            (staging / 'RECEIPT.json').write_text(json.dumps(receipt, indent=2) + '\n')
            if not passed:
                failed = self.base / ('failed-' + digest + '-' + now().replace(':', ''))
                os.replace(staging, failed)
                print(result.stdout[-4000:], result.stderr[-2000:])
                raise SystemExit(f'contract tests failed; kept for inspection at {failed}; nothing was switched')
            for path in staging.rglob('*'):  # read-only once verified
                if not path.is_symlink():
                    path.chmod(path.stat().st_mode & ~0o222)
            os.replace(staging, target)
        except BaseException:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            raise
        print(f'installed runtime {digest}; contract tests PASSED; not switched')
        return digest

    def consumer_source(self, name: str) -> Path | None:
        """Release directory whose code a consumer runs (from its systemd unit)."""
        unit = self.units / (UNITS[name].get('dshUnit') or UNITS[name]['unit'])
        if not unit.exists():
            return None
        for line in unit.read_text().splitlines():
            if line.startswith('WorkingDirectory='):
                path = Path(line.split('=', 1)[1])
                return path.parent.parent if path.name == 'collaboration' else path
        return None

    def adopted(self) -> dict:
        state = {}
        env = self.root / UNITS['full']['env']
        current = str(self.base / 'current')
        if env.exists():
            state['full'] = f'UAP_DSH_ROOT={current}/dsh' in env.read_text().splitlines()
        unit = self.units / UNITS['api']['unit']
        if unit.exists():
            state['api'] = f'Environment=UAP_DSH_ROOT={current}/dsh' in unit.read_text().splitlines()
        return state

    def adopt(self, name: str) -> None:
        current = self.base / 'current'
        if not current.is_symlink():
            raise SystemExit('switch to an installed runtime first (no current pointer yet)')
        stamp = now().replace(':', '')
        if name == 'full':
            env = self.root / UNITS['full']['env']
            backup(env, stamp)
            values = [l for l in env.read_text().splitlines() if not l.startswith(('UAP_DSH_ROOT=', 'UAP_SUPERAGENT_ROOT='))]
            values += [f'UAP_DSH_ROOT={current}/dsh', f'UAP_SUPERAGENT_ROOT={current}/superagent']
            env.write_text('\n'.join(values) + '\n'); env.chmod(0o600)
            unit = self.units / UNITS['full']['dshUnit']; backup(unit, stamp)
            text = re.sub(r'--import \S*/tsx/dist/loader\.mjs', f'--import {current}/dsh/node_modules/tsx/dist/loader.mjs', unit.read_text())
            unit.write_text(text)
        else:
            unit = self.units / UNITS['api']['unit']; backup(unit, stamp)
            text = re.sub(r'^Environment=UAP_DSH_ROOT=.*$', f'Environment=UAP_DSH_ROOT={current}/dsh', unit.read_text(), flags=re.M)
            unit.write_text(text)
        if self.systemctl:
            self.run(['systemctl', 'daemon-reload'])
        print(f'{name} now follows {current}; restart it (or run switch) to take effect')

    def switch(self, digest: str, restart: bool, reason: str = 'switch') -> None:
        if not DIGEST.match(digest):
            raise SystemExit('digest must be 16 hex characters')
        target = self.base / digest
        receipt = json.loads((target / 'RECEIPT.json').read_text()) if (target / 'RECEIPT.json').exists() else None
        if not receipt or receipt.get('contractTests') != 'PASSED':
            raise SystemExit(f'runtime {digest} is not installed with passing contract tests')
        consumers = [name for name, on in self.adopted().items() if on]
        for name in consumers:  # refuse instead of starting code against a runtime it does not pin
            source = self.consumer_source(name)
            if source is None or self.digest_of(source) != digest:
                raise SystemExit(f'{name} runs {source}, whose lock does not match {digest}; activate the matching release first')
        state = self.root / 'shared' / 'data' / 'dsh' / 'superagent.sqlite'
        if state.exists():
            (self.base / 'backups').mkdir(exist_ok=True)
            shutil.copy2(state, self.base / 'backups' / f'{now().replace(":", "")}-superagent.sqlite')
        previous = self.current()
        tmp = self.base / 'current.tmp'
        if tmp.is_symlink() or tmp.exists():
            tmp.unlink()
        tmp.symlink_to(digest, target_is_directory=True); os.replace(tmp, self.base / 'current')
        self.record({'at': now(), 'from': previous, 'to': digest, 'reason': reason, 'consumers': consumers})
        print(f'current: {previous} -> {digest}')
        if restart and self.systemctl:
            for name in consumers:
                for service in UNITS[name]['restart']:
                    self.run(['systemctl', 'restart', service + '.service'])
        elif consumers:
            print('restart skipped; restart', ', '.join(s for n in consumers for s in UNITS[n]['restart']))

    def rollback(self, restart: bool) -> None:
        current = self.current()
        for entry in reversed(self.history()):
            if entry['to'] == current and entry['from']:
                return self.switch(entry['from'], restart, reason='rollback')
        raise SystemExit('no previous runtime in history')

    def status(self) -> None:
        items = []
        for path in sorted(self.base.iterdir()) if self.base.exists() else []:
            if DIGEST.match(path.name) and (path / 'RECEIPT.json').exists():
                receipt = json.loads((path / 'RECEIPT.json').read_text())
                items.append({'digest': path.name, 'contractTests': receipt['contractTests'], 'installedAt': receipt['installedAt'],
                              'runtimeId': receipt['lock']['runtimeId'], 'superagent': receipt['lock']['superagent']['commit'][:7]})
        print(json.dumps({'current': self.current(), 'runtimes': items, 'adopted': self.adopted()}, indent=2))


def now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def backup(path: Path, stamp: str) -> None:
    shutil.copy2(path, path.with_name(path.name + '.bak-' + stamp))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--root', type=Path, default=Path('/opt/yitong-uap/full'))
    parser.add_argument('--no-systemctl', action='store_true', help='never call systemctl (local rehearsal)')
    parser.add_argument('--units', type=Path, default=Path('/etc/systemd/system'), help='systemd unit directory')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('install'); p.add_argument('--source', type=Path, required=True)
    sub.add_parser('status')
    p = sub.add_parser('adopt'); p.add_argument('consumer', choices=sorted(UNITS))
    p = sub.add_parser('switch'); p.add_argument('digest'); p.add_argument('--no-restart', action='store_true')
    p = sub.add_parser('rollback'); p.add_argument('--no-restart', action='store_true')
    args = parser.parse_args(argv)
    tool = Tool(args.root, systemctl=not args.no_systemctl, units=args.units)
    if args.command == 'install':
        tool.install(args.source.resolve())
    elif args.command == 'status':
        tool.status()
    elif args.command == 'adopt':
        tool.adopt(args.consumer)
    elif args.command == 'switch':
        tool.switch(args.digest, restart=not args.no_restart)
    elif args.command == 'rollback':
        tool.rollback(restart=not args.no_restart)
    return 0


if __name__ == '__main__':
    sys.exit(main())
