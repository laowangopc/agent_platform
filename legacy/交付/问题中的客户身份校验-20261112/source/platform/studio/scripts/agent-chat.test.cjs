const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const ts=require('typescript');
const vm=require('node:vm');
const source=fs.readFileSync(new URL('../src/agentChatModel.ts','file://'+__filename.replaceAll('\\','/')),'utf8');
const compiled=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const moduleValue={exports:{}};vm.runInNewContext(compiled,{exports:moduleValue.exports,module:moduleValue,require});const model=moduleValue.exports;
test('business state remains distinct from transport completion',()=>{
 assert.equal(model.chatOutcome({status:'COMPLETED',decision:{state:'NEED_DATA'}}).label,'部分完成');
 assert.equal(model.chatOutcome({status:'PARTIAL',decision:{state:'NEED_INPUT'}}).label,'等待补充');
 assert.equal(model.chatOutcome({status:'FAILED'}).label,'处理失败');
 assert.equal(model.chatOutcome({status:'RUNNING'}).label,'正在处理');
});
test('incremental event updates retain one copy of each original sequence',()=>{
 const result=model.appendChatEvents([{seq:1,type:'started'}],[{seq:1,type:'started'},{seq:2,type:'tool-started'}]);
 assert.equal(result.length,2);assert.equal(result[0].seq,1);assert.equal(result[1].seq,2);
});
test('rule counts retain explicit false and unknown instead of claiming all passed',()=>{
 assert.equal(model.ruleCountLabel({TRUE:22,FALSE:23,UNKNOWN:5}),'22 项通过 · 23 项不通过 · 5 项未知');
 assert.equal(model.ruleCountLabel({TRUE:0,FALSE:50}),'0 项通过 · 50 项不通过');
});
