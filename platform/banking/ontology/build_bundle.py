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


# Evidence-envelope shapes: every property they require is a projection.metadataTerms term, which the engine keeps
# out of the DL/ABox projection by design (selected instance facts may not carry them). They therefore never have a
# target in the instance view; they apply to the evidence graphs, whose release graph is empty until business review.
EVIDENCE_SHAPES = ('AssertionShape', 'TemporalEvidenceShape', 'SourceDocumentVersionShape', 'ReleasedAssertionShape')
TEST_ONLY_GRAPH = 'urn:china-banking:graph:test-only:mock-v1'


def derive_test_only_abox(previous: Path, destination: Path, abox: Path, version: str):
    """A new bundle version: the previous version's files byte for byte, plus one TEST_ONLY synthetic instance graph
    selected as the ABox, so every instance-level shape is executed. The previous version is never modified."""
    previous, destination = previous.resolve(strict=True), destination.absolute()
    if destination.exists():
        raise ValueError('Output must be a new directory; prior versions are immutable')
    bundle = json.loads((previous / 'bundle.json').read_text(encoding='utf-8'))
    definition = bundle['definition']
    data = abox.read_bytes()
    relative = 'abox/test-only/' + abox.name
    if any(f['path'] == relative for f in definition['files']):
        raise ValueError('The previous version already contains ' + relative)
    definition['files'].append({'path': relative, 'sha256': hashlib.sha256(data).hexdigest(), 'content': data.decode('utf-8', errors='strict')})
    definition['projection']['abox'] = {'version': '1', 'graphs': [TEST_ONLY_GRAPH], 'includeDefaultGraph': False}
    reason = ('Evidence-envelope shape: its required properties are projection.metadataTerms, kept out of the DL/ABox '
              'projection by design; it applies to evidence graphs, whose release graph stays empty until business review')
    definition['validationPlan'] = {'version': '1', 'defaultView': 'derived', 'shapes': [
        {'shapeIri': 'urn:china-banking:core:' + name, 'allowEmpty': True, 'scopeReason': reason} for name in EVIDENCE_SHAPES]}
    definition['source'] = {**definition['source'], 'syntheticInstances': {
        'graph': TEST_ONLY_GRAPH, 'path': relative, 'classification': 'TEST_ONLY_SYNTHETIC_TECHNICAL_COVERAGE',
        'note': 'Synthetic instances only make the instance-level SHACL shapes executable; they are not BOC facts and approve nothing'}}
    bundle['version'] = version
    destination.mkdir(parents=True)
    originals = destination / 'originals'
    shutil.copytree(previous / 'originals', originals)
    target = originals / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    for f in definition['files']:
        assert hashlib.sha256((originals / f['path']).read_bytes()).hexdigest() == f['sha256'], f['path']
    (destination / 'bundle.json').write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    manifest = json.loads((previous / 'source-manifest.json').read_text(encoding='utf-8'))
    manifest['files'] = [{k: v for k, v in f.items() if k != 'content'} for f in definition['files']]
    manifest['sourceStatus'] = definition['source']
    manifest['derivedFrom'] = {'version': json.loads((previous / 'bundle.json').read_text(encoding='utf-8'))['version'],
                               'bundleSha256': hashlib.sha256((previous / 'bundle.json').read_bytes()).hexdigest(), 'addedFiles': [relative]}
    (destination / 'source-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'bundle': str(destination / 'bundle.json'), 'version': version, 'lockedFiles': len(definition['files']),
                      'previousModified': False}, ensure_ascii=False))


def derive_read_roles(previous: Path, destination: Path, version: str, read_roles: list):
    """A new bundle version that only changes who may read the knowledge space (accessPolicy.readRoles): every file,
    projection, validation plan and source status of the previous version is kept byte for byte, and the previous
    version is never modified. Reading the bundle approves nothing; the source review status is unchanged."""
    previous, destination = previous.resolve(strict=True), destination.absolute()
    if destination.exists():
        raise ValueError('Output must be a new directory; prior versions are immutable')
    if not read_roles or len(set(read_roles)) != len(read_roles):
        raise ValueError('Give each read role once')
    bundle = json.loads((previous / 'bundle.json').read_text(encoding='utf-8'))
    before = list(bundle['definition']['accessPolicy']['readRoles'])
    if before == read_roles:
        raise ValueError('The read roles are unchanged; no new version is needed')
    bundle['definition']['accessPolicy']['readRoles'] = read_roles
    bundle['version'] = version
    destination.mkdir(parents=True)
    shutil.copytree(previous / 'originals', destination / 'originals')
    for f in bundle['definition']['files']:
        assert hashlib.sha256((destination / 'originals' / f['path']).read_bytes()).hexdigest() == f['sha256'], f['path']
    (destination / 'bundle.json').write_text(json.dumps(bundle, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    manifest = json.loads((previous / 'source-manifest.json').read_text(encoding='utf-8'))
    manifest['derivedFrom'] = {'version': json.loads((previous / 'bundle.json').read_text(encoding='utf-8'))['version'],
                               'bundleSha256': hashlib.sha256((previous / 'bundle.json').read_bytes()).hexdigest(), 'addedFiles': [],
                               'changedAccessPolicy': {'readRolesBefore': before, 'readRoles': read_roles}}
    (destination / 'source-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'bundle': str(destination / 'bundle.json'), 'version': version, 'readRoles': read_roles,
                      'lockedFiles': len(bundle['definition']['files']), 'previousModified': False}, ensure_ascii=False))

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='Original ontology root (build the first version)')
    parser.add_argument('--derive-from', type=Path, help='Previous bundle directory (derive a new version with a TEST_ONLY ABox)')
    parser.add_argument('--abox', type=Path, help='With --derive-from: the TEST_ONLY TriG file to add and select')
    parser.add_argument('--read-roles', help='With --derive-from: comma-separated roles; derive a version that only changes accessPolicy.readRoles')
    parser.add_argument('--version', help='With --derive-from: the new bundle version')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.derive_from and args.read_roles:
        if args.abox or not args.version:
            parser.error('--read-roles needs --version and no --abox')
        derive_read_roles(args.derive_from, args.output, args.version, args.read_roles.split(','))
    elif args.derive_from:
        if not args.abox or not args.version:
            parser.error('--derive-from needs --abox and --version')
        derive_test_only_abox(args.derive_from, args.output, args.abox, args.version)
    elif args.source:
        build(args.source, args.output)
    else:
        parser.error('give --source or --derive-from')
