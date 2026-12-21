"""Diversity keys follow the bank data contract (2026-12-21): the issuer is registered_product.issuer_id, else product.issuer."""
import copy
import json
from pathlib import Path

from uap_worker.ranking import rank
from uap_worker.recommendation_runtime import diversity_keys

CONFIG = json.loads((Path(__file__).resolve().parents[3] / 'resources/product-recommendation-20261112/strategy_config.json').read_text('utf-8'))


def record(entity_type, rid, mode='TEST_ONLY_BANK_RECORDS', **data):
    return {'data': {'id': rid, **data}, 'meta': {'entity_type': entity_type, 'version': 1, 'quality': 'CURRENT', 'data_mode': mode, 'expires_at': '2099-01-01T00:00:00Z'}}


def product(pid, **data):
    return record('product', pid, kind='bank_wealth', **data)


def test_the_registration_record_names_the_issuer_before_the_product_field():
    entities = {'registered_product': [record('registered_product', 'bank-registered:R1', registration_id='R1', issuer_id='ISS-A', issuer_name='甲')]}
    assert diversity_keys(product('p1', registration_id='R1', issuer='乙'), entities) == {'issuer_id': 'ISS-A', 'product_family': None, 'issuerSource': 'registered_product'}


def test_the_product_issuer_is_the_fallback_and_blank_values_do_not_count():
    other = {'registered_product': [record('registered_product', 'bank-registered:R9', registration_id='R9', issuer_id='ISS-Z')]}
    assert diversity_keys(product('p1', registration_id='R1', issuer=' 乙 '), other)['issuer_id'] == '乙'
    assert diversity_keys(product('p1', registration_id='R1', issuer=' 乙 '), other)['issuerSource'] == 'product'
    blank = {'registered_product': [record('registered_product', 'bank-registered:R1', registration_id='R1', issuer_id='')]}
    assert diversity_keys(product('p1', registration_id='R1', issuer='  '), blank) == {'issuer_id': None, 'product_family': None, 'issuerSource': None}
    assert diversity_keys(product('p1'), {}) == {'issuer_id': None, 'product_family': None, 'issuerSource': None}


def test_a_stale_registration_is_not_used_and_conflicting_registrations_are_not_guessed():
    stale = record('registered_product', 'bank-registered:R1', registration_id='R1', issuer_id='ISS-A')
    stale['meta']['quality'] = 'STALE'
    assert diversity_keys(product('p1', registration_id='R1', issuer='乙'), {'registered_product': [stale]})['issuerSource'] == 'product'
    conflict = {'registered_product': [record('registered_product', 'a', registration_id='R1', issuer_id='ISS-A'),
                                       record('registered_product', 'b', registration_id='R1', issuer_id='ISS-B')]}
    assert diversity_keys(product('p1', registration_id='R1', issuer='乙'), conflict) == {'issuer_id': None, 'product_family': None, 'issuerSource': 'AMBIGUOUS_REGISTRATION'}
    same = {'registered_product': [record('registered_product', 'a', registration_id='R1', issuer_id='ISS-A'),
                                   record('registered_product', 'b', registration_id='R1', issuer_id='ISS-A')]}
    assert diversity_keys(product('p1', registration_id='R1'), same)['issuer_id'] == 'ISS-A'


def test_the_product_family_passes_through_for_when_the_contract_adds_it():
    assert diversity_keys(product('p1', product_family='现金管理'), {})['product_family'] == '现金管理'


def test_an_issuer_limit_applies_whichever_contract_field_supplied_the_issuer():
    entities = {'registered_product': [record('registered_product', 'bank-registered:R1', registration_id='R1', issuer_id='ISS-A'),
                                       record('registered_product', 'bank-registered:R2', registration_id='R2', issuer_id='ISS-A')]}
    products = [product('a', registration_id='R1'), product('b', registration_id='R2'), product('c', registration_id='R3', issuer='ISS-A'),
                product('d', registration_id='R4', issuer='ISS-B')]
    rows = [{'product_id': p['data']['id'], 'product_share_id': p['data']['id'], 'kind': 'bank_wealth', 'registration_id': p['data']['registration_id'],
             'compliancePassed': True, 'metrics': {'document_available': 1, 'risk_headroom': score}, **diversity_keys(p, entities)}
            for p, score in zip(products, [4, 3, 2, 1])]
    policy = copy.deepcopy(CONFIG['profiles']['wealth'])
    policy['diversityConstraints'] = [{'key': 'issuer_id', 'maxPerKey': 1, 'missing': 'exclude'}]
    result = rank(rows, policy)
    assert [x['product_id'] for x in result['ranked']] == ['a', 'd']
    assert {x['product_id']: x['reason'] for x in result['notRanked']} == {'b': 'DIVERSITY_LIMIT', 'c': 'DIVERSITY_LIMIT'}
