import fs from 'node:fs/promises';
import path from 'node:path';
import {pathToFileURL,fileURLToPath} from 'node:url';
const {chromium}=await import(pathToFileURL('/runtime/drawio-runtime/node_modules/playwright-core/index.mjs'));
const [root,out]=process.argv.slice(2),axe=await fs.readFile('/runtime-incremental/incremental/axe-core/axe.min.js','utf8'),browser=await chromium.launch({executablePath:process.env.RESOURCE_CHROME,headless:true,args:['--no-sandbox']}),blocked=[],errors=[];
try{
 const ctx=await browser.newContext({viewport:{width:1280,height:900},serviceWorkers:'block',reducedMotion:'reduce'});
 await ctx.route('**/*',r=>{const url=r.request().url();if(url.startsWith('data:'))return r.continue();if(url.startsWith('file:')){const p=path.resolve(fileURLToPath(url));if(p===path.join(path.resolve(root),'index.html'))return r.continue();}blocked.push(url);return r.abort();});
 const page=await ctx.newPage();page.on('pageerror',e=>errors.push(e.message));await page.goto(pathToFileURL(path.join(root,'index.html')).href,{waitUntil:'load'});await page.evaluate(axe);
 const result=await page.evaluate(async()=>{const r=await axe.run(document,{runOnly:{type:'tag',values:['wcag2a','wcag2aa','wcag21aa','wcag22aa']}});return {axeVersion:axe.version,violations:r.violations,incomplete:r.incomplete,passes:r.passes.map(r=>({id:r.id,description:r.description})),timestamp:r.timestamp};});
 await page.screenshot({path:path.join(out,'accessibility-desktop.png')});await page.setViewportSize({width:390,height:844});await page.screenshot({path:path.join(out,'accessibility-mobile.png')});
 await fs.writeFile(path.join(out,'accessibility-report.json'),JSON.stringify({...result,blockedRequests:blocked,errors,network:'none',scripts:'disabled-by-CSP',scope:'Static supplied HTML/CSS; manual and interactive checks not performed'},null,2));if(errors.length)throw Error('Static page has a runtime error');
}finally{await browser.close();}
