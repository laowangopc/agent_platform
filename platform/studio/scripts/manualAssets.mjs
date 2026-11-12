import fs from 'node:fs';
import path from 'node:path';
import {createHash} from 'node:crypto';
import ts from 'typescript';
import {designTokensCSS} from '../designSystem.mjs';
import {manualChapterByWorkspace} from '../manualSections.mjs';
import {manualArchive} from './manualArchive.mjs';

const escape=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;').replaceAll("'",'&#39;');
function workspacePages(root){
 const found={studio:new Set(),business:new Set()};
 for(const [workspace,file,names] of [['studio','App.tsx',['navigation','extraNavigation','executionNavigation']],['business','BusinessPortal.tsx',['tabs']]]){
  const parsed=ts.createSourceFile(file,fs.readFileSync(path.join(root,'src',file),'utf8'),ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
  function rows(node){if(ts.isArrayLiteralExpression(node)&&node.elements.length>=2&&ts.isStringLiteral(node.elements[0])&&ts.isStringLiteral(node.elements[1])){found[workspace].add(node.elements[1].text);return;}ts.forEachChild(node,rows);}
  function visit(node){if(ts.isVariableDeclaration(node)&&ts.isIdentifier(node.name)&&names.includes(node.name.text)&&node.initializer)rows(node.initializer);else ts.forEachChild(node,visit);}
  visit(parsed);
 }
 for(const workspace of ['studio','business']){
  const mapped=new Set(Object.keys(manualChapterByWorkspace[workspace]));
  if(!found[workspace].size||[...found[workspace]].some(title=>!mapped.has(title))||[...mapped].some(title=>!found[workspace].has(title)))throw Error('Workspace menu/manual chapter bindings differ: '+workspace);
 }
 return found;
}
function inline(value){
 const pattern=/`([^`]+)`|\*\*([^*]+)\*\*|\[([^\]]+)\]\(([^)]+)\)|https?:\/\/[^\s<>]+/g;
 let result='',start=0;
 for(const match of value.matchAll(pattern)){
  result+=escape(value.slice(start,match.index));
  if(match[1]!==undefined)result+='<code>'+escape(match[1])+'</code>';
  else if(match[2]!==undefined)result+='<strong>'+escape(match[2])+'</strong>';
  else{
   const label=match[3]??match[0],href=match[4]??match[0];
   // Source-only local paths remain readable text; only real web/chapter links are clickable.
   result+=/^(https?:\/\/|#[a-z0-9-]+$)/i.test(href)?'<a href="'+escape(href)+'" rel="noopener noreferrer">'+escape(label)+'</a>':escape(label)+' <code>'+escape(href)+'</code>';
  }
  start=match.index+match[0].length;
 }
 return result+escape(value.slice(start));
}
function render(lines,images){
 const html=[];let i=0;
 const cells=line=>line.trim().replace(/^\||\|$/g,'').split('|').map(x=>x.trim());
 while(i<lines.length){
  const line=lines[i];if(!line.trim()){i++;continue;}
  const image=line.match(/^!\[([^\]]+)\]\((manual-images\/[a-z0-9-]+\.png)\)\s*$/);
  if(image){const entry=images.get(image[2]);if(!entry)throw Error('Unregistered manual screenshot: '+image[2]);html.push('<figure class="manual-figure" data-figure-id="'+escape(entry.id)+'"><button type="button" class="manual-figure-open" aria-label="放大'+escape(image[1])+'"><img src="'+escape(image[2])+'" width="'+entry.width+'" height="'+entry.height+'" loading="lazy" decoding="async" alt="'+escape(image[1])+'"></button><figcaption>'+escape(image[1])+'</figcaption></figure>');i++;continue;}
  if(/^\|/.test(line)&&/^\|?[\s:|-]+\|?\s*$/.test(lines[i+1]||'')){
   const headers=cells(line),rows=[];i+=2;
   while(i<lines.length&&/^\|/.test(lines[i]))rows.push(cells(lines[i++]));
   if(rows.some(row=>row.length!==headers.length))throw Error('Manual table has an inconsistent column count');
   html.push('<div class="manual-table" tabindex="0" role="region" aria-label="'+escape(headers.join('、'))+'"><table><thead><tr>'+headers.map(v=>'<th scope="col">'+inline(v)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(row=>'<tr>'+row.map(v=>'<td>'+inline(v)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>');continue;
  }
  if(/^```/.test(line)){const code=[];i++;while(i<lines.length&&!/^```/.test(lines[i]))code.push(lines[i++]);i++;html.push('<pre><code>'+escape(code.join('\n'))+'</code></pre>');continue;}
  if(/^(?:\d+\.\s|[-*]\s)/.test(line)){
   const ordered=/^\d+\.\s/.test(line),start=ordered?Number(line.match(/^(\d+)/)[1]):1,items=[],test=ordered?/^\d+\.\s/:/^[-*]\s/;
   while(i<lines.length&&test.test(lines[i]))items.push(lines[i++].replace(test,''));
   const tag=ordered?'ol':'ul';html.push('<'+tag+(ordered?' start="'+start+'"':'')+'>'+items.map(v=>'<li>'+inline(v)+'</li>').join('')+'</'+tag+'>');continue;
  }
  if(/^####\s/.test(line)){html.push('<h3>'+inline(line.replace(/^####\s/,''))+'</h3>');i++;continue;}
  if(/^>\s?/.test(line)){const items=[];while(i<lines.length&&/^>/.test(lines[i]))items.push(lines[i++].replace(/^>\s?/,''));html.push('<blockquote>'+inline(items.join(' '))+'</blockquote>');continue;}
  if(/^---\s*$/.test(line)){html.push('<hr>');i++;continue;}
  const paragraph=[line];i++;while(i<lines.length&&lines[i].trim()&&!/^(?:!\[|\||\d+\.\s|[-*]\s|#{2,4}\s|```|>)/.test(lines[i]))paragraph.push(lines[i++]);
  html.push('<p>'+inline(paragraph.join(' '))+'</p>');
 }
 return html.join('\n');
}

const stylesheet=`${designTokensCSS}
*{box-sizing:border-box}body{margin:0;color:var(--text);background:var(--frame);font:14px/1.8 var(--font)}button,input,select{font:inherit}a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}button,a,input,select{touch-action:manipulation}:focus-visible{outline:2px solid var(--accent);outline-offset:3px}button{cursor:pointer}header{display:flex;align-items:center;justify-content:space-between;gap:24px;min-height:80px;padding:16px 28px;border-bottom:1px solid var(--border)}header h1{font-size:22px;line-height:1.4;margin:0}header p{margin:4px 0 0;color:var(--muted);font-size:12px}.manual-actions{display:flex;gap:12px;flex:none}.manual-actions a{display:inline-flex;align-items:center;min-height:40px;padding:0 14px;border:1px solid var(--control);border-radius:8px;background:var(--surface);color:var(--text)}.manual-shell{display:grid;grid-template-columns:264px minmax(0,1fr);height:calc(100dvh - 88px);gap:12px;padding:12px}.manual-sidebar{padding:16px 12px;min-width:0;overflow:auto}.manual-sidebar input,.manual-sidebar select{width:100%;height:40px;border:1px solid var(--control);border-radius:8px;background:var(--surface);padding:0 12px;color:var(--text)}.manual-search-label{display:block;font-size:12px;color:var(--muted);margin-bottom:6px}.manual-search-result{font-size:12px;color:var(--muted);min-height:20px;margin:6px 0}.manual-sidebar details{margin:8px 0}.manual-sidebar summary{cursor:pointer;font-weight:600;padding:8px 6px}.manual-sidebar button{display:block;width:100%;min-height:36px;padding:8px 12px;margin:2px 0;text-align:left;background:transparent;border:0;border-radius:8px;color:var(--muted);font-size:13px;line-height:1.6}.manual-sidebar button:hover{background:var(--raised);color:var(--accent)}.manual-sidebar button[aria-current=page]{background:var(--active);color:var(--accent);font-weight:500}.manual-mobile-topic{display:none}.manual-content{overflow:auto;min-width:0;border:1px solid var(--border);border-radius:14px;background:var(--surface);padding:32px clamp(24px,4vw,64px);scrollbar-gutter:stable}.manual-content section{max-width:1040px;margin:0 auto}.manual-content h2{font-size:24px;font-weight:600;line-height:1.5;margin:0 0 24px}.manual-content h3{font-size:18px;margin:28px 0 12px}.manual-content p{margin:0 0 16px}.manual-content ol,.manual-content ul{padding-left:24px;margin:0 0 24px}.manual-content li+li{margin-top:10px}.manual-content code{font:12px/1.6 var(--mono);background:var(--raised);padding:2px 4px;border-radius:4px;overflow-wrap:anywhere}.manual-content pre{white-space:pre-wrap;background:var(--raised);padding:16px;border-radius:8px;overflow-wrap:anywhere}.manual-table{max-width:100%;overflow:auto;margin:18px 0 24px;overscroll-behavior-x:contain}.manual-table table{border-collapse:collapse;width:100%;min-width:420px;font-size:13px;text-align:left}.manual-table th{background:var(--raised);color:var(--muted);font-weight:500}.manual-table td,.manual-table th{padding:12px 14px;border-bottom:1px solid var(--rule);vertical-align:top;overflow-wrap:anywhere}.manual-content blockquote{margin:16px 0;padding:12px 16px;border-left:3px solid var(--accent);background:var(--raised)}.manual-pager{display:flex;justify-content:space-between;gap:12px;max-width:1040px;margin:32px auto 0;padding-top:20px;border-top:1px solid var(--border)}.manual-pager button{min-height:40px;border:1px solid var(--control);border-radius:8px;background:var(--surface);padding:0 16px;color:var(--text)}.manual-pager button:disabled{background:var(--disabled-bg);color:var(--disabled-text);cursor:not-allowed}.manual-version{max-width:1040px;margin:28px auto 0;font-size:12px;color:var(--muted)}.manual-version summary{cursor:pointer}.manual-version code{font-size:11px;overflow-wrap:anywhere}.manual-skip{position:absolute;top:-80px;left:12px;z-index:2;padding:8px 16px;background:var(--surface)}.manual-skip:focus{top:8px}[hidden]{display:none!important}
@media(max-width:800px){header{min-height:0;padding:14px 18px;align-items:flex-start;gap:12px}header h1{font-size:19px}.manual-actions{gap:6px}.manual-actions a{min-height:44px;padding:0 10px;font-size:12px}.manual-shell{display:flex;flex-direction:column;height:calc(100dvh - 88px);padding:0;gap:0}.manual-sidebar{overflow:visible;flex:none;padding:12px 18px;border-bottom:1px solid var(--border)}.manual-sidebar nav{display:none}.manual-search-result{margin:3px 0}.manual-mobile-topic{display:block;height:44px!important}.manual-sidebar input{height:44px}.manual-content{flex:1;min-height:0;border:0;border-radius:0;padding:24px 20px}.manual-content h2{font-size:21px;margin-bottom:20px}.manual-content p,.manual-content li{overflow-wrap:anywhere}.manual-pager button{min-height:44px}.manual-version{margin-top:20px}}
@media print{body{background:white}header{display:block;border-bottom:1px solid #bbb}.manual-actions,.manual-sidebar,.manual-pager,.manual-version,.manual-skip{display:none!important}.manual-shell{display:block;height:auto}.manual-content{display:block;overflow:visible;border:0;padding:0}.manual-content section[hidden]{display:block!important}.manual-content section{break-inside:auto;margin-top:28px}.manual-table{overflow:visible}.manual-table table{min-width:0}.manual-table tr{break-inside:avoid}}
`;
const readerScript=`(()=>{
 const topics=Array.from(document.querySelectorAll('[data-manual-topic]')),buttons=Array.from(document.querySelectorAll('[data-manual-target]')),picker=document.getElementById('manual-topic'),search=document.getElementById('manual-search'),result=document.getElementById('manual-search-result'),content=document.getElementById('manual-content');
 const ids=new Set(topics.map(n=>n.id));let chosen='';
 function select(id,focus=false){if(!ids.has(id))id=topics.find(n=>n.id==='section-0-1')?.id||topics[0].id;chosen=id;for(const n of topics)n.hidden=n.id!==id;for(const button of buttons){if(button.dataset.manualTarget===id){button.setAttribute('aria-current','page');button.closest('details').open=true;}else button.removeAttribute('aria-current');}picker.value=id;content.scrollTop=0;document.getElementById('manual-previous').disabled=topics[0].id===id;document.getElementById('manual-next').disabled=topics.at(-1).id===id;const heading=document.getElementById(id).querySelector('h2');document.title=heading.textContent+' · 本元操作手册';if(focus)heading.focus({preventScroll:true});}
 function fromHash(focus){let id='';try{id=decodeURIComponent(location.hash.slice(1));}catch{}if(id==='manual-content'){content.focus();return;}select(id,focus);}
 for(const button of buttons)button.addEventListener('click',()=>{if(chosen===button.dataset.manualTarget)select(chosen,true);else location.hash=button.dataset.manualTarget;});
 picker.addEventListener('change',()=>{location.hash=picker.value;});
 for(const [id,delta] of [['manual-previous',-1],['manual-next',1]])document.getElementById(id).addEventListener('click',()=>{const next=topics[topics.findIndex(n=>n.id===chosen)+delta];if(next)location.hash=next.id;});
 search.addEventListener('input',()=>{const q=search.value.trim().toLocaleLowerCase('zh-CN');let matches=0;for(const button of buttons){const topic=document.getElementById(button.dataset.manualTarget),found=!q||topic.textContent.toLocaleLowerCase('zh-CN').includes(q);button.hidden=!found;const option=picker.querySelector('[value="'+button.dataset.manualTarget+'"]');if(option)option.hidden=!found;if(found)matches++;}for(const group of document.querySelectorAll('.manual-sidebar nav details')){group.hidden=!Array.from(group.querySelectorAll('button')).some(n=>!n.hidden);if(q&&!group.hidden)group.open=true;}result.textContent=q?(matches?'找到 '+matches+' 个章节':'没有匹配章节，请换个关键词。'):'';});
 addEventListener('hashchange',()=>fromHash(true));fromHash(false);
 const header=document.querySelector('header'),shell=document.querySelector('.manual-shell');new ResizeObserver(()=>{shell.style.height='calc(100dvh - '+header.getBoundingClientRect().height+'px)';}).observe(header);
 const viewer=document.getElementById('manual-image-viewer'),viewerImage=document.getElementById('manual-viewer-image'),viewerTitle=document.getElementById('manual-viewer-title');let opener;
 for(const button of document.querySelectorAll('.manual-figure-open'))button.addEventListener('click',()=>{opener=button;const image=button.querySelector('img');viewerImage.src=image.currentSrc||image.src;viewerImage.alt=image.alt;viewerTitle.textContent=image.alt;viewer.showModal();});
 document.getElementById('manual-viewer-close').addEventListener('click',()=>viewer.close());viewer.addEventListener('close',()=>opener?.focus());
})();`;

const imageStyle=`.manual-figure{margin:22px 0 28px;break-inside:avoid}.manual-figure-open{display:block;max-width:100%;width:100%;padding:0;border:1px solid var(--border);border-radius:10px;background:var(--surface);overflow:hidden;text-align:center;cursor:zoom-in}.manual-figure img{display:block;width:auto;height:auto;max-width:100%;max-height:820px;margin:0 auto}.manual-figure figcaption{font-size:12px;line-height:1.8;color:var(--muted);margin-top:10px}.manual-actions{flex-wrap:wrap}.manual-image-viewer{max-width:calc(100vw - 32px);max-height:calc(100dvh - 32px);border:1px solid var(--border);border-radius:14px;padding:20px;background:var(--surface);color:var(--text)}.manual-image-viewer::backdrop{background:#172b3a80}.manual-viewer-bar{position:sticky;top:-20px;display:flex;align-items:center;justify-content:space-between;gap:24px;padding:12px 0;background:var(--surface)}.manual-viewer-bar h2{font-size:15px;margin:0}.manual-viewer-bar button{flex:none;min-height:40px;padding:0 14px;border:1px solid var(--control);border-radius:8px;background:var(--surface);color:var(--text)}.manual-image-viewer img{display:block;max-width:100%;height:auto}.manual-offline-note{font-size:12px;color:var(--muted);margin:8px 0}.manual-inline-download[hidden]{display:none!important}@media(max-width:800px){header{flex-wrap:wrap}.manual-actions{gap:6px}.manual-actions a{font-size:11px;min-height:40px}.manual-figure{margin-block:18px}.manual-figure img{max-height:none}}@media print{.manual-image-viewer,.manual-offline-note{display:none!important}.manual-figure img{max-height:180mm;max-width:170mm}.manual-figure-open{border:0}.manual-figure{break-inside:avoid}}`;

export function buildManualAssets(root,{requirePdf=true}={}){
 const pages=workspacePages(root);
 const manualPath=path.resolve(root,'../docs/操作手册-业务人员与平台管理员.md'),raw=fs.readFileSync(manualPath),source=raw.toString('utf8');
 if(source.includes('\uFFFD'))throw Error('Manual is not readable UTF-8');
 const version=source.match(/^\| 文档版本 \| ([^|]+) \|$/m)?.[1].trim(),updated=source.match(/^\| 更新日期 \| ([^|]+) \|$/m)?.[1].trim(),title=source.match(/^# (.+)$/m)?.[1];
 if(!version||!updated||!title)throw Error('Manual is missing version, date or title');
 const imageRoot=path.resolve(root,'../docs/manual-images'),imageManifestPath=path.join(imageRoot,'manifest.json'),imageManifest=JSON.parse(fs.readFileSync(imageManifestPath,'utf8')),images=new Map(),imageAssets=[];
 for(const entry of imageManifest.images){
  if(!/^manual-images\/[a-z0-9-]+\.png$/.test(entry.path)||images.has(entry.path))throw Error('Invalid manual screenshot identity');
  const file=path.resolve(path.dirname(imageRoot),entry.path);if(!file.startsWith(imageRoot+path.sep)||fs.lstatSync(file).isSymbolicLink())throw Error('Screenshot path escaped source');
  const bytes=fs.readFileSync(file);if(createHash('sha256').update(bytes).digest('hex')!==entry.sha256||bytes.length!==entry.bytes||bytes.toString('hex',0,8)!=='89504e470d0a1a0a'||bytes.readUInt32BE(16)!==entry.width||bytes.readUInt32BE(20)!==entry.height)throw Error('Manual screenshot changed without a matching manifest: '+entry.path);
  images.set(entry.path,entry);imageAssets.push({fileName:'manual/'+entry.path,source:bytes});
 }
 const groups=[{id:'introduction',title:'版本与范围',topics:[]}],topics=[];let group=groups[0],current={id:'manual-introduction',title:'版本与适用范围',group:group.id,lines:[]};topics.push(current);group.topics.push(current);
 for(const line of source.split(/\r?\n/)){
  if(/^#\s/.test(line))continue;
  const heading=line.match(/^(#{2,3}) (\d+(?:\.\d+)*)\.?(?:\s+)(.+)$/);
  if(heading){
   if(heading[1]==='##'){group={id:'group-'+heading[2].replaceAll('.','-'),title:heading[3],topics:[]};groups.push(group);}
   current={id:'section-'+heading[2].replaceAll('.','-'),title:heading[2]+' '+heading[3],group:group.id,lines:[]};topics.push(current);group.topics.push(current);
  }else current.lines.push(line);
 }
 for(let index=topics.length-1;index>=0;index--)if(!topics[index].lines.some(line=>line.trim())){const topic=topics[index];groups.find(g=>g.id===topic.group).topics=groups.find(g=>g.id===topic.group).topics.filter(t=>t!==topic);topics.splice(index,1);}
 const ids=new Set(topics.map(t=>t.id));if(ids.size!==topics.length)throw Error('Duplicate manual chapter IDs');
 for(const entries of Object.values(manualChapterByWorkspace))for(const chapter of Object.values(entries))if(!ids.has('section-'+chapter.replaceAll('.','-')))throw Error('Help points to a missing manual chapter: '+chapter);
 const references=[...source.matchAll(/^!\[([^\]]+)\]\((manual-images\/[a-z0-9-]+\.png)\)/gm)].map(match=>match[2]);
 if(references.length!==images.size||new Set(references).size!==images.size||references.some(name=>!images.has(name)))throw Error('Manual screenshot references and manifest differ');
 const digest=createHash('sha256').update(raw).digest('hex'),imageManifestSha256=createHash('sha256').update(fs.readFileSync(imageManifestPath)).digest('hex');
 const manifest={version,updated,title,source:'docs/操作手册-业务人员与平台管理员.md',sourceSha256:digest,sourceBytes:raw.length,imageManifestSha256,images:imageManifest.images,chapters:topics.map(({id,title,group})=>({id,title,group})),workspacePages:Object.fromEntries(Object.entries(pages).map(([workspace,entries])=>[workspace,[...entries]])),helpChapterByWorkspace:manualChapterByWorkspace};
 const nav=groups.map(g=>'<details'+(g.id==='group-0'?' open':'')+'><summary>'+escape(g.title)+'</summary>'+g.topics.map(t=>'<button type="button" data-manual-target="'+t.id+'" aria-controls="'+t.id+'">'+escape(t.title)+'</button>').join('')+'</details>').join('');
 const options=groups.map(g=>'<optgroup label="'+escape(g.title)+'">'+g.topics.map(t=>'<option value="'+t.id+'">'+escape(t.title)+'</option>').join('')+'</optgroup>').join('');
 const sections=topics.map(t=>'<section id="'+t.id+'" data-manual-topic aria-labelledby="'+t.id+'-heading" hidden><h2 tabindex="-1" id="'+t.id+'-heading">'+escape(t.title)+'</h2>'+render(t.lines,images)+'</section>').join('');
 const html='<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light"><link rel="icon" type="image/svg+xml" href="../favicon.svg"><meta name="manual-version" content="'+escape(version)+'"><title>'+escape(title)+'</title><link rel="stylesheet" href="styles.css"></head><body><a class="manual-skip" href="#manual-content">跳到正文</a><header><div><h1>'+escape(title)+'</h1><p>版本 '+escape(version)+' · 更新于 '+escape(updated)+'</p></div><div class="manual-actions"><a href="manual.md" download="本元通用智能体平台操作手册-v'+escape(version)+'.md">下载手册</a></div></header><div class="manual-shell"><aside class="manual-sidebar"><label class="manual-search-label" for="manual-search">搜索手册</label><input type="search" id="manual-search" autocomplete="off"><p class="manual-search-result" id="manual-search-result" role="status" aria-live="polite"></p><select id="manual-topic" class="manual-mobile-topic" aria-label="选择手册章节">'+options+'</select><nav aria-label="手册章节">'+nav+'</nav></aside><main class="manual-content" id="manual-content" tabindex="-1">'+sections+'<div class="manual-pager"><button id="manual-previous" type="button">上一章</button><button id="manual-next" type="button">下一章</button></div><details class="manual-version"><summary>版本信息</summary><p>原文与在线手册随同一前端版本生成。原文校验码：<code>'+digest+'</code></p></details></main></div><script src="reader.js" defer></script></body></html>';
 const viewer='<dialog id="manual-image-viewer" class="manual-image-viewer" aria-labelledby="manual-viewer-title"><div class="manual-viewer-bar"><h2 id="manual-viewer-title"></h2><button id="manual-viewer-close" type="button">关闭大图</button></div><img id="manual-viewer-image" alt=""></dialog>';
 const pdfPath=path.resolve(root,'../docs/manual-downloads/manual.pdf'),pdfMeta=path.resolve(root,'../docs/manual-downloads/pdf-manifest.json'),downloads=[];
 if(requirePdf){const info=JSON.parse(fs.readFileSync(pdfMeta,'utf8')),pdf=fs.readFileSync(pdfPath);if(info.sourceSha256!==digest||info.imageManifestSha256!==imageManifestSha256||info.pdfSha256!==createHash('sha256').update(pdf).digest('hex')||info.pdfBytes!==pdf.length||pdf.toString('ascii',0,5)!=='%PDF-')throw Error('Regenerate the illustrated PDF after manual or screenshot changes');manifest.pdf=info;downloads.push({fileName:'manual/manual.pdf',source:pdf});}
 const titleActions='<a href="manual.pdf" download="本元操作手册-v'+escape(version)+'-图文版.pdf">下载PDF</a><a href="offline.html" download="本元操作手册-v'+escape(version)+'-离线图文版.html">离线HTML</a><a href="manual-bundle.zip" download="本元操作手册-v'+escape(version)+'-完整图文包.zip">完整图文包</a>';
 const online=html.replace(/<a href="manual\.md" download="[^"]+">下载手册<\/a>/,titleActions).replace('<script src="reader.js" defer></script>',viewer+'<script src="reader.js" defer></script>');
 let offline=online.replace('<link rel="stylesheet" href="styles.css">','<style>'+stylesheet+imageStyle+'</style>').replace('<link rel="icon" type="image/svg+xml" href="../favicon.svg">','').replace('<script src="reader.js" defer></script>','<script>'+readerScript+'</script>').replace('<div class="manual-actions">'+titleActions+'</div>','<div class="manual-offline-note">离线图文版 · 截图已内嵌，可直接转发本文件</div>');
 for(const asset of imageAssets){const encoded='data:image/png;base64,'+asset.source.toString('base64');offline=offline.replaceAll('src="'+asset.fileName.slice('manual/'.length)+'"','src="'+encoded+'"');}
 const printHtml=offline.replaceAll(' data-manual-topic aria-labelledby=', ' data-manual-topic aria-labelledby=').replaceAll(' hidden><h2','><h2').replace('</style>','body{background:white}.manual-shell{display:block;height:auto!important;padding:0}.manual-sidebar,.manual-pager,.manual-version,.manual-offline-note,.manual-skip{display:none}.manual-content{overflow:visible;border:0;padding:28px 32px}.manual-content section{display:block!important;margin-bottom:30px}.manual-content h2{margin-top:24px}.manual-image-viewer{display:none}</style>');
 const assets=[{fileName:'manual/index.html',source:online},{fileName:'manual/styles.css',source:stylesheet+imageStyle},{fileName:'manual/reader.js',source:readerScript},{fileName:'manual/offline.html',source:offline},{fileName:'manual/print.html',source:printHtml},{fileName:'manual/manual.md',source:raw},{fileName:'manual/manual-images/manifest.json',source:JSON.stringify(imageManifest,null,2)+'\n'},...imageAssets,...downloads,{fileName:'manual/manifest.json',source:JSON.stringify(manifest,null,2)+'\n'}];
 if(requirePdf)assets.push({fileName:'manual/manual-bundle.zip',source:manualArchive([...assets.filter(asset=>asset.fileName!=='manual/print.html').map(asset=>({...asset,fileName:asset.fileName.slice('manual/'.length)})),{fileName:'README.txt',source:'本元通用智能体平台操作手册 v'+version+'\n打开 offline.html 可离线阅读；manual.pdf已内嵌截图。manual.md须与manual-images目录一起保留。\n截图的采集日期、运行环境和数据性质分别见图注及截图清单。\n'}])});
 return {manualPath,manifest,document:{title,version,updated,topics:topics.map(({id,title,group,lines})=>({id,title,group,lines})),groups:groups.map(({id,title})=>({id,title}))},watchFiles:[manualPath,imageManifestPath,...imageManifest.images.map(entry=>path.resolve(path.dirname(imageRoot),entry.path)),...(requirePdf?[pdfPath,pdfMeta]:[])],assets};
}
