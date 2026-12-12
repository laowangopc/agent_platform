// Adapter for DeepSeek Harness 0.2.3+ npm packages, implementing uap-harness-protocol/v1.
// 0.2.3 removed the Team membership API (membership, listMembers, spawn_teammate and the maxMembers,
// maxMessageBytes, disposalTimeoutMs settings): teammates are subagents of the Lead. The team() helper
// below rebuilds the platform's Team guarantees on the subagent tree; dsh-0.2 keeps the 0.2.2 form.
// Upstream package names, module names and launch-environment exports live only here.
// When upstream renames or removes any of them, add adapters/dsh-<x.y>/ instead of editing callers.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';

export const id='dsh-0.2.3';
export const protocol='uap-harness-protocol/v1';

// 0.2.3 replaced dsh-tool-executor-native with the native root registry dsh-tool-registry-native, and dsh-session
// became a plain library: the 'sessions' service now comes from dsh-session-store. The agent loop also needs
// 'sessionData' (dsh-session-data-persisted) before it registers the Agent factory.
const BASE=['llm','session-store','session-projection','agent','fs-local','tools','tool-registry-native','session-query','skill',
 'system-prompt','session-persistence-jsonl','session-data-persisted','session-checkpoint-policy','working-directory'];
/** Mount order per profile. Callers pass configuration; order and package names stay in the adapter. */
export const PROFILES={
 capability:[...BASE,'llm-pi-ai','agent-loop'],
 // subagent-fork-in-process stays mounted as a registered provider; only the fresh 'spawn' provider gets a model tool.
 team:[...BASE,'subagent','subagent-spawn-in-process','subagent-fork-in-process','tool-subagent','tool-subagent-control','agent-team','tool-agent-team','llm-pi-ai','agent-loop']
};
/** Context services that must be active after mounting. */
export const SERVICES={capability:['agents','skills','tools','sessionData'],team:['agents','skills','tools','sessionData','agentTeams','subagents','sessionPersistence','sessions','sessionQuery','llm']};
const packageOf=name=>'@deepseek-ai/dsh-'+name;

function resolver(root){
 if(!root)throw new Error('UAP_DSH_ROOT is not configured');
 return createRequire(path.join(root,'package.json'));
}
function installedVersion(require,name){
 try{return JSON.parse(fs.readFileSync(require.resolve(name+'/package.json'),'utf8')).version;}
 catch{
  try{ // packages without an exported package.json
   let dir=path.dirname(require.resolve(name));
   while(dir!==path.dirname(dir)){const file=path.join(dir,'package.json');if(fs.existsSync(file)){const value=JSON.parse(fs.readFileSync(file,'utf8'));if(value.name===name)return value.version;}dir=path.dirname(dir);}
  }catch{}
  return null;
 }
}
function nestedUpstreamCopies(root){
 const base=path.join(root,'node_modules','@deepseek-ai');const found=[];
 if(!fs.existsSync(base))return found;
 for(const entry of fs.readdirSync(base)){
  const nested=path.join(base,entry,'node_modules','@deepseek-ai');
  if(fs.existsSync(nested))for(const inner of fs.readdirSync(nested))found.push(entry+' -> @deepseek-ai/'+inner);
 }
 return found;
}

/**
 * Static compatibility check: pinned versions installed, one copy of each upstream package,
 * every module of the profile resolvable, required exports present. Cheap enough to run at every start.
 */
export async function selfCheck({root,lock,profile='capability'}){
 const problems=[];let require;
 try{require=resolver(root);}catch(error){return {ok:false,adapter:id,problems:[{code:'RUNTIME_ROOT_MISSING',detail:error.message}],installed:{}};}
 const installed={};
 for(const [name,expected] of Object.entries(lock.harness.packages)){
  const actual=installedVersion(require,name);installed[name]=actual;
  if(actual!==expected)problems.push({code:'VERSION_MISMATCH',detail:name+' expected '+expected+' installed '+actual});
 }
 const nested=nestedUpstreamCopies(root);
 if(nested.length)problems.push({code:'DUPLICATE_UPSTREAM_PACKAGES',detail:nested.slice(0,10).join(', ')+(nested.length>10?' …':'')});
 if(!PROFILES[profile])problems.push({code:'UNKNOWN_PROFILE',detail:profile});
 for(const name of [...(PROFILES[profile]||[]),'launch-environment']){
  try{require.resolve(packageOf(name));}catch{problems.push({code:'MODULE_MISSING',detail:packageOf(name)});}
 }
 try{const cordis=await import(pathToFileURL(require.resolve('@deepseek-ai/cordis')).href);if(typeof cordis.Context!=='function')problems.push({code:'EXPORT_MISSING',detail:'@deepseek-ai/cordis Context'});}
 catch{problems.push({code:'MODULE_MISSING',detail:'@deepseek-ai/cordis'});}
 try{const launch=await import(pathToFileURL(require.resolve(packageOf('launch-environment'))).href);
  for(const key of ['DSH_LAUNCH_ENVIRONMENT_KEY','createLaunchEnvironmentSnapshot'])if(!(key in launch))problems.push({code:'EXPORT_MISSING',detail:packageOf('launch-environment')+' '+key});}
 catch{}
 return {ok:problems.length===0,adapter:id,protocol,profile,problems,installed};
}

/** Open a Harness runtime. Throws when selfCheck fails; never falls back to another executor. */
export async function open({root,lock,profile,launchValues={}}){
 const check=await selfCheck({root,lock,profile});
 if(!check.ok){const {AdapterIncompatible}=await import('../../orchestration.mjs');throw new AdapterIncompatible('HARNESS_ADAPTER_INCOMPATIBLE',check.problems);}
 const require=resolver(root);
 const load=name=>import(pathToFileURL(require.resolve(name)).href);
 const {Context}=await load('@deepseek-ai/cordis');
 const ctx=new Context(),fibers=[];
 const launch=await load(packageOf('launch-environment'));
 ctx.provide(launch.DSH_LAUNCH_ENVIRONMENT_KEY,launch.createLaunchEnvironmentSnapshot([{source:'process',values:launchValues}]));
 return {
  ctx,installed:check.installed,
  /** Mount every module of the profile in adapter order. configs: {moduleName: config}. */
  async mountProfile(configs={}){
   for(const name of PROFILES[profile]){const mod=await load(packageOf(name));fibers.push(ctx.plugin(mod.default??mod,configs[name]||{}));}
   await Promise.all(fibers);
   const inactive=SERVICES[profile].filter(service=>!ctx.get(service));
   if(inactive.length){const {AdapterIncompatible}=await import('../../orchestration.mjs');throw new AdapterIncompatible('HARNESS_ADAPTER_INCOMPATIBLE',inactive.map(s=>({code:'SERVICE_INACTIVE',detail:s})));}
  },
  async dispose(){for(const fiber of fibers.reverse())await fiber.dispose();}
 };
}

/** Minimal configuration that mounts every module without network access or model calls. */
export function probeConfigs(directory){
 return {
  'system-prompt':{includeHarnessIdentity:false,includeRuntimeContext:false,personaPrefix:'adapter probe'},
  'session-persistence-jsonl':{root:path.join(directory,'sessions'),compression:'none'},
  'working-directory':{defaultDirectory:directory},
  ...teamConfigs({maxTeammates:2,maxActive:1,maxTasks:2,maxMessageBytes:4096}),
  'llm-pi-ai':{providers:{uap:{api:'openai-completions',baseURL:'http://127.0.0.1:9/v1',apiKeyEnv:'UAP_ADAPTER_PROBE_KEY',defaultContextWindow:8192,defaultMaxTokens:256,
   models:[{id:'uap-managed',name:'probe',input:['text'],contextWindow:8192,maxTokens:256,reasoning:false}],
   compat:{supportsDeveloperRole:false,supportsStore:false,maxTokensField:'max_tokens'},retryPolicy:{mode:'normal',maxRetries:0}}}},
  'agent-loop':{agents:[],maxParallelToolCalls:1}
 };
}

/** Full probe: static check, then mount the profile in a throwaway directory and dispose. No model call. */
export async function probe({root,lock,profile}){
 const check=await selfCheck({root,lock,profile});
 if(!check.ok)return check;
 const directory=fs.mkdtempSync(path.join(os.tmpdir(),'uap-dsh-probe-'));
 let runtime;
 try{runtime=await open({root,lock,profile,launchValues:{UAP_ADAPTER_PROBE_KEY:'probe'}});await runtime.mountProfile(probeConfigs(directory));return {...check,mounted:PROFILES[profile].length};}
 catch(error){return {...check,ok:false,problems:[...check.problems,...(error.problems||[{code:'MOUNT_FAILED',detail:String(error.message||error).slice(0,500)}])]};}
 finally{try{await runtime?.dispose();}catch{}fs.rmSync(directory,{recursive:true,force:true});}
}

/** Model-facing tool names the Lead prompt may mention. */
export const TEAM_TOOLS={spawn:'subagent',message:'send_message',tasks:'team_task_create/team_task_update'};

/**
 * Module configuration for the team profile. limits: {maxTeammates, maxActive, maxTasks, maxMessageBytes}.
 * maxTeammates and maxMessageBytes no longer exist upstream; team() enforces them.
 */
export function teamConfigs({maxTeammates,maxActive=maxTeammates,maxTasks,maxMessageBytes}){
 for(const [key,value] of Object.entries({maxTeammates,maxActive,maxTasks,maxMessageBytes}))
  if(!Number.isSafeInteger(value)||value<1)throw new Error('Team limit '+key+' must be a positive integer');
 return {
  'subagent':{maxDepth:1,maxActiveSubagents:maxActive},
  'subagent-spawn-in-process':{providerName:'spawn'},
  'subagent-fork-in-process':{providerName:'fork'},
  'tool-subagent':{provider:'spawn',toolName:TEAM_TOOLS.spawn,maxDepth:1},
  'tool-subagent-control':{interrupt:true},
  'agent-team':{maxTasks,defaultEnabled:true},
  'tool-agent-team':{}
 };
}

/** Label recorded in run evidence. */
export const teamRuntimeLabel=lock=>'@deepseek-ai/dsh-agent-team@'+lock.harness.packages['@deepseek-ai/dsh-agent-team'];

const deny=(code,reason)=>({kind:'deny',reason,info:{name:'TeamLimit',code,reason}});

/**
 * Team guarantees for one Lead on the 0.2.3 subagent tree.
 * - membership: an Agent belongs to this team when ctx.subagents.rootOf(agent) is the exact Lead;
 *   a teammate is such an Agent other than the Lead.
 * - maxTeammates: every admitted call of the spawn tool counts, failed starts included (0.2.2 semantics:
 *   "teammates a team may ever create, including failed ones"); calls past the limit are denied before dispatch.
 * - maxMessageBytes: send_message bodies above the limit are denied before dispatch.
 * - a start the gate did not admit (for example a provider started outside the tool) is recorded in
 *   violations, so the run cannot report success.
 * hooks: {onMemberStarted({id,parentId,provider}), onMemberEnded({id,status})}.
 */
export function team(ctx,root,{maxTeammates,maxMessageBytes},hooks={}){
 const inTeam=agent=>{try{return !!agent&&ctx.subagents.rootOf(agent)===root;}catch{return false;}};
 let admitted=0;const started=new Set(),ended=new Map(),violations=[],denials=[];
 const disposers=[];
 disposers.push(ctx.on('tools/pre-execute',(exec,next)=>{
  if(!inTeam(exec.agent))return next();
  if(exec.name===TEAM_TOOLS.spawn){
   if(admitted>=maxTeammates){denials.push({code:'TEAM_MEMBER_LIMIT',caller:exec.agent.id});return deny('TEAM_MEMBER_LIMIT','This team may create at most '+maxTeammates+' teammates, including failed ones.');}
   admitted++;
  }else if(exec.name===TEAM_TOOLS.message){
   const text=exec.arguments&&typeof exec.arguments==='object'?exec.arguments.message:undefined;
   const bytes=Buffer.byteLength(JSON.stringify([{type:'text',text:typeof text==='string'?text:''}]),'utf8');
   if(bytes>maxMessageBytes){denials.push({code:'TEAM_MESSAGE_TOO_LARGE',caller:exec.agent.id,bytes});return deny('TEAM_MESSAGE_TOO_LARGE','Team message exceeds '+maxMessageBytes+' bytes; save long content with the workspace file tools instead.');}
  }
  return next();
 }));
 const mine=info=>info.parentSessionId===root.id||started.has(info.parentSessionId);
 disposers.push(ctx.on('subagent/start',info=>{
  if(!mine(info))return;
  started.add(info.id);
  if(started.size>admitted)violations.push({code:'TEAM_MEMBER_NOT_ADMITTED',id:info.id});
  hooks.onMemberStarted?.({id:info.id,parentId:info.parentSessionId,provider:info.provider});
 }));
 disposers.push(ctx.on('subagent/end',info=>{
  if(!started.has(info.id))return;
  ended.set(info.id,info.stopReason);
  hooks.onMemberEnded?.({id:info.id,status:info.stopReason==='completed'?'completed':'failed',stopReason:info.stopReason});
 }));
 return {
  inTeam,
  isTeammate:agent=>agent!==root&&inTeam(agent),
  identity:()=>({teamId:root.id,role:'lead',name:ctx.subagents.namesOf(root).name}),
  /** Lead first, then every descendant in catalog pre-order; unreadable branches and failed runs report status failed. */
  async members(signal){
   const rows=await ctx.subagents.listDescendants(root.id,signal);
   return [{id:root.id,name:'lead',role:'lead',status:'running',diagnostics:[]},...rows.map(row=>row.kind==='diagnostic'
    ?{id:row.id,name:row.id,role:'teammate',status:'failed',diagnostics:[row.reason]}
    :{id:row.id,name:row.path??row.name??row.id,role:'teammate',description:row.label,provider:undefined,
      status:ended.has(row.id)&&ended.get(row.id)!=='completed'?'failed':row.activity,diagnostics:[]})];
  },
  tasks:()=>ctx.agentTeams.listTasks(root),
  waitForTree:()=>ctx.subagents.waitForTreeWork(root),
  limits:()=>({admitted,started:started.size,denials:[...denials],violations:[...violations]}),
  dispose(){for(const dispose of disposers.splice(0))dispose();}
 };
}
