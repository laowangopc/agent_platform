const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('../node_modules/typescript');
const loaded={exports:{}};vm.runInNewContext('(function(module,exports){'+ts.transpileModule(fs.readFileSync(path.resolve(__dirname,'../src/schemaEditorModel.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})')(loaded,loaded.exports);
const {addSchemaField,updateSchemaField,setSchemaRequired,renameSchemaField,removeSchemaField,schemaIssue,schemaFieldType}=loaded.exports;
const plain=v=>JSON.parse(JSON.stringify(v));
test('adding a business field creates a schema definition rather than an arbitrary string value',()=>{
 const original={properties:{field1:{type:'number',default:0}},required:['field1'],additionalProperties:false,custom:{zero:0,flag:false}};const before=JSON.stringify(original);const {schema,key}=addSchemaField(original);
 assert.equal(key,'field2');assert.deepEqual(plain(schema.properties.field2),{title:'新填写项',type:'string'});assert.equal(schema.additionalProperties,false);assert.deepEqual(plain(schema.custom),original.custom);assert.equal(JSON.stringify(original),before);
});
test('field changes preserve schema constraints, unknown keys and required references',()=>{
 const original={properties:{customer:{title:'客户',type:'string',minLength:3,'x-custom':false},flag:{type:'boolean',default:false}},required:['customer'],additionalProperties:{type:'string'},custom:55};
 const next=renameSchemaField(updateSchemaField(original,'customer',{title:'客户名称'}),'customer','customerName');
 assert.deepEqual(Object.keys(next.properties),['customerName','flag']);assert.deepEqual(plain(next.required),['customerName']);assert.equal(next.properties.customerName.minLength,3);assert.equal(next.properties.customerName['x-custom'],false);assert.equal(next.properties.flag.default,false);assert.deepEqual(plain(next.additionalProperties),original.additionalProperties);assert.equal(next.custom,55);
});
test('duplicate and empty renames fail without overwriting another field',()=>{
 const value={properties:{one:{type:'string'},two:{type:'number'}}},before=JSON.stringify(value);
 assert.throws(()=>renameSchemaField(value,'one','two'),/已存在/);assert.throws(()=>renameSchemaField(value,'one','  '),/编号/);assert.equal(JSON.stringify(value),before);
});
test('field identifiers including prototype-like names remain ordinary own data',()=>{
 const value={properties:{one:{type:'string'}},required:['one']};const next=renameSchemaField(value,'one','__proto__');assert.equal(Object.hasOwn(next.properties,'__proto__'),true);assert.equal(next.properties.__proto__.type,'string');assert.deepEqual(plain(next.required),['__proto__']);
});
test('required toggles and deletion change only the selected field',()=>{
 const value={properties:{one:{type:'string'},two:{type:'number'}},required:['one','external'],custom:{original:true}};const next=setSchemaRequired(value,'two',true);assert.deepEqual(plain(next.required),['one','external','two']);const deleted=removeSchemaField(next,'one');assert.deepEqual(plain(deleted.required),['external','two']);assert.equal(Object.hasOwn(deleted.properties,'one'),false);assert.deepEqual(plain(deleted.custom),value.custom);
});
test('malformed definitions are exposed, while boolean and union schemas remain untouched',()=>{
 assert.match(schemaIssue({properties:{'5555':''}}),/5555/);assert.ok(schemaIssue({properties:[]}));const complex={properties:{bool:true,never:false,nullable:{type:['string','null'],default:null}},additionalProperties:{type:'string'}};assert.equal(schemaIssue(complex),undefined);assert.equal(schemaFieldType(complex.properties.nullable),'组合类型');assert.throws(()=>updateSchemaField({properties:{bad:''}},'bad',{title:'名称'}),/修正/);
});
