import type {Data} from './api';
import {effectiveBusinessApp} from './formDefaults';
export const packageSteps=[{key:'basic',label:'基本信息'},{key:'entry',label:'使用入口'},{key:'input',label:'填写项目'},{key:'review',label:'核对创建'}] as const;
export type PackageStep=typeof packageSteps[number]['key'];
export function packageBasicIssues(value:Data):Record<string,string>{
 const issues:Record<string,string>={};
 for(const [key,label] of [['name','应用名称'],['id','应用编号'],['version','应用版本']])if(typeof value[key]!=='string'||!value[key].trim())issues[key]='请填写'+label+'。';
 if(!issues.id&&!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$/.test(value.id))issues.id='编号使用字母或数字开头，可包含点、连接符和下划线，最多120位。';
 if(!issues.version&&!/^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$/.test(value.version))issues.version='版本使用三段数字，如 1.0.0。';
 return issues;
}
export function packageInstallIssue(value:Data):string|undefined{
 return value.protocolVersion==='2.0'&&!['industry','application'].includes(value.packageKind)?'请选择包用途。':undefined;
}
/** A review is a projection only; defaults and references are never inserted. */
export function packageReview(value:Data){
 const app=effectiveBusinessApp(value),properties=app?.inputSchema?.properties;
 return {name:value.name,id:value.id,version:value.version,description:value.description??'',entryName:app.name,entryConfigured:value.businessApp!==undefined,fieldCount:properties&&typeof properties==='object'&&!Array.isArray(properties)?Object.keys(properties).length:0,requiredCount:Array.isArray(app?.inputSchema?.required)?app.inputSchema.required.length:0};
}
