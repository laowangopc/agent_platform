// Task-local Harness worker. No vendor credential, shell tool, or standalone scheduler.
import fs from 'node:fs/promises';
import path from 'node:path';
import {createRequire} from 'node:module';
import {pathToFileURL} from 'node:url';
import {randomUUID,createHash} from 'node:crypto';
import {mountControlledSkills,mountControlledTools} from './controlled-capabilities.mjs';

const jobPath=process.argv[2],job=JSON.parse(await fs.readFile(jobPath,'utf8'));
const require=createRequire(path.join(process.env.UAP_DSH_ROOT,'package.json'));
const load=name=>import(pathToFileURL(require.resolve('@deepseek-ai/dsh-'+name)).href);
const hash=value=>createHash('sha256').update(JSON.stringify(value)).digest('hex');
const controller=new AbortController();
for(const signal of ['SIGTERM','SIGINT'])process.on(signal,()=>controller.abort());
async function rpc(route,body){
 const response=await fetch(job.bridge+route,{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+process.env.UAP_HARNESS_RUN_TOKEN},body:JSON.stringify(body),signal:controller.signal});
 const value=await response.json();if(!response.ok)throw new Error(value.message||'Platform callback refused');return value;
}
const {Context}=await import(pathToFileURL(require.resolve('@deepseek-ai/cordis')).href);
const ctx=new Context(),fibers=[];let events=Promise.resolve(),eventFailure,lastEnd;const pending=[];
const emit=(type,data)=>{events=events.then(()=>rpc('/event',{type,data})).catch(e=>{eventFailure??=e;});};
const mount=async(name,config={})=>{const mod=await load(name);fibers.push(ctx.plugin(mod.default??mod,config));};
let handle,skills,disposeTools,result;
try{
 const version=JSON.parse(await fs.readFile(path.resolve(require.resolve('@deepseek-ai/dsh-skill'),'../../package.json'),'utf8')).version;
 if(version!=='0.2.2-alpha.3')throw new Error('Installed Harness version differs from frozen adapter');
 const launch=await load('launch-environment');
 ctx.provide(launch.DSH_LAUNCH_ENVIRONMENT_KEY,launch.createLaunchEnvironmentSnapshot([{source:'process',values:{UAP_HARNESS_RUN_TOKEN:process.env.UAP_HARNESS_RUN_TOKEN}}]));
 ctx.on('session/event',(session,event)=>{
  if(session.id===job.sessionId&&event.type==='turn/end')lastEnd=event.data?.reason;
  if(/^(tool\/|assistant\/message|turn\/)/.test(event.type))emit('harness.'+event.type,{sessionId:session.id,seq:event.seq,eventDigest:hash(event),
   ...(event.type==='turn/end'?{reason:event.data?.reason}:{} )});
 });
 for(const name of ['llm','session','session-projection','agent','fs-local','tools','tool-executor-native','session-query','skill'])await mount(name);
 const guides=job.assets.filter(a=>a.kind==='skill').map(a=>'Skill '+a.id+'@'+a.version+' ['+a.digest+']:\n'+a.config.instructions).join('\n\n');
 await mount('system-prompt',{includeHarnessIdentity:false,includeRuntimeContext:false,personaPrefix:job.systemPrompt+'\n\n平台固定版本 Skill（已通过原生 Registry 核对）：\n'+guides});
 await mount('session-persistence-jsonl',{root:path.join(path.dirname(jobPath),'sessions'),compression:'none'});
 await mount('session-checkpoint-policy');
 await mount('working-directory',{defaultDirectory:path.dirname(jobPath)});
 await mount('llm-pi-ai',{providers:{uap:{api:'openai-completions',baseURL:job.bridge+'/v1',apiKeyEnv:'UAP_HARNESS_RUN_TOKEN',
  defaultContextWindow:100000,defaultMaxTokens:job.maxOutputTokens,models:[{id:'uap-managed',name:'平台冻结模型',input:['text'],contextWindow:100000,maxTokens:job.maxOutputTokens,reasoning:false}],
  compat:{supportsDeveloperRole:false,supportsStore:false,maxTokensField:'max_tokens'},retryPolicy:{mode:'normal',maxRetries:0}}}});
 await mount('agent-loop',{agents:[],maxParallelToolCalls:1});
 await Promise.all(fibers);
 skills=await mountControlledSkills(ctx,job.assets,{cwd:path.dirname(jobPath),emit});
 disposeTools=mountControlledTools(ctx,job.tools,(id,args,execution)=>rpc('/tool',{id,arguments:args,sessionId:execution.sessionId,callKey:randomUUID()}));
 handle=await ctx.agents.create({sessionId:job.sessionId,meta:{cwd:path.dirname(jobPath)},agentOptions:{provider:'uap',model:'uap-managed',maxTokens:job.maxOutputTokens}});
 const agent=handle.agent;
 agent.followup({role:'user',id:randomUUID(),source:{kind:'user'},content:[{type:'text',text:job.question}]});
 const abort=()=>{try{agent.interrupt();}catch{}};controller.signal.addEventListener('abort',abort);
 await agent.whenIdle();controller.signal.removeEventListener('abort',abort);
 await events;if(eventFailure)throw eventFailure;
 if(controller.signal.aborted)throw new Error('Harness task canceled');
 if(lastEnd?.kind==='error'||lastEnd?.kind==='max-tokens')throw new Error('Harness turn did not complete: '+JSON.stringify(lastEnd));
 const message=[...agent.session.deriveMessages()].reverse().find(m=>m.role==='assistant');
 const answer=(message?.content||[]).filter(c=>c.type==='text').map(c=>c.text).join('\n');
 if(!answer.trim())throw new Error('Harness returned no final answer');
 result={status:'COMPLETED',sessionId:job.sessionId,runtime:'deepseek-harness',runtimeVersion:version,answer,
  nativeSkills:skills.loaded,nativeToolNames:job.tools.map(t=>t.name),lastTurnReason:lastEnd};
}catch(error){result={status:'FAILED',sessionId:job.sessionId,runtime:'deepseek-harness',error:{code:'HARNESS_TASK_FAILED',message:String(error.message||error).slice(0,1000),stack:String(error.stack||'').slice(0,2500)}};}
finally{
 try{disposeTools?.();skills?.dispose();if(handle)await handle.dispose();for(const fiber of fibers.reverse())await fiber.dispose();}catch{}
}
await fs.writeFile(path.join(path.dirname(jobPath),'runner-result.json'),JSON.stringify(result),{mode:0o600});
console.log(JSON.stringify({status:result.status,sessionId:job.sessionId,runtime:result.runtime}));
if(result.status!=='COMPLETED')process.exitCode=1;
