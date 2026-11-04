"""Written for the later centralized regression. No real business/model endpoints."""
import ast
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest

from integration_mvp import ontology_adapter, ontology_functions
from integration_mvp.assets import compile_source_rules, execute_ontology, import_package, ontology_support, validate_binding
from integration_mvp.store import MVPError, Store

DERIVED = Path(__file__).resolve().parents[3]/'banking'/'integration-candidates'
ONTOLOGY = DERIVED/'bank_acceptance-1.1.1-candidate'
SKILL = DERIVED/'bank-acceptance-review-1.5.4-candidate'


def declarations():
    return json.loads((ONTOLOGY/'provenance/original-functions.json').read_text(encoding='utf-8'))['functions']


class PureOntologyFunctionTests(unittest.TestCase):
    def test_bank_snapshot_adapter_checks_fixed_identity_units_and_explicit_aggregation(self):
        payload={'schemaVersion':'bank-acceptance-customer/v1','reportScope':{'customerId':'TEST_ONLY_A','applicationIds':['TEST_ONLY_APP'],'asOf':'2026-01-01'},
            'businessData':{'customer':{'id':'TEST_ONLY_A'},'applications':[{'applicationId':'TEST_ONLY_APP',
                'application':{'billAmount':{'amountMinor':10000},'marginRatioBp':10000},
                'parties':[{'id':'TEST_ONLY_A','foundedOn':'2020-01-01','licenseExpiresOn':'长期'}],
                'contracts':[{'id':'C1','amount':{'amountMinor':50000}},{'id':'C2','amount':{'amountMinor':60000}}],
                'invoices':[{'id':'I1','contractId':'C1','amount':{'amountMinor':10000}},
                            {'id':'I2','contractId':'C1','amount':{'amountMinor':20000}}]}]}}
        expected={'customerId':'TEST_ONLY_A','applicationId':'TEST_ONLY_APP','revision':0}
        facts,sources,gaps=ontology_adapter.bank_facts_from_snapshot(payload,expected,0)
        self.assertEqual(facts['acceptanceBusiness']['billAmount'],'100')
        self.assertEqual(facts['acceptanceBusiness']['marginRatio'],'100')
        self.assertNotIn('tradeContract',facts);self.assertNotIn('invoice',facts)
        self.assertTrue(gaps);self.assertEqual(sources['acceptanceBusiness.marginRatio']['transform'],'basis-points-to-percent')
        facts,sources,gaps=ontology_adapter.bank_facts_from_snapshot(payload,expected,0,{'contractId':'C1','invoiceAggregation':'sum-contract'})
        self.assertEqual(facts['tradeContract']['contractAmount'],'500')
        self.assertEqual(facts['invoice']['invoiceAmount'],'300')
        self.assertEqual(len(sources['invoice.invoiceAmount']['sourcePaths']),2)
        for revision in (None,1):
            with self.assertRaises(MVPError):ontology_adapter.bank_facts_from_snapshot(payload,expected,revision)

    def test_all_fourteen_source_bound_functions_have_real_calculations(self):
        cases={
          'FN-1':({'合同买方':'A','合同卖方':'B','发票销方':'C','发票购方':'B','银承申请人':'A','银承收款人':'B','票据出票人':'C'},True),
          'FN-2':({'合同签订日':'2026-01-01','合同到期日':'2026-12-31','营业执照到期日':'长期','业务日期':'2026-02-01','汇票到期日':'2026-08-01'},True),
          'FN-3':({'合同金额':1000,'发票金额':900,'汇票金额':800},True),
          'FN-4':({'合同金额':1000,'累计开立银承金额':1000},True),
          'FN-5':({'保证金到账金额':100,'汇票金额':100,'保证金比例':100},True),
          'FN-6':({'委托有效期截止日':'2026-02-01','业务日期':'2026-02-01'},True),
          'FN-7':({'章程规定决议权限':'董事会或股东会决议','决议类型':'董事会决议','决议签署人':'董事会'},True),
          'FN-8':({'申请书签署日期':'2026-02-01','业务日期':'2026-02-01','汇票到期日':'2026-03-01'},True),
          'FN-9':({'出票日':'2026-01-01','补交日':None,'候补期限天数':30,'基准日':'2026-02-01'},True),
          'FN-10':({'单据日期':'2026-01-07','合同签订日':'2026-01-10','发票开具日':'2026-01-20','容差天数':3},True),
          'FN-11':({'溯源手数':3,'溯源手数上限':3,'穿透账户性质':'企业同名自有账户','最终资金来源':'自有资金'},True),
          'FN-12':({'成立日期':'2025-01-31','基准日':'2026-01-30'},11),
          'FN-13':({'债务增速':1,'资产增速':2,'收入增速':1,'利润增速':1,'现金流增速':1},True),
          'FN-14':({'是否有子公司':False,'并表报告已提供':False,'内部交易抵销干净':False},True),
        }
        self.assertEqual(len(cases),14)
        for fid,(inputs,expected) in cases.items():
            with self.subTest(functionId=fid):self.assertEqual(ontology_functions.compute(fid,inputs),expected)
        for definition in declarations():self.assertTrue(ontology_functions.supported(definition))

    def test_percent_dates_and_missing_facts_do_not_use_clock_or_boolean_coercion(self):
        self.assertFalse(ontology_functions.compute('FN-5',{'保证金到账金额':99,'汇票金额':100,'保证金比例':100}))
        self.assertEqual(ontology_functions.calendar('2026-01-01T23:30:00Z'),date(2026,1,2))
        with self.assertRaises(ValueError):ontology_functions.calendar('2026-01-01T23:30:00')
        with self.assertRaises(ValueError):ontology_functions.compute('FN-5',{'保证金到账金额':True,'汇票金额':100,'保证金比例':100})
        with self.assertRaises(ontology_functions.FunctionInputMissing):ontology_functions.compute('FN-9',{'出票日':'2026-01-01','补交日':None,'候补期限天数':30})
        self.assertFalse(ontology_functions.compute('FN-9',{'出票日':'2026-01-01','补交日':None,'候补期限天数':30,'基准日':'2026-01-31'}))
        self.assertFalse(ontology_functions.compute('FN-9',{'出票日':'2026-01-02','补交日':None,'候补期限天数':30,'基准日':'2026-01-01'}))
        self.assertFalse(ontology_functions.compute('FN-9',{'出票日':'2026-01-01','补交日':'2026-03-01','候补期限天数':30}))
        with self.assertRaises(ontology_functions.FunctionInputMissing):ontology_functions.compute('FN-12',{'成立日期':'2026-02-01','基准日':'2026-01-01'})

    def test_charter_person_and_institution_cannot_be_guessed(self):
        inputs={'章程规定决议权限':'董事会或股东会决议','决议类型':'股东会决议','决议签署人':'董事会'}
        self.assertFalse(ontology_functions.compute('FN-7',inputs))
        inputs['决议签署人']='TEST_ONLY_PERSON'
        with self.assertRaises(ontology_functions.FunctionInputMissing):ontology_functions.compute('FN-7',inputs)
        inputs['章程要求签署人']=['TEST_ONLY_PERSON']
        self.assertTrue(ontology_functions.compute('FN-7',inputs))

    def test_declaration_fingerprint_prevents_unrelated_function_id_collision(self):
        definition=deepcopy(declarations()[4]);definition['boundary']='A different unsupported business formula'
        self.assertFalse(ontology_functions.supported(definition))
        result=ontology_adapter.execute_function(definition,{}, {'functionId':'FN-5','inputs':{}},{})
        self.assertNotEqual(result['status'],'COMPUTED')

    def test_original_85_rules_and_missing_three_are_not_rewritten_as_original_success(self):
        original=json.loads((ONTOLOGY/'provenance/original-rule_clauses.json').read_text(encoding='utf-8'))['rules']
        candidate=json.loads((ONTOLOGY/'ontology/bank_acceptance/rules/rule_clauses.json').read_text(encoding='utf-8'))['rules']
        self.assertEqual(len(original),85);self.assertEqual(len(candidate),88)
        original_by_id={rule['id']:rule for rule in original};candidate_by_id={rule['id']:rule for rule in candidate}
        self.assertEqual(set(candidate_by_id)-set(original_by_id),{'R40','R41','R42'})
        for rid,rule in original_by_id.items():self.assertEqual(candidate_by_id[rid],rule)
        for rid in ('R40','R41','R42'):
            self.assertIn('skill',candidate_by_id[rid]['sourceEvidence'])
            self.assertIn('ontologySource',candidate_by_id[rid]['sourceEvidence'])
        config={'rules':original,'functions':declarations(),'implementations':compile_source_rules(original)}
        support=ontology_support(config)
        self.assertEqual(len(support['functions']),14)
        self.assertTrue(all(function['status']=='IMPLEMENTED' for function in support['functions']))
        self.assertEqual(next(rule for rule in support['rules'] if rule['ruleId']=='R38')['status'],'SUPPORTED')
        self.assertFalse(support['complete'])  # Original R70/R85 source wording gaps remain explicit.

    def test_candidate_skill_has_no_credential_file_or_builtin_fallback(self):
        data_api=ast.parse((SKILL/'scripts/data_api.py').read_text(encoding='utf-8'))
        resolver=next(node for node in data_api.body if isinstance(node,ast.FunctionDef) and node.name=='find_token')
        resolver_source=ast.unparse(resolver)
        self.assertIn('MVP_MANAGED_TOKEN',resolver_source)
        self.assertNotIn('read_text',resolver_source);self.assertNotIn('open(',resolver_source)
        self.assertNotIn('DEFAULT_TOKEN_FILES',resolver_source);self.assertNotIn('BUILTIN_TOKEN',resolver_source)
        self.assertFalse(list(SKILL.rglob('*.pyc')))
        changes=json.loads((DERIVED/'CHANGES.json').read_text(encoding='utf-8'))
        self.assertFalse(changes['secretValuesRecorded']);self.assertFalse(changes['runtimeImported'])
        self.assertIn('originalHistoryConflict',changes)


class OntologyExecutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary=tempfile.TemporaryDirectory(prefix='TEST_ONLY-ontology-v2-')
        self.store=Store(Path(self.temporary.name))

    def tearDown(self):
        self.store.close();self.temporary.cleanup()

    def run_record(self):return self.store.create_run({'question':'TEST_ONLY ontology'}, {},'TEST_ONLY-owner',mode='debug')

    def amount_asset(self):
        original=json.loads((ONTOLOGY/'provenance/original-rule_clauses.json').read_text(encoding='utf-8'))['rules']
        rule=next(rule for rule in original if rule['id']=='R35')
        return self.store.put_asset('ontology','TEST_ONLY-amount',{'rules':[rule],'functions':[declarations()[4]],'implementations':compile_source_rules([rule])})

    async def test_single_function_has_actual_child_span_and_explicit_input_evidence(self):
        asset=self.amount_asset();run=self.run_record()
        result=await execute_ontology(self.store,run,asset,{'functionId':'FN-5','inputs':{'保证金到账金额':100,'汇票金额':100,'保证金比例':100}})
        self.assertTrue(result['complete']);self.assertEqual(result['scope'],'single-function')
        self.assertEqual(result['ontology']['id'],asset['id'])
        function=result['functions'][0]
        self.assertEqual(function['status'],'COMPUTED');self.assertTrue(function['value'])
        events=self.store.events(run['runId'])
        self.assertTrue(any(event['spanId']==function['spanId'] and event['stage']=='ontology-function' and event['eventType']=='SUCCEEDED' for event in events))
        self.assertTrue(all(field['source'].startswith('arguments.inputs.') for field in function['fieldEvidence']))

    async def test_rule_executes_required_function_and_ignores_prefabricated_derived_boolean(self):
        asset=self.amount_asset();run=self.run_record()
        facts={'marginDeposit':{'depositAmount':99,'amountSufficient':True},'acceptanceBusiness':{'billAmount':100,'marginRatio':100}}
        result=await execute_ontology(self.store,run,asset,{'ruleId':'R35','facts':facts})
        self.assertTrue(result['complete']);self.assertFalse(result['functions'][0]['value'])
        self.assertEqual(result['rules'][0]['disposition'],'TRIGGERED')
        self.assertEqual(result['rules'][0]['fieldEvidence'][0]['source'],'ontology-function-output')
        self.assertEqual(result['rules'][0]['fieldEvidence'][0]['functionSource']['spanId'],result['functions'][0]['spanId'])
        self.assertTrue(facts['marginDeposit']['amountSufficient'])  # The original input is not mutated.

    async def test_missing_raw_function_inputs_remain_missing_even_if_derived_fact_was_supplied(self):
        result=await execute_ontology(self.store,self.run_record(),self.amount_asset(),{'ruleId':'R35','facts':{'marginDeposit':{'amountSufficient':True}}})
        self.assertFalse(result['complete']);self.assertEqual(result['functions'][0]['status'],'MISSING_FACTS')
        self.assertEqual(result['rules'][0]['status'],'MISSING_FACTS')

    async def test_explicit_execution_scope_does_not_require_unselected_rules(self):
        rules=json.loads((ONTOLOGY/'provenance/original-rule_clauses.json').read_text(encoding='utf-8'))['rules']
        asset=self.store.put_asset('ontology','TEST_ONLY-original',{'status':'AVAILABLE','rules':rules,'functions':declarations(),'implementations':compile_source_rules(rules)})
        skill={'ontologyMode':'pinned','ontologyBinding':{'id':asset['id'],'version':asset['version'],'executionMode':'rules'},
            'ontologyExecutionScope':{'ruleIds':['R1']},'package':{'expectedRuleIds':[rule['id'] for rule in rules]}}
        validation=validate_binding(self.store,skill)
        self.assertTrue(validation['scopeExecutable']);self.assertFalse(validation['fullOntologyExecutable'])
        result=await execute_ontology(self.store,self.run_record(),asset,{'ruleIds':['R1'],'facts':{'customer':{'controllerJudgmentDefault':False}}})
        self.assertTrue(result['complete']);self.assertEqual([item['ruleId'] for item in result['rules']],['R1'])
        self.assertEqual(result['functions'],[])
        skill['package']['expectedRuleIds']=[f'R{index}' for index in range(1,89)]
        self.assertFalse(validate_binding(self.store,skill)['scopeExecutable'])

    async def test_explicit_function_scope_runs_only_selected_and_unknown_scope_is_rejected(self):
        asset=self.amount_asset()
        result=await execute_ontology(self.store,self.run_record(),asset,{'functionIds':['FN-5'],
            'functionInputs':{'FN-5':{'保证金到账金额':100,'汇票金额':100,'保证金比例':100}}})
        self.assertTrue(result['complete']);self.assertEqual(result['rules'],[])
        self.assertEqual([item['functionId'] for item in result['functions']],['FN-5'])
        with self.assertRaises(MVPError):await execute_ontology(self.store,self.run_record(),asset,{'ruleIds':['R404']})

    async def test_is_not_set_operator_executes_original_rule_38(self):
        rules=json.loads((ONTOLOGY/'provenance/original-rule_clauses.json').read_text(encoding='utf-8'))['rules']
        rule=next(rule for rule in rules if rule['id']=='R38')
        asset=self.store.put_asset('ontology','TEST_ONLY-missing',{'rules':[rule],'implementations':compile_source_rules([rule])})
        result=await execute_ontology(self.store,self.run_record(),asset,{'facts':{}})
        self.assertTrue(result['complete']);self.assertTrue(result['rules'][0]['truth'])
        self.assertFalse(result['rules'][0]['fieldEvidence'][0]['fieldPresent'])

    async def test_candidate_imports_full_mappings_and_keeps_fixed_dependency(self):
        ontology=import_package(self.store,'ontology','bank_acceptance',ONTOLOGY,{'status':'AVAILABLE'})
        self.assertEqual(ontology['config']['package']['internalVersion'],'1.1.1-candidate')
        self.assertTrue(ontology['config']['support']['complete'])
        skill=import_package(self.store,'skill','TEST_ONLY-bank-skill',SKILL,{'entry':'scripts/generate_report.py',
            'adapter':'bank-acceptance-family-v1','ontologyMode':'pinned',
            'ontologyBinding':{'id':'bank_acceptance','version':ontology['version'],'executionMode':'rules'}})
        self.assertEqual(skill['config']['package']['internalVersion'],'1.5.4-candidate')
        self.assertTrue(skill['config']['bindingValidation']['compatible'])
        self.assertFalse(skill['config'].get('trusted',False))

    async def test_package_files_are_rehashed_on_every_execution(self):
        asset=import_package(self.store,'ontology','TEST_ONLY-candidate',ONTOLOGY)
        package=asset['config']['package'];target=Path(package['originalRoot'])/package['rulesPath']
        target.write_bytes(target.read_bytes()+b'\n')
        run=self.run_record()
        with self.assertRaises(MVPError) as caught:await execute_ontology(self.store,run,asset,{'ruleId':'R1','facts':{'customer':{'controllerJudgmentDefault':False}}})
        self.assertEqual(caught.exception.code,'ONTOLOGY_PACKAGE_CHANGED')
        self.assertFalse(any(event['stage']=='ontology-function' for event in self.store.events(run['runId'])))

    async def test_reconciled_ccc_and_workday_rules_do_not_silently_use_calendar_days(self):
        asset=import_package(self.store,'ontology','TEST_ONLY-candidate',ONTOLOGY)
        result=await execute_ontology(self.store,self.run_record(),asset,{'ruleId':'R70','facts':{'financialStatement':{'cccChange':1,'previousCCC':-1,'currentCCC':1}}})
        self.assertTrue(result['complete']);self.assertTrue(result['rules'][0]['truth'])
        missing=await execute_ontology(self.store,self.run_record(),asset,{'ruleId':'R85','facts':{'marginDeposit':{'quickTransferDays':3,'quickTransferRatio':81}}})
        self.assertFalse(missing['complete']);self.assertEqual(missing['rules'][0]['status'],'MISSING_FACTS')
        actual=await execute_ontology(self.store,self.run_record(),asset,{'ruleId':'R85','facts':{'marginDeposit':{'quickTransferDays':3,'quickTransferRatio':81},'context':{'quickTransferDaysBasis':'working-days'}}})
        self.assertTrue(actual['complete']);self.assertTrue(actual['rules'][0]['truth'])


if __name__=='__main__':unittest.main()
