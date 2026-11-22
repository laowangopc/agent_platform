"""Deploy the orchestration lock/adapters to the platform host, one confirmed step at a time.

Run on the operator workstation that already deploys this platform (SSH through tools/shared_host_deploy.py):

  python tools/deploy_orchestration.py inspect                 read-only; send the output for review first
  python tools/deploy_orchestration.py stage                   new release = live Worker release + the manifest files
  python tools/deploy_orchestration.py install                 install runtime, contract + Worker Harness tests; no switch
  python tools/deploy_orchestration.py switch --confirm NAME   maintenance window; restores automatically on failure
  python tools/deploy_orchestration.py rollback --confirm NAME

Every step writes its JSON result, and for switch/rollback the before/after audit of other business containers,
under D:/CodexRuntime/yitong-universal-agent-platform/orchestration-adapters-20261112/.
Only UAP-owned paths and the three full-platform Harness services change; yitong-uap-api and runtime/dsh are untouched.
"""
from __future__ import annotations
import argparse, hashlib, io, json, shlex, sys, tarfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
PROJECT = TOOLS.parent
MANIFEST = PROJECT / 'legacy' / 'orchestration-overlay-20261112.json'
REMOTE_ROOT = '/opt/yitong-uap/full'
REMOTE_DIR = REMOTE_ROOT + '/incoming/orchestration'
REMOTE_FILES = ['server/orchestration_deploy_remote.py', 'server/orchestration-runtime.py']


def local(project: Path, release_path: str) -> Path:
    """Manifest paths name files in the live release layout, where these tools still live under server/; in this
    repository that directory moved to legacy/ (2026-11-22)."""
    return project / ('legacy/' + release_path[len('server/'):] if release_path.startswith('server/') else release_path)


def load_manifest(project: Path = PROJECT, manifest: Path = MANIFEST) -> dict:
    value = json.loads(manifest.read_text(encoding='utf-8'))
    bad = []
    for item in value['files']:
        path = local(project, item['path'])
        actual = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        if actual != item['sha256']:
            bad.append({'path': item['path'], 'expected': item['sha256'], 'local': actual})
    if bad:
        raise SystemExit('local checkout does not match the overlay manifest; check out the reviewed commit first: '
                         + json.dumps(bad, ensure_ascii=False))
    return value


def build_overlay(manifest: dict, project: Path, output: Path) -> Path:
    """Deterministic tar of exactly the manifest files (fixed mode/mtime), verified against the manifest."""
    with tarfile.open(output, 'w:gz') as package:
        for item in sorted(manifest['files'], key=lambda i: i['path']):
            raw = local(project, item['path']).read_bytes()
            info = tarfile.TarInfo(item['path']); info.size = len(raw); info.mode = 0o644; info.mtime = 0
            package.addfile(info, io.BytesIO(raw))
    return output


def compare_audit(before: dict, after: dict) -> dict:
    """Other business containers (non yitong-uap-*) and their Caddy configs must be identical before and after."""
    key = lambda c: c['name']
    stable = lambda c: {k: c[k] for k in ('id', 'image', 'imageId', 'state', 'startedAt', 'restartCount', 'ports', 'networks', 'mounts')}
    b = {key(c): stable(c) for c in before['containers']}; a = {key(c): stable(c) for c in after['containers']}
    changed = sorted(n for n in set(b) | set(a) if b.get(n) != a.get(n))
    return {'containers': len(b), 'unchanged': not changed and before['configs'] == after['configs'], 'changed': changed,
            'configsUnchanged': before['configs'] == after['configs']}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('command', choices=['inspect', 'stage', 'install', 'switch', 'rollback'])
    parser.add_argument('--confirm', help='release name, required for switch and rollback')
    args = parser.parse_args(argv)

    sys.path.insert(0, str(TOOLS))
    from shared_host_deploy import connect, run, audit, write, RUNTIME, stamp  # noqa: E402  (workstation-only paths)
    work = RUNTIME / 'orchestration-adapters-20261112'; work.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest()
    state_path = work / 'release.json'
    state = json.loads(state_path.read_text()) if state_path.exists() else {}
    if args.command == 'stage' and not state.get('name'):
        state = {'name': stamp() + '-orchestration-v1', 'manifestRevision': manifest['revisionId']}
        write(state_path, state)
    name = state.get('name')
    if args.command in ('install', 'switch', 'rollback') and not name:
        raise SystemExit('run stage first')
    if args.command in ('switch', 'rollback') and args.confirm != name:
        raise SystemExit(f'--confirm must be exactly {name}')

    ssh = connect()
    try:
        prepared = run(ssh, f'set -e\ninstall -d -m 0700 {REMOTE_DIR}\n', sudo=True)
        if prepared['exitCode']:
            raise SystemExit(prepared['stderr'])
        with ssh.open_sftp() as sftp:
            for rel in REMOTE_FILES:  # server module and runtime tool, from the reviewed checkout
                sftp.put(str(local(PROJECT, rel)), f'/tmp/{Path(rel).name}')
            sftp.put(str(MANIFEST), '/tmp/orchestration-overlay.json')
            if args.command == 'stage':
                overlay = build_overlay(manifest, PROJECT, work / 'overlay.tar.gz')
                sftp.put(str(overlay), '/tmp/orchestration-overlay.tar.gz')
        moved = run(ssh, 'set -e\n' + ''.join(f'install -m 0600 /tmp/{Path(r).name} {REMOTE_DIR}/{Path(r).name}\n' for r in REMOTE_FILES)
                    + f'install -m 0600 /tmp/orchestration-overlay.json {REMOTE_DIR}/orchestration-overlay.json\n'
                    + (f'install -m 0600 /tmp/orchestration-overlay.tar.gz {REMOTE_DIR}/orchestration-overlay.tar.gz\n' if args.command == 'stage' else '')
                    + 'rm -f /tmp/orchestration_deploy_remote.py /tmp/orchestration-runtime.py /tmp/orchestration-overlay.json /tmp/orchestration-overlay.tar.gz\n',
                    sudo=True)
        if moved['exitCode']:
            raise SystemExit(moved['stderr'])
        remote = ['python3', f'{REMOTE_DIR}/orchestration_deploy_remote.py', '--root', REMOTE_ROOT, args.command]
        if args.command in ('inspect', 'stage'):
            remote += ['--manifest', f'{REMOTE_DIR}/orchestration-overlay.json']
        if args.command == 'stage':
            remote += ['--overlay', f'{REMOTE_DIR}/orchestration-overlay.tar.gz']
        if args.command != 'inspect':
            remote += ['--name', name]
        before = None
        if args.command in ('switch', 'rollback'):
            remote += ['--confirm', args.confirm]
            before = audit(ssh); write(work / f'{args.command}-audit-before.json', before)
        result = run(ssh, shlex.join(remote) + '\n', sudo=True, timeout=1800)
        record = {'command': args.command, 'release': name, 'exitCode': result['exitCode'], 'stderrTail': result['stderr'][-6000:]}
        if before is not None:
            after = audit(ssh); write(work / f'{args.command}-audit-after.json', after)
            record['otherBusiness'] = compare_audit(before, after)
        try:
            record['result'] = json.loads(result['stdout'])
        except json.JSONDecodeError:
            record['stdout'] = result['stdout'][-6000:]
        out = work / f'{args.command}-{stamp()}.json'
        write(out, record)
        print(json.dumps({'command': args.command, 'release': name, 'exitCode': result['exitCode'], 'saved': str(out)}, ensure_ascii=False))
        print(result['stdout'][-4000:] if result['exitCode'] == 0 else result['stderr'][-4000:])
        return result['exitCode']
    finally:
        ssh.close()


if __name__ == '__main__':
    sys.exit(main())
