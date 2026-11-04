"""Static asset audit only; does not execute engines, workflows, APIs or tests."""
import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator
try:
    from rdflib import Graph
except ImportError:
    Graph=None

ROOT=Path(__file__).resolve().parent


def main():
    package_schema=json.loads((ROOT.parent/'contracts/DomainPackage.schema.json').read_text(encoding='utf-8'))
    shared=json.loads((ROOT/'skills.json').read_text(encoding='utf-8'))['skills']
    packages=[json.loads(p.read_text(encoding='utf-8')) for p in sorted((ROOT/'packages').glob('*.json'))]
    assert len(packages)==6
    for package in packages:
        errors=list(Draft202012Validator(package_schema).iter_errors(package))
        assert not errors,'; '.join(f'{package["id"]} {list(e.path)} {e.message}' for e in errors)
        assert package['dataSource']['sourceMode']=='mock'
        assert len(package['tests'])>=20
        assert len({json.dumps(t['inputs'],sort_keys=True) for t in package['tests']})==len(package['tests'])
        assert package['skills'][:len(shared)]==shared
        assert all(s['toolIds'] for s in package['skills']),'Instructions-only assets cannot pass as executable Skills'
        assert all(f['type']!='date' for o in package['objectTypes'] for f in o['fields']),'Full-DL package projection must not emit unsupported date literals'
        assert all(b['effect']=='read' for s in package['skills'] for tool in s['toolIds'] for b in package['capabilityBindings'] if b['id']==tool),'Model Skills must be read-only'
        if Graph is not None:
            Graph().parse(data=package['ontology']['turtle'],format='turtle')
            Graph().parse(data=package['ontology']['shapes'],format='turtle')
        fields={o['id']:{f['name'] for f in o['fields']} for o in package['objectTypes']}
        for template in package.get('draftTemplates',[]):
            assert template['agentIds'] and set(template['agentIds'])<={a['id'] for a in package['agents']}
            assert set(template['bindings'])==set(template['inputSchema']['properties'])
            assert all(b['field'] in fields[b['objectType']] for b in template['bindings'].values())
        if package['id']=='bank-sme-presign':
            main=next(a for a in package['agents'] if a['id']==package['businessApp']['agentId'])
            assert 'draft-synthetic-sme-contract' not in main['skillIds']
            assert len(package['draftTemplates'])==1
        for seed in package['seedObjects']:
            assert set(seed['values'])<=fields[seed['type']]
        for mapping in package['mappings']:
            assert set(mapping['fields'])<=fields[mapping['objectType']]
        owned={(s['type'],s['id']) for s in package['seedObjects']}
        assert not any(typ=='ExposureItem' for typ,_ in owned),'Source-owned exposures cannot be shadow seeded'
    business=json.loads((ROOT/'business_cases.json').read_text(encoding='utf-8'))
    assert business['executionStatus']=='NOT_RUN'
    for package in packages:
        selected=[c for c in business['cases'] if c['appId']==package['id']]
        assert len(selected)>=20
        assert all(c['snapshotPolicy']=='capture-after-setup' for c in selected)
        assert all(c['classification']=='SYNTHETIC_SNAPSHOT_BUSINESS_CASE_NOT_RUN' for c in selected)
        if package['id']=='bank-knowledge':
            assert {c['expectedOntologyQuery'] for c in selected}=={f'CQ{i:02}' for i in range(1,19)}
            assert all(c['inputs']['queryId']==c['expectedOntologyQuery'] for c in selected)
    manifest=json.loads((ROOT/'manifest.json').read_text(encoding='utf-8'))
    connections=json.loads((ROOT/'connections.json').read_text(encoding='utf-8'))['connections']
    for connection in connections:
        config=connection['config']
        if config.get('method')=='GET':
            expected=['idempotencyKey'] if connection['id']=='bank-effect-query-mock' else ['id','customerId']
            assert config.get('requestFields')==expected,'Read HTTP transport must never forward workflow context or node outputs'
    for group in ['sharedSkills','templates','connections','ruleVectors','businessCases','modelEvaluation']:
        entry=manifest[group]
        assert hashlib.sha256((ROOT/entry['path']).read_bytes()).hexdigest()==entry['sha256'],group
    for path,entry in manifest['applications'].items():
        assert hashlib.sha256((ROOT/path).read_bytes()).hexdigest()==entry['sha256'],path
    public_data=json.loads((ROOT/'public-data'/'sources.json').read_text(encoding='utf-8'))
    assert public_data['fixtureRevision'].startswith('1.4.')
    assert {row['dataOrigin'] for row in public_data['sources']} == {'public_source'}
    assert public_data['derivedRecords']['dataOrigin']=='public_derived_synthetic'
    assert public_data['privateRecords']['dataOrigin']=='synthetic_fixture'
    assert hashlib.sha256((ROOT/manifest['publicData']['path']).read_bytes()).hexdigest()==manifest['publicData']['sha256']
    print(json.dumps({'staticSchemaAndManifestAudit':'PASS','rdfSyntax':'PASS' if Graph else 'NOT_RUN_RDFLIB_UNAVAILABLE','applications':len(packages),'ruleVectors':sum(len(p['tests']) for p in packages),'snapshotBusinessCases':len(business['cases']),'engineWorkflowAPIAndModelQualification':'NOT_RUN'}))


if __name__=='__main__':main()
