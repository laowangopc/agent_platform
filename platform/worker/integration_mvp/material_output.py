"""Controlled native document renderers. No generated code, external media or model SDK."""
from __future__ import annotations
from html import escape
import io
import json
from pathlib import Path
import sys
import zipfile
import xml.etree.ElementTree as ET

from .store import MVPError

SCHEMA={'type':'object','additionalProperties':False,'required':['format','title','summary'],
 'allOf':[{'if':{'properties':{'format':{'const':'document'}}},'then':{'required':['sections']},'else':{'required':['slides']}}],
 'properties':{'format':{'enum':['document','pptx','html-slides']},'title':{'type':'string','minLength':1,'maxLength':48},
 'summary':{'type':'string','minLength':1,'maxLength':600},
 'sections':{'type':'array','maxItems':20,'items':{'type':'object','required':['heading','paragraphs'],'additionalProperties':False,
  'properties':{'heading':{'type':'string','minLength':1,'maxLength':80},'paragraphs':{'type':'array','minItems':1,'maxItems':10,'items':{'type':'string','minLength':1,'maxLength':1500}}}}},
 'slides':{'type':'array','maxItems':12,'items':{'type':'object','additionalProperties':False,'required':['title','bullets'],
  'properties':{'title':{'type':'string','minLength':1,'maxLength':44},'bullets':{'type':'array','minItems':1,'maxItems':5,'items':{'type':'string','minLength':1,'maxLength':120}}}}}}}

def material_format(question):
    marker='项目输入（JSON）：'
    if marker not in question:raise MVPError('MATERIAL_FORMAT_REQUIRED','材料任务必须提供明确的项目输入JSON和format',422)
    try:
        text=question.split(marker,1)[1].lstrip()
        value,end=json.JSONDecoder().raw_decode(text)
        if text[end:].strip():raise ValueError()
        selected=value.get('format')
        if selected not in {'document','pptx','html-slides'}:raise ValueError()
    except (ValueError,AttributeError):raise MVPError('MATERIAL_FORMAT_UNSUPPORTED','当前只支持DOCX、原生PPTX和HTML演示；图片及转写尚未配置执行器',422) from None
    return selected

def validate_native(raw,extension):
    with zipfile.ZipFile(io.BytesIO(raw)) as package:
        if package.testzip() is not None:raise MVPError('MATERIAL_ARCHIVE_INVALID','文档ZIP完整性验证失败',422)
        names=set(package.namelist())
        if '[Content_Types].xml' not in names:raise MVPError('MATERIAL_ARCHIVE_INVALID','缺少Office类型清单',422)
        for name in names:
            if name.endswith(('.xml','.rels')):
                tree=ET.fromstring(package.read(name))
                if name.endswith('.rels') and any(n.get('TargetMode')=='External' for n in tree):
                    raise MVPError('MATERIAL_EXTERNAL_RELATIONSHIP','文档不允许外部关系或资源',422)
        expected='word/document.xml' if extension=='docx' else 'ppt/presentation.xml'
        if expected not in names:raise MVPError('MATERIAL_ARCHIVE_INVALID','缺少Office正文',422)

def render(value,question):
    selected=material_format(question)
    if value['format']!=selected:raise MVPError('MATERIAL_FORMAT_MISMATCH','模型返回格式与当前请求不一致',422)
    if selected=='document' and not value['sections']:raise MVPError('MATERIAL_EMPTY','Word须有实际正文，不能只返回标题',422)
    if selected!='document' and not value['slides']:raise MVPError('MATERIAL_EMPTY','演示须有实际页面，不能只返回大纲',422)
    private_lib=Path('/opt/yitong-uap/runtime/materials-v1')
    if private_lib.exists() and str(private_lib) not in sys.path:sys.path.append(str(private_lib))
    preview=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>'+escape(value['title'])+'</title><style>body{font:20px/1.6 "Microsoft YaHei",sans-serif;color:#18243a;background:#f0f3f8;margin:0}main{max-width:1100px;margin:32px auto}section{background:white;padding:46px 54px;margin-bottom:24px;border-top:7px solid #3859b9;break-after:page}h1{font-size:36px}h2{font-size:30px}li{margin:18px 0}small{color:#52627a}</style><main><section><h1>'+escape(value['title'])+'</h1><p>'+escape(value['summary'])+'</p><small>产研平台生成 · 基于当前项目资料；未确认事项保留</small></section>']
    if selected=='document':
        from docx import Document
        from docx.shared import Cm,Pt
        document=Document();style=document.styles['Normal'];style.font.name='Microsoft YaHei';style.font.size=Pt(11)
        from docx.oxml.ns import qn
        style.element.rPr.rFonts.set(qn('w:eastAsia'),'Microsoft YaHei')
        for section in document.sections:section.top_margin=Cm(2.2);section.bottom_margin=Cm(2.0)
        document.add_heading(value['title'],0);document.add_paragraph(value['summary'])
        for section in value['sections']:
            document.add_heading(section['heading'],1)
            for paragraph in section['paragraphs']:document.add_paragraph(paragraph)
            preview.append('<section><h2>'+escape(section['heading'])+'</h2>'+''.join('<p>'+escape(p)+'</p>' for p in section['paragraphs'])+'</section>')
        output=io.BytesIO();document.save(output);raw=output.getvalue();validate_native(raw,'docx')
        deliver={'material.docx':raw}
    else:
        for slide in value['slides']:preview.append('<section><h2>'+escape(slide['title'])+'</h2><ul>'+''.join('<li>'+escape(b)+'</li>' for b in slide['bullets'])+'</ul></section>')
        if selected=='pptx':
            from pptx import Presentation
            from pptx.util import Inches,Pt
            from pptx.dml.color import RGBColor
            presentation=Presentation();presentation.slide_width=Inches(13.333);presentation.slide_height=Inches(7.5)
            slides=[{'title':value['title'],'bullets':[value['summary']]},*value['slides']]
            for index,spec in enumerate(slides):
                slide=presentation.slides.add_slide(presentation.slide_layouts[6])
                slide.background.fill.solid();slide.background.fill.fore_color.rgb=RGBColor.from_string('F6F8FC')
                def text_box(x,y,width,height,text,size,bold=False,color='18243A'):
                    shape=slide.shapes.add_textbox(Inches(x),Inches(y),Inches(width),Inches(height));frame=shape.text_frame;frame.word_wrap=True
                    paragraph=frame.paragraphs[0];paragraph.text=text;paragraph.font.name='Microsoft YaHei';paragraph.font.size=Pt(size);paragraph.font.bold=bold;paragraph.font.color.rgb=RGBColor.from_string(color)
                    return shape
                text_box(.7,.48,11.8,1.1,spec['title'],30,True)
                if index==0:text_box(.86,1.85,11.55,4.9,value['summary'],19)
                else:
                    for n,bullet in enumerate(spec['bullets']):text_box(.86,1.85+n*.94,11.55,.9,'• '+bullet,19)
                text_box(.8,7.03,11.7,.25,'产研项目资料 · 未确认事项保留                                      '+str(index+1)+' / '+str(len(slides)),10,color='66748C')
            output=io.BytesIO();presentation.save(output);raw=output.getvalue();validate_native(raw,'pptx');deliver={'material.pptx':raw}
        else:deliver={}
    preview.append('</main></html>');html=''.join(preview).encode('utf-8')
    deliver['presentation.html' if selected=='html-slides' else 'material-preview.html']=html
    deliver['material-source.json']=json.dumps(value,ensure_ascii=False,indent=2).encode('utf-8')
    return deliver
