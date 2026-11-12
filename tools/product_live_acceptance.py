"""Real provider acceptance; stages persist input, original run and provider/tool evidence."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import ssl
import time
import zipfile
import httpx
from issue_token import local_tunnel_resolution
from shared_host_deploy import PROJECT,RUNTIME,PRIVATE,write,stamp

WORK=RUNTIME/'product-studio-integration/real-model'
TOKEN=RUNTIME/'private/product-studio/business-token.txt'
ORIGIN='https://124.221.210.78:9443'

def previous(stage):
    path=WORK/stage/'response.json'
    return json.loads(path.read_text(encoding='utf-8'))

def prompt(stage):
    context={'project':'客户回访台账','requirementRevision':1,'userInstruction':'',
        'requirement':'面向客户经理的桌面Web客户回访台账，支持新增、搜索、标记已回访、查看详情。原生HTML/CSS/JS，自包含，无外网请求。样例为合成数据，不用于生产。',
        'attachments':[],'requestedSkills':[],'loadedSkillGuides':[]}
    if stage=='chat1':return 'product-research-agent',{'agent':'product-research-agent','question':'我要做客户经理使用的客户回访台账。桌面Web，功能有新增回访、按客户名称搜索、标记已回访、查看详情。只能用自包含原生HTML/CSS/JS，不联网、不用后端。数据为合成演示。请记住这些约束，先归纳已知需求与关键交互，不要虚构调研。'}
    if stage=='chat2':return 'product-research-agent',{'agent':'product-research-agent','conversationId':previous('chat1')['conversationId'],
        'question':'补充：新增时记录客户名称、回访日期、负责人、备注；客户名称必填。请结合前一轮，明确已有四项功能和技术约束，不要重新追问已知信息。'}
    context['recentDiscussion']=[{'question':previous(s)['question'],'answer':previous(s)['answer']} for s in ['chat1','chat2']]
    context['requirement']+=' 新增字段：客户名称（必填）、回访日期、负责人、备注；两种回访状态为待回访和已回访。详情展示这些字段和当前状态。'
    if stage=='requirements':
        context['requestedSkills']=['synthesize-research','ai-docs']
        context['userInstruction']='请整理为可验收需求，只返回requirement与summary JSON；没有客户调研，不要虚构。'
        return 'product-requirements-agent',{'agent':'product-requirements-agent','question':'整理需求。项目输入（JSON）：\n'+json.dumps(context,ensure_ascii=False)}
    context['requirement']=json.loads(previous('requirements')['answer'])['requirement']
    context['requestedSkills']=['ui-ux-pro-max','frontend-app-builder']
    context['userInstruction']='创建完整桌面客户回访台账，支持新增、搜索、标记已回访、查看详情，至少3条合成种子记录。使用稳定id选择器，详情可关闭。提供3到15步核心业务检查，至少测试新增后搜索到新客户并看到详情或状态更新。仅返回全量files、summary、smokeSteps JSON。'
    if stage=='demo' and (WORK/'demo-protocol-feedback.json').exists():
        context.pop('recentDiscussion',None)
        context['userInstruction']+=' 上次输出被平台拒绝，原因：'+(WORK/'demo-protocol-feedback.json').read_text(encoding='utf-8')+'。顶层严格只有 summary、files、smokeSteps 三个字段；绝对不要输出 answer 字段、额外属性、围栏或解释。'
        context['userInstruction']+=' 这次smokeSteps严格只给6步：打开新增表单、填写客户名称、提交新增、搜索新客户、断言列表文字含新客户、断言匹配行数为1。仅此6步，其余功能实现但暂不加入smokeSteps。精简为3条种子记录和单文件index.html，仍完整实现四项功能。'
    if stage in {'iterate','repair'}:
        last='demo' if stage=='iterate' else 'iterate'
        value=json.loads(previous(last)['answer'])
        context['existingDemo']={f['path']:f['content'] for f in value['files']}
        context['requirementRevision']=2 if stage=='iterate' else 3
        context['userInstruction']='在现有全量源码基础上保留新增、搜索、标记已回访、查看详情，新增状态下拉筛选（全部、待回访、已回访），能与名称搜索组合过滤。稳定id为status-filter，候选值all/pending/done。新增列表为visit-list，每条回访行有data-visit-row属性，状态用data-status=pending/done，不要把隐藏行计作可见数据。筛选空结果显示空状态。每次仍返回全部files和完整smokeSteps，覆盖新增、选择pending、标记done、切换done后断言新客户可见。'
        context.pop('recentDiscussion',None)
        context['userInstruction']+=' 顶层严格只有summary/files/smokeSteps。smokeSteps只给10步，绝不可超过15：click #openFormBtn；fill #fName 值星澜迭代客户；click #submitBtn；fill #searchInput 值星澜迭代客户；select #status-filter 值pending；assertCount #visit-list [data-visit-row] 值1；click #visit-list [data-action="mark"]；select #status-filter 值done；assertText #visit-list 值星澜迭代客户；assertCount #visit-list [data-visit-row] 值1。源码使用这些稳定选择器并保留详情功能。不要增加步骤或附加answer字段。'
        if stage=='repair':
            feedback_path=WORK/'iterate/browser-business-feedback.json'
            if not feedback_path.exists():raise ValueError('Concrete browser failure evidence is required for repair')
            feedback=json.loads(feedback_path.read_text(encoding='utf-8'))
            if feedback.get('status')!='FAIL' or not feedback.get('failure'):raise ValueError('Do not invent a repair failure')
            context['userInstruction']+=' 根据一次真实浏览器失败修复，保持全部功能与关键检查，不删除断言。验证失败证据：'+json.dumps(feedback,ensure_ascii=False)
    return 'product-demo-agent',{'agent':'product-demo-agent','question':'生成桌面Demo。项目输入（JSON）：\n'+json.dumps(context,ensure_ascii=False)}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('stage',choices=['chat1','chat2','requirements','demo','iterate','repair'])
    args=parser.parse_args();folder=WORK/args.stage;folder.mkdir(parents=True,exist_ok=True)
    token=TOKEN.read_text().strip();admin=(PRIVATE/'admin-token.txt').read_text().strip()
    tls=ssl.create_default_context(cafile=str(PROJECT/'server/certs/124.221.210.78-product-ca.pem'))
    result={'stage':args.stage,'status':'FAIL','providerNature':'REAL_DEEPSEEK','realModelRequested':True,'startedAt':stamp()}
    try:
        with local_tunnel_resolution(ORIGIN,19443),httpx.Client(base_url=ORIGIN,verify=tls,trust_env=False,timeout=45) as client:
            auth={'Authorization':'Bearer '+token};management={'Authorization':'Bearer '+admin}
            if (folder/'initial-response.json').exists():
                initial=json.loads((folder/'initial-response.json').read_text());body=initial['body']
            else:
                _,request=prompt(args.stage);write(folder/'request.json',request)
                response=client.post('/api/open/v1/agent/chat',headers=auth,json=request)
                initial={'httpStatus':response.status_code,'body':response.json()};write(folder/'initial-response.json',initial);body=initial['body']
            rid=body.get('runId');result['runId']=rid
            if not rid:raise ValueError('No durable run ID returned; do not automatically resubmit')
            for _ in range(180):
                response=client.get('/api/open/v1/agent/runs/'+rid,headers=auth);body=response.json()
                if response.status_code!=202:break
                time.sleep(2)
            write(folder/'response.json',body)
            detail=client.get('/api/admin/runs/'+rid,headers=management);detail.raise_for_status();detail=detail.json();write(folder/'run-detail.json',detail)
            providers=[{'eventId':e['eventId'],**e['data']} for e in detail['events'] if e['eventType']=='PROVIDER_RESPONSE']
            tools=[e for e in detail['events'] if e['stage']=='tool']
            guides=[e for e in detail['events'] if e['eventType']=='SKILL_INSTRUCTIONS_INJECTED']
            write(folder/'provider-records.json',providers);write(folder/'tool-records.json',tools);write(folder/'skill-guides-loaded.json',guides)
            if body.get('status')!='SUCCEEDED':raise AssertionError('Real run terminal status: '+str(body.get('status'))+'; '+str(body.get('error',{})))
            artifacts=[]
            for item in body.get('reportFiles') or []:
                r=client.get('/api/open/v1/report/download',headers=auth,params={'file':item['file']});r.raise_for_status()
                if item['runId']!=rid or len(r.content)!=item['bytes'] or hashlib.sha256(r.content).hexdigest()!=item['sha256']:
                    raise AssertionError('Caller artifact descriptor mismatch')
                path=folder/Path(item['fileName']).name;path.write_bytes(r.content);artifacts.append({**item,'localPath':str(path)})
                if path.suffix=='.zip':
                    with zipfile.ZipFile(path) as package:
                        dest=folder/'demo-source';dest.mkdir(exist_ok=True)
                        for member in package.infolist():
                            rel=Path(member.filename)
                            if rel.is_absolute() or '..' in rel.parts:raise ValueError('Unsafe downloaded ZIP member')
                            target=dest/rel;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(package.read(member))
            provider_models=[p['response'].get('model') for p in providers]
            if not providers or any(p.get('sourceType')!='provider_return' or not p.get('newModelCall') for p in providers):
                raise AssertionError('Missing actual provider execution evidence')
            if any('TEST_ONLY' in str(m) for m in provider_models):raise AssertionError('Synthetic model cannot count as real provider')
            result.update(status='PASS_REAL_MODEL_PLATFORM_OUTPUT',platformStatus=body['status'],taskId=body['taskId'],
                conversationId=body['conversationId'],initialHttpStatus=initial['httpStatus'],actualModels=provider_models,
                providerCalls=len(providers),skillGuidesLoaded=len(guides),toolEvents=len(tools),artifacts=artifacts,
                browserVerification='PENDING_PRODUCT_SIDE_OR_ACCEPTANCE_BROWSER',networkModes=[e['data'] for e in detail['events'] if e['eventType']=='ROUTE_SELECTED'])
    except Exception as exc:
        result.update(failureType=type(exc).__name__,failureMessage=str(exc))
    result['completedAt']=stamp();write(folder/'RESULT.json',result)
    print(json.dumps({k:v for k,v in result.items() if k not in {'networkModes','artifacts'}},ensure_ascii=False))
    return 0 if result['status'].startswith('PASS') else 1

if __name__=='__main__':raise SystemExit(main())
