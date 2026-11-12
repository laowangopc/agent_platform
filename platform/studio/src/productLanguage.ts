/** Presentation-only vocabulary. Never apply this to transport IDs or customer content. */
export const customerTerms:Record<string,string>={
 '领域应用包':'应用管理','领域包':'应用','领域名称':'应用名称','领域能力模型':'业务能力设置',
 '构建工作台':'制作应用','构建应用':'制作应用','继续构建':'继续制作','构建阶段':'制作阶段','当前构建章节':'当前制作内容',
 '快照与推理':'数据核验','数据快照':'数据版本','快照':'数据版本','本体包':'业务概念与规则','本体':'业务规则','语义映射':'业务字段对照',
 '语义绑定':'业务含义关联','概念 URI':'业务概念编号','属性 URI':'业务属性编号','语义标识':'业务含义编号',
 '智能体与技能':'数字员工与工作技能','智能体执行':'数字员工测试','智能体':'数字员工','技能':'工作技能',
 '创作资源与能力':'创作素材','独立资产':'可复用资源','资产':'资源','执行器':'处理程序',
 '不可变版本':'固定版本','装配':'组合配置','安装与装配':'应用安装','依赖':'关联配置','绑定':'关联',
 'Skill':'工作技能','Agent':'数字员工','SOP':'处理步骤','Harness':'会话服务','Super-agent':'项目协调',
 'JSON Schema':'字段说明','JSON':'代码配置','Turtle':'规则代码','SHACL':'数据检查规则',
 '词元':'文字用量','token':'文字用量','数据模式':'资料来源','幂等标识':'防重复编号',
 '高级设置':'更多设置','高级信息':'补充信息','标识':'编号','执行定义':'工作设置','发布评测策略':'发布前检查',
 '运行证据':'处理记录','原运行':'原任务','封存':'保存归档','执行支撑':'功能支持',
};
export function customerText(value:string):string {
 const pattern=new RegExp(Object.keys(customerTerms).sort((a,b)=>b.length-a.length).map(key=>{const escaped=key.replace(/[.*+?^${}()|[\]\\]/g,'\\$&');return /^[A-Za-z-]+$/.test(key)?'(?<![A-Za-z0-9_])'+escaped+'(?![A-Za-z0-9_])':escaped;}).join('|'),'g');
 // One pass over original copy: replacements must never translate themselves.
 return value.replace(pattern,key=>customerTerms[key]);
}
export function readableBytes(value:unknown):string{
 const n=Number(value);if(!Number.isFinite(n)||n<0)return '大小未记录';
 return n<1024?n+' 字节':n<1024**2?(n/1024).toFixed(1)+' 千字节':(n/1024**2).toFixed(1)+' 兆字节';
}
