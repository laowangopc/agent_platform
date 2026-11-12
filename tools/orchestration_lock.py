"""Maintain platform/collaboration/orchestration.lock.json, the single source of pinned Harness / Super-agent versions.

  check            validate lock, derived package.json, package-lock.json and adapter directories (CI)
  set NAME=VER...  pin npm packages (e.g. @deepseek-ai/dsh-sdk-minimal=0.2.2-rc.1), regenerate package.json and package-lock.json
  set-superagent COMMIT [--adapter NAME]
  upstream         report newer upstream releases without changing anything (JSON; exit 0)

Only `set` and `set-superagent` write files. Nothing here deploys or touches a server.
"""
from __future__ import annotations
import argparse, json, re, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COLLAB = ROOT / 'platform' / 'collaboration'
LOCK = COLLAB / 'orchestration.lock.json'
RUNTIME = COLLAB / 'dsh-runtime'
EXACT = re.compile(r'^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$')
COMMIT = re.compile(r'^[0-9a-f]{40}$')
ADAPTER = re.compile(r'^[a-z0-9][a-z0-9.-]{0,63}$')


def load(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def write(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def problems() -> list[str]:
    found: list[str] = []
    lock = load(LOCK)
    if lock.get('schemaVersion') != 1:
        found.append('lock schemaVersion must be 1')
    harness, superagent = lock.get('harness', {}), lock.get('superagent', {})
    packages = harness.get('packages', {})
    for name, version in packages.items():
        if not EXACT.match(str(version)):
            found.append(f'{name} must be pinned to an exact version, got {version!r}')
    for key, section in (('harness', harness), ('superagent', superagent)):
        name = section.get('adapter', '')
        if not ADAPTER.match(name):
            found.append(f'{key}.adapter invalid: {name!r}')
        elif not (COLLAB / 'adapters' / name / 'index.mjs').is_file():
            found.append(f'{key}.adapter directory missing: adapters/{name}/index.mjs')
    if not COMMIT.match(str(superagent.get('commit', ''))):
        found.append('superagent.commit must be a full 40-character commit hash')
    # Adapter names mark the first upstream version they support; the contract tests decide whether a
    # newer pin still fits the same adapter. A new adapter directory is needed only when they fail.
    sdk = packages.get('@deepseek-ai/dsh-sdk-minimal', '')
    if sdk and not str(lock.get('runtimeId', '')).startswith(f'deepseek-harness@{sdk}/'):
        found.append(f'runtimeId must start with deepseek-harness@{sdk}/')
    try:
        manifest = load(RUNTIME / 'package.json')
        if manifest.get('dependencies') != packages:
            found.append('dsh-runtime/package.json dependencies differ from lock; run: python tools/orchestration_lock.py set')
        npm_lock = load(RUNTIME / 'package-lock.json')
        root = npm_lock.get('packages', {}).get('', {}).get('dependencies')
        if root != packages:
            found.append('dsh-runtime/package-lock.json root dependencies differ from lock; regenerate it')
        for name, version in packages.items():
            installed = npm_lock.get('packages', {}).get('node_modules/' + name, {}).get('version')
            if installed != version:
                found.append(f'package-lock.json resolves {name} to {installed}, lock pins {version}')
        nested = sorted(k for k in npm_lock.get('packages', {}) if k.count('node_modules/@deepseek-ai/') > 1)
        if nested:
            found.append('package-lock.json installs duplicate nested upstream copies (mixed release set): ' + ', '.join(nested[:5]))
    except FileNotFoundError as error:
        found.append(f'missing {error.filename}')
    return found


def regenerate(lock) -> None:
    write(RUNTIME / 'package.json', {
        'name': 'uap-dsh-runtime', 'private': True, 'type': 'module',
        'description': 'Generated from ../orchestration.lock.json by tools/orchestration_lock.py; do not edit by hand.',
        'dependencies': dict(lock['harness']['packages'])})
    # Resolve from scratch: a new upstream release may move shared peers (e.g. @deepseek-ai/cordis),
    # and reusing the previous tree makes npm reject the new pins.
    (RUNTIME / 'package-lock.json').unlink(missing_ok=True)
    subprocess.run(['npm', 'install', '--package-lock-only', '--ignore-scripts', '--no-audit', '--no-fund'], cwd=RUNTIME, check=True)


def npm_tags(name: str) -> dict:
    out = subprocess.run(['npm', 'view', name, 'dist-tags', '--json'], capture_output=True, text=True, timeout=60)
    return json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else {}


def npm_versions(name: str) -> list[str]:
    out = subprocess.run(['npm', 'view', name, 'versions', '--json'], capture_output=True, text=True, timeout=60)
    value = json.loads(out.stdout) if out.returncode == 0 and out.stdout.strip() else []
    return value if isinstance(value, list) else [value]


def upstream() -> dict:
    lock = load(LOCK)
    report = {'harness': {}, 'superagent': {}}
    for name, pinned in lock['harness']['packages'].items():
        if not name.startswith('@deepseek-ai/'):
            continue
        tags = npm_tags(name)
        report['harness'][name] = {'pinned': pinned, 'tags': tags,
                                   'newer': sorted({v for t, v in tags.items() if t in ('alpha', 'next') and v != pinned})}
    # Harness packages are released together; mixing versions installs duplicate nested copies.
    # Suggest the newest version that every pinned @deepseek-ai package has published.
    names = [n for n in lock['harness']['packages'] if n.startswith('@deepseek-ai/')]
    order = npm_versions('@deepseek-ai/dsh-sdk-minimal')
    common = set(order)
    for name in names:
        common &= set(npm_versions(name))
    pinned_sdk = lock['harness']['packages'].get('@deepseek-ai/dsh-sdk-minimal')
    later = [v for v in order if v in common and pinned_sdk in order and order.index(v) > order.index(pinned_sdk)]
    report['harnessConsistentCandidate'] = later[-1] if later else None
    repo = lock['superagent']['repo']
    out = subprocess.run(['git', 'ls-remote', f'https://github.com/{repo}', 'HEAD', 'refs/tags/*'],
                         capture_output=True, text=True, timeout=60)
    refs = dict(reversed(line.split('\t')) for line in out.stdout.splitlines() if '\t' in line)
    head = refs.get('HEAD')
    report['superagent'] = {'pinned': lock['superagent']['commit'], 'head': head,
                            'tags': {k.removeprefix('refs/tags/'): v for k, v in refs.items() if k.startswith('refs/tags/')},
                            'newer': bool(head and head != lock['superagent']['commit'])}
    report['updateAvailable'] = bool(report['harnessConsistentCandidate']) or report['superagent']['newer']
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('check')
    pin = sub.add_parser('set'); pin.add_argument('pins', nargs='*', help='NAME=VERSION')
    sa = sub.add_parser('set-superagent'); sa.add_argument('commit'); sa.add_argument('--adapter')
    sub.add_parser('upstream')
    args = parser.parse_args(argv)
    if args.command == 'check':
        found = problems()
        for item in found:
            print('FAIL', item)
        print('OK' if not found else f'{len(found)} problem(s)')
        return 1 if found else 0
    if args.command == 'upstream':
        print(json.dumps(upstream(), indent=2, ensure_ascii=False))
        return 0
    lock = load(LOCK)
    if args.command == 'set':
        for pin_value in args.pins:
            name, _, version = pin_value.partition('=')
            if not EXACT.match(version):
                parser.error(f'exact version required: {pin_value}')
            lock['harness']['packages'][name] = version
        sdk = lock['harness']['packages']['@deepseek-ai/dsh-sdk-minimal']
        lock['runtimeId'] = re.sub(r'^deepseek-harness@[^/]+/', f'deepseek-harness@{sdk}/', lock['runtimeId'])
        write(LOCK, lock)
        regenerate(lock)
    elif args.command == 'set-superagent':
        if not COMMIT.match(args.commit):
            parser.error('full 40-character commit required')
        lock['superagent']['commit'] = args.commit
        if args.adapter:
            lock['superagent']['adapter'] = args.adapter
        write(LOCK, lock)
    found = problems()
    for item in found:
        print('FAIL', item)
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main())
