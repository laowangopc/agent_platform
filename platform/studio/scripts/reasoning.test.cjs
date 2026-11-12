const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const ts=require('typescript');
const vm=require('node:vm');
const React=require('react');
const {renderToStaticMarkup}=require('react-dom/server');

function component(file="ReasoningResult.tsx"){
 const filename=path.resolve(__dirname,'../src/',file);
 const source=ts.transpileModule(fs.readFileSync(filename,'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,jsx:ts.JsxEmit.ReactJSX,target:ts.ScriptTarget.ES2022}}).outputText;
 const module={exports:{}};
 const load=name=>name==='./ABoxEvidence'?{default:()=>null}:name==='./ControlGateResult'?{default:component('ControlGateResult.tsx')}:name==='./api'?{fileDownload:()=>Promise.resolve()}:name==='./display'?{statusLabel:value=>value,errorMessage:value=>value?.message||String(value)}:require(name);
 vm.runInNewContext('(function(require,module,exports){'+source+'\n})',{console})(load,module,module.exports);
 return module.exports.default;
}
test('unknown result does not render a false conclusion or fabricate a proof',()=>{
 const Result=component();const html=renderToStaticMarkup(React.createElement(Result,{record:{runId:'r',snapshotId:'s',status:'COMPLETED',result:{truth:'UNKNOWN',computeStatus:'COMPLETE',summary:'现有依据不足，结论未知',explanation:{status:'NOT_ENTAILED',justifications:[]}}},onError:()=>{}}));
 assert.match(html,/结论未知/);assert.doesNotMatch(html,/可证明不成立/);assert.match(html,/没有可证明结论/);
});
test('incomplete explanation keeps its partial state visible',()=>{
 const Result=component();const html=renderToStaticMarkup(React.createElement(Result,{record:{status:'PARTIAL',result:{truth:'TRUE',computeStatus:'COMPLETE',explanation:{status:'TIMEOUT'}}},onError:()=>{}}));assert.match(html,/部分完成/);assert.match(html,/本次结果不完整/);assert.match(html,/超时/);
});
test('source text stays escaped and does not become executable HTML',()=>{
 const Result=component();const html=renderToStaticMarkup(React.createElement(Result,{record:{status:'COMPLETED',result:{summary:'<script>alert(1)</script>',explanation:{status:'AVAILABLE',justifications:[]}}},onError:()=>{}}));assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<script>/);
});
