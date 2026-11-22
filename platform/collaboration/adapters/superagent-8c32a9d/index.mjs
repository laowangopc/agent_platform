// Adapter for dsh-superagent-prototype at 8c32a9d, implementing uap-coordination-protocol/v1.
// Upstream exposes no public API for Engine/Store, so internal source paths are confined here.
// When upstream moves or renames them, add adapters/superagent-<commit>/ instead of editing host.mjs.
import fs from 'node:fs';
import path from 'node:path';
import {pathToFileURL} from 'node:url';

export const id='superagent-8c32a9d';
export const protocol='uap-coordination-protocol/v1';

const SOURCES={engine:'src/core/index.ts',store:'src/app/store.ts',migration:'src/app/migration.ts'};
const ENGINE_METHODS=['receive','decide','assignmentStarted','inputsDelivered','inputsRead','report'];

async function loadUpstream(root){
 const load=file=>import(pathToFileURL(path.join(root,file)).href);
 const [core,store,migration]=await Promise.all([load(SOURCES.engine),load(SOURCES.store),load(SOURCES.migration)]);
 return {Engine:core.Engine,Store:store.Store,schemaVersion:migration.SCHEMA_VERSION};
}

/** Static check: sources present, Engine methods and Store class available. Requires a TypeScript loader (tsx). */
export async function selfCheck({root}){
 const problems=[];
 if(!root)return {ok:false,adapter:id,problems:[{code:'RUNTIME_ROOT_MISSING',detail:'UAP_SUPERAGENT_ROOT is not configured'}]};
 for(const file of Object.values(SOURCES))if(!fs.existsSync(path.join(root,file)))problems.push({code:'SOURCE_MISSING',detail:file});
 if(problems.length)return {ok:false,adapter:id,problems};
 let upstream;
 try{upstream=await loadUpstream(root);}catch(error){return {ok:false,adapter:id,problems:[{code:'IMPORT_FAILED',detail:String(error.message||error).slice(0,500)}]};}
 if(typeof upstream.Engine!=='function')problems.push({code:'EXPORT_MISSING',detail:'Engine'});
 else for(const name of ENGINE_METHODS)if(typeof upstream.Engine.prototype[name]!=='function')problems.push({code:'METHOD_MISSING',detail:'Engine.'+name});
 if(typeof upstream.Store!=='function')problems.push({code:'EXPORT_MISSING',detail:'Store'});
 if(!Number.isInteger(upstream.schemaVersion))problems.push({code:'EXPORT_MISSING',detail:'SCHEMA_VERSION'});
 return {ok:problems.length===0,adapter:id,protocol,schemaVersion:upstream.schemaVersion,problems};
}

/**
 * Create the coordinator used by host.mjs. Platform policy, executor and outbox are passed in;
 * only the six state transitions and ticket reads are exposed.
 */
export async function createCoordinator({root,database,policy,executor,outbox,scope,assessor,onStoreError}){
 const check=await selfCheck({root});
 if(!check.ok){const {AdapterIncompatible}=await import('../../orchestration.mjs');throw new AdapterIncompatible('COORDINATION_ADAPTER_INCOMPATIBLE',check.problems);}
 const {Engine,Store}=await loadUpstream(root);
 const store=new Store(database,onStoreError);
 if(!store.tickets||typeof store.tickets.get!=='function'||typeof store.close!=='function'){
  try{store.close?.();}catch{}
  const {AdapterIncompatible}=await import('../../orchestration.mjs');
  throw new AdapterIncompatible('COORDINATION_ADAPTER_INCOMPATIBLE',[{code:'STORE_SHAPE_CHANGED',detail:'Store.tickets.get / Store.close'}]);
 }
 const engine=new Engine({repo:store,scope,policy:()=>policy,assessor,executor,outbox});
 return {
  schemaVersion:check.schemaVersion,
  receive:trigger=>engine.receive(trigger),
  accept:(triggerId,{title,scope:taskScope,reason})=>engine.decide(triggerId,{kind:'accept',title,scope:taskScope,reason}),
  assignmentStarted:(ticketId,assignmentId)=>engine.assignmentStarted(ticketId,assignmentId),
  inputsDelivered:(ticketId,assignmentId,inputIds)=>engine.inputsDelivered(ticketId,assignmentId,inputIds),
  inputsRead:(ticketId,inputIds)=>engine.inputsRead(ticketId,inputIds),
  report:(ticketId,report)=>engine.report(ticketId,report),
  ticket:ticketId=>store.tickets.get(ticketId),
  close:()=>store.close()
 };
}

/** Open an existing state database (use a copy) with this adapter's Store, to verify a version upgrade can read it. */
export async function readCheck({root,database}){
 const check=await selfCheck({root});if(!check.ok)return check;
 const {Store}=await loadUpstream(root);
 let store;
 try{store=new Store(database,()=>{});return {...check,readable:true};}
 catch(error){return {...check,ok:false,readable:false,problems:[{code:'STATE_UNREADABLE',detail:String(error.message||error).slice(0,500)}]};}
 finally{try{store?.close();}catch{}}
}
