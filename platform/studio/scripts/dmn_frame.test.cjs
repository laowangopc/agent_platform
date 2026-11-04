// Execute with the unified regression suite after all four modules are developed.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
function load(name){const source=fs.readFileSync(path.resolve(__dirname,'../src/'+name),'utf8');const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;const loaded={exports:{}};vm.runInNewContext('(function(module,exports){'+code+'\n})')(loaded,loaded.exports);return loaded.exports;}
const {dmnFrameDocument}=load('dmnFrame.ts');
test('editor document blocks outbound requests and uses an explicit inherited host origin',()=>{
 const doc=dmnFrameDocument('/assets/kie-dmn.js','test-channel','http://127.0.0.1:15173');
 assert.ok(doc.includes("connect-src 'none'"));assert.ok(doc.includes("object-src 'none'"));
 assert.ok(doc.includes('event.source!==parent'));assert.ok(doc.includes('event.origin!==hostOrigin'));
 assert.ok(doc.includes('hostOrigin="http://127.0.0.1:15173"'));
 assert.equal(doc.includes('location.origin'),false);
 assert.ok(doc.includes('script.src="/assets/kie-dmn.js"'));
});
test('script URL cannot inject executable markup into the frame transport',()=>{
 const doc=dmnFrameDocument('/assets/editor.js</script><script>alert(1)</script>','test-channel','http://127.0.0.1:15173');
 assert.equal(doc.includes('editor.js</script>'),false);
 assert.equal((doc.match(/<script>/g)||[]).length,1);
 assert.ok(doc.includes('\\u003c/script>'));
});
