const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
const moduleSource=fs.readFileSync(path.resolve(__dirname,'../src/pageRuntime.ts'),'utf8');
const code=ts.transpileModule(moduleSource,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const loaded={exports:{}};
vm.runInNewContext('(function(module,exports){'+code+'\n})')(loaded,loaded.exports);
const {boundPage,matchesPageQuery}=loaded.exports;

test('a cross-type component uses its own query and does not inherit unrelated columns',()=>{
 const page={objectType:'Case',columns:['caseAmount'],query:{objectId:'case-one',filter:{caseStatus:'open'}},groupBy:'caseStatus'};
 const resolved=boundPage(page,{field:'documentCount',binding:{objectType:'Document',filter:{kind:'invoice'}}});
 assert.equal(resolved.objectType,'Document');assert.equal(resolved.query.objectId,undefined);assert.equal(resolved.query.filter.caseStatus,undefined);
 assert.equal(resolved.columns.length,0);assert.equal(resolved.groupBy,undefined);assert.equal(resolved.valueField,'documentCount');
 assert.equal(matchesPageQuery({id:'doc-one',values:{kind:'invoice'}},resolved.query),true);
 assert.equal(matchesPageQuery({id:'doc-two',values:{kind:'letter'}},resolved.query),false);
});

test('component filters and explicit object query both affect the displayed records',()=>{
 const page={objectType:'Case',query:{objectId:'old',filter:{status:'old'}}};
 const resolved=boundPage(page,{binding:{query:{objectId:'current',filter:{status:'open'}},filter:{category:'review'}}});
 assert.equal(matchesPageQuery({id:'current',values:{status:'open',category:'review'}},resolved.query),true);
 assert.equal(matchesPageQuery({id:'other',values:{status:'open',category:'review'}},resolved.query),false);
 assert.equal(matchesPageQuery({id:'current',values:{status:'open',category:'other'}},resolved.query),false);
});

test('a hidden or missing value never matches a null filter and prototype properties are not data',()=>{
 const query={filter:{privateNote:null}};
 assert.equal(matchesPageQuery({id:'one',values:{privateNote:null},redactedFields:['privateNote']},query),false);
 assert.equal(matchesPageQuery({id:'two',values:{}},query),false);
 assert.equal(matchesPageQuery({id:'three',values:{privateNote:null}},query),true);
 assert.equal(matchesPageQuery({id:'four',values:Object.create({privateNote:null})},query),false);
});
