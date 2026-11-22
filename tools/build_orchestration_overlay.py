"""Write legacy/orchestration-overlay-20261112.json: the exact files deploy_orchestration.py overlays on the live release.

For each file: new SHA256 (this checkout) and, for modified files, the SHA256 at the baseline commit, which the live
release must still have. Regenerate after changing any listed file:  python tools/build_orchestration_overlay.py
"""
from __future__ import annotations
import hashlib, json, subprocess, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deploy_orchestration import local  # noqa: E402

PROJECT = Path(__file__).resolve().parents[1]
OUTPUT = PROJECT / 'legacy' / 'orchestration-overlay-20261112.json'  # paths inside it keep the live release layout (server/)
BASELINE = 'b3cb280'  # last commit before the orchestration adapters
FILES = [
    'platform/collaboration/orchestration.lock.json',
    'platform/collaboration/orchestration.mjs',
    'platform/collaboration/adapters/dsh-0.2/index.mjs',
    'platform/collaboration/adapters/superagent-8c32a9d/index.mjs',
    'platform/collaboration/dsh-runtime/package.json',
    'platform/collaboration/dsh-runtime/package-lock.json',
    'platform/collaboration/tests/orchestration.contract.test.mjs',
    'platform/collaboration/capability-runner.mjs',
    'platform/collaboration/team-runtime.mjs',
    'platform/collaboration/host.mjs',
    'platform/worker/integration_mvp/harness_runtime.py',
    'platform/worker/integration_mvp/tests/test_harness_runtime.py',
    'server/orchestration-runtime.py',
    'server/orchestration_deploy_remote.py',
    'tools/orchestration_lock.py',
    'tools/orchestration_contract.sh',
]


def git_blob(rev: str, path: str) -> bytes | None:
    out = subprocess.run(['git', 'show', f'{rev}:{path}'], cwd=PROJECT, capture_output=True)
    return out.stdout if out.returncode == 0 else None


def main() -> int:
    rows = []
    for path in FILES:
        raw = local(PROJECT, path).read_bytes()
        base = git_blob(BASELINE, path)
        row = {'path': path, 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw),
               'operation': 'modify' if base is not None else 'add'}
        if base is not None:
            row['baseSha256'] = hashlib.sha256(base).hexdigest()
        rows.append(row)
    value = {'revisionId': '20261112-orchestration-adapters-v1', 'baselineCommit': subprocess.check_output(
        ['git', 'rev-parse', BASELINE], cwd=PROJECT, text=True).strip(),
             'note': 'Overlay on the release the live Worker runs; build scripts, workflows and docs are not part of the switch.',
             'files': rows}
    OUTPUT.write_text(json.dumps(value, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'{OUTPUT.relative_to(PROJECT)}: {len(rows)} files ({sum(r["operation"] == "modify" for r in rows)} modified)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
