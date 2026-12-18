const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
const source=fs.readFileSync(path.resolve(__dirname,'../src/workspaceNavigation.ts'),'utf8');
const loaded={exports:{}};
vm.runInNewContext('(function(module,exports){'+ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})')(loaded,loaded.exports);
const {studioGroups,businessGroups,packageEditorSections,sectionForRoute,visibleWorkspaceGroups,studioRouteAllowed,businessTaskDetailStart,businessRouteAllowed,businessUserOnly}=loaded.exports;
const flatten=groups=>Array.from(groups.flatMap(g=>g.routes));
test('all 24 original construction routes plus the strategy registry remain reachable in one unambiguous task group',()=>{
 const original=['strategies','overview','packages','workbench','semantic','connections','knowledge','objects','application','runs','governance','ontologies','changes','assets','harness','system','design-assets','collaboration','analytics','metrics','schedules','assemblies','domain-profiles','semantic-mappings','execution'];
 const routes=flatten(studioGroups);assert.equal(new Set(routes).size,original.length);assert.deepEqual(routes.toSorted(),original.toSorted());
 assert.deepEqual(Array.from(studioGroups,g=>g.id),['start','capabilities','data','build','deliver','govern']);
 assert.ok(studioGroups.every(group=>group.routes.length<=7));
});
test('all business routes follow start, follow-up, review and delivery; no capability is dropped',()=>{
 const routes=flatten(businessGroups);assert.equal(new Set(routes).size,10);
 assert.deepEqual(Array.from(businessGroups[0].routes),['apps','assistant','collaboration','analytics']);
 assert.deepEqual(Array.from(businessGroups[1].routes),['tasks','changes','reconciliation']);
 assert.deepEqual(Array.from(businessGroups[2].routes),['approvals','evidence','reports']);
});
test('reviewer role retains its six construction routes plus the strategy registry review page and search cannot disclose other routes',()=>{
 const entries=flatten(studioGroups).filter(id=>studioRouteAllowed(id,{canMaintain:false,roles:['REVIEWER']})).map(id=>({id,label:id}));
 assert.deepEqual(entries.map(e=>e.id).toSorted(),['ontologies','assets','execution','system','domain-profiles','semantic-mappings','strategies'].toSorted());
 assert.deepEqual(Array.from(visibleWorkspaceGroups(studioGroups,entries,'packages')),[]);
 const visible=visibleWorkspaceGroups(studioGroups,entries);assert.equal(visible.reduce((n,g)=>n+g.entries.length,0),7);
 assert.ok(visible.every(group=>group.entries.length>0));
});
test('an OPERATOR-only account sees only the strategy registry and search cannot disclose other routes',()=>{
 const allowed=role=>flatten(studioGroups).filter(id=>studioRouteAllowed(id,{canMaintain:false,roles:role}));
 assert.deepEqual(allowed(['OPERATOR']),['strategies']);
 const entries=allowed(['OPERATOR']).map(id=>({id,label:id}));
 assert.deepEqual(Array.from(visibleWorkspaceGroups(studioGroups,entries,'packages')),[]);
 assert.deepEqual(Array.from(visibleWorkspaceGroups(studioGroups,entries),g=>g.id),['build']);
 assert.deepEqual(allowed(['OPERATOR','REVIEWER']).toSorted(),allowed(['REVIEWER']).toSorted(),'the union adds nothing beyond the reviewer routes');
 assert.deepEqual(allowed(['BUSINESS_USER','READER']),[]);
 assert.equal(flatten(studioGroups).every(id=>studioRouteAllowed(id,{canMaintain:true,roles:['OPERATOR']})),true);
});
test('search finds an entry by purpose, name or stable route key without changing group order',()=>{
 const entries=[{id:'assets',label:'智能体与技能',description:'维护指引和权限'},{id:'execution',label:'智能体执行',description:'调试运行'},{id:'packages',label:'领域应用包'}];
 assert.deepEqual(Array.from(visibleWorkspaceGroups(studioGroups,entries,' 调试 ')[0].entries,e=>e.id),['execution']);
 assert.equal(visibleWorkspaceGroups(studioGroups,entries,'不存在').length,0);
 assert.equal(visibleWorkspaceGroups(studioGroups,entries,'智能体')[0].entries.length,2);
 assert.equal(visibleWorkspaceGroups(studioGroups,entries,'PACKAGES')[0].entries[0].id,'packages');
});
test('all 15 package editing chapters retain one stage and an explicit next chapter',()=>{
 const routes=flatten(packageEditorSections);
 assert.deepEqual(routes.toSorted(),['metadata','objects','relationships','ontology','rules','mappings','skills','agents','actions','workflows','businessApp','pages','report','tests','source'].toSorted());
 assert.equal(new Set(routes).size,15);
 for(const id of routes)assert.ok(sectionForRoute(packageEditorSections,id));
 assert.equal(sectionForRoute(packageEditorSections,'unknown'),undefined);
});
test('task detail opens the relevant view without representing unknown or partial outcomes as success',()=>{
 assert.equal(businessTaskDetailStart({status:'WAITING_APPROVAL',artifactId:'a'}),'approval');
 assert.equal(businessTaskDetailStart({status:'COMPLETED',artifactId:'a'}),'result');
 for(const status of ['RUNNING','FAILED','UNKNOWN_EFFECT','PARTIAL','CREATED'])assert.equal(businessTaskDetailStart({status}),'progress');
 assert.equal(businessTaskDetailStart(undefined),'progress');
});
test('a BUSINESS_USER-only account sees apps, the assistant, read-only projects and self-service queries, its tasks, its change requests and reports; closed routes are hidden, not refused',()=>{
 const allowed=roles=>flatten(businessGroups).filter(id=>businessRouteAllowed(id,roles));
 assert.deepEqual(allowed(['BUSINESS_USER']),['apps','assistant','collaboration','analytics','tasks','changes','reconciliation','reports']);
 for(const closed of ['approvals','evidence'])assert.equal(businessRouteAllowed(closed,['BUSINESS_USER']),false,closed);
 const entries=allowed(['BUSINESS_USER']).map(id=>({id,label:id}));
 assert.deepEqual(Array.from(visibleWorkspaceGroups(businessGroups,entries),g=>g.id),['start','follow','results']);
 assert.ok(visibleWorkspaceGroups(businessGroups,entries).every(group=>group.entries.length>0));
 for(const roles of [['BUSINESS_USER','OPERATOR'],['BUSINESS_USER','READER'],['ADMIN'],['REVIEWER'],['OPERATOR']])assert.deepEqual(allowed(roles),flatten(businessGroups),roles.join());
 assert.equal(businessUserOnly(['BUSINESS_USER']),true);
 assert.equal(businessUserOnly(['BUSINESS_USER','READER']),false);
 assert.equal(businessUserOnly([]),false);
});
