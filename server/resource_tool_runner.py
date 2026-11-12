"""Runs inside a networkless, read-only tool container with one writable task directory."""
from pathlib import Path
import hashlib,html,io,json,os,re,shutil,subprocess,sys,zipfile,xml.etree.ElementTree as ET

JOB=Path('/job');OUTPUT=JOB/'output';OUTPUT.mkdir(exist_ok=True);RUNTIME=Path('/runtime')
def dump(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2)
def write(name,value):p=OUTPUT/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(dump(value) if not isinstance(value,str) else value,encoding='utf-8');return p
def command(name,args,timeout=150,cwd=None):
 result=subprocess.run(args,capture_output=True,text=True,timeout=timeout,cwd=cwd)
 write(name+'.log',result.stdout+'\n'+result.stderr)
 if result.returncode:raise RuntimeError(name+' failed; inspect original log')
 return result.stdout
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def pdf_check(path,prefix='page'):
 import pypdfium2 as pdfium
 from pypdf import PdfReader
 reader=PdfReader(path);texts=[page.extract_text() or '' for page in reader.pages]
 document=pdfium.PdfDocument(path);pngs=[]
 for i in range(len(document)):
  page=document[i];bitmap=page.render(scale=.8);image=bitmap.to_pil();name=f'{prefix}-{i+1:02d}.png';image.save(OUTPUT/name);pngs.append(name);bitmap.close();page.close()
 document.close();return {'pages':len(texts),'renderedPages':len(pngs),'textCharacters':sum(map(len,texts)),'pngs':pngs,'textSample':[t[:300] for t in texts[:3]],'renderer':'PDFium','textExtractor':'pypdf','visualHumanReview':'NOT_RUN'}
def native_check(path):
 with zipfile.ZipFile(path) as z:
  assert z.testzip() is None;names=z.namelist();assert '[Content_Types].xml' in names and 'ppt/presentation.xml' in names
  external=[]
  for name in names:
   if name.endswith(('.xml','.rels')):
    tree=ET.fromstring(z.read(name))
    if name.endswith('.rels'):external.extend(e.get('Target') for e in tree if e.get('TargetMode')=='External')
  return {'zipCRC':'PASS','xmlParsed':True,'slides':len([n for n in names if re.fullmatch(r'ppt/slides/slide\d+\.xml',n)]),'externalRelationships':external,'macros':any('vbaProject' in n for n in names)}
def render_ppt(path):
 target=OUTPUT/(path.stem+'.pdf');command('libreoffice-render',['libreoffice','-env:UserInstallation=file:///tmp/lo-resource-profile','--headless','--convert-to','pdf','--outdir',str(OUTPUT),str(path)],180)
 assert target.exists() and target.stat().st_size>0
 return pdf_check(target,'slide')
def zip_tree(root,dest):
 with zipfile.ZipFile(dest,'w',zipfile.ZIP_DEFLATED,strict_timestamps=False) as z:
  for p in sorted(root.rglob('*')):
   if p.is_file():z.write(p,p.relative_to(root).as_posix())
 with zipfile.ZipFile(dest) as z:assert z.testzip() is None
def pdf_create(value):
 from reportlab.pdfgen import canvas
 from reportlab.pdfbase import pdfmetrics
 from reportlab.pdfbase.cidfonts import UnicodeCIDFont
 pdfmetrics.registerFont(UnicodeCIDFont('STSong-Light'));path=OUTPUT/'document.pdf';c=canvas.Canvas(str(path),pagesize=(595,842));y=790;c.setTitle(value['title'])
 def line(text,size=12):
  nonlocal y
  if y<64:c.showPage();y=790
  c.setFont('STSong-Light',size);c.drawString(52,y,text);y-=size*1.7
 line(value['title'],22)
 for section in value['sections']:
  line(str(section['heading']),16)
  for paragraph in section['paragraphs']:
   for row in str(paragraph).splitlines():
    for index in range(0,len(row),36):line(row[index:index+36])
  y-=12
 c.save();check=pdf_check(path);assert check['pages'] and check['textCharacters']>0;return {'status':'PASS','checks':['pdf-created','pages-rendered','text-extracted'],'pdf':check}
def ppt_master(value):
 from resource_layouts import presentation_pages
 command('ppt-master-attribution',[sys.executable,str(RUNTIME/'ppt-master/scripts/attribution_guard.py')])
 project=JOB/'ppt-project';(project/'svg_output').mkdir(parents=True);source=[]
 pages=presentation_pages(value)
 for i,slide in enumerate(pages,1):
  rows=[]
  for j,text in enumerate(slide['rows']):rows.append(f'<text x="88" y="{slide["bodyTop"]+j*44}" font-family="Noto Sans CJK SC" font-size="26" fill="#172B3A">{html.escape(text)}</text>')
  titles=''.join(f'<text x="72" y="{100+j*42}" font-family="Noto Sans CJK SC" font-size="36" font-weight="700" fill="#172B3A">{html.escape(text)}</text>' for j,text in enumerate(slide['titleLines']))
  svg=f'<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="720" viewBox="0 0 1280 720"><rect width="1280" height="720" fill="#F4F6FA"/><rect x="0" y="0" width="16" height="720" fill="#2858D9"/>'+titles+''.join(rows)+f'<text x="72" y="674" font-family="Noto Sans CJK SC" font-size="16" fill="#6A7786">{i:02d} · 可编辑演示'+(' · 续页' if slide['continuation'] else '')+'</text></svg>'
  p=project/'svg_output'/f'{i:02d}.svg';p.write_text(svg,encoding='utf-8');source.append(svg)
 command('ppt-master-svg-quality',[sys.executable,str(RUNTIME/'ppt-master/scripts/svg_quality_checker.py'),str(project),'--quick-generate','--canonical-authoring','--stage','final','--json'],120)
 command('ppt-master-convert',[sys.executable,str(RUNTIME/'ppt-master/scripts/svg_to_pptx.py'),str(project),'--quick-generate','--primary-language','zh-CN','-o',str(OUTPUT/'presentation.pptx')],180)
 check=native_check(OUTPUT/'presentation.pptx');assert not check['macros'] and check['slides']==len(pages)
 render=render_ppt(OUTPUT/'presentation.pptx');zip_tree(project/'svg_output',OUTPUT/'editable-svg-source.zip')
 return {'status':'PASS','checks':['official-attribution-guard','actual-ppt-master-svg-to-drawingml','office-package-integrity','libreoffice-full-deck-render','pdfium-all-pages-render'],'package':check,'render':render,'pagination':{'sourceSlides':len(value['slides']),'renderedSlides':len(pages),'contentTruncated':False,'pageSources':[p['sourceSlide'] for p in pages]},'pptMasterVersion':'6.8.0','sourceAuthorship':'platform deterministic layout of authorized structured content','notClaimed':'No arbitrary Office editing, native narration or chart rebuilding'}
def template_fill(value,bundle):
 template_id=bundle.get('id');mapping={'fde-ms-solution':'ms-solution.pptx','fde-work-report':'work-report.pptx'};assert template_id in mapping
 path=RUNTIME/'templates'/mapping[template_id];assert sha(path)==bundle['sha256'],'Fixed input template digest changed'
 replacements=value['replacements'];assert all(set(r)=={'old','new'} and isinstance(r['old'],str) and r['old'] and isinstance(r['new'],str) and len(r['new'])<=200 for r in replacements)
 from resource_templates import fill_native_template
 evidence=fill_native_template(path,OUTPUT/'filled-template.pptx',replacements);modified=evidence['modifiedSlides']
 write('template-part-evidence.json',{'templateId':template_id,'sourceSha256':sha(path),**evidence})
 package=native_check(OUTPUT/'filled-template.pptx');render=render_ppt(OUTPUT/'filled-template.pptx')
 return {'status':'PASS','checks':['fixed-original-template-sha256','exact-text-replacement','unchanged-masters-layouts-media-parts-verified','office-package-integrity','actual-full-deck-render'],'package':package,'render':render,'templateId':template_id,'modifiedSlides':modified,'limits':'Exact native text-run filling; no cross-run rewriting or slide restructuring; original hyperlink relationships retained in the source template','brandRights':'Tenant-restricted source template; no public redistribution license inferred'}
def diagram(value):
 p=JOB/'spec.json';p.write_text(dump(value),encoding='utf-8');out=JOB/'flow-output'
 env=os.environ.copy();env['DRAWIO_CHROME']=env.get('RESOURCE_CHROME','')
 result=subprocess.run([sys.executable,str(RUNTIME/'drawio-skill/scripts/run.py'),str(p),'--runtime',str(RUNTIME/'drawio-runtime'),'--out-dir',str(out),'--name','process'],capture_output=True,text=True,timeout=180,env=env)
 write('drawio-tool.log',result.stdout+'\n'+result.stderr)
 assert result.returncode in {0,2},'Offline draw.io execution failed'
 for file in out.iterdir():
  if file.is_file():shutil.copyfile(file,OUTPUT/file.name)
 metrics=json.loads((out/'process.metrics.json').read_text(encoding='utf-8'));return {'status':'PASS' if result.returncode==0 else 'PARTIAL','checks':['actual-graphviz-wasm','official-offline-drawio-libavoid','label-placement','render-metrics'],'metrics':metrics,'network':'none'}
def qingjian(value,bundle):
 root=RUNTIME/'qingjian';source=JOB/'source';source.mkdir();shutil.copytree(root/'assets',source/'assets');shutil.copyfile(root/'examples/fixtures.js',source/'fixtures.js')
 config=value.get('config',{});assert isinstance(config,dict) and set(config)<= {'id','name','example','operator','department','tagline','labels','stages'}
 config={'id':'qj-'+JOB.name[-12:],'name':'清鉴工作台示例','example':'npl',**config};assert re.fullmatch('[a-z][a-z0-9-]{1,47}',config['id']) and config['example'] in {'npl','contract'}
 scene=value.get('scene',bundle.get('scene','workbench'));assert scene==bundle['scene'],'Bound template scene cannot be replaced by another scene'
 script='const project='+dump(config).replace('</','<\\/')+';const example=QingjianExamples.create(project.example);example.config={...example.config,...project,labels:{...example.config.labels,...project.labels}};window.workbench=Qingjian.mount(document.getElementById("app"),{...example,avatar:"assets/assistant.svg",shell:'+json.dumps(value.get('shell','auto'))+',density:'+json.dumps(value.get('density','comfortable'))+',adapter:QingjianExamples.createDemoAdapter(project.id)});workbench.navigate('+json.dumps(scene)+');'
 (source/'app.js').write_text(script,encoding='utf-8');(source/'index.html').write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+html.escape(config['name'])+'</title><link rel="icon" href="data:,"><link rel="stylesheet" href="assets/fonts.css"><link rel="stylesheet" href="assets/tokens.css"><link rel="stylesheet" href="assets/qingjian.css"><style>body{margin:0}</style><div id="app"></div><script src="assets/qingjian.js"></script><script src="fixtures.js"></script><script src="app.js"></script></html>',encoding='utf-8')
 command('browser-check',['node','/tool-source/resource_browser_check.mjs',str(source),str(OUTPUT)],120)
 quality=json.loads((OUTPUT/'browser-quality.json').read_text(encoding='utf-8'));zip_tree(source,OUTPUT/'qingjian-source.zip');return {'status':quality['status'],'checks':['frozen-template-source','full-static-source-package','actual-multiviewport-chromium','test-only-label','navigation-interaction'],'browser':quality,'dataMode':'TEST_ONLY','templateScene':scene}
def openspec(value):
 workspace=JOB/'spec-workspace';spec=workspace/'openspec/specs/task';spec.mkdir(parents=True)
 proposal=value.get('proposal','本次能力验证');requirements=value.get('requirements',[]);assert isinstance(requirements,list) and 1<=len(requirements)<=20
 text='## Purpose\n'+str(proposal)+'\nThis optional specification workspace validates the authorized task requirements and preserves original source references, declared boundaries, and verification evidence. It does not authorize automatic deployment or business data changes.\n\n## Requirements\n'
 for i,item in enumerate(requirements,1):text+=f'\n### Requirement: R{i}\nThe system SHALL '+str(item)+'\n\n#### Scenario: Acceptance '+str(i)+'\n- **WHEN** the authorized input is supplied\n- **THEN** the specified result is returned\n'
 (spec/'spec.md').write_text(text,encoding='utf-8');(workspace/'tasks.md').write_text(str(value.get('tasks','- [ ] 验证本次需求')),encoding='utf-8')
 node=RUNTIME/'openspec/node_modules/@fission-ai/openspec/bin/openspec.js'
 command('openspec-validate',['node',str(node),'validate','--all','--strict','--json'],120,cwd=workspace)
 zip_tree(workspace,OUTPUT/'openspec-workspace.zip');return {'status':'PASS','checks':['explicit-opt-in-workspace','actual-pinned-openspec-cli-validation'],'workflowScope':'Specification writing and validation only; no automatic code changes, archive or global project initialization'}
def main():
 job=json.loads((JOB/'job.json').read_text());ident=job['tool'];value=job['input'];write('input-snapshot.json',job)
 try:
  from resource_incremental import execute as execute_incremental
  calls={'document.pdf.create':lambda:pdf_create(value),'presentation.ppt-master.create':lambda:ppt_master(value),'presentation.template.fill':lambda:template_fill(value,job['template']),'diagram.drawio.create':lambda:diagram(value),'template.qingjian.instantiate':lambda:qingjian(value,job['template']),'workflow.openspec.validate':lambda:openspec(value)}
  result=calls[ident]() if ident in calls else execute_incremental(ident,value,job.get('template'),OUTPUT,RUNTIME,command,pdf_check)
  quality='PASS' if result['status']=='PASS' else 'PARTIAL';result.update(runId=job['runId'],tool=ident,qualityStatus=quality);write('quality-report.json',result)
  files=[]
  for p in sorted(OUTPUT.rglob('*')):
   if not p.is_file():continue
   name=p.relative_to(OUTPUT).as_posix();role='QUALITY_REPORT' if name=='quality-report.json' else 'SCREENSHOT' if p.suffix=='.png' else 'SOURCE_PACKAGE' if p.suffix=='.zip' else 'DELIVERABLE'
   files.append({'path':name,'bytes':p.stat().st_size,'sha256':sha(p),'role':role})
  receipt={'status':'COMPLETED','runId':job['runId'],'tool':ident,'qualityStatus':quality,'checks':result['checks'],'files':files}
 except Exception as error:receipt={'status':'FAILED','runId':job.get('runId'),'tool':ident,'qualityStatus':'FAIL','code':'CONTROLLED_TOOL_FAILED','message':str(error)[:500],'files':[]};write('failure-report.json',receipt)
 (JOB/'result.json').write_text(dump(receipt),encoding='utf-8');print(dump({'status':receipt['status'],'tool':ident,'fileCount':len(receipt['files'])}));return 0 if receipt['status']=='COMPLETED' else 1
if __name__=='__main__':raise SystemExit(main())
