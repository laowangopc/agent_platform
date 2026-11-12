// Acceptance-only browser. Does not add a production browser/runtime to UAP.
import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
import assert from 'node:assert/strict';
const stage=process.argv[2]||'demo';
const root='D:/CodexRuntime/yitong-universal-agent-platform/product-studio-integration/real-model';
const folder=path.join(root,stage);
const response=JSON.parse(await fs.readFile(path.join(folder,'response.json'),'utf8'));
const output=JSON.parse(response.answer);
const {chromium}=await import(pathToFileURL('D:/CodexRuntime/_shared-cache/npm/_npx/31e32ef8478fbf80/node_modules/playwright/index.mjs'));
const browser=await chromium.launch({channel:'msedge',headless:true});
const context=await browser.newContext({viewport:{width:1440,height:900}});
const page=await context.newPage();page.setDefaultTimeout(6000);
const report={stage,status:'FAIL',scope:'REAL_MODEL_ARTIFACT_BROWSER_ACCEPTANCE_ONLY',
 browser:'Playwright MS Edge; Browser plugin not available',url:`http://127.0.0.1:19444/${stage}/demo-source/index.html`,
 viewport:{width:1440,height:900},consoleErrors:[],externalRequests:[],checks:[],failure:null};
page.on('pageerror',e=>report.consoleErrors.push(e.message));
page.on('console',m=>{if(m.type()==='error')report.consoleErrors.push(m.text());});
await context.route('**/*',async route=>{
 if(route.request().url().startsWith(`http://127.0.0.1:19444/${stage}/demo-source/`))await route.continue();
 else{report.externalRequests.push(route.request().url());await route.abort();}
});
try{
 const response=await page.goto(report.url,{waitUntil:'networkidle'});assert(response.ok());
 report.title=await page.title();assert((await page.locator('body').innerText()).trim().length>50);
 report.checks.push({check:'identity-and-nonblank',status:'PASS'});
 await page.screenshot({path:path.join(folder,'desktop-initial.png')});
 await fs.writeFile(path.join(folder,'dom-before.txt'),await page.locator('body').innerText(),'utf8');
 for(const step of output.smokeSteps){
  const target=page.locator(step.selector);
  try{
   if(step.action==='click')await target.click();
   else if(step.action==='fill')await target.fill(step.value);
   else if(step.action==='select')await target.selectOption(step.value);
   else if(step.action==='check')await target.check();
   else if(step.action==='assertText')await page.waitForFunction(({selector,value})=>document.querySelector(selector)?.innerText.includes(value),{selector:step.selector,value:step.value},{timeout:5000});
   else if(step.action==='assertCount')await page.waitForFunction(({selector,value})=>document.querySelectorAll(selector).length===value,{selector:step.selector,value:step.value},{timeout:5000});
   else throw new Error('Unsupported smoke action');
  }catch(e){report.failedStep=step;throw e;}
  report.checks.push({...step,status:'PASS'});
 }
 report.dimensions=await page.evaluate(()=>({viewport:innerWidth,content:document.documentElement.scrollWidth}));
 assert(report.dimensions.content<=report.dimensions.viewport+2,'Desktop horizontal overflow');
 assert.equal(report.consoleErrors.length,0,'Console errors');assert.equal(report.externalRequests.length,0,'External dependencies');
 await page.screenshot({path:path.join(folder,'desktop-after-smoke.png')});
 report.status='PASS';
}catch(e){report.failure={message:e.message,failedStep:report.failedStep||null};await page.screenshot({path:path.join(folder,'desktop-failed.png')}).catch(()=>{});}
report.domControls=await page.locator('input,select,button,[role=dialog]').evaluateAll(es=>es.map(e=>({tag:e.tagName,id:e.id,text:(e.innerText||'').slice(0,80),placeholder:e.getAttribute('placeholder'),type:e.getAttribute('type')})));
await fs.writeFile(path.join(folder,'dom-after.txt'),await page.locator('body').innerText(),'utf8');
await fs.writeFile(path.join(folder,'browser-feedback.json'),JSON.stringify(report,null,2),'utf8');
await browser.close();console.log(JSON.stringify({stage,status:report.status,checks:report.checks.length,failure:report.failure,evidence:folder}));
if(report.status!=='PASS')process.exitCode=1;
