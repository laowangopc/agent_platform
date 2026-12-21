"""Prepare a new immutable domain-pack version whose condition bindings (atom-bindings asset) or executor changed.

  python build_rule_bindings_version.py --source-package patch-1.1.3/package.json --bindings new-bindings.json \
         --package-version 1.1.4 --output new-package-v1.1.4.json

(1.1.2 was built from patch-1.1.1/package.json with atom-bindings.json; 1.1.3 from 1.1.2 with build_strategy_version.py.)

Changing a rule means editing the bindings asset and building a new package version with this helper; the executor
code holds no condition numbers. The helper validates the bindings against the package's model with the installed
executor's validator, pins the bindings by digest and re-pins the executor files (bank_recommendation.py included, since
the runtime evaluates through it). No network access, no publishing, never overwrites an existing file.
"""
from pathlib import Path
import argparse, copy, hashlib, json, re, sys

EXECUTOR_FILES = ['recommendation_runtime.py', 'bank_recommendation.py', 'bank_intent.py', 'ranking.py', 'tool_gates.py', 'strategy_grants.py', 'ed25519.py']


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--source-package', required=True, type=Path)
    p.add_argument('--bindings', required=True, type=Path)
    p.add_argument('--package-version', required=True)
    p.add_argument('--output', required=True, type=Path)
    args = p.parse_args()
    project = next((parent for parent in Path(__file__).resolve().parents if (parent / 'platform/worker/uap_worker').is_dir()), None)
    if project is None:
        raise RuntimeError('Run this helper inside the platform checkout; the installed bindings validator is required')
    sys.path.insert(0, str(project / 'platform/worker'))
    from uap_worker.bank_recommendation import validate_bindings
    from uap_worker.common import digest
    here = Path(__file__).resolve().parent
    source = json.loads(args.source_package.read_text('utf-8'))
    bindings = json.loads(args.bindings.read_text('utf-8'))
    if not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', args.package_version) or args.package_version == source['version']:
        raise ValueError('A different exact package version is required')
    if args.output.exists():
        raise FileExistsError('New output already exists; preserve its bytes')
    assets = source['metadata']['recommendationAssets']
    model_raw = (here / 'model.json').read_bytes()
    if hashlib.sha256(model_raw).hexdigest() != assets['model']['sha256']:
        raise ValueError('model.json differs from the model pinned in the source package')
    validate_bindings(bindings, json.loads(model_raw))
    previous = assets.get('atomBindings')
    if previous and previous.get('id') == bindings['id'] and previous.get('version') == bindings['version'] and previous.get('content') != bindings:
        raise ValueError('Changed bindings need a new bindings version')
    out = copy.deepcopy(source)
    out['version'] = args.package_version
    target = out['metadata']['recommendationAssets']
    target['atomBindings'] = {'id': bindings['id'], 'version': bindings['version'], 'content': bindings, 'sha256': digest(bindings)}
    worker = project / 'platform/worker/uap_worker'
    target['executor'] = {'version': target['executor']['version'],
                          'files': {name: hashlib.sha256((worker / name).read_bytes()).hexdigest() for name in EXECUTOR_FILES}}
    raw = (json.dumps(out, ensure_ascii=False, indent=2) + '\n').encode()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(raw)
    print(json.dumps({'packageId': out['id'], 'version': out['version'], 'bindingsId': bindings['id'], 'bindingsVersion': bindings['version'],
                      'bindingsDigest': target['atomBindings']['sha256'], 'executorFiles': sorted(target['executor']['files']),
                      'output': str(args.output.resolve()), 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw), 'published': False},
                     ensure_ascii=False))


if __name__ == '__main__':
    main()
