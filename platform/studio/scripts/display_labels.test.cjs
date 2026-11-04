const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
const cache={};
function load(name){
 if(cache[name])return cache[name];
 const module={exports:{}};cache[name]=module.exports;
 const source=fs.readFileSync(path.resolve(__dirname,'../src/'+name+'.ts'),'utf8');
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 vm.runInNewContext('(function(module,exports,require){'+code+'\n})')(module,module.exports,id=>load(id.replace('./','')));
 return module.exports;
}
const display=load('display');
test('translated structured values preserve identifiers, originals and protocol values',()=>{
 const result={approvalDigest:'a'.repeat(64),changeRequestId:'request-unchanged',expectedSourceVersion:3,changes:{contact:{phone:'010-12345678'}},currency:'CNY',status:'RECONCILIATION_REQUIRED'};
 const original=JSON.stringify(result),shown=display.valueLabel(result);
 assert.match(shown,/审批依据摘要/);assert.match(shown,/预期源记录版本：3/);assert.match(shown,/人民币/);assert.match(shown,/待对账/);
 assert.match(shown,/request-unchanged/);assert.match(shown,/010-12345678/);assert.equal(JSON.stringify(result),original);
 assert.equal(display.valueLabel('LIVE','customerId'),'LIVE');assert.equal(display.valueLabel('ACTIVE','customerName'),'ACTIVE');
 assert.equal(display.valueLabel('urn:example:Customer','classIri'),'urn:example:Customer');
 for(const key of ['modelConfigured','temporalConfigured','jinjaReports','documentExtraction','mcpClient','actionExecution','pdf','shacl','rdf','reasoner','querySemantics']){
  assert.match(display.fieldLabel(key),/[\u3400-\u9fff]/u);
 }
 assert.match(display.valueLabel('browser availability checked on use','pdf'),/使用时检查浏览器/);
 assert.equal(display.valueLabel('Apache Jena 5.2.0','rdf'),'Apache Jena 5.2.0');
});
test('domain Chinese labels win and field name spelling variants share a display label',()=>{
 assert.equal(display.fieldLabel('expectedSourceVersion','银行源记录当前版本'),'银行源记录当前版本');
 assert.equal(display.fieldLabel('expected_source_version'),'预期源记录版本');assert.equal(display.fieldLabel('unused','Approval Digest'),'审批依据摘要');
 assert.equal(display.fieldLabel('thirdPartyUnknownField','供应商自定义名称'),'供应商自定义名称');
 assert.equal(display.fieldLabel('unrecognizedField'),'unrecognizedField');
});
test('errors retain machine context while explaining common validation and policy failures in Chinese',()=>{
 const issue={code:'EVIDENCE_SOURCE_CHANGED',status:409,message:'Evidence source changed'};
 assert.match(display.errorMessage(issue),/材料来源已变化/);assert.equal(issue.message,'Evidence source changed');
 assert.equal(display.errorMessage("must have required property 'draftObjectId'"),'请填写合同草稿对象编号');
 assert.equal(display.errorMessage('must NOT have additional properties'),'包含未声明的字段');
 assert.match(display.errorMessage({code:'SERVICE_UNAVAILABLE',status:503,message:'Database unavailable'}),/服务暂时不可用/);
});
test('all shipped banking action and workflow schema labels use Chinese',()=>{
 const root=path.resolve(__dirname,'../../banking/packages');const misses=[];
 function schema(value,file){for(const [key,field] of Object.entries(value?.properties||{})){
  if(!/[\u3400-\u9fff]/u.test(display.fieldLabel(key,field.title)))misses.push(file+':'+key);
  schema(field,file);if(field.items)schema(field.items,file);
 }}
 for(const file of fs.readdirSync(root).filter(name=>name.endsWith('.json'))){const pkg=JSON.parse(fs.readFileSync(path.join(root,file),'utf8'));
  schema(pkg.businessApp?.inputSchema,file);for(const asset of [...(pkg.actions||[]),...(pkg.workflows||[])])schema(asset.inputSchema,file);
 }
 assert.deepEqual(misses,[]);
});
