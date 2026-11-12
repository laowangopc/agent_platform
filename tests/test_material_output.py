import io
import json
from pathlib import Path
import sys
import unittest
import zipfile

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'platform/worker'))
from integration_mvp.material_output import render,material_format,validate_native
from integration_mvp.product_output import validate_answer,SCHEMAS
from integration_mvp.store import MVPError

class MaterialOutputTests(unittest.TestCase):
    def sample(self,format):
        return {'format':format,'title':'TEST_ONLY 客户回访需求汇报','summary':'依据合成项目需求整理，未确认接口仍保留未知。',
            'sections':[{'heading':'目标与边界','paragraphs':['支持新增、搜索、标记已回访与查看详情。','当前为合成演示，不代表生产验收。']}] if format=='document' else [],
            'slides':[] if format=='document' else [{'title':'需求与交互','bullets':['新增记录须校验客户名称。','支持搜索和状态筛选，不访问外部接口。']}]}
    def question(self,format):return '项目输入（JSON）：\n'+json.dumps({'format':format,'project':'TEST_ONLY'})
    def test_docx_has_real_editable_office_body_and_no_external_relations(self):
        output=render(self.sample('document'),self.question('document'))
        self.assertIn('material.docx',output);validate_native(output['material.docx'],'docx')
        from docx import Document
        document=Document(io.BytesIO(output['material.docx']))
        self.assertIn('支持新增','\n'.join(p.text for p in document.paragraphs))
    def test_native_pptx_has_actual_editable_text_and_preview(self):
        value=self.sample('pptx');output=render(value,self.question('pptx'))
        from pptx import Presentation
        presentation=Presentation(io.BytesIO(output['material.pptx']))
        self.assertEqual(len(presentation.slides),2)
        texts=[s.text for slide in presentation.slides for s in slide.shapes if s.has_text_frame]
        self.assertTrue(any('支持搜索' in text for text in texts))
        self.assertIn(value['summary'],texts)
        self.assertIn('material-preview.html',output)
    def test_html_slides_are_self_contained_real_html(self):
        output=render(self.sample('html-slides'),self.question('html-slides'))
        self.assertIn('presentation.html',output)
        self.assertIn('需求与交互',output['presentation.html'].decode('utf-8'))
        self.assertNotIn('https://',output['presentation.html'].decode('utf-8'))
    def test_requested_type_cannot_be_switched_by_model(self):
        with self.assertRaises(MVPError):render(self.sample('pptx'),self.question('document'))
    def test_unavailable_picture_format_not_faked(self):
        for value in ['image','infographic','image-slides','audio']:
            with self.assertRaises(MVPError):material_format(self.question(value))
    def test_deck_count_and_text_limits_reject_instead_of_truncating(self):
        value=self.sample('pptx');value['slides'][0]['bullets']=['太长'*61]
        with self.assertRaises(MVPError):validate_answer('materials',json.dumps(value),SCHEMAS['materials'])

if __name__=='__main__':unittest.main()
