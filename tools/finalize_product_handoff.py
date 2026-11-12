"""Build an evidence-linked product-studio handoff from actual accepted runs."""
from datetime import datetime,timezone,timedelta
import hashlib
import json
from pathlib import Path
import sys

PROJECT=Path(__file__).resolve().parents[1]
RUNTIME=Path('D:/CodexRuntime/yitong-universal-agent-platform')
WORK=RUNTIME/'product-studio-integration'

def main():
    sys.path.insert(0,str(PROJECT/'platform/worker'))
    from integration_mvp.product_output import SCHEMAS
    source=Path('E:/屹通/项目/产研平台/docs/智能体平台-产研接入任务提示词.md')
    runs=json.loads((WORK/'REAL-RUNS.json').read_text(encoding='utf-8'))
    caller=json.loads((WORK/'PRODUCT-CALLER.json').read_text(encoding='utf-8'))
    ca=PROJECT/'server/certs/124.221.210.78-product-ca.pem'
    ca_sha=hashlib.sha256(ca.read_bytes()).hexdigest()
    now=datetime.now(timezone(timedelta(hours=8))).isoformat()
    product_probe=json.loads((WORK/'product-runtime-tls-final.json').read_text(encoding='utf-8'))
    probe=json.loads(product_probe['stdout'])
    status='PARTIAL' if probe['status']!='PASS' else 'READY_FOR_PRODUCT_STUDIO_INTEGRATION'
    release=(WORK/'current-release.txt').read_text().strip()
    public_tls=json.loads((WORK/'tls-python314-public-final.json').read_text())
    scenarios=[
      ('I01','BLOCKED' if probe['status']!='PASS' else 'PASS','本机公网Python 3.14严格TLS与me通过；实际产研服务器192.168.0.76访问仍失败，不能替代为已接通。','product-runtime-tls-final.json'),
      ('I02','PASS','真实deepseek-flash两轮中文对话，同一conversationId，第二轮上下文实际含首轮消息。','real-model/chat2/run-detail.json'),
      ('I03','PASS','真实模型返回requirement/summary JSON；真实封存JSON与Markdown并按caller下载核对。','real-model/requirements/RESULT.json'),
      ('I04','PASS','全量静态文件与ZIP；1440×900浏览器新增、搜索、标记已回访、详情及产研静态检查通过。','real-model/demo/browser-business-feedback.json'),
      ('I05','PASS','新增状态筛选；实际发现160字符名称导致2240px溢出；同Agent一次修复后所有关键检查及1440px宽度通过。','real-model/repair/browser-business-feedback.json'),
      ('I06','PASS','真实202、GET原run、SSE断开续查、一次provider调用；公网完整SSE有status/tool/answer/done。','protocol-live/RESULT.json'),
      ('I07','PASS','真实协议错误保留FAILED；隔离TEST_ONLY模型不可达、超时UNKNOWN、截断、文件失败及PARTIAL均未伪成功。','isolated-failures/'),
      ('I08','PASS','真实bytes/sha256匹配；跨caller、越权Agent、路径穿越拒绝；重复下载未增加模型次数。','protocol-live/RESULT.json'),
      ('I09','PASS','原53个容器采集字段与网关摘要一致；现有业务systemd运行目录及生命周期保留；非全功能回归。','final-service-status.json')]
    remaining=[
      '产研部署机192.168.0.76至124.221.210.78:9443的实际可用网络通路；核验其公网出口及入站来源规则，或提供指定外网代理路径。公网IP不能自动登记为内网。',
      '由产研负责人完成新版202查询、终态/工件描述符判断、CA和独立Token注入，以及UI→Agent→验证→预览→下载的跨系统验收；本轮未修改产研代码或服务。',
      '100000字符Demo输出极限及提供商绝对上下文窗口未验证；已实测160000字符输入且未裁剪，不能扩成所有长度保证。',
      'PPTX、Word、图片、音频转写均未向产研开放；没有对应成品执行器及验收，materials不填占位Agent。',
      'Z盘未挂载，正式成果与证据归档待完成；本机源包、失败及通过证据完整保留。']
    handoff={
      'status':status,'verifiedAt':now,'server':'124.221.210.78','httpsOrigin':'https://124.221.210.78:9443',
      'apiBaseUrl':'https://124.221.210.78:9443/api/open/v1','caFile':str(ca).replace('\\','/'),'caSha256':ca_sha,
      'tlsClientVerification':{'localPython':'3.14.5','publicChainAndHostname':'PASS','localSshTunnelTls':'PASS',
          'productServerPython':'3.12.16','productServerTlsReachability':probe['status'],'evidence':str(WORK/'product-runtime-tls-final.json')},
      'callerId':caller['callerId'],'businessTokenFile':caller['businessTokenFile'].replace('\\','/'),
      'tokenExpiresAt':caller['tokenExpiresAt'],'capabilities':caller['capabilities'],
      'agents':{'chat':'product-research-agent','requirements':'product-requirements-agent','demo':'product-demo-agent','materials':'NOT_AVAILABLE'},
      'modelBinding':{'chat':'product-deepseek-chat@1','requirements':'product-deepseek-requirements@2','demo':'product-deepseek-demo@2','actualModel':'deepseek-flash'},
      'realModelVerified':True,'skillsAndToolsEvidence':str(WORK/'registered-product-assets.json').replace('\\','/'),
      'networkRequirements':{'callerToPlatform':'Public HTTPS TCP9443 + explicit CA; source192.168.0.76 still unreachable. Product-side external routing policy required; do not classify public IP as internal.',
          'platformToModel':'User-authorized explicit direct HTTPS api.deepseek.com:443, product-studio-network@1 only; no proxy failure fallback. VPN test resources stopped; other services unchanged.'},
      'limitsAndRetention':{'httpBodyBytes':8000000,'productQuestionCharacters':170000,'actualInputCharactersVerified':160000,
          'answerCharacters':100000,'requirementCharacters':30000,'modelOutputTokens':{'chat':4096,'requirements':8192,'demo':32768},
          'serializedModelContextBytes':1048576,'runTotalSeconds':300,'providerTimeoutSeconds':180,
          'callerWaitSeconds':1,'productRuntimeConcurrency':2,'engineSemaphore':4,'durableQueue':'NOT_AVAILABLE',
          'overloadBehavior':'Engine limit rejects; created run interrupted before execution can become UNKNOWN. Do not assume durable queuing.',
          'artifactBytesPerRun':8388608,'artifactCountPerRun':4,'staticFilesPerDemo':40,'retention':'RETAIN_ALL; no automatic expiry/delete or SLA claim'},
      'transcription':'NOT_AVAILABLE','acceptanceEvidence':str(WORK/'ACCEPTANCE.json').replace('\\','/'),
      'remaining':remaining,'apiGuide':str(PROJECT/'server/产研平台-接入交接.md').replace('\\','/'),
      'release':release,'sourcePromptSha256':hashlib.sha256(source.read_bytes()).hexdigest()}
    acceptance={'status':status,'verifiedAt':now,'scope':'Platform-side real-model and artifact/browser acceptance; product UI integration separate',
      'scenarios':[{'id':i,'status':s,'result':r,'evidence':str(WORK/e)} for i,s,r,e in scenarios],
      'realRuns':runs,'isolation':'53 original containers metadata unchanged; no functional-regression claim',
      'tests':{'frozenRegression':'258 passed, 14 subtests passed, 1 Windows environment skipped',
               'addedIsolatedFaults':'5 passed; explicitly TEST_ONLY','jsonModeFocused':'31 passed'},
      'originalFailuresRetained':True,'formalArchive':'PENDING_Z_NOT_MOUNTED'}
    for name,data in [('HANDOFF.json',handoff),('ACCEPTANCE.json',acceptance)]:
        (WORK/name).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (PROJECT/'server/product_studio/OUTPUT-SCHEMAS.json').write_text(json.dumps(SCHEMAS,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    table='\n'.join('| '+i+' | '+s+' | '+r+' | `'+str(WORK/e).replace('\\','/')+'` |' for i,s,r,e in scenarios)
    run_table='\n'.join('| '+stage+' | `'+r['runId']+'` | `'+r['taskId']+'` | '+r['status']+' |' for stage,r in runs.items())
    demo=next(a for a in runs['repair']['artifacts'] if a['kind']=='zip')
    yaml='\n'.join([
      'status: '+status,'verifiedAt: "'+now+'"','server: 124.221.210.78',
      'httpsOrigin: https://124.221.210.78:9443','apiBaseUrl: https://124.221.210.78:9443/api/open/v1',
      'caFile: '+handoff['caFile'],'caSha256: '+ca_sha,
      'tlsClientVerification: 本机Python3.14公网严格校验PASS；产研机3.12网络BLOCKED',
      'callerId: product-studio','businessTokenFile: '+handoff['businessTokenFile'],
      'tokenExpiresAt: "'+caller['tokenExpiresAt']+'"','capabilities: [agent:chat, agent:chat/report]',
      'agents:','  chat: product-research-agent','  requirements: product-requirements-agent','  demo: product-demo-agent','  materials: NOT_AVAILABLE',
      'modelBinding: product-deepseek-chat@1 / product-deepseek-requirements@2 / product-deepseek-demo@2; deepseek-flash',
      'realModelVerified: true','skillsAndToolsEvidence: '+str(WORK/'registered-product-assets.json').replace('\\','/'),
      'networkRequirements: 产研到平台网络仍受阻；仅产研模型到DeepSeek已授权直连',
      'limitsAndRetention: 详见本节实际限额；RETAIN_ALL',
      'transcription: NOT_AVAILABLE','acceptanceEvidence: '+handoff['acceptanceEvidence'],
      'remaining: [产研部署网络与接入改造, 输出极限未验证, 附加材料和语音未开放, Z归档待完成]',
      'apiGuide: '+handoff['apiGuide']])
    doc=f'''# 产研平台接入交接

版本：v1.0，{now}。模式：Transform；模块：接口契约、状态、权限、验收证据。范围：通用智能体平台支持文本到桌面 Demo；产研平台仍负责版本、输入快照、真实发布验证、预览、下载和模板审核。

状态：**{status}**。真实 DeepSeek 对话、需求整理、Demo、筛选迭代和一次浏览器失败修复均已通过平台侧验收；产研服务器至新 API 的网络仍未打通，不能声明产研 UI 跨系统闭环。原提示词的“9443仅计划／未安装”是读取当时的历史状态；本次实际监听9443、实际发行版为 `{release}`。

## 实际接入参数

```yaml
{yaml}
```

机器可读完整回执为 `{WORK.as_posix()}/HANDOFF.json`。原提示词为 `{source.as_posix()}`，本次完整阅读并按其范围执行，来源摘要 `{handoff['sourcePromptSha256']}`。

HTTPS origin是 `https://124.221.210.78:9443`；产研Gateway配置的API基址是 `https://124.221.210.78:9443/api/open/v1`。`health`、`readyz`及`openapi.json`位于origin根下，`me`、`agent/chat`、`agent/chat/stream`、`agent/runs/{{runId}}`、`report/download`位于API基址下。实际部署OpenAPI快照为 `{WORK.as_posix()}/protocol-live/openapi.json.json`，补充输出Schema在 `server/product_studio/OUTPUT-SCHEMAS.json`。不把OpenAPI缺少特定运行态返回模型的描述当作运行成功证明。

## TLS与两个方向的网络

新平台专用证书具有BasicConstraints、KeyUsage、SKI、AKI和服务端EKU。当前公钥CA为 `{ca.as_posix()}`，SHA256为 `{ca_sha}`。SAN覆盖124.221.210.78、127.0.0.1、localhost、agent.yitong.test、acceptance.yitong.test、loan.yitong.test；不覆盖10.0.0.3，不应使用该云私网地址替换API源地址。IP入口不需要DNS/hosts。`.test`名若用于浏览器需显式DNS/hosts及项目CA信任，未自动配置。

本机Python3.14.5已通过公网TLS证书链及主机名校验，未修改系统信任库、未关闭校验。实际产研服务器192.168.0.76的Python3.12.16/OpenSSL3.5.9仍无法访问四个探针，回执 `{WORK.as_posix()}/product-runtime-tls-final.json`。需核对该服务器的公网出口、到新服务器9443的允许来源和公司出口路径；网络失败根因未唯一确定，不冒称安全组必然是原因。安全组仅需目标入站TCP9443；后端18094～18097继续只监听回环，不要求对外开放。

产研到平台是公网HTTPS来源，不能因为同属公司就放入internalOrigins；产研现有NetworkPolicy的externalOrigins需要明确代理，没有直连回退。本次仅做只读网络探测，未改产研策略。产研方应据实际网络决定受管外部代理或经明确授权支持的直连策略；当前产研代码不支持后一策略时由产研方适配。不能填入未经实测的代理地址。

平台到模型的方向已得到用户单独授权：仅产研 `product-studio-network@1` 将 `https://api.deepseek.com` 设为显式外网直连白名单，保留用户授权引用、固定版本与实际ROUTE_SELECTED证据。不是代理失败后回退，也未放宽银承或其他业务。官方服务模型列表实际返回deepseek-flash；实际生成轨迹也返回deepseek-flash。

公司OpenVPN文档按用户指定读取，仅用于本次网络实施，不加入被排除的知识索引。专用UAP VPN容器曾成功建隧道，但隧道公网HTTPS超时；该探测失败保留。用户改为允许产研模型直连后，仅停止本次新增VPN和CONNECT容器；原有业务VPN未修改。宿主默认路由保持原样，没有全局代理、VPN、Docker重启或防火墙修改。

## 独立Token与注入

调用方为product-studio，业务Token只授权三个产研Agent，能力为agent:chat和agent:chat/report。到期 `{caller['tokenExpiresAt']}`（北京时间2026-12-04 11:31:17.705068）。值只在 `{handoff['businessTokenFile']}`，本机ACL仅当前用户和SYSTEM可读；源码、普通证据及Demo包无Token、管理员码或模型密钥。

接收方通过安全文件传输或既有受管秘密通道，把此业务Token交给产研后端专用账户，文件模式0600；建议服务器位置 `/app/product-studio/shared/private/uap-business-token.txt`，这是**交付注入建议，尚未写入**。当前产研源码的后端运行配置为自身数据根下 `agent-gateway.json`，由owner配置接口保存并脱敏返回；由产研负责人从受限凭据文件导入，不能放进前端、question、发布包或网络普通配置。CA为公开公钥，可单独部署至产研后端可读路径并配置network-policy的caFile。

30天后轮换：先签发新的独立调用方及Token并核对me，产研切换成功后停用旧caller；同caller原位轮换须同步更新固定credentialRef版本并使旧版本失效。禁用旧调用方使用管理员API `POST /api/admin/callers/product-studio/disable`，管理员凭据不交给产研。既有签发工具支持固定CA与安全输出文件；不复用demo-integration或其自测白名单。

本机公网调用示例（此命令生成新运行；查询和续取必须使用原runId，不重复提交）：

```powershell
& 'D:/CodexRuntime/yitong-universal-agent-platform/venv/Scripts/python.exe' -B `
  'E:/屹通/项目/通用智能体平台/tools/call_agent_api.py' `
  --base-url 'https://124.221.210.78:9443' `
  --ca '{ca.as_posix()}' `
  --token-file '{handoff['businessTokenFile']}' `
  --agent product-research-agent --question '请归纳桌面客户回访台账的页面和关键交互，不联网。'
```

## Agent、Skill、本体及实际执行

chat为product-research-agent@1；requirements为product-requirements-agent@2；demo为product-demo-agent@2。需求与Demo模型版本2启用服务商JSON object模式；没有把围栏、片段、diff、非法字段或损坏JSON在平台内偷偷改成成功结果。

平台管理的模型分别为product-deepseek-chat@1（max_tokens4096）、product-deepseek-requirements@2（8192）、product-deepseek-demo@2（32768），绑定平台原有DeepSeek受管凭据，不把模型密钥交付产研。原generic取数Agent及TEST_ONLY模型未用来替代本次生成。

interview-script、synthesize-research、ai-docs、ui-ux-pro-max、frontend-app-builder保存为可追溯的范围化指引：记录原SKILL.md来源、SHA256、适配说明和实际注入正文。用户指定本期为静态桌面、无npm／图像前置／额外审批，故没有把本机Skill中的React/Vite、图像、浏览器等执行步骤伪装成服务器能力。事件SKILL_INSTRUCTIONS_INJECTED的executionEvidence=false。原本地技能安装不证明服务器对应执行器存在。

实际执行的运行器为product-output-runtime@1，绑定product-studio-schema@1。它在模型结束后固定编排执行JSON Schema、静态路径／资源边界和文件封存，使用实际tool span及platform callerType。**不是模型自主调用了浏览器或脚本**；真实模型仅生成文字和源码。本体复用现有平台资产登记与固定版本机制，当前执行的是Schema契约，不是银承规则或完整语义推理。浏览器本次仅做交付验收，生产发布验证仍由产研承担。

实际指引、绑定、模型请求/响应、工具事件及产物均保存在 `{WORK.as_posix()}/registered-product-assets.json` 与各运行的run-detail.json、provider-records.json、tool-records.json、skill-guides-loaded.json。

## 输出、文件和状态协议

请求仅支持agent、question、可选conversationId；已成功的同caller／同Agent会话复用历史。附件与existingDemo是用户输入，不能改变系统权限。需求answer严格为requirement/summary JSON，requirement非空且不超过30000字符；Demo answer严格为summary/files/smokeSteps全量JSON，UTF-8本地静态文件，根index.html，无外网依赖。smokeSteps 3～15步，含实际断言。纯文字chat为非空中文回答。

需求封存requirements.json及requirement.md，Demo封存demo.zip及demo-output.json。ZIP和answer里的files来自同次实际模型输出，ZIP根index.html。文件不执行后端代码；路径不跨运行，也不使用对话ID当下载路径。每件reportFiles都有file、runId、sha256、bytes、fileName、kind、url，下载按file查询并核对原始字节。

当前修复版真实ZIP描述符如下；不是示例占位摘要：

```json
{json.dumps(demo,ensure_ascii=False,indent=2)}
```

| 状态 | HTTP／语义 | 证据 |
| --- | --- | --- |
| CREATED/RUNNING | 202；runId、queryURL持续有效；GET只查原运行 | 各真实运行initial-response.json |
| SUCCEEDED | 200；须同时检查status、完成条件与产物错误；不等于生产业务批准 | real-model/demo/response.json等 |
| PARTIAL | 200但未完整完成，不可发布为全部通过 | isolated-failures/rejected-tool-partial/EVIDENCE.json，明确TEST_ONLY |
| FAILED | 503；保留error、runId/taskId/conversationId及既有字段 | 真实非法JSON／额外字段失败；隔离文件失败 |
| UNKNOWN | 503；超时或中断，不能自动重发整次生成 | isolated-failures/model-timeout/EVIDENCE.json，明确TEST_ONLY |
| CANCELED | 409；仅管理员取消端点已开放，业务Token不能取消 | protocol-live/cancel-sample.json |

失败与取消保留error、artifactErrors、completion、businessConclusion、artifactDelivery、traceCompleteness。SSE实际发送status/tool/answer/done；发生错误发送error，不伪造逐字模型流。模型本身为非流式请求，SSE表示真实平台过程。断开SSE不取消后台运行；公网完整SSE证据为protocol-live/public-complete.sse。取消接口仅为管理员 `/api/admin/runs/{{runId}}/cancel`，产研业务端无取消权限，停止本地等待不等于停止远端。

首次Demo的原始额外answer属性、16步超限、源码引号破坏JSON等均保留为真实FAILED，没有静默删除字段或修补JSON。启用JSON模式后新运行成功；对浏览器实际溢出只做一次Agent修复，新run和原失败并存。

## 实际限额与保留

HTTP实际流式请求体上限8000000字节；产研question上限170000字符，超限413且不调用模型。真实容量样例为160000字符／479924 UTF-8字节／服务商99524输入tokens，首尾标记均返回，实际消息未裁剪。该测试不证明提供商绝对上下文窗口；模型协议支持及输出长度以上游实际返回为准。

模型组装请求上限1048576字节；单次回答上限100000字符，requirement上限30000。Demo最多40个文本静态文件，仅html/css/js/json/svg/txt；本轮静态文本契约不提供二进制图片生成。每运行最多4个登记工件、总计8MiB。模型输出上限chat4096/requirements8192/demo32768 tokens是已生效配置；未验证100000字符Demo极限，不承诺任何内容都能一次完整输出。截断finish_reason=length明确失败，不能把截断前片段标成功。

平台运行总时限300秒，单次模型请求180秒，caller同步等待1秒后返回202。SSE不受1秒同步等待限制。引擎信号量4，产研Agent活动运行限制2，**没有持久化排队／恢复重发承诺**；过载由引擎拒绝，若已建run但执行器未接管可能被标UNKNOWN，接入方须按终态处理而非默认排队。HTTP客户端等候超时不等于任务取消。

会话只纳入最近8个完整成功问答对；这是明确历史窗口，不是全部历史保证。最终组装上下文超限拒绝，不静默截断。产研仍应传当前需求与完整existingDemo，不能依赖无限会话记忆。

工件及轨迹策略为RETAIN_ALL，无自动到期删除。Token到期影响授权，不删除工件；授权下载每次复核所属caller、大小和摘要。磁盘预算及运维保留策略须另行治理，不能解释为永久可用SLA。原件续取和重复GET已证明不增加provider调用次数。

## 实际运行和验收

| 阶段 | runId | taskId | 平台终态 |
| --- | --- | --- | --- |
{run_table}

两轮chat共享conversationId `{runs['chat1']['conversationId']}`。迭代版的普通10步smoke通过，但补充业务边界发现160字符客户名导致2240px横向溢出；原browser-business-feedback.json保持FAIL。修复版保留新增、搜索、标记、详情、组合筛选及所有关键检查，长名称未截断，页面宽1440px；修复版10步smoke及6项额外业务/边界检查PASS。真实生成数据仍为合成演示数据。

浏览器采用现有Playwright/MS Edge，1440×900；Browser插件不可用。检查页面身份、非空、控制台错误、外部请求、交互和横向溢出，截图实际检查过。本期仅桌面，未把移动端列入通过声明。产研现有静态工件验证器以只读方式对首次、迭代、修复三版全部通过，未改其源码。预览本次只在本机验收服务器运行，没有代替产研做发布、模板审核或永久部署。

| 编号 | 结果 | 实际边界 | 证据 |
| --- | --- | --- | --- |
{table}

发布前冻结回归258 passed、14 subtests passed、1 Windows符号链接环境skip；新增5项隔离故障全部通过。所有历史红测及源清单适配错误保留，最终source核验及逐文件摘要见任务manifest。I01未完成不能被其余PASS覆盖。

## 扩展项与剩余交接

| 扩展 | 实际开放状态 | 缺口 |
| --- | --- | --- |
| 原生PPTX | NOT_AVAILABLE | 未接入ppt-master/Presentations服务器执行器、公司模板授权及可编辑文件/版式验收 |
| HTML演示 | NOT_AVAILABLE独立路由 | 当前Demo能返回普通静态HTML，不等于guizang/slides演示流程已验收 |
| 图片型幻灯片 | NOT_AVAILABLE | 没有服务器生图执行器及真实图片成品 |
| Word/DOCX | NOT_AVAILABLE | ai-docs只加载内容组织指引；无DOCX成品生成、渲染和版式验收 |
| 图片/信息图 | NOT_AVAILABLE | 无imagegen/信息图真实文件执行与交付，不以SVG文本冒充AI生图 |
| 录音上传/转写 | NOT_AVAILABLE | 当前问答API只收文本；没有音频上传、格式/时长、转写任务或保留契约，不把浏览器听写当转写服务 |

剩余项：

'''+ '\n'.join('- '+s for s in remaining)+f'''

原53个容器的ID、镜像、状态、启动时间、重启次数、端口、网络、挂载与采集到的网关配置摘要一致。两项既有UAP业务实例的systemd工作目录仍为旧current，未随API升级切换或重启。仅API使用新独立源码目录；专用UAP网关更新本平台证书并重启。既有PostgreSQL/Redis、业务网关/VPN和宿主默认路由保持原样；此核验不是原业务全功能回归。

最终源文件与证据保存在E:/屹通/项目/通用智能体平台及D:/CodexRuntime/yitong-universal-agent-platform/product-studio-integration。Z盘未挂载，正式归档待完成；秘密资料单独保存在private，不进入公开交付包。
'''
    target=PROJECT/'server/产研平台-接入交接.md';target.write_text(doc,encoding='utf-8')
    target.read_text(encoding='utf-8',errors='strict')
    print(json.dumps({'status':status,'guide':str(target),'handoff':str(WORK/'HANDOFF.json'),'caSha256':ca_sha,'verifiedAt':now},ensure_ascii=False))

if __name__=='__main__':main()
