"""Install versioned banking assets through authenticated public APIs.

No fake reviewer is created. The ontology stage stops in REVIEW until an actual
second identity approves it. App publication invokes the platform's real gates.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
from urllib.parse import quote, urlsplit

import httpx

ROOT = Path(__file__).resolve().parent
# The ontology version the application packages reference (see generate_packages.ONTOLOGY_VERSION).
ONTOLOGY_VERSION = '1.0.1'
# Same knowledge space and files as 1.0.1, readable by business users as well (build_bundle.py --read-roles). The
# domain applications (scripts/build_domain_assets.py) reference it; the legacy packages above keep 1.0.1.
ACCESS_ONTOLOGY_VERSION = '1.0.2'


class InstallationError(RuntimeError):
    pass


class Client:
    def __init__(self, url: str, token: str):
        parts = urlsplit(url)
        if parts.scheme not in {'http', 'https'} or parts.username or parts.password or parts.query or parts.fragment:
            raise InstallationError('Core URL must be an http(s) service URL without credentials')
        self.client = httpx.Client(base_url=url.rstrip('/'), headers={'Authorization': 'Bearer '+token}, timeout=300, trust_env=False, follow_redirects=False)

    def call(self, method, path, body=None, missing=False):
        response = self.client.request(method, path, json=body)
        if missing and response.status_code == 404:
            return None
        if response.is_error:
            try:
                code = response.json().get('code', 'API_ERROR')
            except ValueError:
                code = 'NON_JSON_API_ERROR'
            raise InstallationError(f'{method} {path}: HTTP {response.status_code} {code}; no credentials or business payload logged')
        return response.json()


def load(name):
    return json.loads((ROOT/name).read_text(encoding='utf-8'))


def ontology(client, review_token, core_url):
    """Releases every bank ontology version the packages reference; released versions are reused, never changed."""
    results = [ontology_version(client, review_token, core_url, version) for version in (ONTOLOGY_VERSION, ACCESS_ONTOLOGY_VERSION)]
    return {'bundleId':results[0]['bundleId'],'versions':results,'status':'RELEASED' if all(r['status']=='RELEASED' for r in results) else 'PENDING',
            'pending':[p for r in results for p in r['pending']]}


def ontology_version(client, review_token, core_url, version):
    bundle = load('ontology/reference-'+version+'/bundle.json')
    route = '/api/ontology-bundles/'+quote(bundle['id'], safe='')+'/versions/'+bundle['version']
    current = client.call('GET', route, missing=True)
    if current is None:
        # A later version of an existing bundle is added under that bundle; only the first version creates it.
        if client.call('GET', '/api/ontology-bundles/'+quote(bundle['id'], safe=''), missing=True) is None:
            current = client.call('POST', '/api/ontology-bundles', bundle)
        else:
            current = client.call('POST', '/api/ontology-bundles/'+quote(bundle['id'], safe='')+'/versions',
                                  {'version': bundle['version'], 'definition': bundle['definition']})
    if current['status'] == 'DRAFT':
        current = client.call('POST', route+'/validate', {'expectedRevision': current['revision']})
        if current.get('validation', {}).get('valid') is not True:
            raise InstallationError('Ontology validation failed; original results remain on the server')
        current = client.call('POST', route+'/submit', {'expectedRevision': current['revision']})
    if current['status'] == 'REVIEW' and review_token:
        reviewer = Client(core_url, review_token)
        owner = client.call('GET', '/api/me')
        identity = reviewer.call('GET', '/api/me')
        if owner.get('tenantId') != identity.get('tenantId') or owner.get('subject') == identity.get('subject'):
            raise InstallationError('Reviewer must be a different real identity in the same tenant')
        current = reviewer.call('POST', route+'/review', {'expectedRevision': current['revision'], 'decision':'approve', 'note':'Reviewed versioned banking ontology import; candidate evidence remains candidate'})
    return {'bundleId':bundle['id'],'version':bundle['version'],'status':current['status'],'digest':current['digest'],
            'pending':[] if current['status']=='RELEASED' else ['A different authorized reviewer must review the immutable ontology version']}


def connections(client, args):
    """The versioned Mock connections (connections.json), created once with the Mock token in the secret vault."""
    identity = client.call('GET', '/api/me')
    token = os.getenv('BANKING_MOCK_TOKEN', '')
    if not token:
        raise InstallationError('BANKING_MOCK_TOKEN must be configured; credentials are supplied only to the secret vault')
    host = urlsplit(args.mock_url).hostname
    if not host:
        raise InstallationError('Mock base URL is invalid')
    existing = {c['id']:c for c in client.call('GET','/api/connections')}
    revisions = {}
    for original in load('connections.json')['connections']:
        connection = deepcopy(original)
        encoded = json.dumps(connection,ensure_ascii=False).replace('__MOCK_BASE_URL__',args.mock_url.rstrip('/')).replace('__MOCK_HOST__',host).replace('__TENANT__',identity['tenantId'])
        connection = json.loads(encoded)
        old = existing.get(connection['id'])
        if old:
            if old['adapter'] != connection['adapter'] or old['config'] != connection['config']:
                raise InstallationError(f'Existing connection {connection["id"]} differs; create new versioned bindings, never silently repoint a published package')
            if not old.get('hasSecrets'):
                raise InstallationError(f'Existing connection {connection["id"]} has no configured credentials')
            revisions[connection['id']] = old['revision']
        else:
            connection['secrets']={'headers':{'Authorization':'Bearer '+token}}
            result=client.call('POST','/api/connections',connection)
            revisions[connection['id']] = result['revision']
    return revisions


def apps(client, args):
    settings = client.call('GET','/api/environment-binding')
    if settings.get('releaseMode') == 'strict' and args.environment != settings['environmentId']:
        raise InstallationError('Requested deployment environment differs from this server')
    bundle = client.call('GET','/api/ontology-bundles/china-banking-ontology/versions/'+ONTOLOGY_VERSION)
    if bundle['status'] != 'RELEASED':
        raise InstallationError('Banking ontology must be RELEASED by an actual separate reviewer before apps can reference it')
    revisions = connections(client, args)
    summaries=[]
    for path in sorted((ROOT/'packages').glob('*.json')):
        package=json.loads(path.read_text(encoding='utf-8'))
        package['ontologyReferences'][0]['digest']=bundle['digest']
        for binding in package['capabilityBindings']:
            binding['connectionRevision']=revisions[binding['connectionId']]
        route='/api/packages/'+package['id']+'/versions/'+package['version']
        current=client.call('GET',route,missing=True)
        if current is None:
            current=client.call('POST','/api/packages',package)
        else:
            # Source definitions are compared exactly, excluding server metadata.
            if any(current.get(k) != v for k,v in package.items()):
                raise InstallationError(f'Existing immutable application differs: {package["id"]}; increment its version')
        if args.publish and current['status']=='DRAFT':
            current=client.call('POST',route+'/publish')
        if args.publish:
            client.call('POST',route+'/seed')
            for mapping in package.get('mappings',[]):
                client.call('POST','/api/mappings/sync',{'packageId':package['id'],'version':package['version'],'mappingId':mapping['id']})
        summaries.append({'id':package['id'],'version':package['version'],'status':current['status']})
    template_existing={(t['id'],t['version']):t for t in client.call('GET','/api/change-templates')}
    for template in load('templates.json')['templates']:
        if template['definition'].get('effectQueryConnectionId'):
            template['definition']['effectQueryConnectionRevision']=revisions[template['definition']['effectQueryConnectionId']]
        current=template_existing.get((template['id'],template['version']))
        if current is None:
            current=client.call('POST','/api/change-templates',template)
        elif current['definition'] != template['definition']:
            raise InstallationError('An existing template definition differs; publish a new template version')
        if args.publish and current['status']=='DRAFT':
            client.call('POST',f'/api/change-templates/{template["id"]}/versions/{template["version"]}/publish',{'expectedRevision':current['revision']})
    if args.publish:
        projects=client.call('GET','/api/projects')
        if not any(p['id']=='banking-foundation' for p in projects):
            client.call('POST','/api/projects',{'id':'banking-foundation','name':'银行业务应用'})
        environments=client.call('GET','/api/environments')
        if not any(e['id']==args.environment for e in environments):
            client.call('POST','/api/environments',{'id':args.environment,'name':args.environment,'projectId':'banking-foundation'})
        deployed={d['package_id']:d for d in client.call('GET',f'/api/environments/{args.environment}/deployments')}
        for app in summaries:
            old=deployed.get(app['id'])
            if old and old['package_version']==app['version']:
                continue
            client.call('POST',f'/api/environments/{args.environment}/deploy',{'packageId':app['id'],'version':app['version'],'expectedRevision':old['revision'] if old else 0})
    return {'sourceMode':'mock','applications':summaries,'published':args.publish,'classification':'SYNTHETIC_NOT_FORMAL_BANK_ACCEPTANCE'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core-url',default=os.getenv('UAP_CORE_URL','http://127.0.0.1:8080'))
    parser.add_argument('--stage',choices=['ontology','connections','apps'],default='ontology')
    parser.add_argument('--mock-url',default=os.getenv('BANKING_MOCK_URL','http://banking-mock:8094'))
    parser.add_argument('--environment',default=os.getenv('UAP_ENVIRONMENT_ID','banking-mock'))
    parser.add_argument('--publish',action='store_true',help='Run real publication gates, synchronize Mock sources and deploy; intended for centralized validation')
    args=parser.parse_args()
    token=os.getenv('UAP_ACCESS_TOKEN','')
    if not token:
        raise SystemExit('Set UAP_ACCESS_TOKEN to an authorized administrator/build identity')
    try:
        client=Client(args.core_url,token)
        result=ontology(client,os.getenv('UAP_REVIEWER_ACCESS_TOKEN',''),args.core_url) if args.stage=='ontology' else {'connections':connections(client,args)} if args.stage=='connections' else apps(client,args)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except InstallationError as exc:
        raise SystemExit(str(exc)) from None


if __name__=='__main__':
    main()
