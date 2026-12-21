"""Install immutable domain assets through real, authorized public APIs.

Default behavior installs/reviews assets, publishes foundations, and seals,
evaluates and publishes applications. Deployment is a separate --deploy action.
No identity, reviewer, connection, credential, expected answer or approval is
fabricated. Existing versions are compared and never silently updated. Use
UAP_ACCESS_TOKEN and UAP_REVIEWER_ACCESS_TOKEN, or an explicitly supplied protected
JSON --credentials-file containing accessToken and reviewerAccessToken. Tokens
are not accepted on the command line and no request payload is logged.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid
from urllib.parse import quote, urlsplit

import httpx

ROOT = Path(__file__).resolve().parents[1]
DOMAINS = ('banking', 'manufacturing', 'human-resources')
BANK_ONTOLOGY_VERSION = '1.0.2'
PACKAGE_ARRAYS = ('objectTypes', 'seedObjects', 'rules', 'skills', 'agents', 'actions', 'workflows', 'pages', 'tests', 'mappings', 'dependencies', 'capabilityBindings')
PACKAGE_METADATA = ('status', 'digest', 'validation', 'created_at', 'published_at')


class InstallationError(RuntimeError):
    pass


class PendingReview(InstallationError):
    pass


class IndeterminateRequest(InstallationError):
    """A mutating request may have reached Core; its outcome must be queried."""


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def segment(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}', value):
        raise InstallationError('Asset identifier is invalid')
    return quote(value, safe='')


def normalized_package(source):
    package = deepcopy(source)
    for key in PACKAGE_METADATA:
        package.pop(key, None)
    for key in PACKAGE_ARRAYS:
        package.setdefault(key, [])
    package.setdefault('ontology', {'turtle': '', 'shapes': ''})
    package.setdefault('report', {'title': package['name'], 'template': '<html><body><h1>{{ summary }}</h1></body></html>'})
    return package


def normalized_definition(family, source):
    definition = deepcopy(source)
    if family == 'ontology-bundles':
        definition['files'] = sorted(definition.get('files', []), key=lambda row: row['path'])
        definition.setdefault('projection', {'profile': 'explicit-rdf-v1'})
    return definition


def credentials(path=None, environ=None):
    env = os.environ if environ is None else environ
    values = {}
    if path:
        try:
            values = json.loads(Path(path).read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            raise InstallationError('Protected credentials file could not be read') from None
        if not isinstance(values, dict) or set(values) - {'accessToken', 'reviewerAccessToken'}:
            raise InstallationError('Credentials file supports only accessToken and reviewerAccessToken')
    builder = env.get('UAP_ACCESS_TOKEN') or values.get('accessToken', '')
    reviewer = env.get('UAP_REVIEWER_ACCESS_TOKEN') or values.get('reviewerAccessToken', '')
    for value in (builder, reviewer):
        if not isinstance(value, str) or any(character in value for character in '\r\n'):
            raise InstallationError('Invalid credential format')
    if not builder:
        raise InstallationError('Supply an authorized access token through the environment or protected file')
    return builder, reviewer


# A gateway in front of Core answered instead of Core: the mutation may or may not have taken effect.
GATEWAY_STATUSES = {502, 503, 504}


class Client:
    def __init__(self, url, token, timeout=300, token_source=None):
        """token_source: optional callable returning the current token before every request (a protected credentials
        file that an operator tool refreshes while a long installation runs; access tokens live minutes)."""
        parts = urlsplit(url)
        if parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or parts.path not in {'', '/'}:
            raise InstallationError('Core URL must be an HTTP(S) origin without embedded credentials')
        self.token_source = token_source or (lambda: token)
        self.client = httpx.Client(base_url=url.rstrip('/'), timeout=timeout, trust_env=False, follow_redirects=False)

    def close(self):
        self.client.close()

    def call(self, method, path, body=None, missing=False):
        try:
            response = self.client.request(method, path, json=body, headers={'Authorization': 'Bearer ' + self.token_source()})
        except httpx.TransportError:
            error = InstallationError if method == 'GET' else IndeterminateRequest
            raise error('API transport failed; mutating requests are not automatically replayed') from None
        if missing and response.status_code == 404:
            return None
        if method != 'GET' and response.status_code in GATEWAY_STATUSES:
            raise IndeterminateRequest('Gateway HTTP ' + str(response.status_code) + ' on a mutation; its effect is unknown and it is not replayed')
        if response.is_error or response.is_redirect:
            try:
                code = response.json().get('code', 'API_ERROR')
            except (ValueError, AttributeError):
                code = 'NON_JSON_API_ERROR'
            safe_code = code if isinstance(code, str) and re.fullmatch(r'[A-Z0-9_-]{1,100}', code) else 'API_ERROR'
            raise InstallationError('API HTTP ' + str(response.status_code) + ' ' + safe_code + '; server evidence retained')
        try:
            return response.json() if response.status_code != 204 else None
        except ValueError:
            error = InstallationError if method == 'GET' else IndeterminateRequest
            raise error('API response was not readable JSON; query the recorded asset before retrying') from None


class Installer:
    def __init__(self, client, reviewer=None, domains_root=None, output=None, wait_seconds=1800, poll_seconds=2):
        self.client, self.reviewer = client, reviewer
        self.domains_root = Path(domains_root or ROOT / 'domains').resolve()
        self.output = Path(output).resolve() if output else None
        if self.output and self.output.exists():
            raise InstallationError('Evidence output already exists; retain it and choose a new output file')
        self.wait_seconds, self.poll_seconds = wait_seconds, poll_seconds
        self.identity = self.client.call('GET', '/api/me')
        if not set(self.identity.get('roles', [])).intersection({'BUILDER', 'ADMIN'}):
            raise InstallationError('Installation requires a current builder or administrator identity')
        self.review_identity = reviewer.call('GET', '/api/me') if reviewer else None
        if self.review_identity:
            if self.identity.get('tenantId') != self.review_identity.get('tenantId') or self.identity.get('subject') == self.review_identity.get('subject'):
                raise InstallationError('Reviewer must be a different real identity in the same tenant')
            if not set(self.review_identity.get('roles', [])).intersection({'REVIEWER', 'ADMIN'}):
                raise InstallationError('Reviewer identity lacks the required role')
        self.report = {'classification': 'SYNTHETIC_DOMAIN_INSTALLATION', 'startedAt': self.now(), 'inputs': {}, 'assets': [], 'applications': [], 'failures': [], 'deployments': [], 'deploymentRequested': False, 'trafficSwitched': False, 'multiApplicationAtomicDeployment': False}
        self.connections = None

    @staticmethod
    def now():
        return datetime.now(timezone.utc).isoformat()

    def save(self):
        self.report['updatedAt'] = self.now()
        if self.output:
            self.output.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.output.with_name(self.output.name + '.tmp')
            temporary.write_text(json.dumps(self.report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            temporary.replace(self.output)

    def load(self, path):
        target = (self.domains_root / path).resolve()
        if not target.is_relative_to(self.domains_root):
            raise InstallationError('Domain input escaped the declared root')
        try:
            data = target.read_bytes()
            value = json.loads(data.decode('utf-8-sig'))
        except (OSError, ValueError):
            raise InstallationError('Domain input is missing or invalid JSON') from None
        relative = target.relative_to(self.domains_root).as_posix()
        self.report['inputs'][relative] = {'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
        return value

    def ensure_reviewed(self, family, source):
        identifier, version = segment(source['id']), segment(source['version'])
        route = '/api/' + family + '/' + identifier + '/versions/' + version
        wanted = normalized_definition(family, source['definition'])
        current = self.client.call('GET', route, missing=True)
        if current is None:
            parent = self.client.call('GET', '/api/' + family + '/' + identifier, missing=True)
            body = {'version': source['version'], 'definition': source['definition']}
            if parent is None:
                body.update({'id': source['id'], 'name': source['name']})
                current = self.client.call('POST', '/api/' + family, body)
            else:
                current = self.client.call('POST', '/api/' + family + '/' + identifier + '/versions', body)
        if normalized_definition(family, current.get('definition', {})) != wanted or current.get('name') != source['name']:
            raise InstallationError('Existing same-version asset differs; publish a new version, never overwrite')
        if current['status'] == 'DRAFT':
            current = self.client.call('POST', route + '/validate', {'expectedRevision': current['revision']})
            if current.get('validation', {}).get('valid') is not True:
                raise InstallationError('Asset validation failed; original validation evidence remains on Core')
            submit = 'submit' if family == 'ontology-bundles' else 'submit-review'
            current = self.client.call('POST', route + '/' + submit, {'expectedRevision': current['revision']})
        if current['status'] == 'REVIEW':
            if not self.reviewer:
                raise PendingReview('A different authorized reviewer must review the submitted asset')
            if current.get('owner') == self.review_identity.get('subject'):
                raise InstallationError('Actual asset owner cannot independently review this version')
            current = self.reviewer.call('POST', route + '/review', {'expectedRevision': current['revision'], 'decision': 'approve', 'note': 'Reviewed locked technical domain assets; business source-review states remain unchanged'})
        if current['status'] != 'RELEASED':
            raise InstallationError('Asset is not released and cannot become a new package reference')
        if not re.fullmatch(r'[a-f0-9]{64}', current.get('digest', '')):
            raise InstallationError('Released asset has no valid server digest')
        self.report['assets'].append({'family': family, 'id': source['id'], 'version': source['version'], 'status': current['status'], 'digest': current['digest']})
        self.save()
        return current

    def connection_revision(self, identifier, effect=None):
        if self.connections is None:
            self.connections = {row['id']: row for row in self.client.call('GET', '/api/connections')}
        row = self.connections.get(identifier)
        if row is None or row.get('config', {}).get('enabled') is False:
            raise InstallationError('Required existing Mock connection is missing or disabled')
        config = row.get('config', {})
        if config.get('sourceMode') != 'mock':
            raise InstallationError('Mock domain installation cannot bind a live or unknown source')
        actual_effect = config.get('effect', 'read')
        if effect and effect != actual_effect:
            raise InstallationError('Existing connection effect differs from the fixed operation')
        revision = row.get('revision')
        if not isinstance(revision, int) or revision < 1:
            raise InstallationError('Existing connection has no exact positive revision')
        return revision

    def resolve_references(self, package):
        out = deepcopy(package)
        for key, family, id_key in (('ontologyReferences', 'ontology-bundles', 'bundleId'), ('domainProfileReferences', 'domain-profiles', 'profileId'), ('semanticMappingReferences', 'semantic-mappings', 'mappingId')):
            for reference in out.get(key, []):
                # The legacy China-bank knowledge space remains an independently
                # reviewed dependency; never change it to the new alignment. 1.0.1 is 1.0.0 byte for byte plus a TEST_ONLY
                # synthetic instance graph that makes its shapes executable; 1.0.2 is 1.0.1 byte for byte with BUSINESS_USER
                # added to its read roles (banking/ontology/README.md). banking/install.py --stage ontology releases both.
                if reference[id_key] == 'china-banking-ontology' and reference['version'] != BANK_ONTOLOGY_VERSION:
                    raise InstallationError('Historical bank ontology must remain pinned to its actual ' + BANK_ONTOLOGY_VERSION + ' bundle')
                row = self.client.call('GET', '/api/' + family + '/' + segment(reference[id_key]) + '/versions/' + segment(reference['version']))
                if row.get('status') != 'RELEASED':
                    raise InstallationError('Fixed dependency is not released')
                reference['digest'] = row['digest']
        for binding in out.get('capabilityBindings', []):
            binding['connectionRevision'] = self.connection_revision(binding['connectionId'], binding.get('effect'))
        for mapping in out.get('mappings', []):
            if mapping.get('connectionId'):
                mapping['connectionRevision'] = self.connection_revision(mapping['connectionId'], 'read')
        return out

    def import_package(self, source):
        route = '/api/packages/' + segment(source['id']) + '/versions/' + segment(source['version'])
        current = self.client.call('GET', route, missing=True)
        if current is None:
            current = self.client.call('POST', '/api/packages', source)
        elif normalized_package(current) != normalized_package(source):
            raise InstallationError('Existing same-version package differs; it will not be overwritten')
        return current

    def foundation(self, source):
        wanted = self.resolve_references(source)
        current = self.import_package(wanted)
        if current['status'] == 'DRAFT':
            current = self.client.call('POST', '/api/packages/' + segment(current['id']) + '/versions/' + segment(current['version']) + '/publish', {})
        if current['status'] != 'PUBLISHED':
            raise InstallationError('Industry foundation failed its actual publication gates')
        return current

    def wait_evaluation(self, route, current):
        deadline = time.monotonic() + self.wait_seconds
        while current.get('status') == 'EVALUATING':
            self.report['activeEvaluation'] = {'id': current['id'], 'revision': current['revision'], 'status': 'EVALUATING'}
            self.save()
            if time.monotonic() >= deadline:
                raise InstallationError('Evaluation is still in progress; keep its task and inspect before retrying')
            time.sleep(self.poll_seconds)
            current = self.client.call('GET', route)
        self.report.pop('activeEvaluation', None)
        return current

    def application(self, source, foundation, implementation):
        wanted = self.resolve_references(source)
        assembly_id = segment(wanted['id'] + '-' + wanted['version'].replace('.', '-'))
        route = '/api/package-assemblies/' + assembly_id
        current = self.client.call('GET', route, missing=True)
        package_route = '/api/packages/' + segment(wanted['id']) + '/versions/' + segment(wanted['version'])
        existing = self.client.call('GET', package_route, missing=True)
        source_digest = digest(normalized_package(wanted))
        if existing is not None and existing.get('status') == 'DRAFT':
            if normalized_package(existing) != normalized_package(wanted):
                raise InstallationError('Existing application draft differs; do not overwrite it')
            source_digest = existing['digest']
        elif existing is None:
            if current:
                raise InstallationError('Retained assembly has lost its application; manual reconciliation required')
            existing = self.import_package(wanted)
            source_digest = existing['digest']
        elif not current:
            raise InstallationError('Existing immutable application requires its matching retained assembly')
        if current and existing and existing.get('status') in {'CANDIDATE', 'PUBLISHED'}:
            expected_digest = current.get('digest')
            if not expected_digest or existing.get('digest') != expected_digest:
                raise InstallationError('Retained candidate package no longer matches its assembly digest')
        config = deepcopy(implementation)
        for binding in config.get('connectionBindings', {}).values():
            binding['connectionRevision'] = self.connection_revision(binding['connectionId'])
        definition = {'application': {'packageId': wanted['id'], 'version': wanted['version'], 'digest': source_digest},
            'industryReferences': [{'packageId': foundation['id'], 'version': foundation['version'], 'digest': foundation['digest']}], 'implementation': config}
        if current is None:
            current = self.client.call('POST', '/api/package-assemblies', {'id': assembly_id, 'name': wanted['name'] + ' 安装', **definition})
        elif current.get('definition') != definition:
            raise InstallationError('Retained assembly differs from exact source, references or implementation; create a new version')
        if current['status'] == 'DRAFT':
            current = self.client.call('POST', route + '/preview', {'expectedRevision': current['revision']})
            if current.get('preview', {}).get('valid') is not True:
                raise InstallationError('Assembly preview failed; structured issues remain on Core')
            current = self.client.call('POST', route + '/seal', {'expectedRevision': current['revision']})
        if current['status'] == 'SEALED':
            try:
                current = self.client.call('POST', route + '/evaluate', {'expectedRevision': current['revision']})
            except IndeterminateRequest:
                # Evaluation may still own Core/Worker work. GET is safe; never
                # assume a timeout authorizes replay of a mutation.
                current = self.client.call('GET', route)
                if current.get('status') == 'SEALED':
                    raise InstallationError('Evaluation request outcome is unknown; no automatic replay') from None
        current = self.wait_evaluation(route, current)
        if current['status'] == 'EVALUATED':
            if current.get('evaluation', {}).get('valid') is not True or current.get('evaluation', {}).get('candidateDigest') != current.get('digest'):
                raise InstallationError('Candidate evaluation failed or is not bound to this exact candidate')
            try:
                current = self.client.call('POST', route + '/publish', {'expectedRevision': current['revision']})
            except IndeterminateRequest:
                current = self.client.call('GET', route)  # read the outcome; never replay the publication
        if current['status'] != 'PUBLISHED':
            raise InstallationError('Application candidate is not published')
        published = self.client.call('GET', package_route)
        if published['status'] != 'PUBLISHED' or published['digest'] != current['digest']:
            raise InstallationError('Published package does not match its sealed assembly')
        # Seed-only candidate checks and full Mock synchronization are distinct.
        # Sync declared mappings using their pinned revisions only after publish;
        # failure blocks deployment and never falls back to another source.
        for mapping in published.get('mappings', []):
            if not isinstance(mapping.get('connectionRevision'), int):
                raise InstallationError('Published data mapping is not pinned to a connection revision')
            self.client.call('POST', '/api/mappings/sync', {'packageId': published['id'], 'version': published['version'], 'mappingId': mapping['id']})
        snapshot = self.client.call('POST', '/api/snapshots', {'packageId': published['id'], 'version': published['version']})
        if snapshot.get('status') != 'READY':
            raise InstallationError('Published application snapshot is not ready; deployment blocked')
        result = {'id': published['id'], 'version': published['version'], 'status': 'PUBLISHED', 'digest': published['digest'], 'assemblyId': current['id'], 'assemblyRevision': current['revision'], 'snapshotId': snapshot['id'], 'modelAnswerQualityQualified': current.get('evaluation', {}).get('modelAnswerQualityQualified', False), 'mockSynchronization': 'COMPLETED', 'businessAcceptance': 'NOT_PERFORMED'}
        self.report['applications'].append(result)
        self.save()
        return result

    def deploy(self, environment):
        self.report['deploymentRequested'] = True
        if self.report['failures']:
            raise InstallationError('One or more installation items failed; no traffic switching is allowed')
        settings = self.client.call('GET', '/api/environment-binding')
        if settings.get('releaseMode') == 'strict' and settings.get('environmentId') != environment:
            raise InstallationError('Deployment environment differs from the trusted server binding')
        available = self.client.call('GET', '/api/environments')
        if not any(row['id'] == environment for row in available):
            raise InstallationError('Explicit target environment does not exist; no environment is fabricated')
        # Preflight every package before the first switch. Core has per-app CAS,
        # not an all-app transaction; retain partial outcomes if a later call fails.
        for app in self.report['applications']:
            row = self.client.call('GET', '/api/packages/' + segment(app['id']) + '/versions/' + segment(app['version']))
            if row['status'] != 'PUBLISHED' or row['digest'] != app['digest']:
                raise InstallationError('Deployment preflight no longer matches the published candidate')
        route = '/api/environments/' + segment(environment)
        rows = self.client.call('GET', route + '/deployments')
        deployed = {row.get('package_id', row.get('packageId')): row for row in rows}
        for app in self.report['applications']:
            old = deployed.get(app['id'], {})
            if old.get('package_version', old.get('version')) == app['version']:
                self.report['deployments'].append({'id': app['id'], 'environmentId': environment, 'status': 'ALREADY_DEPLOYED', 'version': app['version']})
                continue
            try:
                self.client.call('POST', route + '/deploy', {'packageId': app['id'], 'version': app['version'], 'expectedRevision': int(old.get('revision', 0))})
            except IndeterminateRequest:
                self.report['deployments'].append({'id': app['id'], 'environmentId': environment, 'status': 'UNKNOWN_EFFECT', 'version': app['version']})
                self.save()
                raise InstallationError('Deployment outcome is unknown; inspect current deployment before retrying') from None
            self.report['trafficSwitched'] = True
            self.report['deployments'].append({'id': app['id'], 'environmentId': environment, 'status': 'DEPLOYED', 'version': app['version']})
            self.save()

    def install(self, selected=DOMAINS, application_ids=None, assets_only=False, deploy_environment=None):
        manifest = self.load('manifest.json')
        version = manifest['version']
        if not isinstance(version, str) or not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', version):
            raise InstallationError('Domain manifest version must be numeric major.minor.patch')
        expected_apps = {(row['id'], row['version']) for row in manifest['applications']}
        application_ids = set(application_ids or [])
        discovered = set()
        for domain in dict.fromkeys(selected):
            if domain not in DOMAINS:
                raise InstallationError('Unknown domain selection')
            base = Path(domain) / version
            try:
                if (self.domains_root / base / 'ontology-bundle.json').exists():
                    self.ensure_reviewed('ontology-bundles', self.load(base / 'ontology-bundle.json'))
                self.ensure_reviewed('domain-profiles', self.load(base / 'profile.json'))
                if (self.domains_root / base / 'semantic-mappings.json').exists():
                    self.ensure_reviewed('semantic-mappings', self.load(base / 'semantic-mappings.json'))
                foundation = self.foundation(self.load(base / 'foundation.json'))
                implementation = self.load(base / 'implementation.json')
                if assets_only:
                    continue
                for path in sorted((self.domains_root / base / 'applications').glob('*.json')):
                    app = self.load(path.relative_to(self.domains_root))
                    if (app['id'], app['version']) not in expected_apps:
                        raise InstallationError('Application is absent from the locked domain manifest')
                    discovered.add(app['id'])
                    if application_ids and app['id'] not in application_ids:
                        continue
                    try:
                        self.application(app, foundation, implementation)
                    except InstallationError as exc:
                        self.report['failures'].append({'domain': domain, 'applicationId': app['id'], 'type': type(exc).__name__, 'reason': str(exc)})
                        self.save()
            except InstallationError as exc:
                self.report['failures'].append({'domain': domain, 'type': type(exc).__name__, 'reason': str(exc)})
                self.save()
        if application_ids - discovered:
            self.report['failures'].append({'type': 'InstallationError', 'reason': 'Requested application was not found in the selected domains'})
        if deploy_environment:
            if assets_only:
                raise InstallationError('Assets-only mode cannot deploy applications')
            self.deploy(deploy_environment)
        self.report['status'] = ('PENDING_REVIEW' if all(row['type'] == 'PendingReview' for row in self.report['failures']) else 'FAILED') if self.report['failures'] else 'COMPLETED'
        self.report['completedAt'] = self.now()
        self.save()
        return self.report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core-url', default=os.getenv('UAP_CORE_URL', 'http://127.0.0.1:8080'))
    parser.add_argument('--credentials-file', help='Protected JSON file; token values must not be supplied as arguments')
    parser.add_argument('--domains-root', default=str(ROOT / 'domains'))
    parser.add_argument('--domains', nargs='+', choices=DOMAINS, default=list(DOMAINS))
    parser.add_argument('--application', action='append', help='Optional application id filter; repeat to select several')
    parser.add_argument('--assets-only', action='store_true')
    parser.add_argument('--deploy', action='store_true', help='Separately switch verified published applications to the explicit target environment')
    parser.add_argument('--environment', help='Existing trusted target; required only with --deploy')
    parser.add_argument('--wait-seconds', type=float, default=1800)
    parser.add_argument('--poll-seconds', type=float, default=2)
    parser.add_argument('--output', default=str(ROOT.parent / 'evidence' / ('domain-install-' + time.strftime('%Y%m%d-%H%M%S') + '-' + uuid.uuid4().hex[:8] + '.json')))
    args = parser.parse_args()
    if args.deploy and (not args.environment or args.assets_only) or args.environment and not args.deploy:
        parser.error('--deploy requires --environment and cannot be combined with --assets-only')
    if args.assets_only and args.application:
        parser.error('--application cannot be combined with --assets-only')
    if not 0 <= args.wait_seconds <= 86400 or not 0 < args.poll_seconds <= 60:
        parser.error('Polling limits are invalid')
    client = reviewer = installer = None
    try:
        builder_token, reviewer_token = credentials(args.credentials_file)
        refresh = args.credentials_file and not os.getenv('UAP_ACCESS_TOKEN')  # a file is re-read before every request
        client = Client(args.core_url, builder_token, token_source=(lambda: credentials(args.credentials_file, {})[0]) if refresh else None)
        reviewer = Client(args.core_url, reviewer_token, token_source=(lambda: credentials(args.credentials_file, {})[1]) if refresh else None) if reviewer_token else None
        installer = Installer(client, reviewer, args.domains_root, args.output, args.wait_seconds, args.poll_seconds)
        result = installer.install(args.domains, args.application, args.assets_only, args.environment if args.deploy else None)
        print(json.dumps({'status': result['status'], 'applicationsPublished': len(result['applications']), 'failedItems': len(result['failures']), 'deploymentRequested': args.deploy, 'trafficSwitched': result['trafficSwitched']}, ensure_ascii=False))
        return 2 if result['status'] == 'PENDING_REVIEW' else 1 if result['failures'] else 0
    except InstallationError as exc:
        if installer:
            installer.report['status'] = 'FAILED'
            installer.report['failures'].append({'type': type(exc).__name__, 'reason': str(exc)})
            installer.save()
        print('Installation did not complete: ' + str(exc))
        return 2 if isinstance(exc, PendingReview) else 1
    finally:
        if reviewer:
            reviewer.close()
        if client:
            client.close()


if __name__ == '__main__':
    raise SystemExit(main())
