#!/usr/bin/env python3
"""Regression of every checked-in rule golden case against the real semantic engine (evaluation layer 1).

  UAP_SERVICE_TOKEN=... python3 platform/scripts/eval_rules.py --base-url http://127.0.0.1:8091 --output report.json

Each package's `tests` run through the engine's /decide with the request Core sends when it validates a package
(PlatformService.validatePackage: rules, the case inputs, and dmn when the package has it). A case passes as in Core:
expectedDecisions is non-empty and every expected decision has exactly that status.

Ontology validation is not part of this layer: every package here carries seedObjects, and Core validates the
ontology against the seed snapshot it builds (OntologyBundleService), which plain /validate cannot reproduce (target
coverage would be incomplete). For examples/ and banking/packages/ the Core integration test PackageOntologyIT does it
in the same CI job, on the real engine and Worker; for the domain applications Core does it in layer 2 (the delivery
drill's --evaluate-domains).

No model is called. The report records package digests, every expected/actual pair and the commit; never the token.
Classification SYNTHETIC_GOLDEN_REAL_ENGINE: synthetic rule cases, not business acceptance.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[1]
# The fixed set of checked-in packages with golden cases. A new package with `tests` must be added here (a test
# checks that nothing under these directories is left out).
PACKAGES = [
    'examples/finance.json', 'examples/manufacturing.json', 'examples/human-resources.json',
    'banking/packages/bank-corporate-account.json', 'banking/packages/bank-credit-exposure.json',
    'banking/packages/bank-credit-materials.json', 'banking/packages/bank-knowledge.json',
    'banking/packages/bank-sme-presign.json', 'banking/packages/bank-wealth-suitability.json',
    'domains/banking/1.1.3/applications/bank-corporate-account.json',
    'domains/banking/1.1.3/applications/bank-credit-exposure.json',
    'domains/banking/1.1.3/applications/bank-credit-materials.json',
    'domains/banking/1.1.3/applications/bank-knowledge.json',
    'domains/banking/1.1.3/applications/bank-sme-presign.json',
    'domains/banking/1.1.3/applications/bank-wealth-suitability.json',
    'domains/human-resources/1.1.3/applications/human-resources.json',
    'domains/manufacturing/1.1.3/applications/manufacturing.json',
]
SEARCHED = ['examples', 'banking/packages', 'domains']  # under domains/ only the current version (domains/manifest.json)


class Engine:
    def __init__(self, base_url: str, token: str, timeout: float = 100):
        self.base_url, self.token, self.timeout = base_url.rstrip('/'), token, timeout

    def call(self, path: str, body: dict) -> dict:
        request = urllib.request.Request(self.base_url + path, data=json.dumps(body).encode('utf-8'), method='POST',
                                         headers={'Content-Type': 'application/json', 'X-UAP-Service-Token': self.token})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            try:
                detail = json.loads(error.read().decode('utf-8'))
            except ValueError:
                detail = None
            return {'httpStatus': error.code, 'error': detail}


def case_passes(expected: dict, actual: dict) -> bool:
    """Core's rule: a non-empty expectation, each expected decision with exactly that status."""
    return bool(expected) and all(actual.get(key) == str(value) for key, value in expected.items())


def evaluate_package(engine: Engine, relative: str, platform: Path = PLATFORM) -> dict:
    raw = (platform / relative).read_bytes()
    package = json.loads(raw.decode('utf-8'))
    cases = []
    for case in package.get('tests', []):
        request = {'rules': package.get('rules', []), 'inputs': case.get('inputs', {})}
        if 'dmn' in package:
            request['dmn'] = package['dmn']
        response = engine.call('/decide', request)
        actual = {d.get('id'): d.get('status') for d in response.get('decisions', [])} if 'decisions' in response else {}
        expected = case.get('expectedDecisions', {})
        entry = {'id': case.get('id'), 'passed': case_passes(expected, actual), 'expected': expected, 'actual': actual}
        if 'decisions' not in response:
            entry['engineError'] = response
        cases.append(entry)
    result = {'path': relative, 'id': package.get('id'), 'version': package.get('version'),
              'sha256': hashlib.sha256(raw).hexdigest(), 'cases': cases,
              'casesPassed': sum(c['passed'] for c in cases), 'casesTotal': len(cases)}
    result['ontology'] = 'NOT_IN_THIS_LAYER'
    result['passed'] = bool(cases) and all(c['passed'] for c in cases)
    return result


def commit() -> str | None:
    try:
        return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=PLATFORM, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def run(engine: Engine, packages=PACKAGES, platform: Path = PLATFORM) -> dict:
    results = [evaluate_package(engine, relative, platform) for relative in packages]
    return {
        'kind': 'RULE_GOLDEN_REGRESSION', 'classification': 'SYNTHETIC_GOLDEN_REAL_ENGINE',
        'scope': 'Checked-in rule golden cases on the real semantic engine; no model, no business system, not business acceptance',
        'generatedAt': datetime.now(timezone.utc).isoformat(), 'commit': commit(),
        'packages': len(results), 'casesTotal': sum(r['casesTotal'] for r in results),
        'casesPassed': sum(r['casesPassed'] for r in results), 'passed': all(r['passed'] for r in results),
        'results': results,
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--base-url', default='http://127.0.0.1:8091')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args(argv)
    token = os.environ.get('UAP_SERVICE_TOKEN')
    if not token:
        raise SystemExit('UAP_SERVICE_TOKEN is required; no case was run')
    report = run(Engine(args.base_url, token))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    for result in report['results']:
        failed = [c['id'] for c in result['cases'] if not c['passed']]
        print('%-4s %-70s %d/%d%s' % ('PASS' if result['passed'] else 'FAIL', result['path'], result['casesPassed'],
                                      result['casesTotal'], ('  failed: ' + ', '.join(map(str, failed))) if failed else ''))
    print('%s: %d packages, %d/%d cases' % ('RULE_GOLDEN_REGRESSION_PASSED' if report['passed'] else 'RULE_GOLDEN_REGRESSION_FAILED',
                                             report['packages'], report['casesPassed'], report['casesTotal']))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
