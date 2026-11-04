"""Read actual report files; missing observations remain unknown."""
import base64
import hashlib
from html.parser import HTMLParser
import io
import re

class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style','head','template'): self.skip+=1
        if tag in ('p','div','br','td','th','tr','li','h1','h2','h3'): self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style','head','template'): self.skip=max(0,self.skip-1)
        if tag in ('p','div','tr','li'): self.parts.append('\n')
    def handle_data(self,data):
        if not self.skip: self.parts.append(data)

def normalize_report(report, config, *, domain=None):
    media=report.get('mediaType','text/html')
    if media not in ('text/html','application/pdf','text/plain','text/markdown'):
        raise ValueError('报告格式须为HTML、PDF、Markdown或纯文本')
    if media=='application/pdf':
        body=base64.b64decode(report['contentBase64'],validate=True)
        if not body.startswith(b'%PDF-'): raise ValueError('PDF文件头无效')
        from pypdf import PdfReader
        pdf=PdfReader(io.BytesIO(body))
        if len(pdf.pages)>80: raise ValueError('报告超过80页')
        text='\n'.join(p.extract_text() or '' for p in pdf.pages)
    else:
        content=report.get('content')
        if not isinstance(content,str) or not content.strip(): raise ValueError('报告没有可读正文')
        body=content.encode('utf-8')
        if media=='text/html':
            parser=VisibleText(); parser.feed(content); text=''.join(parser.parts)
        else: text=content
    if len(body)>8*1024*1024: raise ValueError('报告超过8MiB')
    custom=domain.parse_report(report.get('content',''),config) if domain and media=='text/html' else None
    if custom is not None:
        return body,media,hashlib.sha256(body).hexdigest(),custom
    labels={'disposition':'审查结论','riskCodes':'风险代码','applicationId':'业务编号','recommendation':'处理建议',**config.get('fieldMap',{})}
    warnings=[]
    def label(key):
        values=list(dict.fromkeys(x.strip() for x in re.findall(r'(?:^|\n)\s*'+re.escape(labels[key])+r'\s*[:：]\s*([^\n]+)',text)))
        if len(values)>1: warnings.append('报告同名字段存在冲突：'+labels[key]); return None
        return values[0] if values else None
    actions={'通过':'PASS','拒绝':'REJECT','退回补件':'SUPPLEMENT','转人工复核':'MANUAL',**{x:x for x in ('PASS','REJECT','SUPPLEMENT','MANUAL')},**config.get('dispositionMap',{})}
    risks=label('riskCodes')
    observed=risks is not None and risks not in ('未知','未执行','待确认')
    codes=[] if risks in ('无','NONE','[]',None) else [x.strip() for x in re.split('[,，;；、|]',risks) if x.strip()]
    result={'disposition':actions.get(label('disposition')),'riskCodes':[config.get('riskMap',{}).get(c,c) for c in codes],
            'riskListObservable':observed,'facts':{'applicationId':label('applicationId')},
            'recommendation':label('recommendation'),'extractionMethod':'VISIBLE_REPORT_LABELS','parseWarnings':warnings}
    return body,media,hashlib.sha256(body).hexdigest(),result
