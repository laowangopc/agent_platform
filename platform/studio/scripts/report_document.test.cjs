// Definitions only during DEVELOPMENT; execute with the concentrated regression suite.
const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
const source=fs.readFileSync(path.resolve(__dirname,'../src/reportDocument.ts'),'utf8');
const code=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText;
const loaded={exports:{}};
vm.runInNewContext('(function(module,exports){'+code+'\n})')(loaded,loaded.exports);
const {reportDocument,REPORT_PREFIX}=loaded.exports;

test('legacy HTML receives resource protection without modifying the stored original',()=>{
 const original='<html><head><style>p{color:#123}</style></head><body>历史报告</body></html>';
 const revision={html:original,digest:'immutable-original-digest'};
 const view=reportDocument(revision.html);
 assert.equal(view,REPORT_PREFIX+original);
 assert.deepEqual(revision,{html:original,digest:'immutable-original-digest'});
});

test('the resource policy follows a valid doctype and preserves its preamble',()=>{
 for(const preamble of ['<!doctype html>','\ufeff \n<!-- report header -->\n<!DOCTYPE HTML>',
  '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "about:legacy-compat">']){
  const original=preamble+'<html><body>报告</body></html>';
  assert.equal(reportDocument(original),preamble+REPORT_PREFIX+original.slice(preamble.length));
 }
});

test('an existing generated report is stable across repeated opening',()=>{
 const protected='<!doctype html>'+REPORT_PREFIX+'<html><body>报告</body></html>';
 assert.equal(reportDocument(protected),protected);
 assert.equal(reportDocument(reportDocument(protected)),protected);
});

test('untrusted active preambles never precede the injected resource policy',()=>{
 for(const original of ['<style>@import "https://example.invalid/a.css";</style><!doctype html>',
  '<img src="https://example.invalid/x"><!doctype html>',
  '<!doctype html PUBLIC "broken><img src=https://example.invalid/x>">']){
  assert.equal(reportDocument(original),REPORT_PREFIX+original);
 }
});

test('a permissive historical policy cannot replace the fixed policy',()=>{
 const original='<!doctype html><meta http-equiv="Content-Security-Policy" content="default-src *"><p>旧稿</p>';
 assert.ok(reportDocument(original).startsWith('<!doctype html>'+REPORT_PREFIX));
 assert.equal(reportDocument(original).slice(('<!doctype html>'+REPORT_PREFIX).length),original.slice('<!doctype html>'.length));
});
