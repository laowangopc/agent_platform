import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
const stage=process.argv[2]||'demo';
const folder=`D:/CodexRuntime/yitong-universal-agent-platform/product-studio-integration/real-model/${stage}`;
const {chromium}=await import(pathToFileURL('D:/CodexRuntime/_shared-cache/npm/_npx/31e32ef8478fbf80/node_modules/playwright/index.mjs'));
const browser=await chromium.launch({channel:'msedge',headless:true});
const page=await browser.newPage({viewport:{width:1440,height:900}});page.setDefaultTimeout(6000);
const result={stage,status:'FAIL',scope:'REAL_MODEL_ARTIFACT_BUSINESS_AND_LONG_NAME_BOUNDARY',checks:[],failure:null,consoleErrors:[]};
page.on('pageerror',e=>result.consoleErrors.push(e.message));
try{
 await page.goto(`http://127.0.0.1:19444/${stage}/demo-source/index.html`);
 const rows=stage==='demo'?'#recordBody tr':'#visit-list [data-visit-row]';
 const count=await page.locator(rows).count();
 await page.locator('#openFormBtn').click();await page.locator('#fName').fill('   ');await page.locator('#submitBtn').click();
 assert.equal(await page.locator(rows).count(),count);assert.match(await page.locator('#nameErr').innerText(),/不能为空|必填|名称/);
 result.checks.push({name:'whitespace name rejected without creating record',status:'PASS'});
 await page.locator('#fName').fill('验收回访客户');await page.locator('#fOwner').fill('验收负责人');
 await page.locator('#submitBtn').click();await page.locator('#searchInput').fill('验收回访客户');
 assert.equal(await page.locator(rows).count(),1);result.checks.push({name:'create and search actual new record',status:'PASS'});
 await page.locator('[data-action="detail"]').click();assert.match(await page.locator('#detailPanel').innerText(),/验收回访客户/);
 assert.match(await page.locator('#detailPanel').innerText(),/验收负责人/);result.checks.push({name:'detail shows entered values',status:'PASS'});
 await page.locator('#backBtn').click();await page.locator('[data-action="mark"]').click();
 assert.match(await page.locator(rows).innerText(),/已回访/);result.checks.push({name:'mark visited changes actual row',status:'PASS'});
 if(stage!=='demo'){
  await page.locator('#status-filter').selectOption('pending');assert.equal(await page.locator(rows).count(),0);
  assert.match(await page.locator('#emptyTitle').innerText(),/无匹配/);
  await page.locator('#status-filter').selectOption('done');assert.equal(await page.locator(rows).count(),1);
  result.checks.push({name:'combined name/state filters and empty state',status:'PASS'});
  await page.locator('#status-filter').selectOption('all');
 }
 await page.screenshot({path:path.join(folder,'business-main-flow.png')});
 if(stage!=='demo'){
  await page.locator('#searchInput').fill('');await page.locator('#openFormBtn').click();
  const name='合成演示企业客户'.repeat(20);
  await page.locator('#fName').fill(name);await page.locator('#submitBtn').click();
  result.dimensions=await page.evaluate(()=>({viewport:innerWidth,width:document.documentElement.scrollWidth}));
  await page.screenshot({path:path.join(folder,'long-name-boundary.png')});
  assert(result.dimensions.width<=1442,`客户名称${name.length}字符新增后页面横向溢出：${result.dimensions.width}px > 1440px；countHint显示完整名称且white-space:nowrap`);
  result.checks.push({name:'long legitimate text has no page overflow',status:'PASS'});
 }
 assert.equal(result.consoleErrors.length,0);result.status='PASS';
}catch(e){result.failure={message:e.message,scope:'Actual desktop browser failure; preserve customer name data and all key checks',
 instruction:'Only repair layout wrapping/width; do not truncate stored client name or remove four business functions/state-filter checks.'};}
await fs.writeFile(path.join(folder,'browser-business-feedback.json'),JSON.stringify(result,null,2),'utf8');
await browser.close();console.log(JSON.stringify(result));if(result.status!=='PASS')process.exitCode=1;
