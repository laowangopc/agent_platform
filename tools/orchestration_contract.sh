#!/usr/bin/env bash
# Run every orchestration contract check against the versions pinned in orchestration.lock.json.
# No model call, no platform service, no server. Used by CI and for local upgrade checks.
#   tools/orchestration_contract.sh [work-dir]
# Needs: node (>=22.19), npm, git, python3 and uv (Worker tests use platform/worker/uv.lock).
set -euo pipefail
repo=$(cd "$(dirname "$0")/.." && pwd)
work=${1:-$(mktemp -d)}
mkdir -p "$work"
collab="$repo/platform/collaboration"

echo "== lock consistency"
python3 "$repo/tools/orchestration_lock.py" check

echo "== install pinned Harness runtime (npm ci)"
rm -rf "$work/dsh" && mkdir -p "$work/dsh"
cp "$collab/dsh-runtime/package.json" "$collab/dsh-runtime/package-lock.json" "$work/dsh/"
(cd "$work/dsh" && npm ci --ignore-scripts --no-audit --no-fund)

echo "== fetch pinned Super-agent source"
repo_name=$(python3 -c "import json;print(json.load(open('$collab/orchestration.lock.json'))['superagent']['repo'])")
commit=$(python3 -c "import json;print(json.load(open('$collab/orchestration.lock.json'))['superagent']['commit'])")
rm -rf "$work/superagent" && git init -q "$work/superagent"
git -C "$work/superagent" fetch -q --depth 1 "https://github.com/$repo_name" "$commit"
git -C "$work/superagent" checkout -q FETCH_HEAD
test "$(git -C "$work/superagent" rev-parse HEAD)" = "$commit"
ln -sfn "$work/dsh/node_modules" "$work/superagent/node_modules"

echo "== adapter contract tests"
(cd "$collab" && UAP_DSH_ROOT="$work/dsh" UAP_SUPERAGENT_ROOT="$work/superagent" \
  node --import "$work/dsh/node_modules/tsx/dist/loader.mjs" --test tests/orchestration.contract.test.mjs)

echo "== Team runtime on the pinned Harness (TEST_ONLY scripted model on 127.0.0.1)"
(cd "$collab" && UAP_DSH_ROOT="$work/dsh" node --test tests/team-runtime.contract.test.mjs)

echo "== Worker Harness bridge tests against the real pinned SDK (TEST_ONLY model replies)"
export UV_PROJECT_ENVIRONMENT="$work/venv"
(cd "$repo/platform/worker" && uv sync --frozen --python 3.12 -q && \
  UAP_HARNESS_NODE="$(command -v node)" UAP_DSH_ROOT="$work/dsh" \
  uv run --frozen --python 3.12 -q python -m pytest -q -p no:cacheprovider \
    integration_mvp/tests/test_harness_runtime.py integration_mvp/tests/test_direct_capabilities.py)

echo "ORCHESTRATION_CONTRACT_PASSED"
