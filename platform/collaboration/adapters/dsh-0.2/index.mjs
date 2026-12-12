// Adapter for DeepSeek Harness 0.2.x npm packages, implementing uap-harness-protocol/v1.
// Upstream package names, module names and launch-environment exports live only here.
// When upstream renames or removes any of them, add adapters/dsh-<x.y>/ instead of editing callers.
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';

export const id='dsh-0.2';
export const protocol='uap-harness-protocol/v1';

const BASE=['llm','session','session-projection','agent','fs-local','tools','tool-executor-native','session-query','skill',
 'system-prompt','session-persistence-jsonl','session-checkpoint-policy','working-directory'];
/** Mount order per profile. Callers pass configuration; order and package names stay in the adapter. */
export const PROFILES={
 capability:[...BASE,'llm-pi-ai','agent-loop'],
 team:[...BASE,'subagent','subagent-spawn-in-process','subagent-fork-in-process','experimental-agent-team','experimental-tool-agent-team','llm-pi-ai','agent-loop']
};
/** Context services that must be active after mounting. */
export const SERVICES={capability:['agents','skills','tools'],team:['agents','skills','tools','agentTeams','subagents','sessionPersistence','llm']};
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
  'subagent':{maxDepth:1,maxActiveSubagents:1},
  'subagent-spawn-in-process':{providerName:'spawn'},
  'subagent-fork-in-process':{providerName:'fork'},
  'experimental-agent-team':{maxMembers:2,maxTasks:2,maxMessageBytes:4096},
  'experimental-tool-agent-team':{freshProvider:'spawn',forkProvider:'fork',interrupt:true},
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

// Team API shared with adapters/dsh-0.2.3: team-runtime.mjs calls only these, never upstream Team methods.
// 0.2.2 still provides membership, listMembers and the Team limits itself, so this form only forwards.

/** Model-facing tool names the Lead prompt may mention. */
export const TEAM_TOOLS={spawn:'spawn_teammate',message:'team_send_message',tasks:'team_task_create/team_task_update'};

/** Module configuration for the team profile. limits: {maxTeammates, maxActive, maxTasks, maxMessageBytes}. */
export function teamConfigs({maxTeammates,maxActive=maxTeammates,maxTasks,maxMessageBytes}){
 return {
  'subagent':{maxDepth:1,maxActiveSubagents:maxActive},
  'subagent-spawn-in-process':{providerName:'spawn'},
  'subagent-fork-in-process':{providerName:'fork'},
  'experimental-agent-team':{maxMembers:maxTeammates,maxTasks,maxMessageBytes},
  'experimental-tool-agent-team':{freshProvider:'spawn',forkProvider:'fork',interrupt:true}
 };
}

/** Label recorded in run evidence. */
export const teamRuntimeLabel=lock=>'@deepseek-ai/dsh-experimental-agent-team@'+lock.harness.packages['@deepseek-ai/dsh-experimental-agent-team-profile'];

/** Team guarantees for one Lead, using the 0.2.2 membership API. Same shape as dsh-0.2.3 team(). */
export function team(ctx,root,_limits,hooks={}){
 const membership=agent=>{try{return ctx.agentTeams.membership(agent);}catch{return undefined;}};
 const disposers=[
  ctx.on('subagent/start',info=>hooks.onMemberStarted?.({id:info.id,parentId:info.parentId,provider:info.provider})),
  ctx.on('subagent/end',info=>hooks.onMemberEnded?.({id:info.id,status:info.status}))
 ];
 return {
  inTeam:agent=>membership(agent)?.id===root.id,
  isTeammate:agent=>{const m=membership(agent);return m?.role==='teammate'&&m.id===root.id;},
  identity:()=>{const m=ctx.agentTeams.membership(root);return {teamId:m.id,role:m.role,name:m.name};},
  async members(){return ctx.agentTeams.listMembers(root);},
  tasks:()=>ctx.agentTeams.listTasks(root),
  waitForTree:()=>ctx.subagents.waitForChildren(root),
  limits:()=>({enforcedBy:'upstream',denials:[],violations:[]}),
  dispose(){for(const dispose of disposers.splice(0))dispose?.();}
 };
}
