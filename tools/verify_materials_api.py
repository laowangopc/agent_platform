"""Real model materials, sealed original downloads and independent Office file parsing."""
import hashlib
import io
import json
from pathlib import Path
import ssl
import time
import httpx
from shared_host_deploy import RUNTIME,PROJECT,PRIVATE,write

def main():
    root=RUNTIME/'gap-closure-20261104/materials';root.mkdir(parents=True,exist_ok=True)
    token=(RUNTIME/'private/product-studio/business-token.txt').read_text().strip();admin=(PRIVATE/'admin-token.txt').read_text().strip()
    tls=ssl.create_default_context(cafile=str(PROJECT/'server/certs/124.221.210.78-product-ca.pem'))
    outcomes=[]
    with httpx.Client(base_url='https://124.221.210.78:9443',verify=tls,trust_env=False,timeout=40) as client:
        auth={'Authorization':'Bearer '+token};mgmt={'Authorization':'Bearer '+admin}
        for format in ['document','pptx','html-slides']:
            folder=root/format;folder.mkdir(exist_ok=True)
            context={'project':'客户回访台账（合成演示）','format':format,'requirement':'桌面客户回访台账：新增、按名称搜索、标记已回访、查看详情及状态筛选。只用自包含原生HTML/CSS/JS。样例为合成数据，未接生产接口，无正式银行批准。',
                'userInstruction':'请生成本项目需求汇报文件，简洁清晰。Word分目标、功能、验收三节；PPT或HTML演示只需三页内容。明确待确认项：公司模板、生产接口、真实客户数据均未提供。每页2至3条要点，每条不超过70字。'}
            question='本次请求编号：MATERIALS-CLOSURE-20261104-v2-'+format+'；\n项目输入（JSON）：\n'+json.dumps(context,ensure_ascii=False)
            if (folder/'initial.json').exists():body=json.loads((folder/'initial.json').read_text())['body']
            else:
                request={'agent':'product-materials-agent','question':question};write(folder/'request.json',request)
                response=client.post('/api/open/v1/agent/chat',headers=auth,json=request);body=response.json();write(folder/'initial.json',{'httpStatus':response.status_code,'body':body})
            rid=body.get('runId')
            if not rid:raise ValueError('No original material run returned')
            for _ in range(160):
                response=client.get('/api/open/v1/agent/runs/'+rid,headers=auth);body=response.json()
                if response.status_code!=202:break
                time.sleep(1)
            write(folder/'response.json',body);detail=client.get('/api/admin/runs/'+rid,headers=mgmt).json();write(folder/'run-detail.json',detail)
            if body['status']!='SUCCEEDED':raise AssertionError(format+' '+str(body.get('error')))
            files=[]
            for f in body.get('reportFiles') or []:
                response=client.get('/api/open/v1/report/download',headers=auth,params={'file':f['file']});response.raise_for_status();raw=response.content
                assert f['runId']==rid and len(raw)==f['bytes'] and hashlib.sha256(raw).hexdigest()==f['sha256']
                path=folder/Path(f['fileName']).name;path.write_bytes(raw);files.append({**f,'localFile':str(path)})
                if path.suffix=='.docx':
                    from docx import Document
                    doc=Document(io.BytesIO(raw));assert len(doc.paragraphs)>4
                if path.suffix=='.pptx':
                    from pptx import Presentation
                    prs=Presentation(io.BytesIO(raw));assert len(prs.slides)>=3
                    assert sum(bool(s.text) for slide in prs.slides for s in slide.shapes if s.has_text_frame)>=6
            provider=[e for e in detail['events'] if e['eventType']=='PROVIDER_RESPONSE']
            actual=[e['data']['response'].get('model') for e in provider];assert provider and all(m=='deepseek-flash' for m in actual)
            result={'format':format,'runId':rid,'status':'PASS_REAL_MODEL_AND_NATIVE_FILE_INTEGRITY','actualModels':actual,'artifacts':files,
                'renderer':'CONTROLLED_NATIVE_DOCUMENTS_V1','companyTemplate':'NOT_PROVIDED_GENERIC_LAYOUT','officeVisualVerification':'PENDING_SEPARATE_OFFICE_CHECK'}
            write(folder/'RESULT.json',result);outcomes.append(result)
    write(root/'RESULT.json',{'status':'PASS','results':outcomes})
    print(json.dumps([{'format':r['format'],'runId':r['runId'],'files':len(r['artifacts']),'status':r['status']} for r in outcomes]))

if __name__=='__main__':main()
