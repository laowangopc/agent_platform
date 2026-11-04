// Focused structural roundtrip checks; actual KIE/browser and Semantic execution are separate.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
const {DOMParser,XMLSerializer}=require('@xmldom/xmldom');
const {webcrypto}=require('node:crypto');
const modules=new Map();
function load(name){
 if(modules.has(name))return modules.get(name).exports;
 const source=fs.readFileSync(path.resolve(__dirname,'../src/'+name+'.ts'),'utf8');
 const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}};modules.set(name,module);
 const context={DOMParser,XMLSerializer,crypto:webcrypto};
 vm.runInNewContext('(function(module,exports,require){'+code+'\n})',context)(module,module.exports,request=>load(request.replace('./','')));
 return module.exports;
}
const {INITIAL_DMN,executableDmn}=load('dmnModel');
const {readDecisionTables,editDecisionTable}=load('dmnTableModel');
const parse=xml=>new DOMParser().parseFromString(xml,'application/xml');
const xml=node=>new XMLSerializer().serializeToString(node);
const elements=(document,name)=>Array.from(document.getElementsByTagNameNS('*',name));
const table=xml=>readDecisionTables(xml)[0];

test('reads the executable fixture as one ordered standard decision table',()=>{
 const value=table(INITIAL_DMN);
 assert.equal(value.name,'复核级别');assert.equal(value.hitPolicy,'FIRST');
 assert.deepEqual(Array.from(value.inputs),['金额']);
 assert.deepEqual(Array.from(value.rows[0].inputs),['>= 1000']);
 assert.deepEqual(Array.from(value.rows[0].outputs),['"重点复核"']);
 assert.deepEqual(Array.from(value.rows[1].inputs),['< 1000']);
});
test('cell edits retain node identities, requirement links, layout and unrelated decisions',()=>{
 const document=parse(INITIAL_DMN),root=document.documentElement,ns=root.namespaceURI;
 const other=document.createElementNS(ns,'dmn:decision');other.setAttribute('id','untouched-decision');other.setAttribute('name','未修改的决策');
 const expression=document.createElementNS(ns,'dmn:literalExpression'),text=document.createElementNS(ns,'dmn:text');text.textContent='1 + 2';expression.appendChild(text);other.appendChild(expression);root.insertBefore(other,elements(document,'DMNDI')[0]);
 const initial=xml(document),changed=editDecisionTable(initial,table(initial).key,{kind:'cell',row:0,column:0,side:'output',value:'"需要 <复核> & 记录"'}),after=parse(changed);
 assert.equal(table(changed).rows[0].outputs[0],'"需要 <复核> & 记录"');
 for(const name of ['inputData','informationRequirement','DMNDI'])assert.equal(xml(elements(after,name)[0]),xml(elements(document,name)[0]));
 assert.equal(xml(elements(after,'decision')[1]),xml(other));
 assert.equal(elements(after,'rule')[0].getAttribute('id'),'large_amount');
 assert.equal(elements(after,'outputEntry')[0].getAttribute('id'),'large_output');
 assert.ok(changed.includes('&lt;复核&gt; &amp; 记录'));
});
test('adding a row creates distinct IDs, a wildcard condition and an unknown result',()=>{
 const changed=editDecisionTable(INITIAL_DMN,table(INITIAL_DMN).key,{kind:'add-row'}),model=table(changed);
 assert.equal(model.rows.length,3);assert.deepEqual(Array.from(model.rows[2].inputs),['-']);assert.deepEqual(Array.from(model.rows[2].outputs),['null']);
 const ids=elements(parse(changed),'*').map(node=>node.getAttribute('id')).filter(Boolean);
 assert.equal(ids.length,new Set(ids).size);
 assert.equal(model.rows[0].id,'large_amount');assert.equal(model.rows[1].id,'small_amount');
});
test('row removal deletes only the chosen rule and retains the other rule',()=>{
 const changed=editDecisionTable(INITIAL_DMN,table(INITIAL_DMN).key,{kind:'remove-row',row:0});
 assert.equal(table(changed).rows.length,1);assert.equal(table(changed).rows[0].id,'small_amount');assert.equal(table(changed).rows[0].outputs[0],'"常规复核"');
});
test('policy edits are explicit and changing away from collect removes its aggregation',()=>{
 const key=table(INITIAL_DMN).key;
 let changed=editDecisionTable(INITIAL_DMN,key,{kind:'policy',value:'COLLECT'});
 changed=editDecisionTable(changed,key,{kind:'aggregation',value:'COUNT'});
 assert.equal(table(changed).hitPolicy,'COLLECT');assert.equal(table(changed).aggregation,'COUNT');
 changed=editDecisionTable(changed,key,{kind:'policy',value:'FIRST'});
 assert.equal(table(changed).hitPolicy,'FIRST');assert.equal(table(changed).aggregation,'');
 assert.equal(table(changed).rows[0].outputs[0],'"重点复核"');
});
test('mismatched cells and stale row positions fail without rewriting the original model',()=>{
 const document=parse(INITIAL_DMN),rule=elements(document,'rule')[0];rule.removeChild(elements(rule,'outputEntry')[0]);
 assert.throws(()=>readDecisionTables(xml(document)),/不一致/);
 assert.throws(()=>editDecisionTable(INITIAL_DMN,table(INITIAL_DMN).key,{kind:'remove-row',row:20}),/重新选择/);
 assert.throws(()=>editDecisionTable(INITIAL_DMN,'missing',{kind:'add-row'}),/重新选择/);
 assert.equal(table(INITIAL_DMN).rows.length,2);
});
test('unknown executable extensions and external entities are rejected rather than discarded',()=>{
 const unknown=INITIAL_DMN.replace('<dmn:decision id=', '<dmn:extensionElements><other:execute xmlns:other="urn:unknown:executable"/></dmn:extensionElements><dmn:decision id=');
 assert.throws(()=>readDecisionTables(unknown),/扩展/);
 const entity=INITIAL_DMN.replace('<?xml version="1.0" encoding="UTF-8"?>','<!DOCTYPE definitions [<!ENTITY remote SYSTEM "https://example.invalid/model">]>');
 assert.throws(()=>readDecisionTables(entity),/外部定义/);
});
test('empty text is a real edit and never silently restores the previous expression',()=>{
 const changed=editDecisionTable(INITIAL_DMN,table(INITIAL_DMN).key,{kind:'cell',row:0,column:0,side:'input',value:''});
 assert.equal(table(changed).rows[0].inputs[0],'');assert.ok(!changed.includes('&gt;= 1000'));
});
test('annotation data survives edits and new rows receive matching annotation entries',()=>{
 const document=parse(INITIAL_DMN),root=document.documentElement,ns=root.namespaceURI,decisionTable=elements(document,'decisionTable')[0];
 const annotation=document.createElementNS(ns,'dmn:annotation');annotation.setAttribute('name','依据');decisionTable.insertBefore(annotation,elements(document,'rule')[0]);
 for(const rule of elements(document,'rule')){const entry=document.createElementNS(ns,'dmn:annotationEntry'),text=document.createElementNS(ns,'dmn:text');text.textContent='原始说明';entry.appendChild(text);rule.appendChild(entry);}
 const initial=xml(document),changed=editDecisionTable(initial,table(initial).key,{kind:'add-row'}),after=parse(changed);
 assert.equal(elements(after,'annotationEntry').length,3);assert.equal(elements(after,'annotationEntry')[0].textContent,'原始说明');
 assert.equal(elements(after,'annotationEntry')[2].textContent,'');
 assert.doesNotThrow(()=>executableDmn(changed));
});
test('row limit accepts 200 existing rules, refuses 201 and permits replacing a removed row',()=>{
 const document=parse(INITIAL_DMN),decisionTable=elements(document,'decisionTable')[0],sample=elements(document,'rule')[0];
 for(let i=2;i<200;i++){const rule=sample.cloneNode(true);for(const node of [rule,...elements(rule,'*')])if(node.hasAttribute('id'))node.setAttribute('id',node.getAttribute('id')+'_copy_'+i);decisionTable.appendChild(rule);}
 const initial=xml(document),key=table(initial).key;
 assert.equal(table(initial).rows.length,200);assert.throws(()=>editDecisionTable(initial,key,{kind:'add-row'}),/200/);
 const removed=editDecisionTable(initial,key,{kind:'remove-row',row:199});assert.equal(table(removed).rows.length,199);
 const replaced=editDecisionTable(removed,key,{kind:'add-row'});assert.equal(table(replaced).rows.length,200);
});
test('deleting the last rule leaves an explicit empty table that can receive a new row',()=>{
 const key=table(INITIAL_DMN).key;
 const one=editDecisionTable(INITIAL_DMN,key,{kind:'remove-row',row:1}),empty=editDecisionTable(one,key,{kind:'remove-row',row:0});
 assert.equal(table(empty).rows.length,0);assert.throws(()=>editDecisionTable(empty,key,{kind:'remove-row',row:0}),/重新选择/);
 const restored=editDecisionTable(empty,key,{kind:'add-row'});assert.equal(table(restored).rows.length,1);assert.equal(table(restored).rows[0].outputs[0],'null');
});
