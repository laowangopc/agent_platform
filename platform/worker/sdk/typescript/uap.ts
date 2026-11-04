export type Json = Record<string, unknown>;
export type DomainAssetKind = 'domain-profiles'|'semantic-mappings';
export interface LockedPackageReference {packageId:string;version:string;digest:string;}
export interface PackageAssemblyInput {id?:string;name?:string;application:LockedPackageReference;industryReferences:LockedPackageReference[];implementation:{parameters?:Json;connectionBindings?:Record<string,{connectionId:string;connectionRevision:number}>;substitutions?:Record<string,Json>};}

export type DraftBinding = {objectType:string;field:string}&({objectId:string;objectIdInput?:never}|{objectIdInput:string;objectId?:never});
export interface DraftTemplate {id:string;version:string;template:string;inputSchema:Json;bindings:Record<string,DraftBinding>;agentIds:string[];}
export interface DocumentDraft {templateId:string;templateVersion:string;draftText:string;draftHtml:string;status:'DRAFT_ONLY';signable:false;complete:boolean;missingFields:string[];templateDigest:string;inputDigest:string;snapshotDigest:string;bindingDigest:string;draftDigest:string;snapshotId:string;runId:string;packageId:string;packageVersion:string;citations:Json[];sourceMode:'mock'|'live'|'mixed'|'unknown';}
export function documentDrafts(run:{result:Json}):DocumentDraft[]{return (run.result.documentDrafts??[]) as DocumentDraft[];}
export interface JsonLdContextReference {id:string;version:string;digest:string;}
export interface LockedJsonLdContext extends JsonLdContextReference {context:Json;}
export type JsonLdImportInput = {packageId:string;version:string;context:JsonLdContextReference;mode?:'create'|'upsert';sourceName?:string;} & ({document:Json|Json[];documentText?:never}|{documentText:string;document?:never});
export interface JsonLdExchangeResult {document:Json;documentDigest:string;contextDigest:string;tripleCount:number;manifest:Json;manifestDigest:string;}
export type Mode = 'deterministic' | 'model';
export type Decision = 'approve' | 'reject';
export interface ExecutionInput {packageId: string; version: string; snapshotId: string; inputs?: Json; prompt?: string; mode?: Mode}
export interface AgentRunInput extends ExecutionInput {agentId: string}
export interface ActionTarget {id: string; type: string; expectedRevision: number}
export interface ActionInput extends ExecutionInput {actionId: string; idempotencyKey: string; expectedPackageVersion?: string; target?: ActionTarget}
export interface WorkflowInput extends ExecutionInput {workflowId: string}
export interface PendingApproval {nodeId: string; invocationId: string; revision: string; status: 'WAITING_APPROVAL'}
export interface WorkflowState extends Json {status: string; pendingApprovals?: Record<string, PendingApproval>; nodeStates?: Record<string, Json>}
export interface Run extends Json {id: string; status: string; revision: number; artifactId: string; workflow: WorkflowState; result: Json}
export interface Connection extends Json {id: string; name: string; adapter: 'csv'|'sqlite'|'postgresql'|'mysql'|'http'|'mcp'; config: Json; scope?: 'personal'|'shared'; secrets?: Json; expectedRevision?: number}
export interface TableColumn {name: string; type: string; observedTypes: string[]}
export interface ParsedTable extends Json {id: string; columns: TableColumn[]; rows: Json[]; sourceDigest: string; metadata: Json}
const q = encodeURIComponent;
const queryString = (values: Record<string, string | number | undefined>) => {const params = new URLSearchParams(); Object.entries(values).forEach(([k,v])=>{if(v!==undefined)params.set(k,String(v));});return params.size?'?'+params.toString():'';};
export class UAPError extends Error {constructor(public status: number, public code: string, message: string, public requestId?: string){super(message);this.name='UAPError';}}
export class UAPClient {
  constructor(private base: string, private token: string) {}
  private async response(method: string, path: string, body?: unknown, multipart=false): Promise<Response> {
    if(path.includes('://')||path.startsWith('//')||path.split('/').includes('..'))throw new Error('SDK paths must stay within the configured Core API');
    const response = await fetch(`${this.base.replace(/\/$/, '')}/api/${path}`, {method,redirect:'error',headers: {Authorization: `Bearer ${this.token}`, ...(multipart?{}:{'Content-Type':'application/json'})},...(body===undefined?{}:{body:multipart?body as FormData:JSON.stringify(body)})});
    if(!response.ok){let error:Json={};try{error=await response.json() as Json;}catch{/* Never surface arbitrary HTML or upstream credentials. */}throw new UAPError(response.status,String(error.code||'HTTP_ERROR'),String(error.message||`UAP request failed: ${response.status}`),typeof error.requestId==='string'?error.requestId:undefined);}return response;
  }
  async request<T=Json>(method: string,path: string,body?: unknown): Promise<T>{return (await this.response(method,path,body)).json() as Promise<T>;}
  private packagePath(id:string,version:string){return `packages/${q(id)}/versions/${q(version)}`;}
  me(){return this.request('GET','me');}
  health(){return this.request('GET','health');}
  system(){return this.request('GET','system');}
  capabilities(){return this.request('GET','capabilities');}
  audit(){return this.request<Json[]>('GET','audit');}
  packages(){return this.request<Json[]>('GET','packages');}
  importPackage(input:Json){return this.request('POST','packages',input);}
  package(id:string,version:string){return this.request('GET',this.packagePath(id,version));}
  updatePackage(id:string,version:string,definition:Json,expectedDigest:string){return this.request('PUT',this.packagePath(id,version),{package:definition,expectedDigest});}
  validatePackage(id:string,version:string){return this.request('POST',this.packagePath(id,version)+'/validate',{});}
  publishPackage(id:string,version:string){return this.request('POST',this.packagePath(id,version)+'/publish',{});}
  seedPackage(id:string,version:string){return this.request('POST',this.packagePath(id,version)+'/seed',{});}
  rollbackPackage(id:string,version:string,newVersion:string){return this.request('POST',this.packagePath(id,version)+'/rollback',{newVersion});}
  importSkill(packageId:string,version:string,source:string,allowedToolIds:string[]){return this.request('POST','skills/import',{packageId,version,source,allowedToolIds});}
  objects(packageId:string,version:string,type:string){return this.request<Json[]>('GET',`objects/${q(type)}`+queryString({packageId,version}));}
  createObject(packageId:string,version:string,type:string,id:string,values:Json){return this.request('POST',`objects/${q(type)}`+queryString({packageId,version}),{id,values});}
  updateObject(packageId:string,version:string,type:string,id:string,values:Json,expectedVersion:number){return this.request('PUT',`objects/${q(type)}/${q(id)}`+queryString({packageId,version}),{values,expectedVersion});}
  deleteObject(packageId:string,version:string,type:string,id:string,expectedVersion:number){return this.request('DELETE',`objects/${q(type)}/${q(id)}`+queryString({packageId,version,expectedVersion}));}
  snapshot(packageId:string,version:string){return this.request('POST','snapshots',{packageId,version});}
  snapshots(packageId?:string){return this.request<Json[]>('GET','snapshots'+queryString({packageId}));}
  getSnapshot(id:string){return this.request('GET',`snapshots/${q(id)}`);}
  jsonLdContexts(packageId:string,version:string){return this.request<{packageId:string;version:string;packageDigest:string;origin:string;contexts:LockedJsonLdContext[]}>('GET',this.packagePath(packageId,version)+'/jsonld-contexts');}
  exportJsonLd(snapshotId:string,contextId?:string){return this.request<JsonLdExchangeResult>('GET',`snapshots/${q(snapshotId)}/jsonld`+queryString({contextId}));}
  async jsonLdDocument(snapshotId:string,contextId?:string){return (await this.response('GET',`snapshots/${q(snapshotId)}/jsonld/document`+queryString({contextId}))).json() as Promise<Json>;}
  previewJsonLd(input:JsonLdImportInput){return this.request('POST','semantic/jsonld/imports',input);}
  jsonLdImport(id:string){return this.request('GET',`semantic/jsonld/imports/${q(id)}`);}
  commitJsonLd(id:string,expectedDigest:string){return this.request('POST',`semantic/jsonld/imports/${q(id)}/commit`,{expectedDigest});}
  retrySnapshot(id:string){return this.request('POST',`snapshots/${q(id)}/retry`,{});}
  run(input:AgentRunInput){return this.request<Run>('POST','runs',input);}
  executeAction(input:ActionInput){return this.request<Run>('POST','actions/execute',input);}
  startWorkflow(input:WorkflowInput){return this.request<Run>('POST','workflows/start',input);}
  runs(){return this.request<Run[]>('GET','runs');}
  getRun(id:string){return this.request<Run>('GET',`runs/${q(id)}`);}
  workflowStatus(id:string){return this.getRun(id);}
  approve(runId:string,expectedRevision:number,decision:Decision):Promise<Run>;
  approve(runId:string,expectedRevision:string,decision:Decision,nodeId:string):Promise<Run>;
  approve(runId:string,expectedRevision:number|string,decision:Decision,nodeId?:string):Promise<Run>{if(typeof expectedRevision==='string'&&!nodeId||nodeId!==undefined&&typeof expectedRevision!=='string')throw new Error('Workflow approval needs invocationId and revision digest');return this.request<Run>('POST',`runs/${q(runId)}/approve`,{expectedRevision,decision,...(nodeId===undefined?{}:{nodeId})});}
  approveWorkflow(runId:string,invocationId:string,revision:string,decision:Decision='approve'){return this.approve(runId,revision,decision,invocationId);}
  resume(id:string){return this.request<Run>('POST',`runs/${q(id)}/resume`,{});}
  cancel(id:string,reason=''){return this.request<Run>('POST',`runs/${q(id)}/cancel`,{reason});}
  recover(id:string,expectedRevision:number){return this.request('POST',`runs/${q(id)}/recover`,{expectedRevision});}
  query(snapshotId:string,query:string,mode:'asserted'|'materialized'='materialized'){return this.request('POST','semantic/query',{snapshotId,query,mode});}
  entails(snapshotId:string,kind:'type'|'objectProperty',subject:string,predicate:string,object:string){return this.request('POST','semantic/entails',{snapshotId,kind,subject,predicate,object});}
  connections(){return this.request<Json[]>('GET','connections');}
  createConnection(connection:Connection){return this.request('POST','connections',connection);}
  updateConnection(id:string,connection:Json,expectedRevision:number){return this.request('PUT',`connections/${q(id)}`,{...connection,expectedRevision});}
  deleteConnection(id:string,expectedRevision:number){return this.request('DELETE',`connections/${q(id)}`+queryString({expectedRevision}));}
  discoverConnection(id:string){return this.request('POST',`connections/${q(id)}/discover`,{});}
  callConnection(id:string,input:Json){return this.request('POST',`connections/${q(id)}/call`,input);}
  previewMapping(input:Json){return this.request('POST','mappings/preview',input);}
  syncMapping(input:Json){return this.request('POST','mappings/sync',input);}
  documents(){return this.request<Json[]>('GET','knowledge/documents');}
  async uploadDocument(file:Blob,filename:string,packageId?:string,scope:'personal'|'shared'='personal'){const form=new FormData();form.append('file',file,filename);form.append('scope',scope);if(packageId)form.append('packageId',packageId);return (await this.response('POST','knowledge/documents',form,true)).json() as Promise<Json>;}
  searchKnowledge(query:string,options:{datasetIds?:string[];topK?:number;minScore?:number}={}){return this.request('POST','knowledge/search',{query,...options});}
  async artifactHtml(id:string,revision?:number){return (await this.response('GET',`artifacts/${q(id)}`+queryString({revision}))).text();}
  async artifactPdf(id:string,revision?:number){return (await this.response('GET',`artifacts/${q(id)}/pdf`+queryString({revision}))).blob();}
  artifactEvidence(id:string,revision?:number){return this.request('GET',`artifacts/${q(id)}/evidence`+queryString({revision}));}
  artifactRevisions(id:string){return this.request<Json[]>('GET',`artifacts/${q(id)}/revisions`);}
  reviseArtifact(id:string,input:Json){return this.request('POST',`artifacts/${q(id)}/revisions`,input);}
  previewArtifact(input:Json){return this.request('POST','artifacts/preview',input);}
  async parseTable(file:Blob,filename:string,packageId:string,version:string,sheet?:string){const form=new FormData();form.append('file',file,filename);form.append('packageId',packageId);form.append('version',version);if(sheet)form.append('sheet',sheet);return (await this.response('POST','tables/parse',form,true)).json() as Promise<ParsedTable>;}
  previewTable(id:string,objectType:string,idField:string,fields:Record<string,string>,mode:'create'|'upsert'='create'){return this.request('POST',`tables/${q(id)}/preview`,{objectType,idField,fields,mode});}
  commitTable(id:string,expectedDigest:string){return this.request('POST',`tables/${q(id)}/commit`,{expectedDigest});}
  projects(){return this.request<Json[]>('GET','projects');}
  saveProject(input:Json,id?:string){return this.request(id?'PUT':'POST',id?`projects/${q(id)}`:'projects',input);}
  environments(){return this.request<Json[]>('GET','environments');}
  saveEnvironment(input:Json,id?:string){return this.request(id?'PUT':'POST',id?`environments/${q(id)}`:'environments',input);}
  registryAssets(){return this.request<Json[]>('GET','registry/assets');}
  saveRegistryAsset(input:Json,id?:string){return this.request(id?'PUT':'POST',id?`registry/assets/${q(id)}`:'registry/assets',input);}
  deployments(id:string){return this.request<Json[]>('GET',`environments/${q(id)}/deployments`);}
  deploymentHistory(id:string){return this.request<Json[]>('GET',`environments/${q(id)}/deployment-history`);}
  deploy(id:string,packageId:string,version:string,expectedRevision=0,rollback=false){return this.request('POST',`environments/${q(id)}/${rollback?'rollback':'deploy'}`,{packageId,version,expectedRevision});}
  policies(){return this.request<Json[]>('GET','governance/policies');}
  putPolicy(subject:string,input:Json){return this.request('PUT',`governance/policies/${q(subject)}`,input);}
  businessApps(){return this.request<Json[]>('GET','business/apps');}
  businessTask(appId:string,prompt:string,inputs:Json){return this.request('POST',`business/apps/${q(appId)}/tasks`,{prompt,inputs});}
  businessTasks(scope:'mine'|'approvals'='mine'){return this.request<Json[]>('GET',`business/tasks?scope=${scope}`);}
  agentAssets(){return this.request<Json[]>('GET','agent-assets');}
  createAgentAsset(definition:Json){return this.request('POST','agent-assets',definition);}
  evaluateAgentAsset(id:string,version:string,evaluation:Json){return this.request('POST',`agent-assets/${q(id)}/versions/${q(version)}/evaluations`,evaluation);}
  transitionAgentAsset(id:string,version:string,action:'submit'|'review'|'deprecate'|'retire',body:Json){return this.request('POST',`agent-assets/${q(id)}/versions/${q(version)}/${action}`,body);}
  exportAgentAsset(id:string,version:string){return this.request('GET',`agent-assets/${q(id)}/versions/${q(version)}/export`);}
  harnessSessions(){return this.request<Json[]>('GET','harness/sessions');}
  createHarnessSession(definition:Json){return this.request('POST','harness/sessions',definition);}
  harnessSession(id:string){return this.request('GET',`harness/sessions/${q(id)}`);}
  harnessTurn(id:string,prompt:string,inputs:Json,expectedRevision:number,clientTurnId:string){return this.request('POST',`harness/sessions/${q(id)}/turns`,{prompt,inputs,expectedRevision,clientTurnId});}
  harnessEvents(id:string,after=0){return this.request('GET',`harness/sessions/${q(id)}/events?after=${after}`);}
  harnessRuntime(id:string){return this.request('GET',`harness/sessions/${q(id)}/runtime`);}
  controlHarness(id:string,action:'pause'|'resume'|'cancel'|'close',expectedRevision:number){return this.request('POST',`harness/sessions/${q(id)}/${action}`,{expectedRevision});}
  harnessMemories(id:string){return this.request<Json[]>('GET',`harness/sessions/${q(id)}/memories`);}
  saveHarnessMemory(id:string,content:string,expiresAt=''){return this.request('POST',`harness/sessions/${q(id)}/memories`,{content,expiresAt});}
  updateHarnessMemory(id:string,memory:string,content:string,expectedRevision:number,expiresAt=''){return this.request('PUT',`harness/sessions/${q(id)}/memories/${q(memory)}`,{content,expectedRevision,expiresAt});}
  deleteHarnessMemory(id:string,memory:string,expectedRevision:number){return this.request('DELETE',`harness/sessions/${q(id)}/memories/${q(memory)}?expectedRevision=${expectedRevision}`);}
  businessRuntime(id:string){return this.request('GET',`business/apps/${q(id)}/runtime`);}
  businessObjects(id:string,appVersion:string,type:string){return this.request<Json[]>('GET',`business/apps/${q(id)}/objects/${q(type)}?appVersion=${q(appVersion)}`);}
  businessAction(id:string,appVersion:string,action:string,inputs:Json,idempotencyKey:string,target?:ActionTarget){return this.request('POST',`business/apps/${q(id)}/actions/${q(action)}/execute?appVersion=${q(appVersion)}`,{inputs,idempotencyKey,target});}
  businessWorkflow(id:string,appVersion:string,workflow:string,inputs:Json,target?:ActionTarget){return this.request('POST',`business/apps/${q(id)}/workflows/${q(workflow)}/start?appVersion=${q(appVersion)}`,{inputs,target});}

  ontologyBundles(){return this.request<Json[]>('GET','ontology-bundles');}
  createOntologyBundle(body:Json){return this.request('POST','ontology-bundles',body);}
  ontologyBundle(id:string,version:string){return this.request('GET',`ontology-bundles/${q(id)}/versions/${q(version)}`);}
  ontologyBundleOperation(id:string,version:string,operation:'validate'|'submit'|'review'|'deprecate'|'retire',body:Json){return this.request('POST',`ontology-bundles/${q(id)}/versions/${q(version)}/${q(operation)}`,body);}
  ontologyQuery(id:string,version:string,snapshotId:string,queryId:string,parameters:Json={}){return this.request('POST',`${this.packagePath(id,version)}/ontology/queries/${q(queryId)}`,{...parameters,snapshotId});}
  ontologyReason(id:string,version:string,operation:'classify'|'satisfiable',snapshotId:string,classIri?:string){return this.request('POST',`${this.packagePath(id,version)}/ontology/${operation}`,{snapshotId,...(classIri?{classIri}:{})});}
  changeTemplates(){return this.request<Json[]>('GET','change-templates');}
  saveChangeTemplate(body:Json){return this.request('POST','change-templates',body);}
  publishChangeTemplate(id:string,version:string,expectedRevision:number){return this.request('POST',`change-templates/${q(id)}/versions/${q(version)}/publish`,{expectedRevision});}
  changeEvidence(){return this.request<Json[]>('GET','change-evidence');}
  registerChangeEvidence(body:Json){return this.request('POST','change-evidence',body);}
  changeRequests(){return this.request<Json[]>('GET','change-requests');}
  createChangeRequest(body:Json){return this.request('POST','change-requests',body);}
  changeRequest(id:string){return this.request('GET',`change-requests/${q(id)}`);}
  changeOperation(id:string,operation:'submit'|'review'|'execute'|'reconcile',body:Json){return this.request('POST',`change-requests/${q(id)}/${operation}`,body);}
  domainAssets(kind:DomainAssetKind){return this.request<Json[]>('GET',kind);}
  createDomainAsset(kind:DomainAssetKind,body:Json){return this.request('POST',kind,body);}
  domainAsset(kind:DomainAssetKind,id:string,version?:string){return this.request('GET',`${kind}/${q(id)}${version?`/versions/${q(version)}`:''}`);}
  newDomainAssetVersion(kind:DomainAssetKind,id:string,body:Json){return this.request('POST',`${kind}/${q(id)}/versions`,body);}
  updateDomainAsset(kind:DomainAssetKind,id:string,version:string,definition:Json,expectedRevision:number){return this.request('PUT',`${kind}/${q(id)}/versions/${q(version)}`,{definition,expectedRevision});}
  domainAssetOperation(kind:DomainAssetKind,id:string,version:string,operation:'validate'|'submit-review'|'review'|'deprecate'|'retire',body:Json){return this.request('POST',`${kind}/${q(id)}/versions/${q(version)}/${operation}`,body);}
  domainAssetImpact(kind:DomainAssetKind,id:string){return this.request('GET',`${kind}/${q(id)}/impact`);}
  packageAssemblies(){return this.request<Json[]>('GET','package-assemblies');}
  createPackageAssembly(body:PackageAssemblyInput){return this.request('POST','package-assemblies',body);}
  packageAssembly(id:string){return this.request('GET',`package-assemblies/${q(id)}`);}
  assemblyOperation(id:string,operation:'preview'|'seal'|'evaluate'|'publish',expectedRevision:number,cases?:Json[],syncMappings=false){return this.request('POST',`package-assemblies/${q(id)}/${operation}`,{expectedRevision,...(cases?{cases}:{}),...(syncMappings?{syncMappings:true}:{})});}
  connectionRevisions(id:string){return this.request<Json[]>('GET',`connections/${q(id)}/revisions`);}
  revokeConnectionRevision(id:string,revision:number){return this.request('POST',`connections/${q(id)}/revisions/${revision}/revoke`,{});}
  assemblySourceApplication(id:string){return this.request('GET',`package-assemblies/${q(id)}/source-application`);}
}
