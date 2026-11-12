// Task-local Harness worker. No vendor credential, shell tool, or standalone scheduler.
import fs from 'node:fs/promises';
import path from 'node:path';
import {randomUUID,createHash} from 'node:crypto';
import {mountControlledSkills,mountControlledTools} from './controlled-capabilities.mjs';
import {lock,harnessAdapter} from './orchestration.mjs';

const jobPath=process.argv[2],job=JSON.parse(await fs.readFile(jobPath,'utf8'));
const hash=value=>createHash('sha256').update(JSON.stringify(value)).digest('hex');
const controller=new AbortController();
for(const signal of ['SIGTERM','SIGINT'])process.on(signal,()=>controller.abort());
async function rpc(route,body){
 const response=await fetch(job.bridge+route,{method:'POST',headers:{'Content-Type':'application/json','Authorization':'Bearer '+process.env.UAP_HARNESS_RUN_TOKEN},body:JSON.stringify(body),signal:controller.signal});
 const value=await response.json();if(!response.ok)throw new Error(value.message||'Platform callback refused');return value;
}
let harness,ctx,events=Promise.resolve(),eventFailure,lastEnd;const pending=[];
const emit=(type,data)=>{events=events.then(()=>rpc('/event',{type,data})).catch(e=>{eventFailure??=e;});};
let handle,skills,disposeTools,result;
try{
 // The adapter refuses to start when installed packages differ from orchestration.lock.json.
 harness=await (await harnessAdapter()).open({root:process.env.UAP_DSH_ROOT,lock,profile:'capability',launchValues:{UAP_HARNESS_RUN_TOKEN:process.env.UAP_HARNESS_RUN_TOKEN}});
 ctx=harness.ctx;const version=harness.installed['@deepseek-ai/dsh-sdk-minimal'];
 ctx.on('session/event',(session,event)=>{
  if(session.id===job.sessionId&&event.type==='turn/end')lastEnd=event.data?.reason;
  if(/^(tool\/|assistant\/message|turn\/)/.test(event.type))emit('harness.'+event.type,{sessionId:session.id,seq:event.seq,eventDigest:hash(event),
   ...(event.type==='turn/end'?{reason:event.data?.reason}:{} )});
 });
 const guides=job.assets.filter(a=>a.kind==='skill').map(a=>'Skill '+a.id+'@'+a.version+' ['+a.digest+']:\n'+a.config.instructions).join('\n\n');
 await harness.mountProfile({
  'system-prompt':{includeHarnessIdentity:false,includeRuntimeContext:false,personaPrefix:job.systemPrompt+'\n\n平台固定版本 Skill（已通过原生 Registry 核对）：\n'+guides},
  'session-persistence-jsonl':{root:path.join(path.dirname(jobPath),'sessions'),compression:'none'},
  'working-directory':{defaultDirectory:path.dirname(jobPath)},
  'llm-pi-ai':{providers:{uap:{api:'openai-completions',baseURL:job.bridge+'/v1',apiKeyEnv:'UAP_HARNESS_RUN_TOKEN',
  defaultContextWindow:100000,defaultMaxTokens:job.maxOutputTokens,models:[{id:'uap-managed',name:'平台冻结模型',input:['text'],contextWindow:100000,maxTokens:job.maxOutputTokens,reasoning:false}],
  compat:{supportsDeveloperRole:false,supportsStore:false,maxTokensField:'max_tokens'},retryPolicy:{mode:'normal',maxRetries:0}}}},
  'agent-loop':{agents:[],maxParallelToolCalls:1}
 });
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
}catch(error){result={status:'FAILED',sessionId:job.sessionId,runtime:'deepseek-harness',error:{code:error?.code==='HARNESS_ADAPTER_INCOMPATIBLE'?error.code:'HARNESS_TASK_FAILED',...(error?.problems?{problems:error.problems}:{}),message:String(error.message||error).slice(0,1000),stack:String(error.stack||'').slice(0,2500)}};}
finally{
 try{disposeTools?.();skills?.dispose();if(handle)await handle.dispose();await harness?.dispose();}catch{}
}
await fs.writeFile(path.join(path.dirname(jobPath),'runner-result.json'),JSON.stringify(result),{mode:0o600});
console.log(JSON.stringify({status:result.status,sessionId:job.sessionId,runtime:result.runtime}));
if(result.status!=='COMPLETED')process.exitCode=1;
