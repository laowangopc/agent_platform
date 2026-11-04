"""Create a locked platform import from an existing ontology, without changing the source."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat


def build(source: Path, destination: Path):
    source = source.resolve(strict=True)
    destination = destination.absolute()
    if destination.exists():
        raise ValueError('Output must be a new directory; prior versions are immutable')
    paths = sorted({p for pattern in ('schema/**/*.ttl', 'shapes/*.ttl', 'vocab/*.ttl',
                    'abox/candidates/*.trig', 'provenance/*.ttl', 'provenance/*.json',
                    'manifests/*.json', 'queries/cq/*.rq', 'queries/cq/contracts.json', 'tests/fixtures/test-only/*.ttl')
                    for p in source.glob(pattern) if p.is_file()})
    files = []
    for path in paths:
        if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('Linked source requires review: ' + str(path))
        if not path.resolve().is_relative_to(source):
            raise ValueError('Source escapes ontology root')
        data = path.read_bytes()
        files.append({'path': path.relative_to(source).as_posix(), 'sha256': hashlib.sha256(data).hexdigest(),
                      'content': data.decode('utf-8', errors='strict')})
    cb = 'urn:china-banking:core:'
    graph = 'urn:china-banking:graph:'
    provenance = next(f['content'] for f in files if f['path'] == 'schema/rbox/provenance.ttl')
    terms = [cb + term for term in re.findall(r'^cb:([A-Za-z0-9]+) a ', provenance, re.M)]
    terms.extend([cb+'publicationDate', cb+'documentDate'])
    projection = {
        'profile': 'explicit-evidence-v1',
        'metadataTerms': sorted(set(terms)),
        'declarationClassIris': ['http://www.w3.org/ns/prov#Entity', 'http://www.w3.org/ns/prov#Activity'],
        'declarationObjectPropertyIris': ['http://www.w3.org/ns/prov#wasDerivedFrom', 'http://www.w3.org/ns/prov#wasGeneratedBy'],
        'graphs': {'schema': graph+'schema:v0.1', 'vocabulary': graph+'vocabulary:v0.1',
                   'candidates': graph+'candidates:boc:v0.1', 'provenance': graph+'provenance:v0.1',
                   'research': graph+'research:boc:v0.1', 'release': graph+'release:boc:v0.1'},
        'evidenceModel': {
            'assertionClass': cb+'Assertion', 'subject': cb+'assertedSubject', 'predicate': cb+'assertedPredicate',
            'object': cb+'assertedObject', 'scope': cb+'scope', 'review': cb+'reviewStatus', 'rights': cb+'rightsStatus',
            'source': cb+'sourceDocument', 'locator': cb+'sourceLocator', 'precision': cb+'factualTimePrecision',
            'factualTime': cb+'factualTime', 'validFrom': cb+'validFrom', 'validThrough': cb+'validThrough',
            'temporalStatus': cb+'temporalStatus', 'allowedScopes': ['BOC only', 'BOC'],
            'approvedReview': 'business_approved',
            'approvedRights': ['release-authorized', 'open-license-verified', 'public-domain-verified'],
            'testNamespace': 'urn:china-banking:test:'
        },
        'projectionContract': 'Metadata stays in full evidence graphs with original dates; no business axiom is silently dropped. No remote imports.'
    }
    contracts = json.loads(next(f['content'] for f in files if f['path'] == 'queries/cq/contracts.json'))
    definition = {'files': files, 'projection': projection, 'queryContracts': contracts, 'asOf': '2026-10-24',
                  'accessPolicy': {'readRoles': ['BUILDER', 'REVIEWER', 'OPERATOR'],
                                   'knowledgeSpace': 'banking-general-and-boc-public-candidates'},
                  'source': {'ontologyVersion': '0.1.0', 'businessReview': 'pending',
                             'rightsStatus': 'public_copyright_permission_not_verified',
                             'classification': 'TECHNICAL_CANDIDATE', 'scope': 'banking-general-with-boc-instances-only',
                             'sourcePath': str(source), 'derivedViewDoesNotApproveSource': True}}
    bundle = {'id': 'china-banking-ontology', 'version': '1.0.0', 'name': '银行通用本体与BOC公开研究证据',
              'definition': definition}
    destination.mkdir(parents=True)
    originals = destination/'originals'
    for f in files:
        target = originals/f['path']; target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source/f['path'], target)
        assert hashlib.sha256(target.read_bytes()).hexdigest() == f['sha256']
    (destination/'bundle.json').write_text(json.dumps(bundle, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    (destination/'source-manifest.json').write_text(json.dumps({'sourceRoot': str(source), 'sourceUnchanged': True,
        'files': [{k:v for k,v in f.items() if k!='content'} for f in files], 'sourceStatus': definition['source']},
        ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({'bundle': str(destination/'bundle.json'), 'lockedFiles': len(files), 'sourceModified': False}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    build(args.source, args.output)
