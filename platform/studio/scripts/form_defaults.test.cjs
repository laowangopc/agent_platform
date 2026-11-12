const {test}=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('../node_modules/typescript');
function load(file){const m={exports:{}};vm.runInNewContext('(function(module,exports){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/'+file),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})',{structuredClone})(m,m.exports);return m.exports;}
const {resolveSchemaDefaults,schemaDefaults,effectiveBusinessApp,guidedValues,effectiveScheduleTiming}=load('formDefaults.ts');
const plain=v=>JSON.parse(JSON.stringify(v));
test('actual schema defaults are cloned recursively; examples never become inputs',()=>{
 const schema={type:'object',properties:{flag:{type:'boolean',default:false},count:{type:'integer',default:0},name:{type:'string',examples:['仅是示例']},group:{type:'object',properties:{label:{type:'string',default:'已配置默认值'}}},rows:{type:'array',default:[{n:0}]}}};
 const input={},before=JSON.stringify(schema),result=schemaDefaults(schema);
 assert.deepEqual(plain(result),{flag:false,count:0,group:{label:'已配置默认值'},rows:[{n:0}]});
 result.rows[0].n=99;assert.equal(JSON.stringify(schema),before);assert.deepEqual(input,{});
});
test('saved false, zero, null, empty strings and empty lists take precedence',()=>{
 const properties=Object.fromEntries(['flag','count','nothing','name','rows'].map(key=>[key,{default:'默认'}]));
 const input={flag:false,count:0,nothing:null,name:'',rows:[],unknown:{v:0}};
 const result=resolveSchemaDefaults({properties},input);assert.deepEqual(plain(result),input);result.unknown.v=3;assert.equal(input.unknown.v,0);
});
test('partial nested records and list rows receive their own defaults without replacing saved siblings',()=>{
 const item={type:'object',properties:{a:{default:1},b:{default:2}}};
 assert.deepEqual(plain(resolveSchemaDefaults({properties:{group:item,rows:{type:'array',items:item}}},{group:{a:0},rows:[{b:0},null]})),{group:{a:0,b:2},rows:[{a:1,b:0},null]});
});
test('new form root defaults seed values; adding nested defaults does not replace them',()=>{
 const schema={type:'object',default:{name:'默认名称',group:{a:0}},properties:{group:{type:'object',properties:{a:{default:1},b:{default:2}}}}};
 assert.deepEqual(plain(schemaDefaults(schema)),{name:'默认名称',group:{a:0,b:2}});assert.equal(schema.default.group.b,undefined);
});
test('read only fields and unsupported composition are not fabricated',()=>{
 assert.deepEqual(plain(resolveSchemaDefaults({properties:{secret:{readOnly:true,default:'不得填充'},combo:{$ref:'#/x',default:'不解释引用'}}},{})),{});
 assert.deepEqual(plain(resolveSchemaDefaults({oneOf:[{}],properties:{x:{default:1}}},{})),{});
});
test('business entry inherits names, the first employee and actual execution switches',()=>{
 const pkg={name:'应用名称',description:'应用说明',agents:[{id:'worker'}]},raw=JSON.stringify(pkg),v=effectiveBusinessApp(pkg);
 assert.equal(v.name,'应用名称');assert.equal(v.description,'应用说明');assert.equal(v.agentId,'worker');assert.equal(v.mode,'deterministic');assert.equal(v.enabled,true);assert.equal(v.hidden,false);assert.deepEqual(plain(v.inputSchema),{type:'object',properties:{}});assert.equal(JSON.stringify(pkg),raw);
 const saved=effectiveBusinessApp({...pkg,businessApp:{name:'',description:'',enabled:false,hidden:true,agentId:'other',mode:'model',custom:0}});
 assert.equal(saved.name,'');assert.equal(saved.description,'');assert.equal(saved.enabled,false);assert.equal(saved.agentId,'other');assert.equal(saved.custom,0);
});
test('guided defaults are a read only projection and preserve unknowns and secret handling',()=>{
 const raw={count:0,flag:false,name:'',custom:null},guide={fields:[{key:'count',defaultValue:9},{key:'flag',defaultValue:true},{key:'name',defaultValue:'默认'},{key:'missing',defaultValue:15},{key:'sample',example:99},{key:'secret',secret:true,defaultValue:'不回显'}]};
 const original=JSON.stringify(raw),v=guidedValues(raw,guide);assert.equal(v.count,0);assert.equal(v.flag,false);assert.equal(v.name,'');assert.equal(v.missing,15);assert.equal(v.sample,undefined);assert.equal(v.secret,undefined);assert.equal(v.custom,null);assert.equal(JSON.stringify(raw),original);
});
test('prototype-like field identifiers remain ordinary own defaults',()=>{
 const schema=JSON.parse('{"properties":{"__proto__":{"default":{"safe":true}},"constructor":{"default":0}}}');
 const value=resolveSchemaDefaults(schema,{});assert.equal(Object.hasOwn(value,'__proto__'),true);assert.equal(value.__proto__.safe,true);assert.equal(value.constructor,0);assert.equal({}.safe,undefined);
});
const native=vm.createContext({overview:{assets:{skill:[]}}});
vm.runInContext(fs.readFileSync(path.resolve(__dirname,'../../worker/integration_mvp/web/forms.js'),'utf8')+'\nglobalThis.defaultsHooks={formsAssetValue,formsInputDefaults};',native);
test('native saved configurations use executor defaults instead of new-resource examples',()=>{
 const get=native.defaultsHooks.formsAssetValue,raw={limits:{maxRounds:0},custom:false};
 assert.equal(get('agent','limits.maxRounds',{}),8);assert.equal(get('agent','limits.maxToolCalls',{}),24);assert.equal(get('agent','limits.maxTotalTokens',{}),100000);
 assert.equal(get('agent','limits.maxRounds',raw),0);assert.equal(get('model','timeout',{}),45);assert.equal(get('skill','timeout',{}),60);
 assert.equal(get('model','parameters.temperature',{}),undefined);assert.equal(get('tool','readOnly',{}),undefined);assert.equal(get('connection','businessSystemId',{}),undefined);
 assert.equal(Object.hasOwn(raw.limits,'maxToolCalls'),false);
});
test('native tool inputs load only schema defaults with explicit false, zero and null intact',()=>{
 const schema={properties:{yes:{default:true},count:{default:100},empty:{default:'value'},sample:{examples:['示例']}}},input={yes:false,count:0,empty:null};
 assert.deepEqual(plain(native.defaultsHooks.formsInputDefaults(schema,input)),input);
 assert.deepEqual(plain(native.defaultsHooks.formsInputDefaults(schema,{})),{yes:true,count:100,empty:'value'});
});
test('schedule defaults match submitted timing and retain midnight and custom timezone',()=>{
 assert.deepEqual(plain(effectiveScheduleTiming({})),{kind:'DAILY',timeZone:'Asia/Manila',hour:9,minute:0});
 assert.deepEqual(plain(effectiveScheduleTiming({kind:'DAILY',hour:0,minute:0,timeZone:'Asia/Shanghai'})),{kind:'DAILY',hour:0,minute:0,timeZone:'Asia/Shanghai'});
 assert.equal(effectiveScheduleTiming({kind:'INTERVAL'}).intervalMinutes,60);
});
