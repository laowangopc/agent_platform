"""Named data/Excel/static-accessibility executors inside the existing offline sandbox."""
from pathlib import Path
import csv,hashlib,html,io,json,math,subprocess,zipfile,xml.etree.ElementTree as ET

def dump(value):return json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,default=str)
def table_report(value):
 from frictionless import Resource,Schema
 fields=value['schema']['fields'];names=[f['name'] for f in fields]
 descriptor={'fields':fields,**({'primaryKey':value['schema']['primaryKey']} if value['schema'].get('primaryKey') else {})}
 data=[names]+[[row.get(name) for name in names] for row in value['rows']]
 resource=Resource(data=data,schema=Schema.from_descriptor(descriptor))
 report=resource.validate();details=report.to_descriptor()
 return {'status':'PASS' if report.valid else 'PARTIAL','valid':report.valid,'framework':'frictionless','frameworkVersion':__import__('importlib.metadata').metadata.version('frictionless'),'rows':len(value['rows']),'columns':len(names),'report':details,'checks':['declared-column-types','required-values','field-constraints','unique-and-primary-key'],'network':'none','businessTruthVerified':False}

def data_check(value,out):
 report=table_report(value);(out/'table-validation.json').write_text(dump(report),encoding='utf-8')
 (out/'original-table.json').write_text(dump(value),encoding='utf-8');return report

def spreadsheet(value,bundle,out,runtime,command,pdf_check):
 import xlsxwriter,openpyxl
 from resource_spreadsheet_layout import row_height
 report=data_check(value,out)
 if not report['valid']:return {**report,'workbookCreated':False,'reason':'Invalid original table; no silent repair or workbook generation'}
 style={'header':'#16324F','accent':'#2962D9','currencyFormat':'#,##0.00','font':'Noto Sans CJK SC'}
 if bundle:
  ident=bundle.get('id');mapping={'ghx-xlsx-ledger':'ledger-report.json'}
  if ident not in mapping:raise ValueError('Unknown fixed Excel report template')
  path=Path('/runtime-incremental/incremental/templates')/mapping[ident];assert hashlib.sha256(path.read_bytes()).hexdigest()==bundle['sha256'];style.update(json.loads(path.read_text())['style'])
 fields=value['schema']['fields'];names=[f['name'] for f in fields];rows=value['rows'];dest=out/'report.xlsx';workbook=xlsxwriter.Workbook(dest,{'strings_to_formulas':False,'strings_to_urls':False,'strings_to_numbers':False})
 workbook.set_properties({'title':value['title'],'comments':'UAP authorized structured input; synthetic acceptance is labeled separately'});sheet=workbook.add_worksheet('明细');summary=workbook.add_worksheet('汇总')
 body=workbook.add_format({'font_name':style['font'],'font_size':11,'valign':'top','text_wrap':True});header=workbook.add_format({'font_name':style['font'],'font_color':'#FFFFFF','bg_color':style['header'],'bold':True,'text_wrap':True});number=workbook.add_format({'font_name':style['font'],'num_format':style['currencyFormat']});date_style=workbook.add_format({'font_name':style['font'],'num_format':'yyyy-mm-dd'})
 sheet.set_default_row(24);sheet.set_row(0,30);sheet.freeze_panes(1,0);sheet.set_landscape();sheet.set_paper(9);sheet.fit_to_pages(1,0);sheet.repeat_rows(0);sheet.print_area(0,0,len(rows),len(fields)-1);sheet.set_header('&C'+value['title'].replace('&','&&'));sheet.set_footer('&L受控报表&R第 &P 页 / 共 &N 页')
 widths=[32 if field['type']=='string' else 18 for field in fields]
 sheet.set_row(0,max(30,row_height([field.get('title',field['name']) for field in fields],widths)))
 for col,field in enumerate(fields):sheet.set_column(col,col,widths[col]);sheet.write_string(0,col,field.get('title',field['name']),header)
 for index,row in enumerate(rows,1):
  sheet.set_row(index,row_height([row.get(field['name']) for field in fields],widths))
  for col,field in enumerate(fields):
   v=row.get(field['name']);kind=field['type']
   if v is None:sheet.write_blank(index,col,None,body)
   elif kind in {'integer','number'}:
    if isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v):raise ValueError('Numeric report values must be finite JSON numbers; identifiers belong in text columns')
    sheet.write_number(index,col,v,number if kind=='number' else body)
   elif kind=='boolean':sheet.write_boolean(index,col,v,body)
   elif kind=='date':sheet.write_datetime(index,col,__import__('datetime').datetime.fromisoformat(v),date_style)
   else:sheet.write_string(index,col,str(v),body)
 sheet.autofilter(0,0,len(rows),len(fields)-1);summary.set_column(0,0,32);summary.set_column(1,1,24);summary.merge_range(0,0,0,5,value['title'],header);summary.set_row(0,32);summary.write_string(1,0,'数据行数',body);summary.write_number(1,1,len(rows),body);totals=[]
 for col,field in enumerate(fields):
  if field['name'] not in value.get('aggregateFields',[]):continue
  total=sum(row.get(field['name']) or 0 for row in rows);target=len(totals)+3;column=xlsxwriter.utility.xl_col_to_name(col);formula="=SUM('明细'!"+column+'2:'+column+str(len(rows)+1)+')';summary.write_string(target,0,field.get('title',field['name'])+'合计',body);summary.write_formula(target,1,formula,number,total);totals.append({'field':field['name'],'cell':'B'+str(target+1),'formula':formula,'cachedValue':total})
 if totals:
  chart=workbook.add_chart({'type':'column'});chart.add_series({'name':value['title'],'categories':['汇总',3,0,len(totals)+2,0],'values':['汇总',3,1,len(totals)+2,1],'fill':{'color':style['accent']},'border':{'none':True}});chart.set_title({'name':'数值列汇总'});chart.set_legend({'none':True});summary.insert_chart('D2',chart,{'x_scale':1.1,'y_scale':1.1})
 summary.set_landscape();summary.set_paper(9);summary.fit_to_pages(1,1);workbook.close()
 source=openpyxl.load_workbook(dest,data_only=False,read_only=False);cached=openpyxl.load_workbook(dest,data_only=True,read_only=False);readback=[]
 for index,row in enumerate(rows,2):
  for col,field in enumerate(fields,1):
   cell=source['明细'].cell(index,col);expected=row.get(field['name']);actual=cached['明细'].cell(index,col).value
   if expected is None:assert actual is None
   elif field['type'] in {'integer','number'}:assert isinstance(actual,(int,float)) and abs(actual-expected)<=max(1e-8,abs(expected)*1e-12)
   elif field['type']=='date':assert actual.date().isoformat()==str(expected)[:10]
   else:assert actual==expected and cell.data_type!='f','Literal data changed or became a formula'
 for item in totals:assert source['汇总'][item['cell']].value==item['formula'] and abs(cached['汇总'][item['cell']].value-item['cachedValue'])<=max(1e-8,abs(item['cachedValue'])*1e-12)
 source.close();cached.close()
 with zipfile.ZipFile(dest) as archive:
  assert archive.testzip() is None;external=[]
  for name in archive.namelist():
   if name.endswith(('.xml','.rels')):
    tree=ET.fromstring(archive.read(name))
    if name.endswith('.rels'):external.extend(e.get('Target') for e in tree if e.get('TargetMode')=='External')
  assert not external and not any('vbaProject' in name for name in archive.namelist())
 command('excel-native-render',['libreoffice','-env:UserInstallation=file:///tmp/lo-excel-profile','--headless','--convert-to','pdf','--outdir',str(out),str(dest)],180)
 pdf=out/'report.pdf';assert pdf.exists();render=pdf_check(pdf,'worksheet');assert render['pages']>=2 and render['textCharacters']>0
 check={'status':'PASS','checks':['actual-frictionless-table-validation','native-xlsx-created','independent-openpyxl-cell-readback','formula-and-cache-values','bounded-wrapped-row-heights','no-macros-or-external-relationships','libreoffice-calc-native-full-workbook-render','pdfium-each-page-render'],'workbookSheets':['明细','汇总'],'readbackCells':len(rows)*len(fields),'totals':totals,'rowCount':len(rows),'columnCount':len(fields),'templateId':bundle.get('id') if bundle else None,'xlsxWriterVersion':xlsxwriter.__version__,'openpyxlVersion':openpyxl.__version__,'render':render,'formulaInjectionProtection':'External inputs are literal cells; only platform SUM formulas are generated','aestheticHumanReview':'NOT_RUN','businessTruthVerified':False}
 (out/'workbook-readback.json').write_text(dump(check),encoding='utf-8');return check

def accessibility(value,out,runtime,command):
 root=out.parent/'static-source';root.mkdir();document='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; img-src data:; script-src \'none\'; frame-src \'none\'; connect-src \'none\'"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'+html.escape(value['title'])+'</title><style>'+value.get('css','')+'</style><body>'+value['html']+'</body></html>'
 (root/'index.html').write_text(document,encoding='utf-8');command('accessibility-browser',['node','/tool-source/resource_accessibility_check.mjs',str(root),str(out)],90)
 result=json.loads((out/'accessibility-report.json').read_text());return {'status':'PASS' if not result['violations'] else 'PARTIAL','checks':['actual-pinned-axe-core','actual-chromium-static-dom','no-external-network','screenshot-and-rule-evidence'],'axeVersion':result['axeVersion'],'violations':len(result['violations']),'incomplete':len(result['incomplete']),'manualReviewRequired':True,'scope':'Static supplied HTML/CSS; scripts disabled; not a full WCAG or interactive app audit','network':'none'}

def execute(ident,value,bundle,out,runtime,command,pdf_check):
 if ident=='data.table.validate':return data_check(value,out)
 if ident=='spreadsheet.report.create':return spreadsheet(value,bundle,out,runtime,command,pdf_check)
 if ident=='web.accessibility.check':return accessibility(value,out,runtime,command)
 raise ValueError('Tool is not registered')
