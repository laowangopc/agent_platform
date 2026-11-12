/** Actual Chromium checks inside an owned networkless container. No generated Node code executes. */
import fs from 'node:fs/promises';
import path from 'node:path';
import http from 'node:http';
import {spawnSync} from 'node:child_process';
import {createRequire} from 'node:module';
const require=createRequire(process.env.UAP_PLAYWRIGHT_PACKAGE||'/deps/package.json');
const {chromium}=require('playwright');
const jobRoot=path.resolve(process.argv[2]),job=JSON.parse(await fs.readFile(path.join(jobRoot,'job.json'),'utf8'));
const source=path.join(jobRoot,'source'),out=path.join(jobRoot,'evidence');await fs.mkdir(out,{recursive:true});
const checks=[],consoleErrors=[],external=[],steps=[];const VERSION='uap-browser-checker/1.2.0';
const record=(name,status,location,description,evidence='initial.png')=>checks.push({name,status,location,description,evidence,checkerVersion:VERSION,source:'actual-browser-or-parser'});
const mime={'.html':'text/html','.css':'text/css','.js':'text/javascript','.svg':'image/svg+xml','.json':'application/json','.txt':'text/plain'};
const server=http.createServer(async(req,res)=>{
 try{const pathname=decodeURIComponent(new URL(req.url,'http://localhost').pathname).slice(1)||'index.html';const target=path.resolve(source,pathname);if(!target.startsWith(source+path.sep))throw new Error();const stat=await fs.lstat(target);if(!stat.isFile()||stat.isSymbolicLink())throw new Error();res.setHeader('Content-Type',mime[path.extname(target)]||'application/octet-stream');res.end(await fs.readFile(target));}catch{res.writeHead(404).end();}
});
await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const origin='http://127.0.0.1:'+server.address().port;
let browser;
try{
 for(const name of job.files.filter(n=>n.endsWith('.js'))){const result=spawnSync(process.execPath,['--check',path.join(source,name)],{timeout:5000,encoding:'utf8'});record('javascript-syntax',result.status===0?'PASS':'FAIL',name,result.status===0?'JavaScript parser accepted the source':String(result.stderr).slice(0,1000),'quality.json');}
 browser=await chromium.launch({headless:true,args:['--no-sandbox','--disable-dev-shm-usage']});
 const context=await browser.newContext({viewport:{width:1440,height:900},reducedMotion:'reduce',acceptDownloads:false});const page=await context.newPage();page.setDefaultTimeout(3500);
 page.on('pageerror',error=>consoleErrors.push(error.message));page.on('console',message=>{if(message.type()==='error')consoleErrors.push(message.text());});
 await page.route('**/*',route=>{const url=route.request().url();if(url.startsWith(origin+'/'))return route.continue();external.push(url.slice(0,500));return route.abort();});
 await page.goto(origin,{waitUntil:'networkidle',timeout:15000});await page.screenshot({path:path.join(out,'initial.png'),fullPage:false});
 record('meaningful-page',(await page.locator('body').innerText()).trim().length>40?'PASS':'FAIL','body','Meaningful rendered page content at 1440x900');
 const metrics=await page.evaluate(()=>{
  const css=getComputedStyle(document.documentElement),body=getComputedStyle(document.body),rectangles=[];
  const location=e=>e.id?'#'+e.id:e.tagName.toLowerCase()+(e.className&&typeof e.className==='string'?'.'+e.className.trim().split(/\s+/).slice(0,2).join('.'):'');
  const candidates=[...document.querySelectorAll('button,input,select,textarea,a')].filter(e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0&&getComputedStyle(e).visibility!=='hidden'});
  for(const e of candidates){const r=e.getBoundingClientRect();if(r.right>innerWidth+2||r.left< -2)rectangles.push({type:'overflow',selector:location(e),rect:{x:r.x,y:r.y,width:r.width,height:r.height}});if(r.top>=0&&r.bottom<=innerHeight&&r.left>=0&&r.right<=innerWidth&&!e.disabled){const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);if(hit!==e&&!e.contains(hit))rectangles.push({type:'occlusion',selector:location(e),occluder:hit?location(hit):null});}}
  const textIssues=[];for(const e of document.querySelectorAll('h1,h2,h3,p,label,th,td,button')){const rect=e.getBoundingClientRect(),style=getComputedStyle(e);if(!rect.width||!rect.height||style.visibility==='hidden'||rect.bottom<0||rect.top>innerHeight)continue;const nodes=[...e.childNodes].filter(n=>n.nodeType===Node.TEXT_NODE&&n.textContent.trim());for(const node of nodes){const range=document.createRange();range.selectNodeContents(node);for(const r of range.getClientRects()){if((r.right>rect.right+2||r.left<rect.left-2)&&!(style.textOverflow==='ellipsis'&&e.title))textIssues.push({selector:location(e),kind:'text-exceeds-layout-box',text:node.textContent.trim().slice(0,90),textRight:r.right,boxRight:rect.right});}}if(e.scrollHeight>e.clientHeight+2&&['hidden','clip'].includes(style.overflowY)&&!e.title)textIssues.push({selector:location(e),kind:'vertical-text-clipping'});}
  const headings=[...document.querySelectorAll('h1,h2,h3')].filter(e=>e.getBoundingClientRect().width>0).map(e=>({selector:location(e),rect:e.getBoundingClientRect().toJSON(),fontSize:getComputedStyle(e).fontSize,fontFamily:getComputedStyle(e).fontFamily}));
  const probe=document.createElement('span');document.body.append(probe);const expected={};for(const name of ['background','ink','accent','on-accent']){probe.style.color='var(--'+name+')';expected[name]=getComputedStyle(probe).color;}probe.style.fontFamily='var(--font-body)';expected.fontFamily=getComputedStyle(probe).fontFamily;probe.remove();
  const primary=document.querySelector('.primary'),cell=document.querySelector('td'),grid=document.querySelector('.board');
  return {viewport:{width:innerWidth,height:innerHeight},scrollWidth:document.documentElement.scrollWidth,rectangles,textIssues,headings,body:{fontFamily:body.fontFamily,color:body.color,backgroundColor:body.backgroundColor},expected,primary:primary?{background:getComputedStyle(primary).backgroundColor,color:getComputedStyle(primary).color,radius:getComputedStyle(primary).borderRadius}:null,cellPadding:cell?getComputedStyle(cell).paddingTop:null,gridGap:grid?getComputedStyle(grid).columnGap:null,tokens:Object.fromEntries([...css].filter(k=>k.startsWith('--')).map(k=>[k,css.getPropertyValue(k).trim()]))};
 });
 record('horizontal-overflow',metrics.scrollWidth<=1440?'PASS':'FAIL','html','Measured scrollWidth='+metrics.scrollWidth+' viewport=1440');
 record('controls-visible',metrics.rectangles.length?'FAIL':'PASS',metrics.rectangles[0]?.selector||'interactive-controls',metrics.rectangles.length?JSON.stringify(metrics.rectangles.slice(0,15)):'No offscreen horizontal controls or occluded controls in the initial viewport');
 record('text-clipping-overlap',metrics.textIssues.length?'FAIL':'PASS',metrics.textIssues[0]?.selector||'visible-text-layout',metrics.textIssues.length?JSON.stringify(metrics.textIssues.slice(0,12)):'Visible direct text ranges stay inside their layout boxes; no vertical text clipping','dom-metrics.json');
 for(const [key,expected] of Object.entries(job.tokens||{}))record('design-token',metrics.tokens['--'+key]===expected?'PASS':'FAIL',':root --'+key,'Expected '+expected+'; observed '+String(metrics.tokens['--'+key]),'dom-metrics.json');
 record('applied-body-tokens',metrics.body.backgroundColor===metrics.expected.background&&metrics.body.color===metrics.expected.ink&&metrics.body.fontFamily===metrics.expected.fontFamily?'PASS':'FAIL','body','Computed body background/text/font compared with actual resolved design tokens','dom-metrics.json');
 record('applied-primary-component',!metrics.primary?'NOT_APPLICABLE':metrics.primary.background===metrics.expected.accent&&metrics.primary.color===metrics.expected['on-accent']&&metrics.primary.radius===job.tokens.radius?'PASS':'FAIL','.primary',JSON.stringify(metrics.primary),'dom-metrics.json');
 record('applied-layout-density',metrics.cellPadding?metrics.cellPadding===job.tokens['cell-pad']?'PASS':'FAIL':metrics.gridGap?metrics.gridGap===job.tokens.gap?'PASS':'FAIL':'NOT_APPLICABLE',metrics.cellPadding?'td':'.board','Measured padding='+metrics.cellPadding+' grid gap='+metrics.gridGap,'dom-metrics.json');
 for(const selector of job.requiredSelectors||[]){try{record('template-component',await page.locator(selector).count()?'PASS':'FAIL',selector,'Template-required component exists','dom-metrics.json');}catch(error){record('template-component','FAIL',selector,error.message.slice(0,400));}}
 let observedError=false;
 if(await page.locator('#search').count()&&await page.locator('#empty').count()){
  const original=await page.locator('#search').inputValue();await page.locator('#search').fill('UAP-NO-MATCH-QUALITY-CHECK');const visible=await page.locator('#empty').isVisible();record('empty-state',visible?'PASS':'FAIL','#empty','Actual no-match search displays an empty state','empty.png');await page.screenshot({path:path.join(out,'empty.png'),fullPage:false});await page.locator('#search').fill(original);
 }else record('empty-state','NOT_APPLICABLE','.empty','This fixture has no separate empty-search region; core interactions are checked below');
 for(let i=0;i<(job.smokeSteps||[]).length;i++){
  const step=job.smokeSteps[i];try{
   const locator=page.locator(step.selector);
   if(step.action==='click')await locator.click();else if(step.action==='fill')await locator.fill(step.value);else if(step.action==='select')await locator.selectOption(String(step.value));else if(step.action==='check')await locator.setChecked(step.value===undefined?true:Boolean(step.value));
   else if(step.action==='assertText'){const actual=await locator.innerText();if(!actual.includes(step.value))throw new Error('Expected '+step.value+'; observed '+actual.slice(0,500));}
   else if(step.action==='assertCount'){const actual=await locator.count();if(actual!==step.value)throw new Error('Expected count '+step.value+'; observed '+actual);}
   else throw new Error('Unsupported smoke action');
   if(step.action==='assertText'&&/error|err/.test(step.selector))observedError=true;
   steps.push({...step,status:'PASS'});record('interaction-'+(i+1),'PASS',step.selector,step.action+(step.value!==undefined?': '+step.value:''),'after-interaction.png');
  }catch(error){steps.push({...step,status:'FAIL',error:error.message.slice(0,700)});record('interaction-'+(i+1),'FAIL',step.selector,error.message.slice(0,700),'failed-interaction.png');await page.screenshot({path:path.join(out,'failed-interaction.png'),fullPage:false});break;}
 }
 await page.screenshot({path:path.join(out,'after-interaction.png'),fullPage:false});
 await page.keyboard.press('Escape');await page.keyboard.press('Tab');const focus=await page.evaluate(()=>{const e=document.activeElement,c=getComputedStyle(e);return {element:e.tagName,outline:c.outlineStyle,width:c.outlineWidth,background:c.backgroundColor,color:c.color}});
 record('keyboard-focus',focus.element==='BODY'?'NOT_APPLICABLE':focus.outline!=='none'&&parseFloat(focus.width)>0?'PASS':'FAIL','document.activeElement',JSON.stringify(focus),'focus.png');await page.screenshot({path:path.join(out,'focus.png'),fullPage:false});
 const disabled=await page.locator('button:disabled').count();record('disabled-state',disabled?'PASS':'NOT_APPLICABLE','button:disabled',disabled?'Disabled controls exist and native browser activation is blocked':'No disabled control in this rendered state');
 record('error-state',job.layout==='form-detail'?observedError?'PASS':'NOT_RUN':'NOT_APPLICABLE','validation',observedError?'An actual error-text assertion passed':'No applicable error assertion was executed');
 record('console-errors',consoleErrors.length?'FAIL':'PASS','browser-console',consoleErrors.length?consoleErrors.join('\n').slice(0,1200):'No JavaScript or console errors');
 record('offline-local-resources',external.length?'FAIL':'PASS','browser-network',external.length?JSON.stringify(external):'All loaded requests used the job-local static origin; container has no external network');
 await fs.writeFile(path.join(out,'dom-metrics.json'),JSON.stringify({metrics,focus,steps,consoleErrors,external},null,2));
}catch(error){record('browser-execution','FAIL','browser',error.message.slice(0,1800));}
finally{if(browser)await browser.close();await new Promise(resolve=>server.close(resolve));}
const result={schemaVersion:'uap-quality/v1',checkerVersion:VERSION,kind:'actual-browser-and-static-parser',status:checks.some(c=>c.status==='FAIL')?'FAIL':'PASS',checks,smokeSteps:steps,viewport:[1440,900],modelSelfEvaluation:{status:'NOT_RUN',reason:'No model aesthetic score is fabricated'},externalRequests:external,consoleErrors};
await fs.writeFile(path.join(out,'quality.json'),JSON.stringify(result,null,2));console.log(JSON.stringify({status:result.status,checks:checks.length}));
