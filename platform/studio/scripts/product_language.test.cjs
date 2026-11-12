const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('../node_modules/typescript');
const mod={exports:{}};
vm.runInNewContext('(function(module,exports){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/productLanguage.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})')(mod,mod.exports);
const {customerText,readableBytes}=mod.exports;
test('customer names explain the work without recursively translating themselves',()=>{
 assert.equal(customerText('智能体与技能'),'数字员工与工作技能');assert.equal(customerText('Skill'),'工作技能');
 assert.equal(customerText('领域应用包'),'应用管理');assert.equal(customerText('安装与装配'),'应用安装');
 assert.equal(customerText('JSON Schema'),'字段说明');assert.equal(customerText('快照与推理'),'数据核验');
});
test('vocabulary changes do not corrupt camel-case identifiers or protocol words',()=>{
 assert.equal(customerText('HarnessSessions'),'HarnessSessions');assert.equal(customerText('max_tokens'),'max_tokens');
 assert.equal(customerText('AgentLoop'),'AgentLoop');assert.equal(customerText('tokenizer'),'tokenizer');
});
test('file size display avoids unexplained technical units',()=>{
 assert.equal(readableBytes(32),'32 字节');assert.equal(readableBytes(1024),'1.0 千字节');assert.equal(readableBytes(1024**2),'1.0 兆字节');assert.equal(readableBytes(undefined),'大小未记录');
});
