"""Rehearse the orchestration deploy end to end on a fake host. No SSH, no systemd, no docker, no model.

  python tools/rehearse_orchestration_deploy.py --work <empty dir> --superagent-src <checkout of the pinned commit>
         --worker-python <python with the Worker dependencies and pytest> [--state-db <superagent.sqlite>]

Runs the real legacy/orchestration_deploy_remote.py (and orchestration-runtime.py) against a scratch root whose
"live" release is the baseline commit, with systemctl/journalctl/docker shims and stub health endpoints, through:
inspect, refused stage on a tampered live file, stage, install, switch refused while runs are active, switch whose
health check fails (must restore), switch, rollback. Prints a table and exits non-zero on any unexpected result.
"""
from __future__ import annotations
import argparse, http.server, json, os, shutil, subprocess, sys, tarfile, threading
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'tools'))
from deploy_orchestration import load_manifest, build_overlay  # noqa: E402

LIVE = '20261112T043552632384Z-product-recommendation-v1'
# The commit that recorded the 20261112 overlay manifest. The overlay is a fixed, reviewed set of file contents, so the
# rehearsal packages it from this commit; later edits to the same files belong to later releases, not to this overlay.
REVIEWED = 'cd724526e1efecf5d60ea51bd06e1b9fe691193e'
OLD = '20261104T000000000000Z-full-v1'
SHIMS = {
    'systemctl': '#!/bin/sh\necho "$@" >> "$REHEARSE_LOG"\nif [ "$1" = is-active ]; then\n'
                 '  if [ "$2" = "$REHEARSE_FAIL_UNIT.service" ]; then echo failed; exit 3; fi; echo active; fi\nexit 0\n',
    'journalctl': '#!/bin/sh\n[ -n "$REHEARSE_NO_READY" ] || echo UAP_SUPERAGENT_HOST_READY\n',
    'docker': '#!/bin/sh\necho "${REHEARSE_ACTIVE_RUNS:-0}"\n',
}


class Ok(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        self.send_response(200); self.end_headers(); self.wfile.write(b'{"status":"ok"}')

    def log_message(self, *args):
        pass


def git_release(target: Path, rev: str) -> None:
    target.mkdir(parents=True)
    archive = subprocess.run(['git', 'archive', '--format=tar', rev, 'platform', 'server', 'tools'], cwd=PROJECT, capture_output=True, check=True).stdout
    subprocess.run(['tar', '-x', '-C', str(target)], input=archive, check=True)


def reviewed_tree(target: Path, rev: str = REVIEWED) -> Path:
    """The reviewed commit's files in this repository's layout (server/ of that time is legacy/ now)."""
    git_release(target, rev)
    if (target / 'server').is_dir():
        (target / 'server').rename(target / 'legacy')
    return target


def prepare(work: Path, superagent_src: Path, worker_python: str, state_db: Path | None, baseline: str) -> dict:
    root, units, bin_dir = work / 'root', work / 'units', work / 'bin'
    for d in (units, bin_dir, root / 'cache', root / 'shared/private', root / 'shared/data/dsh', root / 'runtime/dsh', root / 'incoming'):
        d.mkdir(parents=True, exist_ok=True)
    live, old = root / 'releases' / LIVE, root / 'releases' / OLD
    git_release(live, baseline); git_release(old, baseline)
    commit = json.loads((PROJECT / 'platform/collaboration/orchestration.lock.json').read_text())['superagent']['commit']
    tarball = subprocess.run(['git', 'archive', '--format=tar.gz', f'--prefix=dsh-superagent-prototype-{commit}/', 'HEAD'],
                             cwd=superagent_src, capture_output=True, check=True).stdout
    (root / 'cache' / f'superagent-{commit[:7]}.tar.gz').write_bytes(tarball)
    (root / 'runtime/dsh/package-lock.json').write_text('{"legacy": true}\n')
    if state_db:
        shutil.copy2(state_db, root / 'shared/data/dsh/superagent.sqlite')
    env = root / 'shared/private/full.env'
    env.write_text(f'UAP_SECRET_KEY=keep\nUAP_DSH_ROOT={root}/runtime/dsh\nUAP_SUPERAGENT_ROOT={root}/runtime/upstream/superagent\nOTHER=1\n')
    node = shutil.which('node')
    for unit in ('yitong-uap-full-worker', 'yitong-uap-full-temporal-worker'):
        (units / f'{unit}.service').write_text(f'[Service]\nWorkingDirectory={old}/platform/worker\nExecStart={worker_python} -m uvicorn app:app\n')
        drop = units / f'{unit}.service.d'; drop.mkdir()
        (drop / 'zzzzzzzzzzz-product-recommendation-v1-release.conf').write_text(
            f'[Service]\nWorkingDirectory={live}/platform/worker\nEnvironment=PYTHONPATH={live}/platform/worker\n')
    (units / 'yitong-uap-full-dsh.service').write_text(
        f'[Service]\nWorkingDirectory={old}/platform/collaboration\n'
        f'ExecStart={node} --import {root}/runtime/dsh/node_modules/tsx/dist/loader.mjs {old}/platform/collaboration/host.mjs\n')
    (units / 'yitong-uap-api.service').write_text(f'[Service]\nWorkingDirectory=/opt/old-api\nEnvironment=UAP_DSH_ROOT={root}/runtime/dsh\n')
    for name, body in SHIMS.items():
        path = bin_dir / name; path.write_text(body); path.chmod(0o755)
    return {'root': root, 'units': units, 'bin': bin_dir, 'live': live, 'old': old}


def snapshot(units: Path) -> dict:
    return {str(p.relative_to(units)): p.read_text() for p in sorted(units.rglob('*')) if p.is_file()}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--work', type=Path, required=True)
    parser.add_argument('--superagent-src', type=Path, required=True)
    parser.add_argument('--worker-python', required=True)
    parser.add_argument('--state-db', type=Path)
    parser.add_argument('--baseline', default=json.loads((PROJECT / 'legacy/orchestration-overlay-20261112.json').read_text())['baselineCommit'])
    args = parser.parse_args(argv)
    if args.work.exists() and any(args.work.iterdir()):
        raise SystemExit('--work must be empty')
    paths = prepare(args.work, args.superagent_src, args.worker_python, args.state_db, args.baseline)
    root, units = paths['root'], paths['units']
    servers = [http.server.ThreadingHTTPServer(('127.0.0.1', 0), Ok) for _ in range(2)]
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    manifest_path = PROJECT / 'legacy/orchestration-overlay-20261112.json'
    reviewed = reviewed_tree(args.work / 'reviewed')
    manifest = load_manifest(reviewed, manifest_path)
    overlay = build_overlay(manifest, reviewed, args.work / 'overlay.tar.gz')
    base_env = dict(os.environ, PATH=f'{paths["bin"]}{os.pathsep}{os.environ["PATH"]}', UAP_ORCHESTRATION_NODE=shutil.which('node'),
                    REHEARSE_LOG=str(args.work / 'systemctl.log'))
    name = '20261112T200000000000Z-orchestration-v1'
    remote = [sys.executable, str(PROJECT / 'legacy/orchestration_deploy_remote.py'), '--root', str(root), '--units', str(units),
              '--unit-source', 'files', '--health-seconds', '6',
              *sum((['--health-url', f'http://127.0.0.1:{s.server_address[1]}/h'] for s in servers), [])]
    results, failures = [], []

    def step(label, command, expect_ok, extra_env=None, check=None):
        proc = subprocess.run(remote + command, capture_output=True, text=True, env=base_env | (extra_env or {}), timeout=1800)
        body = None
        try:
            body = json.loads(proc.stdout) if proc.stdout.strip() else None
        except json.JSONDecodeError:
            pass
        ok = (proc.returncode == 0) == expect_ok
        detail = ''
        if ok and check:
            detail = check(body, proc) or ''
            ok = not detail
        if not ok:
            failures.append(label); detail = detail or (proc.stderr.strip().splitlines() or ['?'])[-1][:300]
        results.append((label, 'PASS' if ok else 'FAIL', detail or (proc.stderr.strip().splitlines() or [''])[-1][:160]))
        return body

    units_before = snapshot(units); env_before = (root / 'shared/private/full.env').read_text()
    legacy_before = (root / 'runtime/dsh/package-lock.json').read_bytes()

    step('inspect is read-only and baseline matches', ['inspect', '--manifest', str(manifest_path)], True,
         check=lambda b, p: None if b['baselineOk'] and b['changesNothing'] and b['baseRelease'].endswith(LIVE)
         and not b['sameRelease'] and snapshot(units) == units_before else f'unexpected inspect {json.dumps(b)[:300]}')
    target = paths['live'] / 'platform/worker/integration_mvp/harness_runtime.py'; original = target.read_bytes()
    target.write_bytes(original + b'\n# hotfix deployed outside git\n')
    step('stage refuses when a live file differs from baseline', ['stage', '--manifest', str(manifest_path), '--overlay', str(overlay), '--name', name], False,
         check=lambda b, p: None if 'differs from the expected baseline' in p.stderr and not (root / 'releases' / name).exists() else 'wrong refusal')
    target.write_bytes(original)
    step('stage copies live release and overlays files', ['stage', '--manifest', str(manifest_path), '--overlay', str(overlay), '--name', name], True,
         check=lambda b, p: None if b['files'] == len(manifest['files']) and b['base'].endswith(LIVE) else 'bad stage receipt')
    inst = step('install: runtime, contract tests, Worker Harness tests', ['install', '--name', name], True,
                check=lambda b, p: None if b['switchable'] and b['contractTests'] == 'PASSED' and b['workerHarnessTests']['status'] == 'PASSED'
                else f'not switchable: {json.dumps(b)[:400]}')
    step('switch refuses while runs are active', ['switch', '--name', name, '--confirm', name], False, {'REHEARSE_ACTIVE_RUNS': '1'},
         check=lambda b, p: None if 'are active' in p.stderr and snapshot(units) == units_before else 'did not refuse cleanly')
    step('switch refuses a wrong confirmation', ['switch', '--name', name, '--confirm', 'x'], False)
    step('failed health check restores everything', ['switch', '--name', name, '--confirm', name], False, {'REHEARSE_FAIL_UNIT': 'yitong-uap-full-dsh'},
         check=lambda b, p: None if snapshot(units) == units_before and (root / 'shared/private/full.env').read_text() == env_before
         and not (root / 'runtime/orchestration/current').is_symlink() else 'state not restored')

    def switched(b, p):
        status = json.loads(subprocess.run([sys.executable, str(PROJECT / 'legacy/orchestration-runtime.py'), '--root', str(root), '--units', str(units),
                                            '--unit-source', 'files', '--no-systemctl', 'status'], capture_output=True, text=True, env=base_env).stdout)
        rel = {u: v['release'] for u, v in status['consumers']['full'].items()}
        if b.get('status') != 'SWITCHED' or not all(r.endswith(name) for r in rel.values()):
            return f'not switched: {rel}'
        if status['current'] != inst['digest'] or not status['adopted']['full'] or status['adopted'].get('api'):
            return f'pointer/adoption wrong: {status["current"]} {status["adopted"]}'
        dsh = (units / 'yitong-uap-full-dsh.service.d').glob('*orchestration-v1-release.conf')
        text = next(dsh).read_text()
        if 'runtime/orchestration/current/dsh/node_modules/tsx' not in text or f'{name}/platform/collaboration/host.mjs' not in text:
            return 'dsh drop-in wrong'
        return None
    step('switch: drop-ins, adopt, pointer, restart, health', ['switch', '--name', name, '--confirm', name], True, check=switched)
    step('rollback restores the previous releases and env', ['rollback', '--name', name, '--confirm', name], True,
         check=lambda b, p: None if b['status'] == 'ROLLED_BACK' and snapshot(units) == units_before
         and (root / 'shared/private/full.env').read_text() == env_before else f'rollback incomplete {json.dumps(b)[:300]}')
    if (root / 'runtime/dsh/package-lock.json').read_bytes() != legacy_before or snapshot(units).get('yitong-uap-api.service') != units_before['yitong-uap-api.service']:
        failures.append('legacy runtime or API unit changed'); results.append(('legacy runtime/dsh and API unit untouched', 'FAIL', ''))
    else:
        results.append(('legacy runtime/dsh and API unit untouched', 'PASS', ''))
    for server in servers:
        server.shutdown()
    width = max(len(r[0]) for r in results)
    for label, verdict, detail in results:
        print(f'{verdict}  {label.ljust(width)}  {detail}')
    restarts = [l for l in (args.work / 'systemctl.log').read_text().splitlines() if l.startswith('restart')]
    print(f'systemctl restart calls: {len(restarts)} (units: {sorted({l.split()[1] for l in restarts})})')
    print('REHEARSAL_PASSED' if not failures else f'REHEARSAL_FAILED: {failures}')
    return 1 if failures else 0


if __name__ == '__main__':
    sys.exit(main())
