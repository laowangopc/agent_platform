"""Create a portable illustrated manual from the same exported Markdown chapter model."""
from pathlib import Path
import argparse,hashlib,json,re,xml.sax.saxutils as xml
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import BaseDocTemplate,PageTemplate,Frame,Paragraph,Spacer,PageBreak,NextPageTemplate,Table,TableStyle,Image,KeepTogether
from reportlab.platypus.tableofcontents import TableOfContents

parser=argparse.ArgumentParser();parser.add_argument('--model',type=Path,required=True);parser.add_argument('--docs',type=Path,required=True);parser.add_argument('--out',type=Path,required=True);parser.add_argument('--font',type=Path,default=Path('C:/Windows/Fonts/msyh.ttc'));parser.add_argument('--bold-font',type=Path,default=Path('C:/Windows/Fonts/msyhbd.ttc'));args=parser.parse_args()
data=json.loads(args.model.read_text(encoding='utf-8'));version=data['version'];updated=data['updated'];docs=args.docs.resolve(strict=True);output=args.out.resolve();assert output.parent==docs/'manual-downloads';output.parent.mkdir(exist_ok=True)
pdfmetrics.registerFont(TTFont('ManualSans',str(args.font),subfontIndex=0));pdfmetrics.registerFont(TTFont('ManualSansBold',str(args.bold_font),subfontIndex=0));pdfmetrics.registerFontFamily('ManualSans',normal='ManualSans',bold='ManualSansBold',italic='ManualSans',boldItalic='ManualSansBold')
ink=colors.HexColor('#172b3a');blue=colors.HexColor('#2858d9');muted=colors.HexColor('#64748b');rule=colors.HexColor('#e7ebf0');pale=colors.HexColor('#f4f6fa')
body=ParagraphStyle('Body',fontName='ManualSans',fontSize=10.2,leading=17.5,textColor=ink,wordWrap='CJK',spaceAfter=8)
h1=ParagraphStyle('ChapterTitle',parent=body,fontName='ManualSansBold',fontSize=20,leading=29,spaceBefore=3,spaceAfter=16,keepWithNext=True)
groupstyle=ParagraphStyle('GroupTitle',parent=h1,fontSize=23,leading=32)
h2=ParagraphStyle('Subheading',parent=body,fontName='ManualSansBold',fontSize=13,leading=21,spaceBefore=14,spaceAfter=9,keepWithNext=True)
caption=ParagraphStyle('Caption',parent=body,fontSize=8.8,leading=14,textColor=muted,spaceAfter=16)
small=ParagraphStyle('Small',parent=body,fontSize=8.4,leading=13.5)
cell=ParagraphStyle('Cell',parent=body,fontSize=9,leading=15,spaceAfter=0)
W,H=A4;left=45;right=45;top=52;bottom=44;content_width=W-left-right;content_height=H-top-bottom

def inline(text):
 parts=[];start=0
 for match in re.finditer(r'`([^`]+)`|\*\*([^*]+)\*\*|\[([^\]]+)\]\(([^)]+)\)',text):
  parts.append(xml.escape(text[start:match.start()]))
  if match[1] is not None:parts.append('<font color="#35506d">'+xml.escape(match[1])+'</font>')
  elif match[2] is not None:parts.append('<b>'+xml.escape(match[2])+'</b>')
  else:parts.append(xml.escape(match[3])+' ('+xml.escape(match[4])+')')
  start=match.end()
 return ''.join(parts)+xml.escape(text[start:])

class ManualDoc(BaseDocTemplate):
 def afterFlowable(self,item):
  if isinstance(item,Paragraph) and item.style.name in {'ChapterTitle','GroupTitle'}:
   title=item.getPlainText();key='chapter-'+str(self.seq.nextf('chapter'));self.canv.bookmarkPage(key);self.canv.addOutlineEntry(title,key,0,False);self.notify('TOCEntry',(0,title,self.page,key))

def page_chrome(canvas,doc):
 canvas.saveState();canvas.setFont('ManualSans',8);canvas.setFillColor(muted);canvas.drawString(left,H-28,'本元通用智能体平台 / 操作手册');canvas.drawRightString(W-right,H-28,'v'+version+' · '+updated);canvas.setStrokeColor(rule);canvas.line(left,H-36,W-right,H-36);canvas.line(left,31,W-right,31);canvas.drawString(left,19,'实际界面截图 · 运行环境与数据性质见图注');canvas.drawRightString(W-right,19,str(doc.page));canvas.restoreState()

def cover_chrome(canvas,doc):
 canvas.saveState();canvas.setFillColor(pale);canvas.rect(0,0,W,H,fill=1,stroke=0);canvas.setFillColor(blue);canvas.rect(left,H-105,44,5,fill=1,stroke=0);canvas.restoreState()

doc=ManualDoc(str(output),pagesize=A4,leftMargin=left,rightMargin=right,topMargin=top,bottomMargin=bottom,title=data['title']+' v'+version,author='本元通用智能体平台',pageCompression=1)
doc.addPageTemplates([PageTemplate(id='Cover',frames=[Frame(left,bottom,content_width,content_height,leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0)],onPage=cover_chrome),PageTemplate(id='Body',frames=[Frame(left,bottom,content_width,content_height,leftPadding=0,rightPadding=0,topPadding=0,bottomPadding=0)],onPage=page_chrome)])
story=[Spacer(1,94),Paragraph('本元通用智能体平台',ParagraphStyle('CoverTitle',parent=h1,fontSize=29,leading=43)),Paragraph('操作手册 · 图文版',ParagraphStyle('CoverSubtitle',parent=h1,fontSize=24,leading=38,textColor=blue)),Spacer(1,20),Paragraph('业务人员 / 建设人员 / 平台管理员',body),Paragraph('版本 '+version+' · 更新于 '+updated,body),Spacer(1,24),Paragraph(str(len(data['images']))+'张实际界面截图，操作步骤与图片对应。',body),Paragraph('截图包含真实空状态与明确标注的合成联调结果；正式业务验收单独记录。',body),Spacer(1,32),Paragraph('平台入口：https://124.221.210.78:9443/platform/',small),Paragraph('在线图文手册与本PDF来自同一份版本化原文及固定截图。',small),NextPageTemplate('Body'),PageBreak(),Paragraph('目录',ParagraphStyle('TOCTitle',parent=h1)),Spacer(1,10)]
toc=TableOfContents();toc.levelStyles=[ParagraphStyle('TOCEntry',parent=body,fontSize=9.6,leading=17,spaceAfter=4)];story.extend([toc,PageBreak()])
image_map={entry['path']:entry for entry in data['images']};image_occurrences=0

def render_lines(lines):
 global image_occurrences
 blocks=[];i=0
 def cells(line):return [c.strip() for c in line.strip().strip('|').split('|')]
 while i<len(lines):
  line=lines[i]
  if not line.strip():i+=1;continue
  match=re.match(r'^!\[([^\]]+)\]\((manual-images/[a-z0-9-]+\.png)\)$',line.strip())
  if match:
   entry=image_map[match[2]];file=(docs/entry['path']).resolve(strict=True);assert file.is_relative_to(docs);raw=file.read_bytes();assert hashlib.sha256(raw).hexdigest()==entry['sha256']
   max_width=content_width if entry['width']>=620 else min(content_width,entry['width']*.62)
   scale=min(max_width/entry['width'],360/entry['height']);image=Image(str(file),entry['width']*scale,entry['height']*scale);image.hAlign='CENTER';blocks.append(KeepTogether([Spacer(1,7),image,Spacer(1,7),Paragraph(xml.escape(match[1]),caption)]));image_occurrences+=1;i+=1;continue
  if line.startswith('|') and i+1<len(lines) and re.match(r'^\|?[\s:|\-]+\|?\s*$',lines[i+1]):
   rows=[cells(line)];i+=2
   while i<len(lines) and lines[i].startswith('|'):rows.append(cells(lines[i]));i+=1
   count=len(rows[0]);assert all(len(row)==count for row in rows)
   if count==2:widths=[content_width*.25,content_width*.75]
   elif count==3:widths=[content_width*.23,content_width*.38,content_width*.39]
   else:widths=[content_width/count]*count
   table=Table([[Paragraph(inline(value),cell) for value in row] for row in rows],colWidths=widths,repeatRows=1,hAlign='LEFT');table.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),pale),('VALIGN',(0,0),(-1,-1),'TOP'),('LINEBELOW',(0,0),(-1,-1),.5,rule),('LEFTPADDING',(0,0),(-1,-1),9),('RIGHTPADDING',(0,0),(-1,-1),9),('TOPPADDING',(0,0),(-1,-1),8),('BOTTOMPADDING',(0,0),(-1,-1),8)]));blocks.extend([table,Spacer(1,12)]);continue
  match=re.match(r'^(\d+)\.\s+(.+)$',line)
  if match:blocks.append(Paragraph(match[1]+'. '+inline(match[2]),ParagraphStyle('Step',parent=body,leftIndent=16,firstLineIndent=-16)));i+=1;continue
  if re.match(r'^[-*]\s+',line):blocks.append(Paragraph('• '+inline(re.sub(r'^[-*]\s+','',line)),ParagraphStyle('Bullet',parent=body,leftIndent=12,firstLineIndent=-12)));i+=1;continue
  if line.startswith('#### '):blocks.append(Paragraph(inline(line[5:]),h2));i+=1;continue
  if line.startswith('```'):
   i+=1;code=[]
   while i<len(lines) and not lines[i].startswith('```'):code.append(lines[i]);i+=1
   blocks.append(Paragraph('<br/>'.join(xml.escape(s) for s in code),small));i+=1;continue
  paragraph=[line];i+=1
  while i<len(lines) and lines[i].strip() and not re.match(r'^(?:!\[|\||\d+\.\s|[-*]\s|#### |```)',lines[i]):paragraph.append(lines[i]);i+=1
  blocks.append(Paragraph(inline(' '.join(paragraph)),body))
 return blocks

for topic in data['topics']:
 story.append(Paragraph(xml.escape(topic['title']),groupstyle if '.' not in topic['title'].split(' ')[0] else h1));story.extend(render_lines(topic['lines']));story.append(Spacer(1,18))
doc.multiBuild(story)
raw=output.read_bytes();info={'version':version,'updated':updated,'sourceSha256':data['sourceSha256'],'imageManifestSha256':data['imageManifestSha256'],'pdfSha256':hashlib.sha256(raw).hexdigest(),'pdfBytes':len(raw),'screenshotReferences':image_occurrences,'generator':'ReportLab, embedded Chinese font and actual screenshots','pdf':output.name,'notPerformed':'Screenshots are not independent business acceptance; execution classification is recorded per figure'}
(output.parent/'pdf-manifest.json').write_text(json.dumps(info,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');print(json.dumps(info,ensure_ascii=False))
