// Contract tests for the pinned orchestration adapters. No model call, no network, no platform service.
//   UAP_DSH_ROOT          installed dsh-runtime (npm ci of ../dsh-runtime); Harness tests skip without it
//   UAP_SUPERAGENT_ROOT   checkout of the pinned Super-agent commit; coordination tests skip without it
// Coordination tests import upstream TypeScript, so run with: node --import <tsx>/dist/loader.mjs --test
import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {lock,harnessAdapter,coordinationAdapter} from '../orchestration.mjs';

const dshRoot=process.env.UAP_DSH_ROOT,saRoot=process.env.UAP_SUPERAGENT_ROOT;
const tsxLoaded=process.execArgv.some(a=>a.includes('tsx'))||process.env.NODE_OPTIONS?.includes('tsx');

test('lock pins exact versions and names existing adapters',()=>{
 for(const [name,version] of Object.entries(lock.harness.packages))assert.match(version,/^\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?$/,name);
 for(const name of [lock.harness.adapter,lock.superagent.adapter])assert.ok(fs.existsSync(new URL('../adapters/'+name+'/index.mjs',import.meta.url)),name);
 const manifest=JSON.parse(fs.readFileSync(new URL('../dsh-runtime/package.json',import.meta.url)));
 assert.deepEqual(manifest.dependencies,lock.harness.packages,'dsh-runtime/package.json must be generated from the lock');
});

for(const profile of ['capability','team']){
 test('harness adapter mounts the '+profile+' profile',{skip:!dshRoot&&'UAP_DSH_ROOT not set'},async()=>{
  const adapter=await harnessAdapter();
  const result=await adapter.probe({root:dshRoot,lock,profile});
  assert.deepEqual(result.problems,[]);assert.equal(result.ok,true);
  assert.equal(result.mounted,adapter.PROFILES[profile].length);
 });
}

test('harness adapter refuses a version that differs from the lock',{skip:!dshRoot&&'UAP_DSH_ROOT not set'},async()=>{
 const adapter=await harnessAdapter();
 const altered=structuredClone(lock);altered.harness.packages['@deepseek-ai/dsh-sdk-minimal']='0.0.0-not-installed';
 const result=await adapter.selfCheck({root:dshRoot,lock:altered,profile:'capability'});
 assert.equal(result.ok,false);assert.ok(result.problems.some(p=>p.code==='VERSION_MISMATCH'));
 await assert.rejects(adapter.open({root:dshRoot,lock:altered,profile:'capability'}),error=>error.code==='HARNESS_ADAPTER_INCOMPATIBLE');
});

const skipCoordination=(!saRoot&&'UAP_SUPERAGENT_ROOT not set')||(!tsxLoaded&&'run with the tsx loader');
test('coordination adapter keeps the ticket state sequence host.mjs relies on',{skip:skipCoordination},async()=>{
 const adapter=await coordinationAdapter();
 const check=await adapter.selfCheck({root:saRoot});assert.deepEqual(check.problems,[]);
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'uap-coord-'));const database=path.join(dir,'superagent.sqlite');
 const started=[];
 const executor={start(ticket,assignment){started.push({ticket:ticket.id,assignment:assignment.id});},deliver(){},stop(){}};
 const policy={version:'contract',paused:false,evalTimeoutMs:10000,gate(trigger){return {admissible:true,strength:'explicit',basis:{via:'addressed',addressed:'direct',source:'uap',scope:{taskId:trigger.meta.taskId}}};},revalidate(){return true;},admitsInferred(){return false;}};
 const options={root:saRoot,database,policy,executor,onStoreError(){},scope:{scope(){return {listened:true,observed:false};}},
  assessor:{request(){throw new Error('explicit admission only');}},outbox:{send(){},status(){return 'sent';},withdraw(){}}};
 const coordinator=await adapter.createCoordinator(options);
 try{
  const trigger={id:'contract-event-1',source:'uap',threads:[{source:'uap',id:'contract-task-1'}],actor:{source:'uap',id:'contract'},human:true,addressed:'direct',
   at:new Date().toISOString(),text:'TEST_ONLY contract task',meta:{taskId:'contract-task',projectId:'contract',inputDigest:'0'.repeat(64)}};
  assert.equal(coordinator.receive(trigger),'stored');
  const decision=coordinator.accept(trigger.id,{title:'contract',scope:'contract-task',reason:'TEST_ONLY'});
  assert.equal(decision.kind,'accept');
  assert.equal(started.length,1,'accepting a task must start exactly one assignment');
  const {ticket,assignment}=started[0];
  assert.ok(coordinator.ticket(ticket),'ticket readable by id');
  assert.ok(coordinator.ticket(ticket).assignments.some(a=>a.id===assignment));
  coordinator.assignmentStarted(ticket,assignment);
  const reported=coordinator.report(ticket,{state:'ready',summary:'TEST_ONLY done'});
  assert.ok(reported.ended,'ready report ends the ticket');
 }finally{coordinator.close();}
 const reread=await adapter.readCheck({root:saRoot,database});
 assert.equal(reread.readable,true,'state database written by this version is readable again');
 fs.rmSync(dir,{recursive:true,force:true});
});

test('coordination adapter can open a state database from the previous version',{skip:skipCoordination||(!process.env.UAP_PREVIOUS_STATE_DB&&'UAP_PREVIOUS_STATE_DB not set')},async()=>{
 const adapter=await coordinationAdapter();
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'uap-coord-prev-'));const copy=path.join(dir,'copy.sqlite');
 fs.copyFileSync(process.env.UAP_PREVIOUS_STATE_DB,copy); // never open the original
 const result=await adapter.readCheck({root:saRoot,database:copy});
 assert.deepEqual(result.problems,[]);assert.equal(result.readable,true);
 fs.rmSync(dir,{recursive:true,force:true});
});
