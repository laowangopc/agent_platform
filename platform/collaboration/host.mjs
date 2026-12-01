/** PlatformSource + upstream Super-agent (through the pinned coordination adapter) + controlled DSH Executor. */
import {createHmac} from 'node:crypto';
import {childTraceparent} from './trace-context.mjs';
import fs from 'node:fs';
import path from 'node:path';
import {runTeam} from './team-runtime.mjs';
import {coordinationAdapter} from './orchestration.mjs';
// Docker secret files (/run/secrets/<NAME>) are the credential source in the Compose delivery; an existing variable wins.
for(const name of ['UAP_SERVICE_TOKEN','UAP_DSH_GATEWAY_SECRET']){const file='/run/secrets/'+name;if(!process.env[name]&&fs.existsSync(file))process.env[name]=fs.readFileSync(file,'utf8').replace(/\r?\n$/,'');}
const data=process.env.UAP_COLLABORATION_DATA;fs.mkdirSync(data,{recursive:true,mode:0o700});
const tasks=new Map(),active=new Map(),queued=[];
// W3C trace context (ADR 0007): calls made for a task continue the trace of the request that created it. Core
// supplies the task's traceparent; each call gets a new span id so Core's spans sit under the original request.
const api=async(route,body,trace)=>{
 const traceparent=childTraceparent(trace);
 const response=await fetch(process.env.UAP_CORE_BASE_URL+'/api/internal/collaboration/'+route,{method:body?'POST':'GET',headers:{'Content-Type':'application/json','X-UAP-Service-Token':process.env.UAP_SERVICE_TOKEN,...(traceparent?{traceparent}:{})},...(body?{body:JSON.stringify(body)}:{}),signal:AbortSignal.timeout(15000)});
 if(!response.ok)throw Object.assign(new Error('Core HTTP '+response.status),{status:response.status});return response.json();
};
const outbox={send(){},status(){return 'sent';},withdraw(){}}; // Internal UI only; no GitHub/IM sends.
const policy={version:'uap-explicit-v1',paused:false,evalTimeoutMs:10000,gate(trigger){return {admissible:true,strength:'explicit',basis:{via:'addressed',addressed:'direct',source:'uap',scope:{taskId:trigger.meta.taskId}}};},revalidate(){return true;},admitsInferred(){return false;}};
const executor={start(ticket,assignment){if(!active.has(assignment.id)&&!queued.some(q=>q.assignment.id===assignment.id))queued.push({ticket,assignment});},deliver(ticket,assignment){coordinator.inputsDelivered(ticket.id,assignment.id,ticket.undelivered);coordinator.inputsRead(ticket.id,ticket.undelivered);},stop(ticket,assignment){active.get(assignment.id)?.abort();}};
const coordinator=await (await coordinationAdapter()).createCoordinator({root:process.env.UAP_SUPERAGENT_ROOT,database:path.join(data,'superagent.sqlite'),
 onStoreError:error=>console.error('SUPERAGENT_STORE_ERROR',error.name),scope:{scope(){return {listened:true,observed:false};}},policy,
 assessor:{request(){throw new Error('Typed UAP tasks use explicit deterministic admission');}},executor,outbox});
function grant(task){const value={taskId:task.id,runId:task.runId,activationId:task.activationId,tenantId:task.tenantId,expires:Math.floor(Date.now()/1000)+1800};const payload=Buffer.from(JSON.stringify(value)).toString('base64url');return payload+'.'+createHmac('sha256',process.env.UAP_DSH_GATEWAY_SECRET).update(payload).digest('hex');}
async function execute({ticket,assignment}){
 const prior=tasks.get(ticket.origin.triggerId);if(!prior)throw new Error('Missing platform event binding');
 const recover=prior.status==='RUNNING';
 let task=prior;const controller=new AbortController();active.set(assignment.id,controller);
 let monitor,deadline;
 try{
  if(!recover){task={...prior,...await api('tasks/'+prior.id+'/activate',{eventId:prior.eventId,ticketId:ticket.id,assignmentId:assignment.id,activationId:prior.eventId,rootSessionId:'team-'+prior.eventId},prior.traceContext)};}
  const context={runId:task.runId,activationId:task.activationId};
  coordinator.assignmentStarted(ticket.id,assignment.id);
  let lastVerified=Date.now();
  monitor=setInterval(()=>{void api('tasks/'+task.id+'/inspect',context,prior.traceContext).then(()=>{lastVerified=Date.now();}).catch(error=>{if([401,403,404,409].includes(error.status)||Date.now()-lastVerified>60000)controller.abort();});},5000);
  deadline=setTimeout(()=>controller.abort(),15*60*1000);
  const result=await runTeam(task,{grant:grant(task),recover,signal:controller.signal,onEvent:event=>api('tasks/'+task.id+'/events',{...context,...event},prior.traceContext)});
  await api('tasks/'+task.id+'/finish',{...context,...result},prior.traceContext);
  const question=result.result.questions?.join('\n');
  coordinator.report(ticket.id,{state:result.status==='SUCCEEDED'?'ready':result.status==='PARTIAL'?'blocked':'failed',summary:result.result.summary,...(result.status!=='SUCCEEDED'&&question?{question}:{})});
 }catch(error){
  console.error('COLLABORATION_EXECUTION_FAILED',prior.id,error.name,error.message?.slice(0,240));
  if(!closing){
   if(task.runId)try{await api('tasks/'+task.id+'/finish',{runId:task.runId,activationId:task.activationId,status:'FAILED',result:{summary:'协作执行未完成，请检查运行证据后重试。',errorType:error.name,message:error.message?.slice(0,500)},files:[]});}catch{}
   coordinator.report(ticket.id,{state:'failed',summary:'Platform execution failed; inspect the associated Run.'});
  }
 }finally{clearInterval(monitor);clearTimeout(deadline);active.delete(assignment.id);}
}
let closing=false;
for(const signal of ['SIGINT','SIGTERM'])process.on(signal,()=>{closing=true;for(const controller of active.values())controller.abort();});
console.log('UAP_SUPERAGENT_HOST_READY');
while(!closing){
 try{
  const ready=await api('ready');
  for(const task of ready){
   tasks.set(task.eventId,task);
   if(task.status==='READY'){
    if(active.size+queued.length>=2)continue;
    const trigger={id:task.eventId,source:'uap',threads:[{source:'uap',id:task.id+'-'+task.attempt}],actor:{source:'uap',id:task.ownerSubject},human:true,addressed:'direct',at:task.createdAt,text:task.input.prompt,meta:{taskId:task.id,projectId:task.projectId,inputDigest:task.inputDigest}};
    coordinator.receive(trigger);coordinator.accept(trigger.id,{title:task.title,scope:task.id,reason:'Platform-authorized explicit task with satisfied dependencies'});
   }else if(task.status==='RUNNING'&&!active.has(task.assignmentId)){
    const ticket=coordinator.ticket(task.ticketId);const assignment=ticket?.assignments.find(a=>a.id===task.assignmentId);
    if(ticket&&assignment)executor.start(ticket,assignment);
   }
  }
  while(active.size<2&&queued.length){const job=queued.shift();void execute(job).catch(error=>console.error('EXECUTOR_ERROR',error.name));}
 }catch(error){console.error('PLATFORM_SOURCE_UNAVAILABLE',error.name,error.message?.slice(0,120));}
 await new Promise(resolve=>setTimeout(resolve,3000));
}
while(active.size)await new Promise(resolve=>setTimeout(resolve,100));
coordinator.close();
