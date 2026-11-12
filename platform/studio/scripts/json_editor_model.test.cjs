const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
const source=fs.readFileSync(path.resolve(__dirname,'../src/jsonEditorModel.ts'),'utf8');
const loaded={exports:{}};
vm.runInNewContext('(function(module,exports){'+ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})',{structuredClone})(loaded,loaded.exports);
const {parseJsonDraft,sourceMatchesValue,addJsonField,removeJsonField,newJsonListItem,jsonKind}=loaded.exports;
const domain={exports:{}};
vm.runInNewContext('(function(module,exports){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/domain.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})',{structuredClone})(domain,domain.exports);

test('an imported package retains unknown metadata and immutable references after a form field change',()=>{
 const original={id:'fixture',version:'1.0.0',name:'原名',extensions:{vendor:{disabled:false,limit:0}},assetReferences:[{id:'skill',version:3,sha256:'fixed'}]};
 const edited={...original,name:'表单修改'};
 const roundtrip=parseJsonDraft(JSON.stringify(edited),'object');
 assert.equal(roundtrip.name,'表单修改');assert.equal(roundtrip.extensions.vendor.disabled,false);assert.equal(roundtrip.extensions.vendor.limit,0);
 assert.equal(roundtrip.assetReferences[0].sha256,'fixed');assert.equal(original.name,'原名');
});
test('incomplete JSON and incompatible root types cannot become an accepted draft',()=>{
 for(const text of ['{','{"name":','{"a":1,}'])assert.throws(()=>parseJsonDraft(text,'object'),/语法/);
 for(const text of ['[]','null','true','4','"text"'])assert.throws(()=>parseJsonDraft(text,'object'),/对象/);
 assert.throws(()=>parseJsonDraft('{}','array'),/列表/);assert.equal(parseJsonDraft('[0,false,null]','array')[1],false);
});
test('source acceptance keeps the typed whitespace and meaningful null, zero and false values',()=>{
 const text='{  "count": 0, "enabled": false, "absent": null }';
 assert.equal(sourceMatchesValue(text,parseJsonDraft(text)),true);assert.equal(sourceMatchesValue(text,{count:0,enabled:false}),false);assert.equal(sourceMatchesValue('{',{}),false);
});
test('empty objects accept new typed fields without JSON and reject duplicate or blank names',()=>{
 const object=addJsonField({},'enabled','boolean'),next=addJsonField(object,' settings ','object');
 assert.equal(next.enabled,false);assert.equal(jsonKind(next.settings),'object');assert.equal(Object.hasOwn(object,'settings'),false);
 assert.throws(()=>addJsonField(next,'enabled','string'),{message:'配置项名称已存在，请换一个名称。'});assert.throws(()=>addJsonField(next,'  ','string'),{message:'请填写配置项名称。'});
});
test('property-like names are preserved as ordinary data without changing the prototype',()=>{
 const object=addJsonField({},'__proto__','object');assert.equal(Object.hasOwn(object,'__proto__'),true);
 const roundtrip=JSON.parse(JSON.stringify(object));assert.equal(Object.hasOwn(roundtrip,'__proto__'),true);assert.equal(Object.getPrototypeOf(roundtrip),Object.prototype);
 const removed=removeJsonField({...object,keep:false},'__proto__');assert.equal(removed.keep,false);assert.equal(Object.hasOwn(removed,'__proto__'),false);
});
test('adding array rows never duplicates a previous row identity or permission contents',()=>{
 const row={id:'real-id',roles:['ADMIN'],approved:true};
 const added=newJsonListItem([row],'object');assert.equal(added.id,'');assert.equal(added.roles.length,0);assert.equal(added.approved,false);
 assert.equal(row.id,'real-id');assert.equal(row.roles[0],'ADMIN');
 const agent=newJsonListItem([],'object','agents');assert.equal(agent.id,'');assert.equal(agent.skillIds.length,0);
});
test('incomplete package structures cannot crash a form builder and legacy empty defaults still normalize',()=>{
 for(const value of [{agents:4},{objectTypes:{}},{skills:[null]},{ontology:'text'},{report:[]},{version:4}])assert.throws(()=>domain.exports.normalizePackage(value));
 const value=domain.exports.normalizePackage({id:'fixture',name:'测试',agents:null,report:null,ontology:null,extension:{enabled:false}});
 assert.equal(value.agents.length,0);assert.equal(typeof value.report,'object');assert.equal(value.ontology.turtle,'');assert.equal(value.extension.enabled,false);
});
