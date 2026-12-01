"""Centralized acceptance of locked standards and cross-industry assembly inputs."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[2]
CURRENT=json.loads((ROOT/'domains/manifest.json').read_text(encoding='utf-8'))['version']
sys.path.insert(0,str(ROOT/'worker'))
from uap_worker.skill_plan import compile_plan

def load(path):return json.loads((ROOT/path).read_text(encoding='utf-8'))
def sha(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode('utf-8')).hexdigest()

def test_all_standard_imports_are_locked_and_source_bytes_match():
    manifest=load('domains/standards/manifest.json')
    files=manifest['files'];assert len({f['path'] for f in files})==len(files)
    iris=set()
    imports=set()
    for record in files:
        source=ROOT/'domains/standards'/record['path'];raw=source.read_bytes()
        assert hashlib.sha256(raw).hexdigest()==record['sha256']
        assert raw.decode('utf-8-sig',errors='strict')
        if source.suffix=='.rdf':
            tree=ET.fromstring(raw)
            iris.update(n.attrib.get('{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about') for n in tree.iter('{http://www.w3.org/2002/07/owl#}Ontology'))
            imports.update(n.attrib.get('{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource') for n in tree.iter('{http://www.w3.org/2002/07/owl#}imports'))
    assert imports-iris==set(), 'Every selected standard dependency must be local, not fetched at runtime'
    assert manifest['pins']['bian']['commit']=='b58bf4c2c300dd018afc084e9bb24b7adaaa3500'
    assert manifest['pins']['fibo']['commit']=='2d73435a4419b66b7c9f44cb9763e35fe8ac7890'

def test_mapping_identifiers_resolve_to_locked_source_definitions_and_do_not_assert_equivalence():
    mapping=load('domains/banking/'+CURRENT+'/semantic-mappings.json')['definition']
    assert len(mapping['mappings'])>=9
    for entry in mapping['mappings']:
        assert entry['relation']=='related'
        source=entry['source'];raw=(ROOT/'domains/standards'/source['path']).read_bytes()
        assert hashlib.sha256(raw).hexdigest()==source['sha256']
        tree=ET.fromstring(raw)
        assert any(n.attrib.get('{http://www.w3.org/1999/02/22-rdf-syntax-ns#}about')==entry['targetIri'] for n in tree)
    bundle=load('domains/banking/'+CURRENT+'/ontology-bundle.json')['definition']
    business=''.join(f['content'] for f in bundle['files'] if f['path'].startswith('schema/'))
    assert 'equivalentClass' not in business and 'owl:imports' not in business
    assert any(f['path'].startswith('reference/') for f in bundle['files'])

def test_same_generic_skill_definition_is_compilable_in_three_industries():
    definitions=[]
    for domain in ['banking','manufacturing','human-resources']:
        pkg=load('domains/'+domain+'/'+CURRENT+'/foundation.json')
        skill=next(s for s in pkg['skills'] if s['id']=='validate-input-completeness')
        assert compile_plan(skill,pkg)['legacy'] is False
        definitions.append(skill)
    assert all(sha(s)==sha(definitions[0]) for s in definitions)
    assert sha(definitions[0])==load('domains/manifest.json')['sharedSkillDigest']

def test_all_new_skill_plans_compile_only_after_full_assembly():
    for domain in ['banking','manufacturing','human-resources']:
        base=load('domains/'+domain+'/'+CURRENT+'/foundation.json')
        for file in (ROOT/'domains'/domain/CURRENT/'applications').glob('*.json'):
            app=json.loads(file.read_text(encoding='utf-8'))
            pkg={**app,'skills':base['skills']+app['skills']}
            assert app['executionTests']
            for case in app['executionTests']:
                assert any(a['path'].startswith('result.skills.') for a in case['assertions'])
                assert any(a['path'].startswith('evidence.') for a in case['assertions'])
            assert all(m.get('connectionRevision',0)>0 for m in app.get('mappings',[]))
            assert all(compile_plan(skill,pkg)['planDigest'] for skill in pkg['skills'])

def test_historical_cq15_remains_a_gap_and_original_golden_cases_are_retained():
    old=load('banking/ontology/reference-1.0.0/bundle.json')['definition']
    cq15=next(q for q in old['queryContracts']['queries'] if q['id']=='CQ15')
    assert cq15['expected_state']=='knowledge_gap'
    assert len(old['queryContracts']['queries'])==18
    bank=load('banking/business_cases.json')
    cases=bank['cases'] if isinstance(bank,dict) else bank
    assert len(cases)==154
    for domain in ['manufacturing','human-resources']:
        old=load('examples/'+domain+'.json');new=load('domains/'+domain+'/'+CURRENT+'/applications/'+domain+'.json')
        assert len(old['tests'])==20 and new['tests']==old['tests']
        assert new['dataSource']['sourceMode']=='mock'

def test_post_sync_oracle_is_separate_from_seed_candidate_expectations():
    oracle=load('domains/mock-expectations.json')
    assert len(oracle['applications'])==8
    assert oracle['classification']=='SYNTHETIC_MOCK_SYNC_EXPECTATIONS'
    case=load('domains/banking/'+CURRENT+'/applications/bank-credit-exposure.json')['executionTests'][0]
    assert oracle['applications']['bank-credit-exposure']['expectedDecisions']!=case['expectedDecisions']
