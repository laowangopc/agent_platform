"""Evaluation layer 2 (domain execution cases): guards and the verdict over each application's assembly evaluation."""
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / 'eval_domains.py'
spec = importlib.util.spec_from_file_location('eval_domains', SCRIPT)
ed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ed)


def args(tmp_path, mode='mock', domains=('manufacturing', 'human-resources')):
    env = tmp_path / 'uap.env'
    env.write_text('UAP_DATA_MODE=%s\nUAP_ENVIRONMENT_ID=ci-eval-mock\n' % mode)
    return SimpleNamespace(env_file=str(env), output=str(tmp_path / 'out'), domains=list(domains), studio='http://localhost:8080',
                           identity='http://localhost:8180/realms/uap', tenant='ci', timeout=60, admin_username='a', admin_password_file='x')


def test_refuses_a_deployment_that_is_not_mock_mode(tmp_path):
    with pytest.raises(SystemExit, match='mock-mode'):
        ed.Evaluation(args(tmp_path, mode='live'))


def test_default_domains_and_the_current_version():
    assert ed.DEFAULT_DOMAINS == ('banking', 'manufacturing', 'human-resources')
    assert ed.DOMAIN_VERSION == json.loads((ed.PLATFORM / 'domains/manifest.json').read_text(encoding='utf-8'))['version']


def evaluation(digest='d1', cases=None, valid=True, qualified=False):
    cases = [{'runId': 'r1', 'mode': 'deterministic', 'passed': True, 'assertions': [{'passed': True}, {'passed': True}]}] if cases is None else cases
    return {'status': 'PUBLISHED', 'evaluation': {'caseResults': cases, 'valid': valid, 'candidateDigest': digest, 'modelAnswerQualityQualified': qualified}}


@pytest.mark.parametrize('assembly, passed', [
    (evaluation(), True),
    (evaluation(digest='other'), False),                                   # published something other than what was evaluated
    (evaluation(cases=[]), False),                                         # no case ran
    (evaluation(cases=[{'runId': 'r1', 'passed': False, 'assertions': []}]), False),
    (evaluation(valid=False), False),
    (evaluation(qualified=True), False),                                   # must never claim model answer quality
])
def test_application_verdict(tmp_path, assembly, passed):
    e = ed.Evaluation(args(tmp_path))
    assert e.expected == 2 and set(e.declared) == {'manufacturing', 'human-resources'} and set(e.declared.values()) == {1}
    e.api = lambda token, method, path, body=None: (200, assembly)
    rows = e.applications('t', {'applications': [{'id': 'manufacturing', 'version': '1.1.0', 'status': 'PUBLISHED', 'digest': 'd1', 'assemblyId': 'm'}]})
    assert rows[0]['passed'] is passed
    if passed:
        assert rows[0]['cases'] == [{'runId': 'r1', 'mode': 'deterministic', 'passed': True, 'assertionsPassed': 2, 'assertionsTotal': 2}]


def test_a_secret_in_the_evidence_fails_the_evaluation(tmp_path, capsys):
    e = ed.Evaluation(args(tmp_path))
    e.run = lambda: (_ for _ in ()).throw(RuntimeError('stopped'))
    e.keep_secret('TEST_ONLY-secret-value-123')
    (e.out / 'tool.log').write_text('leaked TEST_ONLY-secret-value-123')
    assert e.execute() == 1
    report = json.loads((e.out / 'domain-evaluation.json').read_text())
    assert report['passed'] is False and report['error'] == 'RuntimeError: stopped'
    assert 'evidence contains a secret value: tool.log' in capsys.readouterr().out
    assert (e.work.stat().st_mode & 0o777) == 0o700


def test_failed_applications_are_diagnosed_with_codes_only(tmp_path):
    e = ed.Evaluation(args(tmp_path))
    calls = []

    def api(token, method, path, body=None):
        calls.append((method, path))
        if path.startswith('/api/package-assemblies/'):
            return 200, {'status': 'EVALUATED', 'evaluation': {'error': {'code': 'CONFLICT', 'message': 'Candidate snapshot is not ready'},
                                                               'snapshotId': 's1', 'evaluatedAt': 't'}}
        return 200, {'status': 'FAILED', 'error': {'code': 'ENGINE_TIMEOUT', 'message': 'x'}, 'objects': ['secret content'], 'createdAt': 'c'}
    e.api = api
    row = e.diagnose('t', 'bank-knowledge')
    assert all(method == 'GET' for method, _ in calls)
    assert calls[0][1] == '/api/package-assemblies/bank-knowledge-' + ed.DOMAIN_VERSION.replace('.', '-')
    assert row['evaluationError'] == {'code': 'CONFLICT', 'message': 'Candidate snapshot is not ready'}
    assert row['snapshot'] == {'httpStatus': 200, 'status': 'FAILED', 'errorCode': 'ENGINE_TIMEOUT', 'createdAt': 'c'}
    assert 'secret content' not in json.dumps(row)


def test_a_failed_evaluation_is_diagnosed_per_case_without_actual_values(tmp_path):
    e = ed.Evaluation(args(tmp_path))
    case = {'runId': 'r9', 'mode': 'deterministic', 'passed': False,
            'expectedDecisions': {'product-current': 'unknown', 'no-trade': 'pass'}, 'actualDecisions': {'product-current': 'fail', 'no-trade': 'pass'},
            'assertions': [{'path': 'result.skills.8.output.snapshotId', 'operator': 'not_empty', 'passed': True, 'actual': 'snap'},
                           {'path': 'result.skills.8.output.decisions.1.status', 'operator': 'equals', 'expected': 'unknown', 'passed': False,
                            'actual': 'customer secret content'}]}
    e.api = lambda token, method, path, body=None: (200, {'status': 'EVALUATED', 'digest': 'd1', 'evaluation': {
        'valid': False, 'candidateDigest': 'd1', 'caseResults': [case], 'evaluatedAt': 't'}})
    row = e.diagnose('t', 'bank-wealth-suitability')
    assert row['evaluationValid'] is False and row['candidateDigestMatchesAssembly'] is True
    assert row['cases'] == [{'runId': 'r9', 'mode': 'deterministic', 'passed': False, 'error': None,
                             'decisionDifferences': {'product-current': {'expected': 'unknown', 'actual': 'fail'}},
                             'failedAssertions': [{'path': 'result.skills.8.output.decisions.1.status', 'operator': 'equals', 'expected': 'unknown'}]}]
    assert 'customer secret content' not in json.dumps(row)
