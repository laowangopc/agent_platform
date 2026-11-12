"""Incremental fixture checks; real offline/browser/model acceptance stays separate."""
from pathlib import Path
import copy,json
import pytest
from integration_mvp.controlled_resources import validate_input,ControlledCapabilities
from integration_mvp.generic_assets import validate_generic
from integration_mvp.reusable_assets import AssetRegistry
from integration_mvp.store import Store,MVPError

def table():return {'title':'TEST_ONLY','schema':{'fields':[{'name':'id','type':'string'},{'name':'amount','type':'number'}]},'rows':[{'id':'A001','amount':12.5}]}

def test_new_pack_stays_separate_from_the_48_curated_resources_and_has_fixed_license_sources(tmp_path):
 root=Path(__file__).resolve().parents[4]/'resources';new=json.loads((root/'github-incremental-20261106/assets.json').read_text(encoding='utf-8'))['items'];old=json.loads((root/'curated-20261106/ASSETS.json').read_text(encoding='utf-8'))['items'];keys={(a['kind'],a['id']) for a in old};store=Store(tmp_path/'store');registry=AssetRegistry(store)
 assert len(new)==6 and not keys.intersection((a['kind'],a['id']) for a in new)
 for a in new:
  validate_generic(a['kind'],a['config']);assert len(a['config']['source']['commit'])==40 and a['config']['source']['files'];registry.save(a['kind'],a['id'],a['config'])
 assert len(registry.catalog())==6;store.close()

def test_table_input_accepts_only_declared_inline_fields_and_numeric_aggregation():
 valid=table();validate_input('data.table.validate',valid);validate_input('spreadsheet.report.create',{**valid,'aggregateFields':['amount']})
 for changed in [{**valid,'url':'https://external.invalid'},{**valid,'aggregateFields':['id']},{**valid,'rows':[{'not_declared':12}]}]:
  with pytest.raises(MVPError):validate_input('spreadsheet.report.create',changed)
 duplicate=copy.deepcopy(valid);duplicate['schema']['fields'].append(duplicate['schema']['fields'][0])
 with pytest.raises(MVPError):validate_input('data.table.validate',duplicate)

def test_data_quality_issues_reach_checker_without_overwriting_original_values():
 value=table();value['rows']=[{'id':'A001','amount':-10},{'id':'A001','amount':None}];before=copy.deepcopy(value);validate_input('data.table.validate',value);assert value==before

def test_accessibility_contract_never_accepts_remote_url_file_or_credentials():
 value={'title':'TEST_ONLY','html':'<main><h1>测试</h1></main>'};validate_input('web.accessibility.check',value)
 for field in ['url','path','command','apiKey']:
  with pytest.raises(MVPError):validate_input('web.accessibility.check',{**value,field:'TEST_ONLY'})

def test_server_tool_schemas_keep_nested_bounds_and_explicit_summary_selection():
 from jsonschema import Draft202012Validator
 for ident in ['data.table.validate','spreadsheet.report.create','web.accessibility.check']:Draft202012Validator.check_schema(ControlledCapabilities.tool_schema(ident))
 assert ControlledCapabilities.tool_schema('spreadsheet.report.create')['properties']['rows']['maxItems']==200
 assert 'aggregateFields' not in ControlledCapabilities.tool_schema('spreadsheet.report.create')['required']

def test_literal_long_cells_increase_spreadsheet_row_height_without_dropping_text():
 import importlib.util
 path=Path(__file__).resolve().parents[4]/'server/resource_spreadsheet_layout.py';spec=importlib.util.spec_from_file_location('resource_spreadsheet_layout',path);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
 assert m.row_height(['A001'],[32])==26
 assert m.row_height(['=HYPERLINK("https://example.invalid","TEST_ONLY")'],[32])>=42
 assert m.row_height(['中文内容'*10],[32])>=58
 with pytest.raises(ValueError):m.row_height(['中'*500],[32])
