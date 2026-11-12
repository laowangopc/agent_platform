const {test}=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm'),ts=require('../node_modules/typescript');
const root=path.resolve(__dirname,'../src');
function load(name){const m={exports:{}};vm.runInNewContext('(function(module,exports,require){'+ts.transpileModule(fs.readFileSync(path.join(root,name+'.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})',{structuredClone})(m,m.exports,id=>load(id.slice(2)));return m.exports;}
const {formGuides,guideIssue}=load('formGuidance');
test('every editor entry declares a contract, schema form, deliberate custom values or technical source',()=>{
 let count=0;const missing=[];
 for(const file of fs.readdirSync(root).filter(p=>p.endsWith('.tsx'))){const source=ts.createSourceFile(file,fs.readFileSync(path.join(root,file),'utf8'),ts.ScriptTarget.ESNext,true,ts.ScriptKind.TSX);function walk(node){if((ts.isJsxOpeningElement(node)||ts.isJsxSelfClosingElement(node))&&node.tagName.getText(source)==='JsonEditor'){count++;const attrs=node.attributes.properties.filter(ts.isJsxAttribute),names=attrs.map(a=>a.name.getText(source));if(!['guide','guideList','listKind','renderForm','sourceOnly','valueMode'].some(k=>names.includes(k)))missing.push(file+':'+(source.getLineAndCharacterOfPosition(node.getStart(source)).line+1));for(const a of attrs)if(['guide','guideList'].includes(a.name.getText(source))&&a.initializer&&ts.isStringLiteral(a.initializer))assert.ok(formGuides[a.initializer.text],file+':'+a.initializer.text);}ts.forEachChild(node,walk);}walk(source);}
 assert.ok(count>=40);assert.deepEqual(missing,[]);
});
test('typed object lists validate actual child contracts without inserting text values or examples',()=>{
 const input={title:'资料整理',slides:[{title:'本次目标',bullets:['保留原文','第二条']}],custom:{zero:0,flag:false}},before=JSON.stringify(input);
 assert.equal(guideIssue(input,formGuides['tool-ppt']),undefined);assert.equal(JSON.stringify(input),before);
 assert.ok(guideIssue({slides:['标题不是对象']},formGuides['tool-ppt']));assert.ok(guideIssue({slides:[{}]},formGuides['tool-ppt']));
});
test('role lists preserve explicit empty deny and accept only their actual enumerated roles',()=>{
 const guide=formGuides['access-policy'];assert.equal(guideIssue({enabled:false,roles:[]},guide),undefined);assert.equal(guideIssue({enabled:true,roles:['ADMIN','REVIEWER']},guide),undefined);assert.ok(guideIssue({enabled:true,roles:['invented-role']},guide));
});
test('assertions allow structured expected values, zero, false and null',()=>{
 for(const expected of [0,false,null,{rows:[1,2]},['a','b']])assert.equal(guideIssue({path:'result.output',operator:'eq',expected},formGuides.assertion),undefined);
 assert.ok(guideIssue({operator:'exists'},formGuides.assertion));
});
test('source-only advanced views are confined to complete definitions with a separate main form',()=>{
 const expected={'PackageBindings.tsx':'完整安装声明','PackageWorkbench.tsx':'应用完整定义','DomainAssets.tsx':'业务能力完整定义','SopBuilder.tsx':'完整步骤定义'};
 for(const [file,label] of Object.entries(expected)){const text=fs.readFileSync(path.join(root,file),'utf8');assert.ok(text.includes('sourceOnly label="'+label+'"'));assert.ok(/AssetEditor|ParameterTargets|FlowBuilder|ReactFlow/.test(text),file);}
});
