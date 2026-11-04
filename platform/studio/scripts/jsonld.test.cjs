const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const crypto=require('node:crypto');
const ts=require('../node_modules/typescript');
const source=fs.readFileSync(path.resolve(__dirname,'../src/jsonld.ts'),'utf8');
const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const moduleValue={exports:{}};
vm.runInNewContext('(function(module,exports){'+code+'\n})',{crypto:crypto.webcrypto,TextEncoder,Uint8Array,Blob,setTimeout})(moduleValue,moduleValue.exports);
const exchange=moduleValue.exports;
test('local context digest matches canonical UTF-8 fixture without changing the original',async()=>{
 const pkg=JSON.parse(fs.readFileSync(path.resolve(__dirname,'../../examples/jsonld/package.json'),'utf8'));
 const context=pkg.jsonLdContexts[0],before=JSON.stringify(context);
 const locked=await exchange.lockContext(context.id,context.version,context.context);
 assert.equal(locked.digest,context.digest);assert.equal(JSON.stringify(context),before);
 assert.equal(JSON.stringify(exchange.reference(context)),JSON.stringify({id:context.id,version:context.version,digest:context.digest}));
});
test('generated aliases keep canonical IRIs and avoid legal identifier collisions',()=>{
 const pkg={id:'sample',objectTypes:[{id:'A_B',fields:[{name:'C',type:'number'}]},{id:'A',fields:[{name:'B_C',type:'string',refType:'A_B'}]}]};
 const result=exchange.objectContext(pkg);
 assert.equal(Object.keys(result).length,6);assert.equal(result.field_3_A_B_C['@type'],'http://www.w3.org/2001/XMLSchema#decimal');
 assert.equal(result.field_1_A_B_C['@type'],'@id');assert.equal(result.type_A_B,'urn:uap:sample:A_B');
});
