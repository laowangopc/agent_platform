"""Locked semantic-contract driver checks with no external calls."""
import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location('ontology_contract_probe_tests', Path(__file__).resolve().parents[2] / 'local/ontology_contract_probe.py')
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


def test_all_five_original_sparql_texts_have_positive_and_negative_examples():
    root = probe.SOURCE / 'banking/ontology/reference-1.0.0/originals/shapes'
    cases = probe.constraint_cases(root)
    assert len(cases) == 10
    assert len({case['querySha256'] for case in cases}) == 5
    assert sum(case['expectedValid'] for case in cases) == 5
    assert all(case['request']['validationProfile'] == 'trusted-sparql' for case in cases)


def test_knowledge_gap_cannot_be_relabelled_as_positive_knowledge():
    contract = {'id': 'CQ15', 'expected_state': 'knowledge_gap', 'min_rows': 0, 'max_rows': 0}
    assert probe.contract_failures(contract, {'state': 'knowledge_gap', 'rows': []}, {}) == []
    assert 'state_mismatch' in probe.contract_failures(contract, {'state': 'schema_explanation', 'rows': []}, {})
    assert 'unexpected_rows_for_gap' in probe.contract_failures(contract, {'state': 'knowledge_gap', 'rows': [{'value': 'invented'}]}, {})


def test_actual_contract_values_columns_and_forbidden_date_precision_are_checked():
    contract = {'expected_state': 'source_supported_candidate', 'min_rows': 1, 'required_values': ['cb:Party'],
                'required_columns': ['term'], 'forbidden_values': ['2025-09-01']}
    assert probe.contract_failures(contract, {'state': 'source_supported_candidate', 'rows': [{'term': 'urn:bank:Party'}]}, {'cb': 'urn:bank:'}) == []
    errors = probe.contract_failures(contract, {'state': 'source_supported_candidate', 'rows': [{'date': '2025-09-01'}]}, {'cb': 'urn:bank:'})
    assert len(errors) == 3


def test_synthetic_probe_rejects_remote_targets():
    with pytest.raises(ValueError): probe.Client('https://bank.example', 'synthetic-not-real')
