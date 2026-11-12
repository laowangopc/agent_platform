const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('../node_modules/typescript');
function load(name){const m={exports:{}};vm.runInNewContext('(function(module,exports,require){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/'+name+'.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})',{structuredClone})(m,m.exports,id=>load(id.slice(2)).exports);return m;}
const loaded=load('formGuidance');
const {formGuides,guideIssue,partitionBusinessFields,businessExample}=loaded.exports;

test('every named profile has usable help and unique keys, and nested profiles resolve',()=>{
 for(const [id,profile] of Object.entries(formGuides)){
  assert.ok(profile.purpose,id);const keys=new Set();
  for(const f of profile.fields){assert.ok(f.label&&f.help,id+'.'+f.key);assert.equal(keys.has(f.key),false,id+'.'+f.key);keys.add(f.key);if(f.profile)assert.ok(formGuides[f.profile],f.profile);}
 }
});
test('opening guidance never inserts examples, permissions or optional defaults into a saved value',()=>{
 const value={maxSteps:6,custom:{count:0,flag:false,empty:null}},before=JSON.stringify(value);
 guideIssue(value,formGuides['agent-budget']);assert.equal(JSON.stringify(value),before);assert.equal(Object.hasOwn(value,'maxTokens'),false);
 assert.equal(formGuides['connection-http'].fields.some(f=>['password','token','headers','tenants','subjects'].includes(f.key)),false);
});
test('budget bounds match the actual Worker contract and reject bad numeric source values',()=>{
 const source=fs.readFileSync(path.resolve(__dirname,'../../worker/uap_worker/definitions.py'),'utf8');
 const budget=formGuides['agent-budget'];for(const [key,max] of [['maxSteps',12],['maxToolCalls',32],['maxTokens',100000],['timeoutSeconds',180]]){
  assert.ok(source.includes("'"+key+"': "+max));assert.equal(budget.fields.find(f=>f.key===key).maximum,max);
  for(const value of [max+1,0,-1,1.5,'8',null])assert.ok(guideIssue({[key]:value},budget),key+':'+value);
  assert.equal(guideIssue({[key]:max},budget),undefined);
 }
});
test('mandatory business fields stay visible even if an author marks them advanced',()=>{
 const properties=Object.fromEntries(Array.from({length:10},(_,i)=>['field'+i,{type:'string'}]));properties.field9['x-ui-level']='advanced';
 const result=partitionBusinessFields({properties,required:['field9']});assert.ok(result.basic.some(([key])=>key==='field9'));assert.equal(result.advanced.some(([key])=>key==='field9'),false);
 assert.equal(result.basic.length+result.advanced.length,10);
});
test('optional field grouping preserves stable order and explicit basic choices',()=>{
 const schema={properties:{a:{'x-ui-level':'advanced'},b:{},c:{'x-ui-level':'basic'},d:{}},required:[]};
 const result=partitionBusinessFields(schema);assert.equal(result.basic.map(([k])=>k).join(','),'b,c,d');assert.equal(result.advanced.map(([k])=>k).join(','),'a');
});
test('empty examples are display hints and explicit false and zero remain meaningful',()=>{
 assert.equal(businessExample({type:'boolean',examples:[false]}),'false');assert.equal(businessExample({type:'number',examples:[0]}),'0');
 assert.equal(businessExample({type:'string',examples:['']}),'');assert.equal(businessExample({type:'string'}),undefined);
});
test('valid union schema types and schema-valued additionalProperties are preserved',()=>{
 const value={type:['object','null'],additionalProperties:{type:'string'}};
 assert.equal(guideIssue(value,formGuides['json-schema']),undefined);assert.equal(value.type[1],'null');assert.equal(value.additionalProperties.type,'string');
});
test('execution policy does not claim that a tool or Skill has run',()=>{
 for(const [id,guide] of Object.entries(formGuides))assert.equal(guide.fields.some(f=>['sha256','digest','previews','executionReadiness','toolExecuted','guidanceLoaded'].includes(f.key)),false,id);
});
