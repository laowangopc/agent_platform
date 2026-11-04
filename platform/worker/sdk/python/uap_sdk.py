"""Authenticated Core SDK. Identity always comes from the Bearer session."""
from __future__ import annotations
from pathlib import Path
from typing import Any, Literal, NotRequired, TypedDict
from urllib.parse import quote
import httpx

JSON = dict[str, Any]
Mode = Literal['deterministic', 'model']
Decision = Literal['approve', 'reject']

class JsonLdContextReference(TypedDict):
    id: str
    version: str
    digest: str

class LockedJsonLdContext(JsonLdContextReference):
    context: JSON

class JsonLdImportInput(TypedDict):
    packageId: str
    version: str
    context: JsonLdContextReference
    document: NotRequired[JSON | list[JSON]]
    documentText: NotRequired[str]
    mode: NotRequired[Literal['create', 'upsert']]
    sourceName: NotRequired[str]

class DraftBinding(TypedDict):
    objectType: str
    field: str
    objectId: NotRequired[str]
    objectIdInput: NotRequired[str]

class DraftTemplate(TypedDict):
    id: str
    version: str
    template: str
    inputSchema: JSON
    bindings: dict[str, DraftBinding]
    agentIds: list[str]

class DocumentDraft(TypedDict):
    templateId: str
    templateVersion: str
    draftText: str
    draftHtml: str
    status: Literal['DRAFT_ONLY']
    signable: Literal[False]
    complete: bool
    missingFields: list[str]
    templateDigest: str
    inputDigest: str
    snapshotDigest: str
    bindingDigest: str
    draftDigest: str
    snapshotId: str
    runId: str
    packageId: str
    packageVersion: str
    citations: list[JSON]
    sourceMode: str

def document_drafts(run: JSON) -> list[DocumentDraft]:
    """Read persistent run drafts; signing and arbitrary-template rendering are absent."""
    return run.get('result', {}).get('documentDrafts', [])

class ExecutionInput(TypedDict):
    packageId: str
    version: str
    snapshotId: str
    inputs: NotRequired[JSON]
    prompt: NotRequired[str]
    mode: NotRequired[Mode]

class AgentRunInput(ExecutionInput):
    agentId: str

class ActionTarget(TypedDict):
    id: str
    type: str
    expectedRevision: int

class ActionInput(ExecutionInput):
    actionId: str
    idempotencyKey: str
    expectedPackageVersion: NotRequired[str]
    target: NotRequired[ActionTarget]

class WorkflowInput(ExecutionInput):
    workflowId: str

class Run(TypedDict):
    id: str
    status: str
    revision: int
    artifactId: str
    workflow: JSON
    result: JSON

def _q(value: str) -> str:
    return quote(str(value), safe='')

class UAPClient:
    def __init__(self, base_url: str, token: str, timeout: float = 240):
        self.http = httpx.Client(base_url=base_url.rstrip('/') + '/api/', headers={'Authorization': f'Bearer {token}'}, timeout=timeout, trust_env=False, follow_redirects=False)
    def close(self): self.http.close()
    def __enter__(self): return self
    def __exit__(self, *_): self.close()
    def _response(self, method: str, path: str, **kwargs) -> httpx.Response:
        if '://' in path or path.startswith('//') or any(part == '..' for part in path.split('/')):
            raise ValueError('SDK paths must stay within the configured Core API')
        response = self.http.request(method, path.lstrip('/'), **kwargs)
        response.raise_for_status()
        return response
    def request(self, method: str, path: str, **kwargs) -> Any: return self._response(method, path, **kwargs).json()
    def me(self): return self.request('GET', 'me')
    def health(self): return self.request('GET', 'health')
    def system(self): return self.request('GET', 'system')
    def capabilities(self): return self.request('GET', 'capabilities')
    def audit(self): return self.request('GET', 'audit')
    def packages(self): return self.request('GET', 'packages')
    def import_package(self, package: JSON): return self.request('POST', 'packages', json=package)
    def _package_path(self, package_id: str, version: str): return f'packages/{_q(package_id)}/versions/{_q(version)}'
    def package(self, package_id: str, version: str): return self.request('GET', self._package_path(package_id, version))
    def update_package(self, package_id: str, version: str, package: JSON, expected_digest: str): return self.request('PUT', self._package_path(package_id, version), json={'package': package, 'expectedDigest': expected_digest})
    def validate_package(self, package_id: str, version: str): return self.request('POST', self._package_path(package_id, version) + '/validate', json={})
    def publish_package(self, package_id: str, version: str): return self.request('POST', self._package_path(package_id, version) + '/publish', json={})
    def seed_package(self, package_id: str, version: str): return self.request('POST', self._package_path(package_id, version) + '/seed', json={})
    def rollback_package(self, package_id: str, version: str, new_version: str): return self.request('POST', self._package_path(package_id, version) + '/rollback', json={'newVersion': new_version})
    def import_skill(self, package_id: str, version: str, source: str, allowed_tool_ids: list[str]): return self.request('POST', 'skills/import', json={'packageId': package_id, 'version': version, 'source': source, 'allowedToolIds': allowed_tool_ids})
    def objects(self, package_id: str, version: str, object_type: str): return self.request('GET', f'objects/{_q(object_type)}', params={'packageId': package_id, 'version': version})
    def create_object(self, package_id: str, version: str, object_type: str, object_id: str, values: JSON): return self.request('POST', f'objects/{_q(object_type)}', params={'packageId': package_id, 'version': version}, json={'id': object_id, 'values': values})
    def update_object(self, package_id: str, version: str, object_type: str, object_id: str, values: JSON, expected_version: int): return self.request('PUT', f'objects/{_q(object_type)}/{_q(object_id)}', params={'packageId': package_id, 'version': version}, json={'values': values, 'expectedVersion': expected_version})
    def delete_object(self, package_id: str, version: str, object_type: str, object_id: str, expected_version: int): return self.request('DELETE', f'objects/{_q(object_type)}/{_q(object_id)}', params={'packageId': package_id, 'version': version, 'expectedVersion': expected_version})
    def snapshot(self, package_id: str, version: str): return self.request('POST', 'snapshots', json={'packageId': package_id, 'version': version})
    def snapshots(self, package_id: str | None = None): return self.request('GET', 'snapshots', params={} if package_id is None else {'packageId': package_id})
    def get_snapshot(self, snapshot_id: str): return self.request('GET', f'snapshots/{_q(snapshot_id)}')
    def jsonld_contexts(self, package_id: str, version: str): return self.request('GET', f'packages/{_q(package_id)}/versions/{_q(version)}/jsonld-contexts')
    def export_jsonld(self, snapshot_id: str, context_id: str | None = None): return self.request('GET', f'snapshots/{_q(snapshot_id)}/jsonld', params={} if context_id is None else {'contextId': context_id})
    def jsonld_document(self, snapshot_id: str, context_id: str | None = None): return self.request('GET', f'snapshots/{_q(snapshot_id)}/jsonld/document', params={} if context_id is None else {'contextId': context_id})
    def preview_jsonld(self, body: JsonLdImportInput): return self.request('POST', 'semantic/jsonld/imports', json=body)
    def jsonld_import(self, import_id: str): return self.request('GET', f'semantic/jsonld/imports/{_q(import_id)}')
    def commit_jsonld(self, import_id: str, expected_digest: str): return self.request('POST', f'semantic/jsonld/imports/{_q(import_id)}/commit', json={'expectedDigest': expected_digest})
    def retry_snapshot(self, snapshot_id: str): return self.request('POST', f'snapshots/{_q(snapshot_id)}/retry', json={})
    def run(self, package_id: str, version: str, snapshot_id: str, agent_id: str, prompt: str, inputs: JSON, mode: Mode = 'deterministic') -> Run: return self.request('POST', 'runs', json={'packageId': package_id, 'version': version, 'snapshotId': snapshot_id, 'agentId': agent_id, 'prompt': prompt, 'inputs': inputs, 'mode': mode})
    def run_agent(self, inputs: AgentRunInput) -> Run: return self.request('POST', 'runs', json=inputs)
    def execute_action(self, inputs: ActionInput) -> Run: return self.request('POST', 'actions/execute', json=inputs)
    def start_workflow(self, inputs: WorkflowInput) -> Run: return self.request('POST', 'workflows/start', json=inputs)
    def runs(self): return self.request('GET', 'runs')
    def get_run(self, run_id: str) -> Run: return self.request('GET', f'runs/{_q(run_id)}')
    def workflow_status(self, run_id: str) -> Run: return self.get_run(run_id)
    def approve(self, run_id: str, revision: int | str, decision: Decision = 'approve', node_id: str | None = None) -> Run:
        if isinstance(revision, str) and not node_id or node_id is not None and not isinstance(revision, str):
            raise ValueError('Workflow approval needs node invocationId and string digest; short runs use numeric revision')
        body: JSON = {'expectedRevision': revision, 'decision': decision}
        if node_id is not None: body['nodeId'] = node_id
        return self.request('POST', f'runs/{_q(run_id)}/approve', json=body)
    def approve_workflow(self, run_id: str, invocation_id: str, revision: str, decision: Decision = 'approve') -> Run: return self.approve(run_id, revision, decision, invocation_id)
    def resume(self, run_id: str) -> Run: return self.request('POST', f'runs/{_q(run_id)}/resume', json={})
    def cancel(self, run_id: str, reason: str = '') -> Run: return self.request('POST', f'runs/{_q(run_id)}/cancel', json={'reason': reason})
    def recover(self, run_id: str, expected_revision: int): return self.request('POST', f'runs/{_q(run_id)}/recover', json={'expectedRevision': expected_revision})
    def query(self, snapshot_id: str, sparql: str, mode: str = 'materialized'): return self.request('POST', 'semantic/query', json={'snapshotId': snapshot_id, 'query': sparql, 'mode': mode})
    def entails(self, snapshot_id: str, kind: str, subject: str, predicate: str, object: str): return self.request('POST', 'semantic/entails', json={'snapshotId': snapshot_id, 'kind': kind, 'subject': subject, 'predicate': predicate, 'object': object})
    def connections(self): return self.request('GET', 'connections')
    def create_connection(self, connection: JSON): return self.request('POST', 'connections', json=connection)
    def update_connection(self, connection_id: str, connection: JSON, expected_revision: int): return self.request('PUT', f'connections/{_q(connection_id)}', json={**connection, 'expectedRevision': expected_revision})
    def delete_connection(self, connection_id: str, expected_revision: int): return self.request('DELETE', f'connections/{_q(connection_id)}', params={'expectedRevision': expected_revision})
    def discover_connection(self, connection_id: str): return self.request('POST', f'connections/{_q(connection_id)}/discover', json={})
    def call_connection(self, connection_id: str, request: JSON): return self.request('POST', f'connections/{_q(connection_id)}/call', json=request)
    def preview_mapping(self, request: JSON): return self.request('POST', 'mappings/preview', json=request)
    def sync_mapping(self, request: JSON): return self.request('POST', 'mappings/sync', json=request)
    def documents(self): return self.request('GET', 'knowledge/documents')
    def upload_document(self, filename: str | Path, package_id: str | None = None, scope: str = 'personal'):
        with Path(filename).open('rb') as stream:
            return self.request('POST', 'knowledge/documents', files={'file': (Path(filename).name, stream)}, data={**({} if package_id is None else {'packageId': package_id}), 'scope': scope})
    def search_knowledge(self, query: str, dataset_ids: list[str] | None = None, top_k: int = 5, min_score: float | None = None): return self.request('POST', 'knowledge/search', json={'query': query, 'topK': top_k, **({} if dataset_ids is None else {'datasetIds': dataset_ids}), **({} if min_score is None else {'minScore': min_score})})
    def artifact_html(self, artifact_id: str, revision: int | None = None) -> str: return self._response('GET', f'artifacts/{_q(artifact_id)}', params={} if revision is None else {'revision': revision}).text
    def artifact_pdf(self, artifact_id: str, revision: int | None = None) -> bytes: return self._response('GET', f'artifacts/{_q(artifact_id)}/pdf', params={} if revision is None else {'revision': revision}).content
    def artifact_evidence(self, artifact_id: str, revision: int | None = None): return self.request('GET', f'artifacts/{_q(artifact_id)}/evidence', params={} if revision is None else {'revision': revision})
    def artifact_revisions(self, artifact_id: str): return self.request('GET', f'artifacts/{_q(artifact_id)}/revisions')
    def revise_artifact(self, artifact_id: str, request: JSON): return self.request('POST', f'artifacts/{_q(artifact_id)}/revisions', json=request)
    def preview_artifact(self, request: JSON): return self.request('POST', 'artifacts/preview', json=request)
    def parse_table(self, filename: str | Path, package_id: str, version: str, sheet: str | None = None):
        with Path(filename).open('rb') as stream:
            return self.request('POST', 'tables/parse', files={'file': (Path(filename).name, stream)}, data={'packageId': package_id, 'version': version, **({} if sheet is None else {'sheet': sheet})})
    def preview_table(self, import_id: str, object_type: str, id_field: str, fields: dict[str, str], mode: str = 'create'): return self.request('POST', f'tables/{_q(import_id)}/preview', json={'objectType': object_type, 'idField': id_field, 'fields': fields, 'mode': mode})
    def commit_table(self, import_id: str, expected_digest: str): return self.request('POST', f'tables/{_q(import_id)}/commit', json={'expectedDigest': expected_digest})
    def projects(self): return self.request('GET', 'projects')
    def save_project(self, project: JSON, project_id: str | None = None): return self.request('POST' if project_id is None else 'PUT', 'projects' if project_id is None else f'projects/{_q(project_id)}', json=project)
    def environments(self): return self.request('GET', 'environments')
    def save_environment(self, environment: JSON, environment_id: str | None = None): return self.request('POST' if environment_id is None else 'PUT', 'environments' if environment_id is None else f'environments/{_q(environment_id)}', json=environment)
    def registry_assets(self): return self.request('GET', 'registry/assets')
    def save_registry_asset(self, asset: JSON, asset_id: str | None = None): return self.request('POST' if asset_id is None else 'PUT', 'registry/assets' if asset_id is None else f'registry/assets/{_q(asset_id)}', json=asset)
    def deployments(self, environment_id: str): return self.request('GET', f'environments/{_q(environment_id)}/deployments')
    def deployment_history(self, environment_id: str): return self.request('GET', f'environments/{_q(environment_id)}/deployment-history')
    def deploy(self, environment_id: str, package_id: str, version: str, expected_revision: int = 0, rollback: bool = False): return self.request('POST', f"environments/{_q(environment_id)}/{'rollback' if rollback else 'deploy'}", json={'packageId': package_id, 'version': version, 'expectedRevision': expected_revision})
    def policies(self): return self.request('GET', 'governance/policies')
    def put_policy(self, subject: str, request: JSON): return self.request('PUT', f'governance/policies/{_q(subject)}', json=request)

    # Role-facing business API; identity and execution configuration remain server-owned.
    def business_apps(self): return self.request('GET', 'business/apps')
    def business_app(self, app_id: str): return self.request('GET', f'business/apps/{_q(app_id)}')
    def business_task(self, app_id: str, prompt: str, inputs: JSON): return self.request('POST', f'business/apps/{_q(app_id)}/tasks', json={'prompt': prompt, 'inputs': inputs})
    def business_tasks(self, scope: Literal['mine', 'approvals'] = 'mine'): return self.request('GET', 'business/tasks', params={'scope': scope})
    def agent_assets(self): return self.request('GET', 'agent-assets')
    def create_agent_asset(self, definition: JSON): return self.request('POST', 'agent-assets', json=definition)
    def agent_asset_version(self, asset_id: str, version: str): return self.request('GET', f'agent-assets/{_q(asset_id)}/versions/{_q(version)}')
    def evaluate_agent_asset(self, asset_id: str, version: str, evaluation: JSON): return self.request('POST', f'agent-assets/{_q(asset_id)}/versions/{_q(version)}/evaluations', json=evaluation)
    def transition_agent_asset(self, asset_id: str, version: str, action: Literal['submit','review','deprecate','retire'], body: JSON): return self.request('POST', f'agent-assets/{_q(asset_id)}/versions/{_q(version)}/{_q(action)}', json=body)
    def export_agent_asset(self, asset_id: str, version: str): return self.request('GET', f'agent-assets/{_q(asset_id)}/versions/{_q(version)}/export')
    def harness_sessions(self): return self.request('GET', 'harness/sessions')
    def create_harness_session(self, definition: JSON): return self.request('POST', 'harness/sessions', json=definition)
    def harness_session(self, session_id: str): return self.request('GET', f'harness/sessions/{_q(session_id)}')
    def harness_turn(self, session_id: str, prompt: str, inputs: JSON, expected_revision: int, client_turn_id: str): return self.request('POST', f'harness/sessions/{_q(session_id)}/turns', json={'prompt':prompt,'inputs':inputs,'expectedRevision':expected_revision,'clientTurnId':client_turn_id})
    def harness_events(self, session_id: str, after: int = 0): return self.request('GET', f'harness/sessions/{_q(session_id)}/events', params={'after':after})
    def harness_runtime(self, session_id: str): return self.request('GET', f'harness/sessions/{_q(session_id)}/runtime')
    def control_harness(self, session_id: str, action: Literal['pause','resume','cancel','close'], expected_revision: int): return self.request('POST', f'harness/sessions/{_q(session_id)}/{_q(action)}', json={'expectedRevision':expected_revision})
    def harness_memories(self, session_id: str): return self.request('GET', f'harness/sessions/{_q(session_id)}/memories')
    def save_harness_memory(self, session_id: str, content: str, expires_at: str = ''): return self.request('POST', f'harness/sessions/{_q(session_id)}/memories', json={'content':content,'expiresAt':expires_at})
    def update_harness_memory(self, session_id: str, memory_id: str, content: str, expected_revision: int, expires_at: str = ''): return self.request('PUT', f'harness/sessions/{_q(session_id)}/memories/{_q(memory_id)}', json={'content':content,'expectedRevision':expected_revision,'expiresAt':expires_at})
    def delete_harness_memory(self, session_id: str, memory_id: str, expected_revision: int): return self.request('DELETE', f'harness/sessions/{_q(session_id)}/memories/{_q(memory_id)}', params={'expectedRevision':expected_revision})

    def business_runtime(self, app_id: str): return self.request('GET', f'business/apps/{_q(app_id)}/runtime')
    def business_objects(self, app_id: str, app_version: str, object_type: str): return self.request('GET', f'business/apps/{_q(app_id)}/objects/{_q(object_type)}', params={'appVersion':app_version})
    def business_create_object(self, app_id: str, app_version: str, object_type: str, object_id: str, values: JSON): return self.request('POST', f'business/apps/{_q(app_id)}/objects/{_q(object_type)}', params={'appVersion':app_version}, json={'id':object_id,'values':values})
    def business_update_object(self, app_id: str, app_version: str, object_type: str, object_id: str, values: JSON, expected_version: int): return self.request('PUT', f'business/apps/{_q(app_id)}/objects/{_q(object_type)}/{_q(object_id)}', params={'appVersion':app_version}, json={'values':values,'expectedVersion':expected_version})
    def business_action(self, app_id: str, app_version: str, action_id: str, inputs: JSON, idempotency_key: str, target: ActionTarget | None = None): return self.request('POST', f'business/apps/{_q(app_id)}/actions/{_q(action_id)}/execute', params={'appVersion':app_version}, json={'inputs':inputs,'idempotencyKey':idempotency_key,**({} if target is None else {'target':target})})
    def business_workflow(self, app_id: str, app_version: str, workflow_id: str, inputs: JSON, target: ActionTarget | None = None): return self.request('POST', f'business/apps/{_q(app_id)}/workflows/{_q(workflow_id)}/start', params={'appVersion':app_version}, json={'inputs':inputs,**({} if target is None else {'target':target})})

    def ontology_bundles(self): return self.request('GET', 'ontology-bundles')
    def create_ontology_bundle(self, body: JSON): return self.request('POST', 'ontology-bundles', json=body)
    def ontology_bundle(self, bundle_id: str, version: str): return self.request('GET', f'ontology-bundles/{_q(bundle_id)}/versions/{_q(version)}')
    def ontology_bundle_operation(self, bundle_id: str, version: str, operation: Literal['validate','submit','review','deprecate','retire'], body: JSON): return self.request('POST', f'ontology-bundles/{_q(bundle_id)}/versions/{_q(version)}/{_q(operation)}', json=body)
    def ontology_query(self, package_id: str, version: str, snapshot_id: str, query_id: str, parameters: JSON | None = None): return self.request('POST', f'packages/{_q(package_id)}/versions/{_q(version)}/ontology/queries/{_q(query_id)}', json={'snapshotId':snapshot_id, **(parameters or {})})
    def ontology_reason(self, package_id: str, version: str, operation: Literal['classify','satisfiable'], snapshot_id: str, class_iri: str | None = None): return self.request('POST', f'packages/{_q(package_id)}/versions/{_q(version)}/ontology/{_q(operation)}', json={'snapshotId':snapshot_id, **({} if class_iri is None else {'classIri':class_iri})})
    def change_templates(self): return self.request('GET', 'change-templates')
    def save_change_template(self, body: JSON): return self.request('POST', 'change-templates', json=body)
    def publish_change_template(self, template_id: str, version: str, expected_revision: int): return self.request('POST', f'change-templates/{_q(template_id)}/versions/{_q(version)}/publish', json={'expectedRevision':expected_revision})
    def change_evidence(self): return self.request('GET', 'change-evidence')
    def register_change_evidence(self, body: JSON): return self.request('POST', 'change-evidence', json=body)
    def change_requests(self): return self.request('GET', 'change-requests')
    def create_change_request(self, body: JSON): return self.request('POST', 'change-requests', json=body)
    def change_request(self, request_id: str): return self.request('GET', f'change-requests/{_q(request_id)}')
    def change_operation(self, request_id: str, operation: Literal['submit','review','execute','reconcile'], body: JSON): return self.request('POST', f'change-requests/{_q(request_id)}/{_q(operation)}', json=body)

    # Industry-neutral domain assets and three-layer application assembly.
    def domain_assets(self, kind: Literal['domain-profiles','semantic-mappings']): return self.request('GET', kind)
    def create_domain_asset(self, kind: Literal['domain-profiles','semantic-mappings'], body: JSON): return self.request('POST', kind, json=body)
    def domain_asset(self, kind: Literal['domain-profiles','semantic-mappings'], asset_id: str, version: str | None = None): return self.request('GET', f'{kind}/{_q(asset_id)}' + ('' if version is None else f'/versions/{_q(version)}'))
    def new_domain_asset_version(self, kind: Literal['domain-profiles','semantic-mappings'], asset_id: str, body: JSON): return self.request('POST', f'{kind}/{_q(asset_id)}/versions', json=body)
    def update_domain_asset(self, kind: Literal['domain-profiles','semantic-mappings'], asset_id: str, version: str, definition: JSON, expected_revision: int): return self.request('PUT', f'{kind}/{_q(asset_id)}/versions/{_q(version)}', json={'definition':definition,'expectedRevision':expected_revision})
    def domain_asset_operation(self, kind: Literal['domain-profiles','semantic-mappings'], asset_id: str, version: str, operation: Literal['validate','submit-review','review','deprecate','retire'], body: JSON): return self.request('POST', f'{kind}/{_q(asset_id)}/versions/{_q(version)}/{operation}', json=body)
    def domain_asset_impact(self, kind: Literal['domain-profiles','semantic-mappings'], asset_id: str): return self.request('GET', f'{kind}/{_q(asset_id)}/impact')
    def package_assemblies(self): return self.request('GET', 'package-assemblies')
    def create_package_assembly(self, body: JSON): return self.request('POST', 'package-assemblies', json=body)
    def package_assembly(self, assembly_id: str): return self.request('GET', f'package-assemblies/{_q(assembly_id)}')
    def assembly_operation(self, assembly_id: str, operation: Literal['preview','seal','evaluate','publish'], expected_revision: int, cases: list[JSON] | None = None, sync_mappings: bool = False): return self.request('POST', f'package-assemblies/{_q(assembly_id)}/{operation}', json={'expectedRevision':expected_revision,**({} if cases is None else {'cases':cases}),**({'syncMappings':True} if sync_mappings else {})})
    def connection_revisions(self, connection_id: str): return self.request('GET', f'connections/{_q(connection_id)}/revisions')
    def revoke_connection_revision(self, connection_id: str, revision: int): return self.request('POST', f'connections/{_q(connection_id)}/revisions/{revision}/revoke', json={})

    def assembly_source_application(self, assembly_id: str): return self.request('GET', f'package-assemblies/{_q(assembly_id)}/source-application')
