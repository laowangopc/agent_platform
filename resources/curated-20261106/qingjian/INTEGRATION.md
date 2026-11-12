# 数据与业务适配

本包提供前端设计系统与交互模板。实际服务、身份、权限、数据库、OCR、AI、消息与审批执行由接入系统提供；本包没有默认网络地址、供应商、密钥读取或模型调用。

## 完整模板入口

按顺序加载 `assets/qingjian.js`，准备自己的 config、data 和 adapter，再调用：

```javascript
const workbench = Qingjian.mount(document.getElementById('app'), {
  config, data, adapter,
  avatar: 'assets/assistant.svg',
  shell: 'auto',
  density: 'comfortable',
  onNavigate(page) { /* 在这里接入现有路由 */ }
});
```

实例支持 `navigate(page, recordId?)`、`setShell('auto'|'pc'|'tablet'|'mobile')`、`setDensity('comfortable'|'compact')`、`setAssistantMode(state)`、`getDraft()`、`getState()`、`destroy()`。销毁会取消 AI 请求、释放本地图片 URL、移除媒体监听与对话框。

页面 id 为 workbench、list、detail、verify、report、capture；design 为组件与风格展示。

## 数据结构

`config` 必填 id、name。其他字段包括 tagline、operator、department、recordNoun、assistantName、labels（六类页面名称）、stages（办理阶段数组）。id 用于示例草稿隔离，不代替租户权限。

`data.records` 是非空业务对象数组。每个对象包含：

- id、name、code、owner、status、stageIndex；status 支持 review、blocked、pending、active、done。
- metrics：`{label, value, unit, caption, tone?}` 数组。value 为展示值，不由前端推算金额口径。
- summary：已有整理结果的示例摘要；facts：`{title, text, sourceId}` 数组。
- timeline：`{date, text}` 数组。
- materials：`{id, name, meta, fields}` 数组；fields 为 `{id, label, extracted, recordValue, difference, sourceId}`。
- report：`{version, title, sections, findings}`；sections 为 `{title, previous, current, sourceId}`，findings 同 facts。

`data.sources` 是 `{id,title,body,meta?}` 数组；引用 sourceId 必须对应实际可读来源。`data.tasks` 是 `{id,recordId,title,meta,status,route,action?}` 数组。首页指标放在 `data.metrics`。`data.snapshot` 明确数据时间和口径。

`data.testOnly:true` 始终保留示例标识。测试数据不能因换用真实适配器就变成生产数据。示例字段可直接参考 `examples/fixtures.js` 中的两个配置；新业务数据应由接入系统提供。

## 适配器合同

未提供的方法对应动作保持不可用，不弹出假成功。下列保存／提交方法可以返回 Promise；成功必须返回 `{ok:true, message, scope}`，否则显示失败并保留草稿。scope 应说明本机、会话或实际业务服务的保存范围，message 应与真实执行结果一致。

| 方法 | 输入 | 返回／要求 |
| --- | --- | --- |
| `readDraft()`（可选，同步） | 无 | `{checks,reports,edits}` 或 null；服务端草稿需先获取，再通过此方法提供初始快照 |
| `saveDraft(snapshot)` | checks、reports、edits | 实际持久化完成后返回回执 |
| `saveVerification(payload)` | recordId、materialId、checks、draft | checks 为 `{fieldId,decision}`，decision 为 accept／reject／null；由业务端校验范围及版本 |
| `submitReview(payload)` | recordId、version、decision、draft | decision 包含 choice（approve／return）、comment、deadline；服务端校验授权、版本、并发与幂等 |
| `recognize(payload)` | recordId、file（用户选择的 File）；仅演示适配器另有 exampleMaterial | 回执需包含 material（同材料结构，fields 非空）和可选 sources；只采用返回的识别字段，不用预置值补造真实结果 |
| `assistant(payload)` | record、page、signal（AbortSignal） | `{summary,facts}`；facts 引用可读来源。服务实现应响应取消。迟到的结果不会写入新的页面上下文 |

后端异常可以抛出 Error 或返回 `{ok:false,message}`。UI 不因返回字符串“成功”就认为操作完成。真实服务的审计、数据版本、文件保存和授权不由本机示例适配器证明。

## 示例适配器

`QingjianExamples.createDemoAdapter(projectId)` 明确携带 `testOnly:true`。草稿键为 `qingjian:demo:v1:<projectId>`。草稿实际写入 localStorage；如果浏览器拒绝存储，则明确退到当前会话。切换项目时关闭上一实例并隔离状态，刷新时恢复显式保存的草稿。

采集可以真实选择本地文件并在浏览器预览，但示例识别仅返回合成字段，不读取该文件并生成 OCR。示例 AI 是可取消的延迟预置结果，不访问模型。示例提交只保存本机演示草稿，不发消息、不触发真实业务流程。

自定义适配器没有 testOnly 标记时，默认 AI 为 unconfigured；服务准备好后由调用方显式设置状态。仅提供服务函数不证明其已接通或完成业务验收。
