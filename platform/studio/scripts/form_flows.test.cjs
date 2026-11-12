const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('../node_modules/typescript');
const loaded={exports:{}};vm.runInNewContext('(function(module,exports){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/formFlows.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})')(loaded,loaded.exports);
const {formFlows,flowGroupFor,missingFormValue,cleanFieldName,requiredFieldIssue}=loaded.exports;
test('every complex form has stable groups and each required label has one visible home',()=>{
 assert.equal(Object.keys(formFlows).length,14);
 for(const [name,flow] of Object.entries(formFlows)){const keys=flow.groups.map(g=>g.key);assert.equal(new Set(keys).size,keys.length,name);assert.ok(keys.includes(flow.contentGroup));for(const field of flow.required)assert.equal(flow.groups.filter(g=>g.fields.includes(field)).length,1,name+':'+field);}
});
test('zero and false are meaningful and never treated as missing required values',()=>{
 for(const value of [false,0,{},['value'],'0','false'])assert.equal(missingFormValue(value),false);
 for(const value of [undefined,null,'','  ',[]])assert.equal(missingFormValue(value),true);
});
test('material source requires one authorized source without requiring both',()=>{
 const source=formFlows.material.groups.find(g=>g.key==='source');assert.deepEqual(Array.from(source.oneOf),['原始文档','材料对象编号']);assert.equal(formFlows.material.required.includes('原始文档'),false);assert.equal(formFlows.material.required.includes('材料对象编号'),false);assert.equal(formFlows.material.required.includes('材料对应的源业务对象编号'),false);
});
test('conditional source definitions and time modes stay in their appropriate step',()=>{
 assert.equal(flowGroupFor(formFlows.resource,'来源定义'),'content');assert.equal(flowGroupFor(formFlows.schedule,'每天执行时间'),'timing');assert.equal(flowGroupFor(formFlows.schedule,'间隔分钟数'),'timing');assert.equal(flowGroupFor(formFlows.schedule,'业务参数'),'task');assert.equal(flowGroupFor(formFlows.connection,'服务端凭据'),'access');
});
test('display cleanup changes no permission, model or backend defaults',()=>{
 assert.equal(cleanFieldName('从已发布应用导入（可选）'),'从已发布应用导入');for(const flow of Object.values(formFlows)){assert.equal(Object.hasOwn(flow,'defaults'),false);assert.equal(Object.hasOwn(flow,'roles'),false);assert.equal(Object.hasOwn(flow,'model'),false);}
});
test('required format checks apply only to stable platform identifiers and documented versions',()=>{
 assert.ok(requiredFieldIssue('连接编号','wrong/id'));assert.ok(requiredFieldIssue('版本','1'));assert.ok(requiredFieldIssue('版本','01.0.0'));assert.equal(requiredFieldIssue('版本','1.0.0'),undefined);assert.equal(requiredFieldIssue('源系统对象编号','customer/@external'),undefined);assert.equal(requiredFieldIssue('数值',0),undefined);assert.equal(requiredFieldIssue('是否确认',false),undefined);
});
test('grouping retains controlled values and stable component keys across new feedback',()=>{
 const React=require('../node_modules/react'),m={exports:{}},code=ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/formFlowLayout.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 vm.runInNewContext('(function(module,exports,require){'+code+'\n})')(m,m.exports,id=>id==='react'?React:loaded.exports);
 function Field(){}function Feedback(){}function Editor(){}const change=()=>{};
 const input=React.createElement(Field,{name:'连接编号',value:'fixture',onChange:change}),editor=React.createElement(Editor,{label:'连接配置',value:{zero:0,flag:false},onChange:change});
 const before=m.exports.partitionFlowChildren([false,React.createElement('div',{className:'two-columns'},input),editor],formFlows.connection,Field,Feedback),after=m.exports.partitionFlowChildren([React.createElement(Feedback,{message:'failure'}),React.createElement('div',{className:'two-columns'},input),editor],formFlows.connection,Field,Feedback);
 assert.equal(before.groups.basic[0].key,after.groups.basic[0].key);assert.equal(before.groups.config[0].key,after.groups.config[0].key);assert.equal(before.groups.config[0].props.onChange,change);assert.deepEqual(before.groups.config[0].props.value,{zero:0,flag:false});assert.equal(after.shared.length,1);
});
