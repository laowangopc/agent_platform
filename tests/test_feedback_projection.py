import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'platform/worker'))
from integration_mvp.runtime import feedback_summary, digest


def test_summary_retains_missing_ids_and_exact_full_output_digest():
    original = {'status': 'PARTIAL', 'result': {'conclusion': 'REJECTED', 'blank': 2}, 'artifacts': [],
        'ontologyEvidence': {'complete': False, 'rules': [{'ruleId': 'R1', 'status': 'COMPUTED'},
            {'ruleId': 'R2', 'status': 'MISSING_FACTS'}, {'ruleId': 'R3', 'status': 'UNSUPPORTED'}],
            'functions': [{'functionId': 'F1', 'status': 'DESIGNED'}]}}
    summary = feedback_summary(original, 'run1', 'span1')
    assert summary['ontologySummary']['incompleteRuleIds'] == ['R2', 'R3']
    assert summary['ontologySummary']['incompleteFunctionIds'] == ['F1']
    assert summary['status'] == 'PARTIAL' and summary['ontologySummary']['complete'] is False
    assert summary['projection']['fullOutputDigest'] == digest(original)
    assert summary['projection']['fullOutputRetained'] is True
    assert len(original['ontologyEvidence']['rules']) == 3
