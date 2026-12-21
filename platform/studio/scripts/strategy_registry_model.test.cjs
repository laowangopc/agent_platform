const {test}=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const ts=require('../node_modules/typescript');
const source=fs.readFileSync(path.resolve(__dirname,'../src/strategyRegistryModel.ts'),'utf8');
const loaded={exports:{}};
vm.runInNewContext('(function(module,exports){'+ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.CommonJS,target:ts.ScriptTarget.ES2022}}).outputText+'\n})')(loaded,loaded.exports);
const m=loaded.exports;
const version=(extra={})=>({strategyId:'wealth',version:'2.0.0',status:'DRAFT',owner:'alice',createdBy:'alice',review:{},signed:false,revision:1,...extra});
const list=value=>Array.from(value);

test('owner builder may submit a draft; another builder and a reviewer may not',()=>{
 assert.deepEqual(list(m.strategyActions(version(),{subject:'alice',roles:['BUILDER']})),['submit']);
 assert.deepEqual(list(m.strategyActions(version(),{subject:'bob',roles:['BUILDER']})),[]);
 assert.deepEqual(list(m.strategyActions(version(),{subject:'alice',roles:['REVIEWER']})),[]);
 assert.deepEqual(list(m.strategyActions(version(),{subject:'root',roles:['ADMIN']})),['submit']);
});

test('owner, creator and submitter cannot review, administrators included',()=>{
 const review=version({status:'REVIEW',owner:'alice',createdBy:'carol',review:{submittedBy:'dave'}});
 for(const subject of ['alice','carol','dave'])for(const roles of [['REVIEWER'],['ADMIN']])
  assert.ok(!list(m.strategyActions(review,{subject,roles})).includes('review'),subject+' '+roles);
 assert.deepEqual(list(m.strategyActions(review,{subject:'erin',roles:['REVIEWER']})),['review']);
 assert.deepEqual(list(m.strategyActions(review,{subject:'erin',roles:['BUILDER']})),[]);
});

test('only signed approved versions can be activated by an operator or administrator, not the active one',()=>{
 const approved=version({status:'APPROVED',signed:true});
 assert.deepEqual(list(m.strategyActions(approved,{subject:'op',roles:['OPERATOR']})),['activate']);
 assert.deepEqual(list(m.strategyActions(approved,{subject:'op',roles:['OPERATOR']},'2.0.0')),[]);
 assert.deepEqual(list(m.strategyActions({...approved,signed:false},{subject:'op',roles:['OPERATOR']})),[]);
 assert.deepEqual(list(m.strategyActions(approved,{subject:'alice',roles:['BUILDER']})),['retire']);
 assert.deepEqual(list(m.strategyActions(approved,{subject:'alice',roles:['BUILDER']},'2.0.0')),[],'the active version cannot be retired');
 assert.equal(m.canActivate({roles:['BUILDER','REVIEWER']}),false);
 assert.equal(m.canActivate({roles:['ADMIN']}),true);
 for(const status of ['REJECTED','RETIRED'])assert.deepEqual(list(m.strategyActions(version({status,signed:true}),{subject:'root',roles:['ADMIN']})),[]);
});

test('a legacy HMAC version is shown as such and cannot be activated; an Ed25519 one is offline-verifiable',()=>{
 const legacy=version({status:'APPROVED',signed:true,signatureAlgorithm:'HMAC-SHA256',offlineVerifiable:false});
 assert.deepEqual(list(m.strategyActions(legacy,{subject:'op',roles:['OPERATOR']})),[]);
 assert.deepEqual(list(m.strategyActions(legacy,{subject:'alice',roles:['BUILDER']})),['retire']);
 assert.equal(m.signatureLabel(legacy).text,'旧 HMAC 签名，需重新审批');
 const current=version({status:'APPROVED',signed:true,signatureAlgorithm:'Ed25519',offlineVerifiable:true});
 assert.deepEqual(list(m.strategyActions(current,{subject:'op',roles:['OPERATOR']})),['activate']);
 assert.equal(m.signatureLabel(current).text,'已签名（可离线核验）');
 assert.equal(m.signatureLabel(version()).text,'未签名');
});

test('after a key rotation: a retired-key version stays usable, an untrusted one must be approved again',()=>{
 const retired=version({status:'APPROVED',signed:true,signatureAlgorithm:'Ed25519',keyStatus:'retired'});
 assert.deepEqual(list(m.strategyActions(retired,{subject:'op',roles:['OPERATOR']})),['activate']);
 assert.equal(m.signatureLabel(retired).text,'旧密钥签名（过渡期内可用）');
 const untrusted=version({status:'APPROVED',signed:true,signatureAlgorithm:'Ed25519',keyStatus:'untrusted'});
 assert.deepEqual(list(m.strategyActions(untrusted,{subject:'op',roles:['OPERATOR']})),[]);
 assert.equal(m.signatureLabel(untrusted).text,'签名密钥已停用，需重新审批');
 assert.equal(m.signatureLabel(version({status:'APPROVED',signed:true,signatureAlgorithm:'Ed25519',keyStatus:'current'})).text,'已签名（可离线核验）');
});

test('rollback target is the active version rollbackTo only when that version is registered',()=>{
 const detail={activeVersion:'2.0.0',versions:[version({version:'1.0.0',status:'APPROVED'}),version({version:'2.0.0',status:'APPROVED',rollbackTo:'1.0.0'})]};
 assert.equal(m.rollbackTarget(detail).version,'1.0.0');
 assert.equal(m.rollbackTarget({...detail,activeVersion:'1.0.0'}),undefined);
 assert.equal(m.rollbackTarget({activeVersion:'2.0.0',versions:[version({version:'2.0.0',rollbackTo:'0.9.0'})]}),undefined);
 assert.equal(m.rollbackTarget(undefined),undefined);
});

test('register body carries only server-accepted keys and UTC instants',()=>{
 const from=new Date(Date.UTC(2026,11,1,0,0)),to=new Date(Date.UTC(2027,0,1,0,0));
 const local=d=>new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);
 const body=m.registerBody({source:'package',packageRef:'bank-product-recommendation@1.1.4',effectiveFrom:local(from),effectiveTo:local(to),rollbackTo:' 1.0.0 ',owner:''});
 assert.deepEqual(JSON.parse(JSON.stringify(body)),{fromPackage:{packageId:'bank-product-recommendation',version:'1.1.4'},effectiveFrom:'2026-12-01T00:00:00Z',effectiveTo:'2027-01-01T00:00:00Z',rollbackTo:'1.0.0'});
 assert.deepEqual(Object.keys(m.registerBody({source:'config',config:{id:'x',version:'1.0.0'},effectiveFrom:local(from),owner:'alice'})).toSorted(),['config','effectiveFrom','owner']);
 assert.throws(()=>m.registerBody({source:'package',packageRef:'',effectiveFrom:local(from)}),/已发布的应用/);
 assert.throws(()=>m.registerBody({source:'config',config:[],effectiveFrom:local(from)}),/策略配置/);
 assert.throws(()=>m.registerBody({source:'config',config:{},effectiveFrom:''}),/生效开始/);
 assert.throws(()=>m.registerBody({source:'config',config:{},effectiveFrom:local(to),effectiveTo:local(from)}),/晚于开始/);
 assert.throws(()=>m.instantFromLocal('not a time'),/时间格式/);
});

test('review body: rejection requires a reason, approval note is optional',()=>{
 assert.deepEqual(JSON.parse(JSON.stringify(m.reviewBody('approve','',3))),{expectedRevision:3,decision:'approve'});
 assert.deepEqual(JSON.parse(JSON.stringify(m.reviewBody('approve',' ok ',3))),{expectedRevision:3,decision:'approve',note:'ok'});
 assert.deepEqual(JSON.parse(JSON.stringify(m.reviewBody('reject','weights wrong',3))),{expectedRevision:3,decision:'reject',reason:'weights wrong'});
 assert.throws(()=>m.reviewBody('reject','  ',3),/原因/);
 assert.throws(()=>m.reviewBody('maybe','',3),/批准或退回/);
 assert.throws(()=>m.requiredText(' ','启用原因'),/请填写启用原因/);
});

test('person names come only from the detail people map; unknown subjects stay as recorded',()=>{
 const detail={people:{'usr-1':'TEST_ONLY 作者','usr-2':'  '}};
 assert.equal(m.personName(detail,'usr-1'),'TEST_ONLY 作者');
 assert.equal(m.personName(detail,'usr-2'),'usr-2');
 assert.equal(m.personName(detail,'free-text owner'),'free-text owner');
 assert.equal(m.personName(undefined,'usr-1'),'usr-1');
 assert.equal(m.personName(detail,''),'—');
 assert.equal(m.personName({people:{toString:'x'}},'toString'),'x');
});
