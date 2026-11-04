"""Validate local protocol schemas and generated domain examples without network."""
import json
from pathlib import Path
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT=Path(__file__).resolve().parent
schemas=[json.loads(p.read_text(encoding='utf-8')) for p in ROOT.glob('*.schema.json')]
registry=Registry().with_resources((s['$id'],Resource.from_contents(s)) for s in schemas)
for schema in schemas:
    Draft202012Validator.check_schema(schema)
domain=next(s for s in schemas if s['title']=='DomainPackage')
validator=Draft202012Validator(domain,registry=registry)
files=[]
for filename in ('finance.json','manufacturing.json','human-resources.json','jsonld/package.json'):
    package=json.loads((ROOT.parent/'examples'/filename).read_text(encoding='utf-8'))
    errors=list(validator.iter_errors(package))
    if errors:
        raise SystemExit(f'{filename}: '+ '; '.join(e.message for e in errors))
    files.append(filename)
for filename in sorted((ROOT.parent/'domains').glob('*/1.1.0/**/*.json')):
    package=json.loads(filename.read_text(encoding='utf-8'))
    if not isinstance(package,dict) or 'packageKind' not in package:
        continue
    errors=list(validator.iter_errors(package))
    if errors:
        raise SystemExit(str(filename.relative_to(ROOT.parent))+': '+ '; '.join(str(e.json_path)+': '+e.message for e in errors))
    files.append(filename.relative_to(ROOT.parent).as_posix())
print(json.dumps({'passed':True,'schemaCount':len(schemas),'validatedExamples':files,'scope':'JSON Schema structural validation only; no business/engine acceptance'}))
