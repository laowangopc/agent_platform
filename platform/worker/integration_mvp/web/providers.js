/* Official-document presets verified 2026-11-02. No account discovery or API calls. */
const MODEL_PROVIDERS=[
  {id:'deepseek',label:'DeepSeek',baseUrl:'https://api.deepseek.com',protocol:'chat-completions',
    models:[{id:'deepseek-flash',label:'DeepSeek Flash'},{id:'deepseek-v4-pro',label:'DeepSeek V4 Pro'}],
    keyUrl:'https://platform.deepseek.com/api_keys',docsUrl:'https://api-docs.deepseek.com/',parameters:{max_tokens:4096}},
  {id:'alibaba',label:'阿里百炼 · 通义千问（北京）',baseUrl:'https://dashscope.aliyuncs.com/compatible-mode/v1',protocol:'chat-completions',
    models:[{id:'qwen3.7-plus',label:'Qwen3.7 Plus'},{id:'qwen3.8-flash',label:'Qwen3.8 Flash'},{id:'qwen3.8-max',label:'Qwen3.8 Max'}],
    keyUrl:'https://bailian.console.aliyun.com/cn-beijing/model/settings/api-key',docsUrl:'https://help.aliyun.com/zh/model-studio/text-generation-model/',parameters:{max_tokens:4096}},
  {id:'zhipu',label:'智谱 · GLM',baseUrl:'https://open.bigmodel.cn/api/paas/v4',protocol:'chat-completions',
    models:[{id:'glm-5.3',label:'GLM-5.3'},{id:'glm-5.3-flash',label:'GLM-5.3 Flash'},{id:'glm-5.3-flashx',label:'GLM-5.3 FlashX'}],
    keyUrl:'https://bigmodel.cn/usercenter/proj-mgmt/apikeys',docsUrl:'https://docs.bigmodel.cn/cn/guide/develop/openai/introduction',parameters:{max_tokens:4096}},
  {id:'moonshot',label:'月之暗面 · Kimi',baseUrl:'https://api.moonshot.cn/v1',protocol:'chat-completions',
    models:[{id:'kimi-k3.1-pro',label:'Kimi K3.1 Pro'},{id:'kimi-k3.1-pro-highspeed',label:'Kimi K3.1 Pro Highspeed'},{id:'kimi-k3',label:'Kimi K3'}],
    keyUrl:'https://platform.kimi.com/console/api-keys',docsUrl:'https://platform.kimi.com/docs/models',parameters:{max_tokens:4096}},
  {id:'volcengine',label:'火山引擎 · 豆包',baseUrl:'https://ark.cn-beijing.volces.com/api/v3',protocol:'chat-completions',
    models:[{id:'doubao-seed-2-1-pro-260915',label:'豆包 Seed 2.1 Pro'},{id:'doubao-seed-2-1-lite-260915',label:'豆包 Seed 2.1 Lite'},{id:'doubao-seed-2-0-mini-260428',label:'豆包 Seed 2.0 Mini'}],
    keyUrl:'https://ark.volcengine.com/region:cn-beijing/apiKey',docsUrl:'https://ark.volcengine.com/region:cn-beijing/docs/chat-api',parameters:{max_tokens:4096}},
  {id:'baidu',label:'百度智能云 · 千帆',baseUrl:'https://qianfan.baidubce.com/v2',protocol:'chat-completions',
    models:[{id:'ernie-5.1',label:'ERNIE 5.1'},{id:'deepseek-v4.1-flash',label:'DeepSeek V4.1 Flash（千帆托管）'},{id:'deepseek-v4-pro',label:'DeepSeek V4 Pro（千帆托管）'}],
    keyUrl:'https://console.bce.baidu.com/iam/#/iam/apikey/list',docsUrl:'https://cloud.baidu.com/doc/qianfan-api/s/3m7of64lb',parameters:{max_tokens:4096}},
  {id:'siliconflow',label:'硅基流动',baseUrl:'https://api.siliconflow.cn/v1',protocol:'chat-completions',
    models:[{id:'deepseek-ai/DeepSeek-V4-Flash',label:'DeepSeek V4 Flash'}],
    keyUrl:'https://cloud.siliconflow.cn/account/ak',docsUrl:'https://docs.siliconflow.cn/docs/api/chat-completions-post',parameters:{max_tokens:4096}},
  {id:'openai',label:'OpenAI',baseUrl:'https://api.openai.com/v1',protocol:'chat-completions',
    models:[{id:'gpt-6-luna',label:'GPT-6 Luna'},{id:'gpt-6-sol',label:'GPT-6 Sol'}],
    keyUrl:'https://platform.openai.com/api-keys',docsUrl:'https://developers.openai.com/api/docs/models/gpt-6-luna',parameters:{reasoning_effort:'none',max_completion_tokens:4096}},
  {id:'google',label:'Google · Gemini',baseUrl:'https://generativelanguage.googleapis.com/v1beta/openai',protocol:'chat-completions',
    models:[{id:'gemini-3.8-flash',label:'Gemini 3.8 Flash'}],
    keyUrl:'https://aistudio.google.com/apikey',docsUrl:'https://ai.google.dev/gemini-api/docs/openai',parameters:{max_tokens:4096}},
  {id:'custom',label:'自定义 · OpenAI 兼容服务',baseUrl:'',protocol:'chat-completions',models:[],keyUrl:'',docsUrl:'',parameters:{max_tokens:2048}}
];
function modelProviderById(id){return MODEL_PROVIDERS.find(provider=>provider.id===id)||MODEL_PROVIDERS.find(provider=>provider.id==='custom');}
function inferModelProvider(config){
  const base=String(config?.baseUrl||'').replace(/\/+$/,'').replace(/\/chat\/completions$/,'');
  return MODEL_PROVIDERS.find(provider=>provider.id!=='custom'&&provider.baseUrl===base)?.id||'custom';
}
