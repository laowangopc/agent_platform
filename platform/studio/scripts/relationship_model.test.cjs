const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('../node_modules/typescript');
const m={exports:{}};vm.runInNewContext('(function(module,exports){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/relationshipModel.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})',{JSON})(m,m.exports);
const plain=v=>JSON.parse(JSON.stringify(v));
const {referenceFields,availableFields,newRelationship,relationshipIssues,generationRequest,generationError,CHARACTERISTICS}=m.exports;
const types=[{id:'Customer',name:'客户',fields:[{name:'name',type:'string'}]},{id:'Account',name:'账户',fields:[{name:'holder',type:'string',refType:'Customer'}]},{id:'Org',fields:[{name:'parent',type:'string',refType:'Org'}]},{id:'Guarantee',fields:[{name:'guarantor',type:'string',refType:'Customer'},{name:'account',type:'string',refType:'Account'}]}];

test('only reference fields can back a relationship, each at most once',()=>{
 assert.deepEqual(plain(referenceFields(types).map(f=>f.source+'.'+f.sourceField)),['Account.holder','Org.parent','Guarantee.guarantor','Guarantee.account']);
 const first=newRelationship(types,[],'Account.holder');
 assert.deepEqual(plain(first),{id:'holder',label:'',source:'Account',target:'Customer',sourceField:'holder',cardinality:'many',characteristics:[]});
 assert.equal(availableFields(types,[first]).some(f=>f.sourceField==='holder'),false);
 assert.throws(()=>newRelationship(types,[first],'Account.holder'));
 assert.throws(()=>newRelationship(types,[],'Customer.name'));
});

test('the editor reports the same rule violations Core and the generator enforce',()=>{
 const ok={id:'heldBy',source:'Account',target:'Customer',sourceField:'holder',inverse:{id:'holds'},characteristics:['functional'],linkObjectType:'Guarantee'};
 assert.deepEqual(plain(relationshipIssues(types,[ok])),[]);
 const cases=[{...ok,id:'9bad'},{...ok,sourceField:'missing'},{...ok,characteristics:['symmetric','asymmetric']},{...ok,characteristics:['symmetric']},{...ok,inverse:{id:''}},{...ok,linkObjectType:'Customer'},
  {id:'partOf',source:'Org',target:'Org',sourceField:'parent',characteristics:['transitive','functional']}];
 for(const r of cases)assert.ok(relationshipIssues(types,[r]).length>0,JSON.stringify(r));
 assert.ok(relationshipIssues(types,[ok,ok]).some(x=>x.includes('重复')));
 assert.deepEqual(plain(relationshipIssues(types,[{id:'partOf',source:'Org',target:'Org',sourceField:'parent',characteristics:['transitive']}])),[]);
});

test('the characteristic choices match Core RelationshipRules exactly',()=>{
 const source=fs.readFileSync(path.resolve(__dirname,'../../core/src/main/java/io/uap/core/RelationshipRules.java'),'utf8');
 const expected=source.match(/CHARACTERISTICS = Set\.of\(([^)]+)\)/)[1].match(/"[^"]+"/g).map(v=>JSON.parse(v)).sort();
 assert.deepEqual(plain(CHARACTERISTICS.map(c=>c.value).sort()),expected);
});

test('the generation request carries the model and the current definitions, and engine errors become one message',()=>{
 const pkg={id:'bank-demo',objectTypes:types,ontology:{turtle:'# hand',shapes:''}};
 assert.deepEqual(plain(generationRequest(pkg)),{packageId:'bank-demo',objectTypes:types,relationships:[],turtle:'# hand',shapes:''});
 assert.equal(generationError({errors:[{code:'A',message:'第一条'},{code:'B'}]}),'第一条；B');
 assert.ok(generationError({}).length>0);
});
