const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('../node_modules/typescript');
const moduleValue={exports:{}};vm.runInNewContext('(function(module,exports){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/runPresentation.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})',{structuredClone})(moduleValue,moduleValue.exports);
const {runDisplayTitle,runDisplaySubtitle,runKindLabel}=moduleValue.exports;
test('collaboration runs use their actual summaries instead of a shared fallback title',()=>{
 assert.equal(runDisplayTitle({id:'a',packageId:'_platform',kind:'collaboration',result:{summary:'已完成需求任务：根目录保存 requirement.json'}}),'项目协作 · 需求任务');
 assert.equal(runDisplayTitle({id:'b',packageId:'_platform',kind:'collaboration',result:{summary:'已交付测试设计与静态复核两份正式产物'}}),'项目协作 · 测试设计与静态复核两份正式产物');
 assert.notEqual(runDisplayTitle({id:'a',packageId:'_platform',kind:'collaboration',result:{summary:'已完成需求任务：根目录保存 requirement.json'}},[]),runDisplayTitle({id:'b',packageId:'_platform',kind:'collaboration',result:{summary:'模型最终输出未符合产物协议；原始回复已保留。'}},[]));
});
test('non-collaboration runs use target metadata, package names or explicit mode',()=>{
 assert.equal(runDisplayTitle({kind:'agent',agentId:'review-agent'}),'数字员工 · review-agent');
 assert.equal(runDisplayTitle({kind:'action',actionId:'sync-customer'}),'业务动作 · sync-customer');
 assert.equal(runDisplayTitle({packageId:'customer-app'},[{id:'customer-app',name:'客户资料核对'}]),'客户资料核对');
 assert.equal(runDisplayTitle({mode:'deterministic'}),'规则任务');
});
test('subtitles retain useful summaries and fall back to the run identifier',()=>{
 const run={id:'1234567890abcdef',kind:'collaboration',result:{summary:'模型最终输出未符合产物协议；原始回复已保留。'}};
 assert.equal(runDisplaySubtitle(run),'模型最终输出未符合产物协议；原始回复已保留。');
 assert.equal(runKindLabel(run),'项目协作');
 assert.equal(runDisplaySubtitle({id:'1234567890abcdef',kind:'agent'}),'运行编号 · 1234567890ab');
});
