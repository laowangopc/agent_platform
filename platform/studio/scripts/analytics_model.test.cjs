const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
const source=fs.readFileSync(path.resolve(__dirname,'../src/analyticsModel.ts'),'utf8');
const loaded={exports:{}};
vm.runInNewContext('(function(module,exports){'+ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})')(loaded,loaded.exports);
const {availableQueryFields,serializeFilters,queryParameters,newAnalyticsQuery,hydrateAnalyticsQuery,buildAnalyticsQuery,displayAnalyticsValue,filterGroup}=loaded.exports;
const fields=[{name:'amount',label:'金额',type:'number'},{name:'approved',label:'已批准',type:'boolean'}];
const group=rules=>({combinator:'and',rules});

test('business numeric conditions retain the typed decimal without a JS number conversion',()=>{
 const value='9007199254740993.1234567890123456789';
 const query=buildAnalyticsQuery({...newAnalyticsQuery('snapshot','Order'),fields:['amount']},group([{field:'amount',operator:'gte',value}]),fields);
 assert.equal(query.filters[0].value,value);
});
test('boolean select values become typed booleans including explicit false',()=>{
 assert.equal(serializeFilters(group([{field:'approved',operator:'eq',value:'false'}]),fields)[0].value,false);
});
test('null checks carry no value while literal empty text remains a value',()=>{
 const actual=serializeFilters(group([{field:'name',operator:'isNull',value:'ignored'},{field:'name',operator:'eq',value:''}]));
 assert.equal(Object.hasOwn(actual[0],'value'),false);assert.equal(actual[1].value,'');
});
test('reusable parameters are separated from literals and unused runtime inputs are omitted',()=>{
 const q={...newAnalyticsQuery('s','Order'),parameters:{minimum:'12.34',oldSecret:'discard'}};
 const actual=buildAnalyticsQuery(q,group([{field:'amount',operator:'gte',value:'{{minimum}}'}]),fields);
 assert.equal(actual.filters[0].parameter,'minimum');assert.equal(Object.hasOwn(actual.filters[0],'value'),false);
 assert.equal(actual.parameters.minimum,'12.34');assert.equal(Object.hasOwn(actual.parameters,'oldSecret'),false);
});
test('parameter metadata is unique and preserves deliberate saved settings',()=>{
 const result=queryParameters([{field:'amount',parameter:'minimum'},{field:'amount',parameter:'minimum'}],fields,[{name:'minimum',type:'number',required:false,defaultValue:'0.01'}]);
 assert.equal(result.length,1);assert.equal(result[0].required,false);assert.equal(result[0].defaultValue,'0.01');
});
test('unsupported boolean group operators are rejected instead of silently changed',()=>{
 assert.throws(()=>serializeFilters({combinator:'or',rules:[]}),/同时满足/);
 assert.throws(()=>serializeFilters({combinator:'and',not:true,rules:[]}),/同时满足/);
 assert.throws(()=>serializeFilters(group([group([])])),/同一层/);
});
test('empty lists and parameterized IN are rejected before a saved template can become unusable',()=>{
 assert.throws(()=>serializeFilters(group([{field:'name',operator:'in',value:''}])),/列表值/);
 assert.throws(()=>serializeFilters(group([{field:'name',operator:'in',value:'{{names}}'}])),/列表值/);
});
test('relationship field discovery follows only provided schemas and stops after three hops',()=>{
 const types=[{id:'Order',fields:[{name:'customer',label:'客户',type:'string',refType:'Customer'}]},{id:'Customer',fields:[{name:'name',label:'姓名',type:'string'},{name:'parent',label:'上级',type:'string',refType:'Customer'}]}];
 const actual=availableQueryFields(types,'Order');
 assert.equal(actual.some(f=>f.name==='customer.name'),true);assert.equal(actual.some(f=>f.name==='customer.parent.parent.name'),true);
 assert.equal(actual.some(f=>f.name==='customer.parent.parent.parent.name'),false);
 assert.equal(actual.some(f=>f.name.includes('privateField')),false);
});
test('an incomplete query does not become an unrestricted request',()=>{
 assert.throws(()=>buildAnalyticsQuery(newAnalyticsQuery('',''),group([])),/先选择/);
 assert.throws(()=>buildAnalyticsQuery({...newAnalyticsQuery('s','Order'),fields:[]},group([])),/至少选择/);
});
test('missing and explicit false remain distinguishable in query results',()=>{
 assert.equal(displayAnalyticsValue(null),'—');assert.equal(displayAnalyticsValue(false),'否');assert.equal(displayAnalyticsValue(0),'0');
});

test('copying an API parameter card without fields retains its grouped metric meaning',()=>{
 const saved={query:{snapshotId:'fixed-snapshot',objectType:'Order',groupBy:['status'],metricRefs:[{id:'amount',version:'1.0.0'}],filters:[{field:'amount',op:'gt',parameter:'threshold'}]},parameterDefinitions:[{name:'threshold',type:'number',required:true,defaultValue:'9007199254740993.123456788'}]};
 const reopened={...hydrateAnalyticsQuery(saved.query),parameters:Object.fromEntries(saved.parameterDefinitions.map(p=>[p.name,p.defaultValue]))};
 const body=buildAnalyticsQuery(reopened,filterGroup(saved.query.filters),fields);
 assert.deepEqual(Array.from(body.fields),['status']);assert.deepEqual(Array.from(body.groupBy),['status']);
 assert.equal(body.metricRefs[0].id,'amount');assert.equal(body.metricRefs[0].version,'1.0.0');assert.equal(body.snapshotId,'fixed-snapshot');
 assert.equal(body.filters[0].parameter,'threshold');assert.equal(body.parameters.threshold,'9007199254740993.123456788');
 const parameters=queryParameters(body.filters,fields,saved.parameterDefinitions);assert.equal(parameters[0].defaultValue,'9007199254740993.123456788');assert.equal(parameters[0].required,true);
 assert.equal(Object.hasOwn(saved.query,'fields'),false);assert.equal(body.fields.includes('$id'),false);
});

test('scalar saved aggregations and metric queries default to no record projection',()=>{
 for(const computation of [{aggregates:[{alias:'n',operation:'count'}]},{metricRefs:[{id:'amount',version:'1.0.0'}]}]){
  const saved={snapshotId:'fixed-snapshot',objectType:'Order',...computation};
  const reopened=hydrateAnalyticsQuery(saved),body=buildAnalyticsQuery(reopened,group([]),fields);
  assert.deepEqual(Array.from(reopened.fields),[]);assert.deepEqual(Array.from(body.fields),[]);
  assert.equal(body.snapshotId,'fixed-snapshot');assert.equal(Object.hasOwn(saved,'fields'),false);
 }
});

test('ordinary saved projections keep the id default and preserve explicit field choices',()=>{
 const saved={snapshotId:'fixed-snapshot',objectType:'Order'};
 assert.deepEqual(Array.from(hydrateAnalyticsQuery(saved).fields),['$id']);
 assert.deepEqual(Array.from(buildAnalyticsQuery(saved,group([]),fields).fields),['$id']);
 assert.deepEqual(Array.from(hydrateAnalyticsQuery({...saved,fields:['amount']}).fields),['amount']);
 assert.throws(()=>buildAnalyticsQuery({...saved,fields:[]},group([]),fields),/至少选择/);
});
