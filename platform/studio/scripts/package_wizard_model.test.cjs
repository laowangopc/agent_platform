const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('../node_modules/typescript');
function load(name){const m={exports:{}};vm.runInNewContext('(function(module,exports,require){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/'+name+'.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})',{structuredClone})(m,m.exports,id=>load(id.slice(2)).exports);return m;}
const loaded=load('packageWizardModel');
const {packageBasicIssues,packageInstallIssue,packageReview}=loaded.exports;
test('all three required package fields are validated together before leaving basics',()=>{
 assert.deepEqual(Object.keys(packageBasicIssues({name:' ',id:'',version:''})),['name','id','version']);assert.equal(Object.keys(packageBasicIssues({name:'客户核验',id:'customer-review',version:'0.1.0'})).length,0);
});
test('identifier and version checks match the actual Core import rules',()=>{
 const java=fs.readFileSync(path.resolve(__dirname,'../../core/src/main/java/io/uap/core/Json.java'),'utf8');assert.ok(java.includes('[A-Za-z0-9][A-Za-z0-9_.-]{0,119}'));
 for(const id of ['空格 编号','wrong/id','_start','a'.repeat(121),' id'])assert.ok(packageBasicIssues({name:'应用',id,version:'1.0.0'}).id);
 for(const version of ['1','1.0','01.0.0','1.0.0-beta',' 1.0.0'])assert.ok(packageBasicIssues({name:'应用',id:'app',version}).version);
 for(const version of ['0.0.0','1.23.456'])assert.equal(packageBasicIssues({name:'应用',id:'app',version}).version,undefined);
});
test('protocol 2 makes its actual package purpose conditional rather than hiding a required choice',()=>{
 assert.equal(packageInstallIssue({}),undefined);assert.ok(packageInstallIssue({protocolVersion:'2.0'}));assert.equal(packageInstallIssue({protocolVersion:'2.0',packageKind:'application'}),undefined);
});
test('review does not inject defaults or lose false, zero, unknown fields or imported assets',()=>{
 const value={name:'客户核验',id:'customer-review',version:'1.0.0',businessApp:{enabled:false,inputSchema:{properties:{amount:{type:'number',default:0}},required:['amount']}},custom:{keep:false}};const before=JSON.stringify(value);const review=packageReview(value);assert.equal(review.fieldCount,1);assert.equal(review.requiredCount,1);assert.equal(review.entryName,'客户核验');assert.equal(JSON.stringify(value),before);assert.equal(packageReview({name:'应用'}).entryConfigured,false);
});
