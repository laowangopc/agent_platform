const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('../node_modules/typescript');
const m={exports:{}};vm.runInNewContext('(function(module,exports){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/policyFormModel.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})',{structuredClone})(m,m.exports);
const {policyRoles,roleMode,objectPolicyIssue,actionPolicyIssue,patchPolicy,putFieldRule,patchConstraint,appendPrecondition}=m.exports;
const fields=[{name:'name',type:'string'},{name:'amount',type:'number'},{name:'status',type:'string',required:true},{name:'ref',type:'string',required:true,refType:'Other'}];
test('supported role choices match the actual Core object-policy contract',()=>{
 const source=fs.readFileSync(path.resolve(__dirname,'../../core/src/main/java/io/uap/core/ObjectPolicies.java'),'utf8');
 const expected=source.match(/ROLES=Set\.of\(([^)]+)\)/)[1].match(/"[^"]+"/g).map(v=>JSON.parse(v));assert.deepEqual(Array.from(policyRoles),expected);
});
test('omitted role restrictions, explicit deny and a selected list remain distinct',()=>{
 assert.equal(roleMode(undefined),'inherit');assert.equal(roleMode([]),'deny');assert.equal(roleMode(['REVIEWER']),'restricted');
 const raw={custom:{keep:false},readRoles:[]};const result=patchPolicy(raw,'createRoles',['OPERATOR']);assert.equal(raw.createRoles,undefined);assert.equal(result.readRoles.length,0);assert.equal(result.custom.keep,false);
 assert.equal(Object.hasOwn(patchPolicy(result,'readRoles',undefined),'readRoles'),false);
});
test('arbitrary text keys and invalid role shapes are exposed, not reinterpreted as business fields',()=>{
 const raw={'111':'',readRoles:[]},before=JSON.stringify(raw);assert.ok(objectPolicyIssue(raw,fields));assert.equal(JSON.stringify(raw),before);
 for(const value of [null,[],{readRoles:'ADMIN'},{readRoles:[false]},{readRoles:['READER']}])assert.ok(objectPolicyIssue(value,fields));
 assert.equal(objectPolicyIssue({},fields),undefined);assert.equal(objectPolicyIssue({readRoles:[],updateRoles:['OPERATOR']},fields),undefined);
});
test('field rule editing changes only the selected constraint and retains false, zero and unknowns',()=>{
 const raw={readRoles:[],fieldRules:{amount:{min:0,max:100}},custom:false},before=JSON.stringify(raw);
 const next=putFieldRule(raw,'amount',patchConstraint(raw.fieldRules.amount,'max',0));assert.equal(next.fieldRules.amount.min,0);assert.equal(next.fieldRules.amount.max,0);assert.equal(next.custom,false);assert.equal(JSON.stringify(raw),before);
 const removed=putFieldRule(next,'amount',undefined);assert.equal(Object.hasOwn(removed.fieldRules,'amount'),false);assert.equal(removed.readRoles.length,0);
});
test('field constraints match the server types, bounds and actual field names',()=>{
 assert.equal(objectPolicyIssue({fieldRules:{amount:{min:0,max:0},name:{minLength:0,maxLength:10,enum:['A','']}}},fields),undefined);
 for(const rule of [{unknown:{min:0}},{name:{min:0}},{amount:{min:2,max:1}},{name:{minLength:-1}},{name:{maxLength:1.5}},{name:{enum:'A'}},{amount:{other:false}}])assert.ok(objectPolicyIssue({fieldRules:rule},fields));
});
test('state changes require an eligible field, initial state and unique permitted transitions',()=>{
 const policy={stateMachine:{field:'status',initial:'待处理',transitions:[{from:'待处理',to:'已完成',roles:[]}]}};assert.equal(objectPolicyIssue(policy,fields),undefined);
 for(const change of [{field:'name'},{field:'ref'},{initial:''},{transitions:[{from:'',to:'done'}]},{transitions:[{from:'a',to:'b'},{from:'a',to:'b'}]},{transitions:[{from:'a',to:'b',roles:['READER']}]}])assert.ok(objectPolicyIssue({stateMachine:{...policy.stateMachine,...change}},fields));
 assert.equal(objectPolicyIssue({stateMachine:{}},fields),undefined);
});
test('action conditions preserve expressions and follow Worker precondition limits',()=>{
 const raw={preconditions:[{id:'condition-1',expression:'inputs.amount > 0'}]},next=appendPrecondition(raw);assert.equal(raw.preconditions.length,1);assert.equal(next.preconditions[1].id,'condition-2');assert.equal(next.preconditions[0].expression,'inputs.amount > 0');assert.ok(actionPolicyIssue(next));
 assert.equal(actionPolicyIssue(raw),undefined);for(const value of [{arbitrary:''},{preconditions:[{id:'a',expression:'1'},{id:'a',expression:'2'}]},{preconditions:[{id:'a',expression:''}]},{preconditions:Array.from({length:33},(_,i)=>({id:'a'+i,expression:'true'}))}])assert.ok(actionPolicyIssue(value));
});
test('empty action policies preserve their valid null source while rejecting unrelated primitive roots',()=>{
 const model={exports:{}};vm.runInNewContext('(function(module,exports){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/jsonEditorModel.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})',{structuredClone})(model,model.exports);
 const {parseJsonDraft,sourceMatchesValue}=model.exports;assert.equal(parseJsonDraft('null',['object','null']),null);assert.equal(sourceMatchesValue('null',null),true);assert.deepEqual(Object.keys(parseJsonDraft('{}',['object','null'])),[]);for(const input of ['false','0','[]','"text"'])assert.throws(()=>parseJsonDraft(input,['object','null']));
});
