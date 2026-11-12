import fs from 'node:fs/promises';
import {createServer} from 'node:http';
import {createHash} from 'node:crypto';
import {createHeadlessDataService} from 'file:///D:/CodexRuntime/bank-a31-completion-20261112/cloud-release/release/staging/server/data-service/headless.mjs';
const work='D:/CodexRuntime/yitong-universal-agent-platform/bank-all-customers-20261112';const expected=JSON.parse(await fs.readFile(work+'/BANK-ALL-CUSTOMERS-PACKAGE.json','utf8'));
await fs.copyFile(work+'/bank-data-all-customers.sqlite',work+'/bank-data-all-customers-http.sqlite');
const instance=createHeadlessDataService(work+'/bank-data-all-customers-http.sqlite');const server=createServer(instance.app);await new Promise(r=>server.listen(0,'127.0.0.1',r));const base='http://127.0.0.1:'+server.address().port+'/api/data/v1';let token;const receipts=[];
async function request(method,path,body,auth=true){const headers={'Content-Type':'application/json'};if(auth)headers.Authorization='Bearer '+token;const r=await fetch(base+path,{method,headers,body:body?JSON.stringify(body):undefined});const bytes=new Uint8Array(await r.arrayBuffer());const value=JSON.parse(new TextDecoder().decode(bytes));receipts.push({method,path,status:r.status,sha256:createHash('sha256').update(bytes).digest('hex'),bytes:bytes.length});return {status:r.status,value};}
let result;
try{
 const index=JSON.parse(await fs.readFile('D:/CodexRuntime/aliyun-fc-bank-data-20261112/latest-preparation.json','utf8'));const credential=JSON.parse(await fs.readFile(index.credential_file,'utf8'));
 const auth=await request('POST','/auth/token',{client_id:credential.client_id,client_secret:credential.client_secret,purpose:'用户授权的全部银行客户只读接入验证'},false);if(auth.status!==200)throw Error('Application authentication failed');token=auth.value.data.access_token;
 const access=await request('GET','/access-context');const ids=access.value.data.customers.map(x=>x.customer_id).sort();if(JSON.stringify(ids)!==JSON.stringify(expected.authorizedCustomerIds))throw Error('Expanded grant set differs from source customer directory');
 const list=await request('GET','/customers?limit=200');if(list.status!==200||list.value.data.length!==22)throw Error('Customer list not complete');
 const verified=[];
 for(const id of ids){const read=await request('GET','/customers/'+encodeURIComponent(id)+'?fields=id');if(read.status!==200||read.value.data.data.id!==id)throw Error('Customer read failed: '+id);verified.push(id);}
 for(const id of ['P3401000001','P3401000004']){const snap=await request('POST','/snapshot',{customer_id:id,entity_types:['customer','account','risk_assessment']});if(snap.status!==200)throw Error('Snapshot failed: '+id);for(const rows of Object.values(snap.value.data.entities))for(const row of rows)if(row.meta.customer_id&&row.meta.customer_id!==id)throw Error('Cross-customer record in snapshot');}
 const denied=await request('GET','/customers/P9999999999');if(denied.status!==404)throw Error('Unknown customer must return404: '+denied.status);
 const anonymous=await request('GET','/customers',undefined,false);if(anonymous.status!==401)throw Error('Anonymous read not denied');
 const write=await request('POST','/customers',{id:'should-never-write'});if(write.status!==403)throw Error('Write not denied');
 const sources=await request('GET','/sources');if(sources.status!==403)throw Error('Source administration scope changed');
 result={status:'PASS_AUTHORIZATION_PACKAGE_LOCAL_HTTP_ONLY',classification:'ACTUAL_STAGED_READ_ONLY_BANK_API_WITH_REUSED_APP_CREDENTIAL_NOT_CLOUD_DEPLOYMENT',authorizedCustomerCount:ids.length,customerListCount:list.value.data.length,verifiedCustomerIds:verified,isolatedSnapshotCustomers:['P3401000001','P3401000004'],anonymousStatus:anonymous.status,unknownCustomerStatus:denied.status,writeStatus:write.status,sourceAdministrationStatus:sources.status,credentialChanged:false,requests:receipts,cloudVerified:false};
}finally{server.closeAllConnections();await new Promise(r=>server.close(r));instance.close();}
await fs.writeFile(work+'/BANK-AUTHORIZATION-LOCAL-HTTP-ACCEPTANCE-R2.json',JSON.stringify(result,null,2));console.log(JSON.stringify({status:result.status,customers:result.authorizedCustomerCount,requests:receipts.length,cloudVerified:false}));
