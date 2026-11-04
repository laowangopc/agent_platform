"""Concentrated local regression after a unified source freeze; no real providers."""
from pathlib import Path
from datetime import datetime, timezone
import importlib.util
import json
import os
import subprocess
import sys
import xml.etree.ElementTree as ET

SOURCE = Path(__file__).resolve().parents[1]
PROJECT = SOURCE.parent
EVIDENCE = PROJECT / 'development/unification-20261103'
RUNTIME = Path(r'D:\CodexRuntime\PRJ-202611-001\unified-verification')
PLATFORM_RUNTIME = RUNTIME.parent / 'platform'


def source_state():
    spec = importlib.util.spec_from_file_location('unified_source_freeze', SOURCE / 'tools/freeze_unified_source.py')
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper.source_state()


def main():
    phase = json.loads((EVIDENCE / 'PHASE.json').read_text(encoding='utf-8'))
    if phase.get('phase') != 'SOURCE_COMPLETE':
        raise SystemExit('Unified source development is not complete; tests remain deferred')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    root = RUNTIME / stamp
    root.mkdir(parents=True, exist_ok=False)
    before = source_state()
    env = {key: value for key, value in os.environ.items() if not key.startswith('UAP_')}
    env.update(PYTHONPATH=os.pathsep.join([str(SOURCE / 'worker'), str(SOURCE)]), PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1')
    env.update(UAP_WORKER_DATA=str(root / 'worker-data'), TEMP=str(root / 'temp-env'), TMP=str(root / 'temp-env'),
               JAVA_HOME=str(PLATFORM_RUNTIME / 'toolchain/jdk-21.0.9+10'),
               PATH=str(PLATFORM_RUNTIME / 'toolchain/node') + os.pathsep + str(PLATFORM_RUNTIME / 'toolchain/jdk-21.0.9+10/bin') + os.pathsep + env.get('PATH', ''))
    (root / 'temp-env').mkdir()
    command = [sys.executable, '-m', 'pytest', str(SOURCE / 'worker/tests'),
               str(SOURCE / 'worker/integration_mvp/tests'), str(SOURCE / 'scripts/tests'), '--ignore-glob=*banking*',
               '--import-mode=importlib', '-q', '--tb=short',
               '-p', 'no:cacheprovider', '--basetemp=' + str(root / 'temp'), '--junitxml=' + str(root / 'junit.xml')]
    with (root / 'pytest.log').open('w', encoding='utf-8') as log:
        result = subprocess.run(command, cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT)
    after = source_state()
    xml = ET.parse(root / 'junit.xml').getroot()
    suites = [xml] if xml.tag == 'testsuite' else list(xml)
    counts = {key: sum(int(s.get(key, 0)) for s in suites) for key in ('tests', 'failures', 'errors', 'skipped')}
    record = {'recordedAt': datetime.now(timezone.utc).isoformat(), 'scope': 'Original Worker + merged MVP + integration boundaries; synthetic only',
              'exitCode': result.returncode, 'counts': counts, 'sourceSha256': before['sourceSha256'],
              'sourceChanged': before != after, 'evidenceRoot': str(root), 'productionReady': False}
    (root / 'result.json').write_text(json.dumps(record, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    (EVIDENCE / ('PYTHON-' + stamp + '.json')).write_text(json.dumps(record, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(record, ensure_ascii=False))
    raise SystemExit(result.returncode or int(before != after))


if __name__ == '__main__':
    main()
