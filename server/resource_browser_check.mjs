import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL} from 'node:url';
const {chromium}=await import(pathToFileURL('/runtime/drawio-runtime/node_modules/playwright-core/index.mjs'));
const [root,out]=process.argv.slice(2),browser=await chromium.launch({executablePath:process.env.RESOURCE_CHROME,headless:true,args:['--no-sandbox']});
const checks=[],errors=[],network=[];
try{
 const ctx=await browser.newContext({viewport:{width:1440,height:1000},serviceWorkers:'block',reducedMotion:'reduce'});await ctx.route('**/*',r=>r.request().url().startsWith('file:')||r.request().url().startsWith('data:')?r.continue():(network.push(r.request().url()),r.abort()));const page=await ctx.newPage();page.on('pageerror',e=>errors.push(e.message));
 for(const width of [1440,768,390]){await page.setViewportSize({width,height:1000});await page.goto(pathToFileURL(path.join(root,'index.html')).href,{waitUntil:'load'});const body=await page.locator('body').innerText();const geometry=await page.evaluate(()=>({width:innerWidth,scroll:document.documentElement.scrollWidth,scale:getComputedStyle(document.querySelector('.qj')||document.body).transform}));checks.push({name:'Rendered '+width,pass:body.includes('TEST_ONLY')&&body.length>100&&geometry.scroll<=width,geometry});await page.screenshot({path:path.join(out,'preview-'+width+'.png'),fullPage:false});}
 await page.evaluate(()=>window.workbench.navigate('list'));await page.locator('button:visible').first().waitFor();checks.push({name:'Actual template navigation',pass:(await page.locator('body').innerText()).length>100});checks.push({name:'No external network',pass:network.length===0});checks.push({name:'No JavaScript error',pass:errors.length===0});
}finally{await browser.close();}
await fs.writeFile(path.join(out,'browser-quality.json'),JSON.stringify({status:checks.every(c=>c.pass)?'PASS':'FAIL',checks,errors,network,dataMode:'TEST_ONLY',engine:'Chromium',viewports:[1440,768,390]},null,2));
