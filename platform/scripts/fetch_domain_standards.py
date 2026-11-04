"""Fetch the pinned, narrowly selected public reference inputs for domain adapters.

This does not publish assets, approve bank policy, or execute tests. Original
bytes, source URL, commit, SHA256 and license files are retained for reproduction.
"""
from __future__ import annotations
import concurrent.futures
import hashlib
import json
from pathlib import Path
import time
import urllib.parse
import urllib.request
import urllib.error
import base64
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1] / 'domains' / 'standards'
PINS = {'bian': ('bian-official/public', 'b58bf4c2c300dd018afc084e9bb24b7adaaa3500', '14.0.0'),
        'fibo': ('edmcouncil/fibo', '2d73435a4419b66b7c9f44cb9763e35fe8ac7890', '2026Q3')}
BIAN_DOMAINS = ['PartyReferenceDataDirectory', 'CustomerReferenceDataManagement',
                'CustomerDueDiligence', 'DocumentDirectory', 'CreditFacility',
                'CollateralAssetAdministration', 'CustomerAgreement', 'CustomerCreditRating',
                'CustomerProductandServiceEligibility', 'ConsumerLoan', 'CorporateLoan']
FIBO_ROOTS = ['FND/Parties/Parties.rdf', 'FND/AgentsAndPeople/People.rdf',
              'FND/Organizations/FormalOrganizations.rdf', 'FND/Arrangements/IdentifiersAndIndices.rdf',
              'FND/Agreements/Contracts.rdf', 'FND/Accounting/CurrencyAmount.rdf',
              'FND/DatesAndTimes/FinancialDates.rdf', 'FND/OwnershipAndControl/Ownership.rdf',
              'FND/OwnershipAndControl/Control.rdf', 'LOAN/LoansGeneral/Loans.rdf']
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

def fetch(url):
    error = None
    for _ in range(3):
        try:
            request = urllib.request.Request(url, headers={'User-Agent': 'UAP-domain-input-lock/1.1'})
            with OPENER.open(request, timeout=15) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                raise RuntimeError('Pinned reference is absent: ' + url) from exc
            error = exc
            time.sleep(.3)
        except Exception as exc:
            error = exc
            time.sleep(.3)
    raise RuntimeError('Reference download failed: ' + url) from error

def raw_url(repo, commit, path):
    return 'https://raw.githubusercontent.com/' + repo + '/' + commit + '/' + urllib.parse.quote(path, safe='/')

def save_input(kind, path):
    repo, commit, version = PINS[kind]
    url = raw_url(repo, commit, path)
    # Preserve upstream spelling in the manifest; encode Windows-forbidden
    # trailing-space path segments locally without changing the original bytes.
    local_path = '/'.join(p.replace(' ', '%20') for p in path.split('/'))
    target = ROOT / kind / version / local_path
    if target.exists():
        raw = target.read_bytes()
    else:
        # Prefer GitHub's contents API on networks where the raw CDN stalls.
        api = 'https://api.github.com/repos/' + repo + '/contents/' + urllib.parse.quote(path, safe='/') + '?ref=' + commit
        try:
            payload = json.loads(fetch(api))
            if payload.get('encoding') != 'base64':
                raise RuntimeError('Pinned content API did not return original bytes: ' + path)
            raw = base64.b64decode(payload['content'])
        except RuntimeError:
            # Immutable-commit CDN fallback; manifest keeps both origin and
            # transport URL, and consumers lock the exact content SHA256.
            mirror = 'https://cdn.jsdelivr.net/gh/' + repo + '@' + commit + '/' + urllib.parse.quote(path, safe='/')
            try:
                raw = fetch(mirror)
            except RuntimeError:
                raw = fetch(url)
    raw.decode('utf-8-sig', errors='strict')
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(raw)
    return {'path': target.relative_to(ROOT).as_posix(), 'upstreamPath': path,
            'url': url, 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}

def main():
    ROOT.mkdir(parents=True, exist_ok=True)
    records, gaps, external = [], [], set()
    repo, commit, _ = PINS['bian']
    directory = 'release14.0.0/semantic-apis/oas3 /yamls'
    listing_url = 'https://api.github.com/repos/' + repo + '/contents/' + urllib.parse.quote(directory, safe='/') + '?ref=' + commit
    listing_file = ROOT / 'bian-listing.json'
    if listing_file.exists():
        listing = json.loads(listing_file.read_text(encoding='utf-8'))
    else:
        try:
            listing = json.loads(fetch(listing_url))
            listing_file.write_text(json.dumps(listing, ensure_ascii=False), encoding='utf-8')
        except RuntimeError:
            listing = [{'path': directory + '/' + p.name, 'name':p.name} for p in (ROOT/'bian'/'14.0.0'/directory.replace(' ', '%20')).glob('*.yaml')]
            if not listing:
                raise
    selected = []
    for domain in BIAN_DOMAINS:
        matches = [x['path'] for x in listing if x['name'].lower() == (domain + '.yaml').lower()]
        if matches:
            selected.extend(matches)
        else:
            gaps.append({'standard': 'bian', 'requestedDomain': domain, 'status': 'NO_MATCH_IN_PINNED_RELEASE'})
    selected += ['LICENSE', 'README.md', 'release14.0.0/Readme.md']
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        records.extend(pool.map(lambda path: save_input('bian', path), selected))
    # A bounded closure of FIBO imports is retained as source; no network imports
    # are performed by the runtime or OWL engine. External standards stay explicit.
    pending, seen = list(FIBO_ROOTS), set()
    while pending:
        batch = sorted({p for p in pending if p not in seen})
        pending = []
        if not batch:
            break
        if len(seen) + len(batch) > 180:
            raise RuntimeError('FIBO reference closure exceeds the declared 180-file bound')
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = {pool.submit(save_input, 'fibo', p): p for p in batch}
            for future in concurrent.futures.as_completed(futures):
                path = futures[future]
                seen.add(path)
                try:
                    record = future.result()
                except RuntimeError:
                    if path in FIBO_ROOTS:
                        gaps.append({'standard': 'fibo', 'requestedModule': path, 'status': 'NO_MODULE_AT_PIN'})
                        continue
                    raise
                records.append(record)
                tree = ET.fromstring((ROOT / record['path']).read_bytes())
                for node in tree.iter('{http://www.w3.org/2002/07/owl#}imports'):
                    iri = node.attrib.get('{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource', '')
                    prefix = 'https://spec.edmcouncil.org/fibo/ontology/'
                    if iri.startswith(prefix):
                        module = iri[len(prefix):].rstrip('/') + '.rdf'
                        if module not in seen:
                            pending.append(module)
                    elif iri:
                        external.add(iri)
    records += [save_input('fibo', 'LICENSE'), save_input('fibo', 'README.md')]
    # The selected FIBO release imports OMG Commons/LCC. Preserve their exact
    # dated ontology versions and license text as inputs as well. No runtime fetch.
    locked_external, external_seen = [], set()
    pending_external = sorted(external)
    while pending_external:
        batch = sorted(set(pending_external) - external_seen)
        pending_external = []
        if len(external_seen) + len(batch) > 80:
            raise RuntimeError('External reference closure exceeds 80 modules')
        def external_input(iri):
            if not iri.startswith(('https://www.omg.org/spec/Commons/', 'https://www.omg.org/spec/LCC/')):
                raise RuntimeError('Unapproved reference import host or path: ' + iri)
            name = iri.removeprefix('https://www.omg.org/spec/').rstrip('/')
            target = ROOT / 'omg' / (name + '.rdf')
            meta_path = target.with_suffix('.source.json')
            if target.exists() and meta_path.exists():
                raw = target.read_bytes(); metadata = json.loads(meta_path.read_text(encoding='utf-8'))
            else:
                origin = iri.rstrip('/') + '.rdf'
                raw = fetch(origin)
                tree = ET.fromstring(raw)
                version = next((n.attrib.get('{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource','') for n in tree.iter('{http://www.w3.org/2002/07/owl#}versionIRI')), '')
                metadata = {'ontologyIri':iri, 'sourceUrl':origin, 'versionIri':version, 'sha256':hashlib.sha256(raw).hexdigest()}
                target.parent.mkdir(parents=True, exist_ok=True); target.write_bytes(raw)
                meta_path.write_text(json.dumps(metadata,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
            tree = ET.fromstring(raw)
            if hashlib.sha256(raw).hexdigest() != metadata['sha256']:
                raise RuntimeError('External source bytes differ from the saved lock')
            imports = [n.attrib.get('{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource','') for n in tree.iter('{http://www.w3.org/2002/07/owl#}imports')]
            return {**metadata,'path':target.relative_to(ROOT).as_posix(),'bytes':len(raw),'url':metadata['sourceUrl']},imports
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            for record,imports in pool.map(external_input,batch):
                records.append(record); locked_external.append(record);external_seen.add(record['ontologyIri'])
                pending_external.extend(x for x in imports if x and x not in external_seen)
    records = list({record['path']:record for record in records}.values())
    manifest = {'schemaVersion': '1.0', 'purpose': 'PINNED_REFERENCE_INPUTS_NOT_BANK_POLICY',
                'pins': {k: {'repository': r, 'commit': c, 'version': v} for k, (r,c,v) in PINS.items()},
                'files': sorted(records, key=lambda x:x['path']), 'gaps': gaps,
                'externalImportIris': sorted(external), 'lockedExternalModules':locked_external,
                'externalImportPolicy': 'full selected import closure retained; no runtime remote loading; business view declares its own explicit axioms'}
    (ROOT / 'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'files': len(records), 'bytes': sum(x['bytes'] for x in records), 'gaps': gaps,
                      'externalImportCount': len(external)}, ensure_ascii=False))

if __name__ == '__main__':
    main()
