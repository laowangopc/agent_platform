const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('../node_modules/typescript');
const m={exports:{}};vm.runInNewContext('(function(module,exports){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/modelDraftModel.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})',{JSON,Math,Set,Object,Array})(m,m.exports);
const plain=v=>JSON.parse(JSON.stringify(v));
const {draftableConnections,draftRequest,mergeDraft,verificationRows,findingText}=m.exports;
const src=(o)=>({...o,draftSource:{table:'t'}});
const draft={
 objectTypes:[
  src({id:'Branches',name:'网点',fields:[src({name:'branch_id',label:'branch_id',type:'string',required:true}),src({name:'name',label:'网点名称',type:'string',required:true})]}),
  src({id:'Customers',name:'客户',fields:[src({name:'customer_id',label:'customer_id',type:'string',required:true}),src({name:'home_branch',label:'开户网点',type:'string',required:false,refType:'Branches'}),src({name:'region',label:'地区',type:'string',required:false})]}),
 ],
 relationships:[src({id:'home_branch',label:'开户网点',source:'Customers',target:'Branches',sourceField:'home_branch',cardinality:'many'})],
 profile:{customers:{rowCount:4,tenantScoped:true,primaryKey:['customer_id'],primaryKeyUnique:true,columns:{customer_id:{nulls:0,nullRate:0},region:{nulls:1,nullRate:0.25}},foreignKeys:[{column:'home_branch',refTable:'branches',orphans:2,orphanRate:0.5}]},
  branches:{rowCount:0,primaryKey:[],columns:{},foreignKeys:[]}},
};

test('only database and CSV connections can be drafted from, and the request is shaped per adapter',()=>{
 assert.deepEqual(plain(draftableConnections([{id:'a',adapter:'postgresql'},{id:'b',adapter:'http'},{id:'c',adapter:'csv'},{id:'d',adapter:'mcp'},{id:'e',adapter:'sqlite'}]).map(c=>c.id)),['a','c','e']);
 assert.deepEqual(plain(draftRequest('postgresql',' sales ','customers\nbranches, customers，orders')),{schema:'sales',tables:['customers','branches','orders']});
 assert.deepEqual(plain(draftRequest('postgresql','','')),{});
 assert.deepEqual(plain(draftRequest('csv','x','y')),{});
});

test('a merge into an empty package adds the picked types and relationships without the preview annotations',()=>{
 const out=mergeDraft({objectTypes:[],relationships:[]},draft,['Branches','Customers'],['home_branch']);
 assert.deepEqual(plain(out.added),{types:2,fields:5,relationships:1});
 assert.deepEqual(plain(out.conflicts),[]);
 assert.ok(!JSON.stringify(out).includes('draftSource'));
 assert.deepEqual(plain(out.relationships),[{id:'home_branch',label:'开户网点',source:'Customers',target:'Branches',sourceField:'home_branch',cardinality:'many'}]);
 assert.equal(out.objectTypes[1].fields[1].refType,'Branches');
});

test('existing types, fields and relationships are never overwritten; they are reported',()=>{
 const pkg={objectTypes:[{id:'Customers',name:'我的客户',description:'手写',fields:[{name:'customer_id',label:'客户编号',type:'integer',required:true}]}],relationships:[]};
 const out=mergeDraft(pkg,draft,['Branches','Customers'],['home_branch']);
 const customers=out.objectTypes.find(t=>t.id==='Customers');
 assert.equal(customers.name,'我的客户');assert.equal(customers.description,'手写');
 assert.deepEqual(plain(customers.fields.map(f=>[f.name,f.label,f.type])),[['customer_id','客户编号','integer'],['home_branch','开户网点','string'],['region','地区','string']]);
 assert.ok(out.conflicts.some(x=>x.includes('Customers.customer_id')&&x.includes('未覆盖')));
 assert.ok(out.conflicts.some(x=>x.startsWith('Customers：对象类型已存在')));
 assert.equal(out.added.relationships,1);
 assert.deepEqual(plain(pkg.objectTypes[0].fields.length),1,'the input package is not mutated');
 const again=mergeDraft({objectTypes:out.objectTypes,relationships:out.relationships},draft,['Customers'],['home_branch']);
 assert.equal(again.added.relationships,0);assert.ok(again.conflicts.some(x=>x.includes('home_branch：关系编号或关联字段已被使用')));
});

test('a reference whose target was not picked becomes a plain field and its relationship is not merged',()=>{
 const out=mergeDraft({objectTypes:[],relationships:[]},draft,['Customers'],['home_branch']);
 const field=out.objectTypes[0].fields.find(f=>f.name==='home_branch');
 assert.equal(field.refType,undefined);
 assert.equal(out.added.relationships,0);
 assert.ok(out.conflicts.some(x=>x.includes('没有选入')));
 assert.ok(out.conflicts.some(x=>x.includes('关系未合并')));
});

test('verification rows and finding text show aggregate numbers only',()=>{
 assert.deepEqual(plain(verificationRows(draft)),[
  {table:'customers',rowCount:4,tenantScoped:true,primaryKey:'customer_id',primaryKeyUnique:'唯一',highestNullRate:'region：25%',orphans:2},
  {table:'branches',rowCount:0,tenantScoped:false,primaryKey:'—',primaryKeyUnique:'—',highestNullRate:'—',orphans:0}]);
 assert.equal(findingText({table:'customers',column:'home_branch',message:'有记录的关联值在目标表中找不到',orphans:2,orphanRate:0.5}),'customers.home_branch：有记录的关联值在目标表中找不到（2 行，50%）');
 assert.equal(findingText({table:'audit_log',message:'没有主键'}),'audit_log：没有主键');
});

test('Studio calls the API without repeating the /api prefix that api() adds',()=>{
 const dir=path.resolve(__dirname,'../src');
 for(const name of fs.readdirSync(dir).filter(f=>/\.(ts|tsx)$/.test(f))){
  const text=fs.readFileSync(path.join(dir,name),'utf8');
  assert.ok(!/\bapi(<[^>]*>)?\(\s*['"`]\/api\//.test(text),name+' passes a path starting with /api/ to api()');
 }
});
