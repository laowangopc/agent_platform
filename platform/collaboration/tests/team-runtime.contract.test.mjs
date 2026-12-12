// Team runtime contract test against the pinned Harness. No model vendor, no network beyond 127.0.0.1.
// A local TEST_ONLY OpenAI-compatible server scripts each agent by role, so runTeam exercises the real
// upstream subagent tree, task board, tool pipeline and persistence through the pinned adapter.
//   UAP_DSH_ROOT  installed dsh-runtime (npm ci of ../dsh-runtime); skipped without it
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import http from 'node:http';
import {randomUUID} from 'node:crypto';

const dshRoot=process.env.UAP_DSH_ROOT;

/** Text of every message in an OpenAI chat request, for role detection. */
const textOf=message=>typeof message.content==='string'?message.content:(message.content||[]).map(part=>part.text||'').join('');
const called=messages=>messages.flatMap(m=>(m.tool_calls||[]).map(c=>c.function.name));
const lastToolText=messages=>textOf([...messages].reverse().find(m=>m.role==='tool')||{content:''});
const call=(name,args)=>({id:'call-'+randomUUID(),type:'function',function:{name,arguments:JSON.stringify(args)}});

/** One scripted step per request; the decision depends only on the agent's own history. */
let failExtra=false;
function script(messages){
 const all=messages.map(textOf).join('\n'),done=called(messages);
 if(all.includes('ROLE:reviewer')){
  if(!done.includes('platform_read_file'))return [call('platform_read_file',{name:'index.html'}),call('team_task_list',{})];
  const task=/"id":"(task-\d+)"[^}]*?"revision":(\d+)/.exec(lastToolText(messages));
  if(!done.includes('team_task_update')){
   assert.ok(task,'reviewer sees the shared task');
   return [call('team_task_update',{task_id:task[1],expected_revision:Number(task[2]),action:'claim'})];
  }
  if(done.filter(n=>n==='team_task_update').length===1)return [call('team_task_update',{task_id:task[1],expected_revision:Number(task[2]),action:'complete'})];
  if(!done.includes('platform_review_result'))return [call('platform_review_result',{verdict:'PASS',summary:'TEST_ONLY review of the saved file'})];
  return 'REVIEW_SUBMITTED';
 }
 if(failExtra&&all.includes('ROLE:extra'))throw new Error('TEST_ONLY model failure for one teammate');
 if(all.includes('ROLE:analyst')||all.includes('ROLE:extra')){
  // A teammate may not write workspace files; the attempt must be refused.
  if(all.includes('ROLE:analyst')&&!done.includes('platform_write_file'))return [call('platform_write_file',{name:'index.html',content:'teammate write'})];
  return 'ANALYSIS_DONE';
 }
 if(all.includes('项目任务类型')){
  if(!done.includes('platform_write_file'))return [
   call('platform_write_file',{name:'index.html',content:'<!doctype html><title>TEST_ONLY</title>'}),
   call('team_task_create',{subject:'TEST_ONLY review',description:'Review index.html'}),
   call('platform_review_result',{verdict:'PASS',summary:'Lead must not review its own work'})];
  if(!done.includes('subagent'))return [
   call('subagent',{description:'analysis',name:'analyst',prompt:'ROLE:analyst give one suggestion'}),
   call('subagent',{description:'review',name:'reviewer',prompt:'ROLE:reviewer read index.html, claim and complete the task, then submit a review'}),
   call('subagent',{description:'extra',name:'extra',prompt:'ROLE:extra reply'}),
   call('subagent',{description:'over the limit',name:'overflow',prompt:'ROLE:extra reply'})];
  if(!done.includes('send_message'))return [call('send_message',{agent:'analyst',message:'x'.repeat(70000)})];
  if(!all.includes('REVIEW_SUBMITTED'))return 'waiting for teammates';
  if(!done.includes('platform_finish'))return [call('platform_finish',{status:'SUCCEEDED',summary:'TEST_ONLY team run',smokeSteps:['open index.html']})];
  return '{"status":"SUCCEEDED","summary":"TEST_ONLY","files":[],"questions":[],"smokeSteps":["open index.html"]}';
 }
 throw new Error('unscripted request');
}

async function fakeGateway(requests){
 const server=http.createServer((req,res)=>{
  let body='';req.on('data',d=>body+=d);req.on('end',()=>{
   try{
    if(req.url==='/capabilities'){res.writeHead(200,{'content-type':'application/json'});return res.end(JSON.stringify({assets:[],sha256:'0'.repeat(64)}));}
    if(req.url!=='/llm/v1/chat/completions'){res.writeHead(404);return res.end();}
    const value=JSON.parse(body);requests.push(value);
    const step=script(value.messages);
    const message=typeof step==='string'?{role:'assistant',content:step}:{role:'assistant',content:null,tool_calls:step.map((c,index)=>({index,...c}))};
    const finish=typeof step==='string'?'stop':'tool_calls';
    const envelope={id:'test-'+requests.length,created:Math.floor(Date.now()/1000),model:'uap-managed'};
    if(!value.stream){res.writeHead(200,{'content-type':'application/json'});return res.end(JSON.stringify({...envelope,object:'chat.completion',choices:[{index:0,message,finish_reason:finish}],usage:{prompt_tokens:1,completion_tokens:1,total_tokens:2}}));}
    res.writeHead(200,{'content-type':'text/event-stream'});
    res.write('data: '+JSON.stringify({...envelope,object:'chat.completion.chunk',choices:[{index:0,delta:message,finish_reason:null}]})+'\n\n');
    res.write('data: '+JSON.stringify({...envelope,object:'chat.completion.chunk',choices:[{index:0,delta:{},finish_reason:finish}],usage:{prompt_tokens:1,completion_tokens:1,total_tokens:2}})+'\n\n');
    res.end('data: [DONE]\n\n');
   }catch(error){res.writeHead(500,{'content-type':'application/json'});res.end(JSON.stringify({error:{message:String(error.message)}}));}
  });
 });
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
 return server;
}

async function teamRun(){
 const requests=[],events=[];const server=await fakeGateway(requests);
 const data=fs.mkdtempSync(path.join(os.tmpdir(),'uap-team-contract-'));
 Object.assign(process.env,{UAP_COLLABORATION_DATA:data,UAP_DSH_GATEWAY_URL:'http://127.0.0.1:'+server.address().port+'/llm/v1'});
 try{
  const {runTeam}=await import('../team-runtime.mjs');
  const task={assignmentId:'contract-'+randomUUID(),rootSessionId:randomUUID(),type:'web',input:{prompt:'TEST_ONLY static page'},dependencyResults:[]};
  return {task,requests,events,...await runTeam(task,{grant:'TEST_ONLY-grant',onEvent:async event=>{events.push(event);}})};
 }finally{server.close();fs.rmSync(data,{recursive:true,force:true});}
}

test('team runtime keeps the platform Team guarantees on the pinned Harness',{skip:!dshRoot&&'UAP_DSH_ROOT not set',timeout:120000},async()=>{
 failExtra=false;
 const {task,requests,events,status,result,files}=await teamRun();
 {
  const toolText=requests.flatMap(r=>r.messages).filter(m=>m.role==='tool').map(textOf).join('\n');
  // Exact Lead writes; teammates read only; the Lead cannot review itself.
  assert.match(toolText,/Only the Team Lead may write project artifacts/);
  assert.match(toolText,/Independent teammate required/);
  // Limits removed upstream are enforced before dispatch.
  assert.deepEqual(result.teamLimits.denials.map(d=>d.code).sort(),['TEAM_MEMBER_LIMIT','TEAM_MESSAGE_TOO_LARGE']);
  assert.deepEqual(result.teamLimits.violations,[]);
  assert.equal(result.teamLimits.admitted,3);
  // Roster comes from the subagent tree: the Lead plus exactly the three admitted teammates.
  assert.equal(result.roster[0].role,'lead');
  assert.deepEqual(result.roster.slice(1).map(m=>m.name).sort(),['analyst','extra','reviewer']);
  // The review receipt names the reviewer's own session and the saved file digest.
  const reviewer=result.roster.find(m=>m.name==='reviewer');
  assert.equal(result.reviewReceipt.verdict,'PASS');assert.equal(result.reviewReceipt.reviewerSessionId,reviewer.id);
  assert.deepEqual(result.reviewReceipt.files.map(f=>f.name),['index.html']);
  assert.deepEqual(result.board.map(t=>t.status),['completed']);
  assert.equal(status,'SUCCEEDED',JSON.stringify({status,validation:result.artifactValidation,turnErrors:result.turnErrors,roster:result.roster}));
  assert.deepEqual(files.map(f=>f.name),['index.html']);
  assert.equal(files[0].content,'<!doctype html><title>TEST_ONLY</title>');
  const initialized=events.find(e=>e.type==='team.initialized');
  assert.equal(initialized.data.membership.teamId,task.rootSessionId);assert.equal(initialized.data.membership.role,'lead');
  assert.equal(events.filter(e=>e.type==='team.member.started').length,3);
 }
});

test('a failed teammate leaves the team run PARTIAL and is reported as failed',{skip:!dshRoot&&'UAP_DSH_ROOT not set',timeout:120000},async()=>{
 failExtra=true;
 try{
  const {status,result,events}=await teamRun();
  assert.equal(status,'PARTIAL');
  assert.equal(result.roster.find(m=>m.name==='extra').status,'failed');
  assert.ok(events.some(e=>e.type==='team.member.ended'&&e.data.status==='failed'));
 }finally{failExtra=false;}
});

test('team membership follows the exact subagent tree root',{skip:!dshRoot&&'UAP_DSH_ROOT not set',timeout:60000},async()=>{
 const {lock,harnessAdapter}=await import('../orchestration.mjs');
 const adapter=await harnessAdapter();
 const directory=fs.mkdtempSync(path.join(os.tmpdir(),'uap-team-membership-'));
 const runtime=await adapter.open({root:dshRoot,lock,profile:'team',launchValues:{UAP_ADAPTER_PROBE_KEY:'probe'}});
 const handles=[];let team;
 try{
  await runtime.mountProfile(adapter.probeConfigs(directory));
  const agentOptions={provider:'uap',model:'uap-managed'};
  for(let i=0;i<2;i++)handles.push(await runtime.ctx.agents.create({sessionId:randomUUID(),meta:{cwd:directory},agentOptions}));
  const [lead,other]=handles.map(h=>h.agent);
  team=adapter.team(runtime.ctx,lead,{maxTeammates:1,maxTasks:1,maxMessageBytes:1024});
  assert.equal(team.inTeam(lead),true);assert.equal(team.isTeammate(lead),false);
  assert.equal(team.inTeam(other),false,'another root leads its own tree');assert.equal(team.isTeammate(other),false);
  assert.equal(team.inTeam(undefined),false);
  assert.equal(team.identity().teamId,lead.id);
  assert.deepEqual((await team.members()).map(m=>m.role),['lead']);
 }finally{team?.dispose();for(const h of handles)await h.dispose();await runtime.dispose();fs.rmSync(directory,{recursive:true,force:true});}
});
