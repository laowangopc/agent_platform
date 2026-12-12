const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
const source=fs.readFileSync(path.resolve(__dirname,'../src/accessModel.ts'),'utf8');
const loaded={exports:{}};
vm.runInNewContext('(function(module,exports){'+ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})')(loaded,loaded.exports);
const {platformAccess,workspaceDestination,uniqueErrorMessages,shouldShowCollectionEmpty}=loaded.exports;

test('an authenticated account without platform roles cannot enter either workspace',()=>{
 for(const identity of [undefined,null,{}, {roles:[]},{roles:null},{roles:'ADMIN'}]){
  assert.equal(platformAccess(identity).hasPlatformRole,false);
  assert.equal(workspaceDestination(identity,'business'),'unprovisioned');
  assert.equal(workspaceDestination(identity,'studio'),'unprovisioned');
 }
});

test('unknown roles, administrator-like names and external claims cannot grant platform access',()=>{
 const identity={displayName:'Administrator',username:'admin',roles:['SERVICE','SYSTEM','UNKNOWN','admin'],realm_access:{roles:['ADMIN']},resource_access:{studio:{roles:['BUILDER']}}};
 const access=platformAccess(identity);
 assert.equal(access.hasPlatformRole,false);assert.equal(access.canStudio,false);assert.equal(access.canMaintain,false);
 assert.equal(workspaceDestination(identity,'studio'),'unprovisioned');
});

for(const [role,studio,maintain] of [['ADMIN',true,true],['BUILDER',true,true],['OPERATOR',true,false],['REVIEWER',true,false],['BUSINESS_USER',false,false],['READER',false,false]]){
 test(role+' enters its permitted workspace without inventing extra role grants',()=>{
  const identity={roles:[role]},access=platformAccess(identity);
  assert.equal(access.hasPlatformRole,true);assert.equal(access.canStudio,studio);assert.equal(access.canMaintain,maintain);
  assert.deepEqual(Array.from(access.roles),[role]);
  assert.equal(workspaceDestination(identity,'business'),'business');
  assert.equal(workspaceDestination(identity,'studio'),studio?'studio':'business');
 });
}

test('OPERATOR alone enters the construction workbench only as strategy-only access, and only on request',()=>{
 const operator=platformAccess({roles:['OPERATOR']});
 assert.equal(operator.strategyOnly,true);assert.equal(operator.canMaintain,false);
 assert.equal(workspaceDestination({roles:['OPERATOR']}),'business');
 for(const roles of [['OPERATOR','REVIEWER'],['OPERATOR','BUILDER'],['ADMIN'],['REVIEWER'],['BUSINESS_USER'],['READER']])assert.equal(platformAccess({roles}).strategyOnly,false,roles.join('+'));
 assert.equal(platformAccess({roles:['BUSINESS_USER','READER']}).canStudio,false);
});

test('rechecking a role assignment changes the destination only after a fresh platform identity',()=>{
 const before={roles:[],displayName:'Admin'},after={roles:['BUILDER'],displayName:'Admin'};
 assert.equal(workspaceDestination(before,'studio'),'unprovisioned');
 assert.equal(workspaceDestination(after,'studio'),'studio');
 assert.equal(workspaceDestination({...after,roles:['READER','FUTURE_ROLE']},'studio'),'business');
 assert.equal(workspaceDestination({...after,roles:[]},'studio'),'unprovisioned');
});

test('concurrent access failures show one actionable message while distinct failures remain',()=>{
 const permission='当前账号没有此操作权限，请联系管理员。';
 assert.equal(uniqueErrorMessages([permission,permission]),permission);
 assert.equal(uniqueErrorMessages([' '+permission+' ',permission,'网络不稳定，请稍后重试。','']),permission+'；网络不稳定，请稍后重试。');
 assert.equal(uniqueErrorMessages([]),'');
});

test('an error or pending collection read does not become an empty-data claim',()=>{
 for(const state of ['idle','loading','error'])assert.equal(shouldShowCollectionEmpty(0,state),false);
 assert.equal(shouldShowCollectionEmpty(0,'loaded'),true);
 assert.equal(shouldShowCollectionEmpty(3,'loaded'),false);
});
