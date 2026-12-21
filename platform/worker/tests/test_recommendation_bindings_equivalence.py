"""Phase 4 slice 1: the condition bindings moved from code into the atom-bindings asset without changing behaviour.

The pre-migration executors are kept byte for byte in tests/fixtures/recommendation_baseline/. Over a seeded,
combinatorial set of customers, products, terms, policies, accounts, limits, risk mappings, qualification records and
intents, every one of the 132 source conditions and both recommendation roots must give exactly the same truth value,
reason code and evidence references in the old and the new engine (base engine and the runtime engine with its
overrides), and the legacy ranking bonuses and runtime gate flags/metrics must be reproduced from the asset.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import random
import re
import sys
from pathlib import Path

import pytest

from uap_worker import bank_recommendation as new_br
from uap_worker import recommendation_runtime as new_rt

HERE = Path(__file__).resolve().parent
BASELINE = HERE / 'fixtures' / 'recommendation_baseline'
RESOURCES = HERE.parents[2] / 'resources' / 'product-recommendation-20261112'
MODEL = json.loads((RESOURCES / 'model.json').read_text(encoding='utf-8'))
BINDINGS = json.loads((RESOURCES / 'atom-bindings.json').read_text(encoding='utf-8'))


def load_baseline():
    """Import the old modules as siblings inside uap_worker, so their relative imports still resolve."""
    def load(name, path, replace=None):
        source = path.read_text(encoding='utf-8')
        for old, new in (replace or {}).items():
            source = source.replace(old, new)
        spec = importlib.util.spec_from_loader('uap_worker.' + name, loader=None)
        module = importlib.util.module_from_spec(spec)
        module.__package__ = 'uap_worker'
        sys.modules['uap_worker.' + name] = module
        exec(compile(source, str(path), 'exec'), module.__dict__)
        return module
    old_br = load('_baseline_bank_recommendation', BASELINE / 'bank_recommendation_before.py.txt')
    old_rt = load('_baseline_recommendation_runtime', BASELINE / 'recommendation_runtime_before.py.txt',
                  {'from .bank_recommendation import': 'from ._baseline_bank_recommendation import'})
    return old_br, old_rt


OLD_BR, OLD_RT = load_baseline()
NOW = '2026-01-01T00:00:00Z'
META = {'quality': 'CURRENT', 'data_mode': 'TEST_ONLY_BANK_RECORDS', 'version': 1}


def money(minor):
    return {'amount_minor': minor, 'currency': 'CNY', 'scale': 2}


def row(kind_id, data, meta=None):
    return {'data': {'id': kind_id, 'evidence': [{'entity_type': 'customer', 'entity_id': 'c1'}], **data}, 'meta': {**META, **(meta or {})}}


def pick(rng, *values):
    return rng.choice(values)


def scenario(rng):
    """One synthetic bank snapshot and intent. Values include missing, null, stale and invalid cases on purpose."""
    stale = {'quality': 'STALE'}
    kind = pick(rng, 'bank_wealth', 'loan', None)
    product = row('p1', {'kind': kind, 'name': pick(rng, '徽银e贷', '个人住房贷款', '个人二手住房贷款', '装修e贷', '云押贷', '其他产品'),
                         'personal_audience_confirmed': pick(rng, True, False, None), 'risk_scheme': 'S', 'risk_grade': pick(rng, 'R2', 'R3'),
                         'seller_risk_scheme': 'S', 'manager_risk_scheme': 'M', 'seller_risk_grade': 2, 'manager_risk_grade': 2,
                         'purposes': pick(rng, ['business'], ['consumption', 'decoration'], None), 'guarantees': pick(rng, ['credit'], ['mortgage', 'pledge'], None),
                         'maximum_amount': pick(rng, money(100000000), money(100), 500000, None), 'maximum_term_months': pick(rng, 12, 60, None),
                         'max_house_age_years_principle': pick(rng, 20, None), 'online_maximum_amount': pick(rng, money(5000000), money(100), None),
                         'non_mortgage_max_months': pick(rng, 36, None)}, pick(rng, {}, {}, stale))
    customer = row('c1', {'subject_type': pick(rng, 'natural_person', 'organization', None), 'civil_capacity': pick(rng, 'full', 'limited', None),
                          'stable_income': pick(rng, True, False, None), 'lawful_business_operator': pick(rng, True, False, None),
                          'monthly_income': pick(rng, money(1000000), money(0), None), 'total_monthly_debt_repayment': pick(rng, money(600000), money(100000), None)},
                   pick(rng, {}, {}, stale))
    assessment = row('ra1', {'state': pick(rng, 'VALID', 'EXPIRED', None), 'valid_through': pick(rng, '2099-12-31', '2000-01-01', None),
                             'grade': pick(rng, 1, 3, 5, None), 'scheme': 'S'})
    terms = row('t1', {'product_id': 'p1', 'minimum': pick(rng, money(100000), None), 'increment': pick(rng, money(10000), money(0), None),
                       'increment_anchor': pick(rng, money(100000), None)})
    policy = row('lp1', {'product_id': 'p1', 'allowed_purposes': pick(rng, ['business'], ['decoration'], None), 'supported_guarantees': pick(rng, ['credit', 'guarantee'], None),
                         'maximum_amount': pick(rng, money(50000000), None), 'maximum_term_months': pick(rng, 36, None),
                         'permitted_decoration_relations': pick(rng, ['self_owned', 'parents'], None)})
    entities = {
        'customer': [customer], 'risk_assessment': [assessment], 'product_terms': pick(rng, [terms], []),
        'loan_policy': pick(rng, [policy], [], []), 'account': [row('a1', {'available': pick(rng, money(20000000), money(1), None)})],
        'limit_check': pick(rng, [row('l1', {'product_id': 'p1', 'check': 'fast_redemption_limit', 'remaining': pick(rng, money(100000), None)})], []),
        'risk_scheme_mapping': pick(rng, [], [row('m1', {'approval_status': pick(rng, 'APPROVED', 'CONFIRMED_FOR_BANK_SCENARIO', 'DRAFT'), 'approval_document_id': 'doc',
                                                          'target_scheme': 'S', 'source_scheme': 'S', 'customer_scheme': 'S', 'seller_scheme': 'S', 'manager_scheme': 'M',
                                                          'mappings': [{'source_grade': 'R2', 'comparable_grade': pick(rng, 2, 9), 'customer_grade': pick(rng, 3, 5), 'seller_grade': 2, 'manager_grade': 2}]})]),
        'qualification': [row('q%d' % n, {'check': code, 'product_id': 'p1', 'status': pick(rng, 'PASS', 'FAIL', 'STALE'), 'value': pick(rng, True, False, None)})
                          for n, code in enumerate(sorted({a['核验定义代码'] for a in MODEL['atoms'].values() if a.get('核验定义代码')})) if rng.random() < 0.5],
        'sale_state': pick(rng, [], [row('s1', {'product_id': 'p1', 'product_share_id': None, 'natural_person_allowed': pick(rng, True, False)})]),
        'bank_record': pick(rng, [], [row('b1', {'record_type': 'income', 'facts': {'monthly_debt_payment_yuan': pick(rng, 6000, 100, True, None)}})]),
    }
    intent = {k: v for k, v in {
        'amount': pick(rng, money(1000000), money(0), money(150000), None, 'bad'), 'term_months': pick(rng, 12, 0, 120, None, '12'),
        'purpose': pick(rng, 'business', 'decoration', 'consumption', None), 'guarantee': pick(rng, 'credit', 'mortgage', 'pledge', 'guarantee', None),
        'channel': pick(rng, 'mobile', 'branch', None), 'principal_requirement': pick(rng, 'accept_fluctuation', 'no_loss', None),
        'decoration_house_relation': pick(rng, 'self_owned', 'self', 'parents', None), 'house_age_years': pick(rng, 10, 30, None),
        'uses_fast_redemption': pick(rng, True, False, None), 'fast_redemption_amount': pick(rng, money(50000), money(500000), None),
        'account_id': pick(rng, 'a1', None), 'external_share': pick(rng, True, False, None), 'entry': pick(rng, 'proactive_marketing', 'self', None),
        'stage': pick(rng, 'signing', 'browsing', None), 'is_auction_house': pick(rng, True, False, None), 'purchase_stage': None,
        'uses_existing_lots': pick(rng, True, False), 'uses_professional_treatment': pick(rng, True, False), 'requires_redemption': pick(rng, True, False),
        'partial_redemption': pick(rng, True, False), 'new_assessment_requested': pick(rng, True, False), 'compares_actual_cost': pick(rng, True, False),
    }.items() if v is not None or rng.random() < 0.3}
    checks = {code: {'check': code, 'status': pick(rng, 'PASS', 'FAIL', 'UNKNOWN'), 'evidence': [{'entity_type': 'customer', 'entity_id': 'c1'}], 'reason_code': 'BANK'}
              for code in sorted({a['核验定义代码'] for a in MODEL['atoms'].values() if a.get('核验定义代码')}) if rng.random() < 0.3}
    system = {key: pick(rng, True, False, None) for key in ('decision_reasons_recorded', 'card_claims_within_scope', 'audit_record_written', 'relevant_input_changed', 'recomputed_from_current_inputs',
                                                              'demo_mode', 'mock_dependencies_labeled', 'real_judgment_mode', 'only_eligible_candidates_ranked', 'existing_ranking_and_dedup_applied')}
    return entities, intent, product, checks, pick(rng, 'wealth', 'loan', 'other', None), system


def run(engine_cls, scenario_value, **extra):
    entities, intent, product, checks, mode, system = copy.deepcopy(scenario_value)
    engine = engine_cls(MODEL, entities, intent, product, None, checks, {}, mode=mode, **extra)
    engine.system = system
    atoms = {aid: (engine.atom(aid), engine.atoms[aid]['reasonCode'], json.dumps(engine.atoms[aid]['sources'], sort_keys=True, default=str))
             for aid in MODEL['atoms']}
    roots = {d: engine.decision(d) for d in ('D17', 'D27')}
    return atoms, roots, getattr(engine, 'applicable_risk', None)


SCENARIOS = [scenario(random.Random(seed)) for seed in range(400)]


@pytest.mark.parametrize('index', range(len(SCENARIOS)))
def test_every_condition_and_root_is_unchanged_in_the_base_engine(index):
    assert run(new_br.ConditionEngine, SCENARIOS[index], bindings=BINDINGS) == run(OLD_BR.ConditionEngine, SCENARIOS[index])


@pytest.mark.parametrize('index', range(len(SCENARIOS)))
def test_every_condition_and_root_is_unchanged_in_the_runtime_engine(index):
    assert run(new_rt.Bank12ConditionEngine, SCENARIOS[index], bindings=BINDINGS) == run(OLD_RT.Bank12ConditionEngine, SCENARIOS[index])


def test_the_scenarios_exercise_every_outcome_of_every_bound_condition_kind():
    seen = {}
    for value in SCENARIOS:
        atoms, _, _ = run(new_rt.Bank12ConditionEngine, value, bindings=BINDINGS)
        for aid, (truth, _, _) in atoms.items():
            seen.setdefault(aid, set()).add(truth)
    # not_provided is UNKNOWN by definition; every other bound condition must be seen both TRUE and FALSE.
    bound = {aid for aid, b in BINDINGS['atoms'].items() if b['kind'] != 'not_provided'} | set(BINDINGS['runtimeOverrides'])
    narrow = sorted(aid for aid in bound if not {'TRUE', 'FALSE'} <= seen[aid])
    assert not narrow, 'scenarios never reach both TRUE and FALSE for: ' + ', '.join(narrow)


def test_legacy_ranking_bonuses_come_from_the_asset():
    products = [{'data': {'id': k}, 'meta': {}} for k in ['a', 'b', 'c']]
    items = [{'product_id': k, 'product_share_id': None, 'kind': 'loan', 'atoms': atoms, 'rankingInputs': {'guarantee': g}}
             for k, g, atoms in [('a', 'guarantee', [{'id': 'A71', 'truth': 'TRUE'}]), ('b', 'credit', [{'id': 'A71', 'truth': 'TRUE'}]),
                                 ('c', 'credit', [{'id': 'A43', 'truth': 'TRUE'}, {'id': 'A71', 'truth': 'TRUE'}])]]
    assert new_br.rank_and_dedupe(copy.deepcopy(items), products, {}, 'loan', BINDINGS) == OLD_BR.rank_and_dedupe(copy.deepcopy(items), products, {}, 'loan')


def test_the_worker_copy_of_the_bindings_is_the_package_asset():
    assert json.loads(new_br.DEFAULT_BINDINGS.read_text(encoding='utf-8')) == BINDINGS
    package = json.loads((RESOURCES / 'patch-1.1.7' / 'package.json').read_text(encoding='utf-8'))
    assert package['metadata']['recommendationAssets']['atomBindings']['content'] == BINDINGS


def test_the_executors_hold_no_condition_or_decision_numbers():
    """Phase 4 acceptance: changing a rule means publishing a new package; the executor code names no rule."""
    for name in ('bank_recommendation.py', 'recommendation_runtime.py'):
        text = (Path(new_br.__file__).parent / name).read_text(encoding='utf-8')
        assert not re.search(r"\b[AD]\d{1,3}\b", text), name


@pytest.mark.parametrize('broken', [
    {'atoms': {'A01': {'kind': 'eval_python'}}, 'decisionRoots': {}},
    {'atoms': {}, 'decisionRoots': {}, 'runtimeOverrides': {'A11': {'kind': 'unknown'}}},
    {'atoms': {'A999': {'kind': 'mode_known'}}, 'decisionRoots': {}},
    {'atoms': {}, 'decisionRoots': {'wealth': 'D99'}},
])
def test_bindings_outside_the_fixed_kinds_or_the_model_are_refused(broken):
    with pytest.raises(new_br.WorkerError):
        new_br.validate_bindings(broken, MODEL)
