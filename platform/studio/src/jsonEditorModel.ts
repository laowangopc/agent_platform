export type JsonKind='string'|'number'|'boolean'|'object'|'array'|'null';
export type JsonObject=Record<string,any>;

export function jsonKind(value:unknown):JsonKind {
 if(value===null||value===undefined)return 'null';
 if(Array.isArray(value))return 'array';
 return typeof value as Exclude<JsonKind,'array'|'null'>;
}
export function emptyJsonValue(kind:JsonKind):any {
 return kind==='object'?{}:kind==='array'?[]:kind==='number'?0:kind==='boolean'?false:kind==='null'?null:'';
}
export function parseJsonDraft(text:string,expected?:JsonKind|JsonKind[]):any {
 let parsed:any;
 try {parsed=JSON.parse(text);}catch {throw new Error('JSON 语法不完整，请检查引号、逗号和括号。');}
 if(expected&&(Array.isArray(expected)?!expected.includes(jsonKind(parsed)):jsonKind(parsed)!==expected))throw new Error(Array.isArray(expected)?'此配置需要一个对象或空值。':expected==='object'?'此配置需要一个 JSON 对象。':expected==='array'?'此配置需要一个 JSON 列表。':'请保留此配置的原始数据类型。');
 return parsed;
}
export function addJsonField(value:JsonObject,name:string,kind:JsonKind):JsonObject {
 const key=name.trim();
 if(!key)throw new Error('请填写配置项名称。');
 if(Object.hasOwn(value,key))throw new Error('配置项名称已存在，请换一个名称。');
 // A computed own property also preserves names such as __proto__ as data.
 return {...value,[key]:emptyJsonValue(kind)};
}
export function removeJsonField(value:JsonObject,name:string):JsonObject {
 return Object.fromEntries(Object.entries(value).filter(([key])=>key!==name));
}
export function newJsonListItem(items:unknown[],kind:JsonKind,name=''):any {
 // Never clone another row's identifiers, permissions or business values.
 const templates:Record<string,JsonObject>={
  objectTypes:{id:'',name:'',fields:[]},agents:{id:'',name:'',instructions:'',skillIds:[]},
  skills:{id:'',name:'',instructions:'',inputSchema:{type:'object'},outputSchema:{type:'object'},toolIds:[]},
  rules:{id:'',name:'',expression:'',inputs:{}},actions:{id:'',name:'',effect:'read',requiresApproval:false,toolId:''},
  pages:{id:'',name:'',kind:'list',layout:[]},workflows:{id:'',name:'',nodes:[]},
 };
 if(kind==='object'&&templates[name])return structuredClone(templates[name]);
 const example=items.find(item=>jsonKind(item)===kind);
 if(kind==='object'&&example)return Object.fromEntries(Object.entries(example as JsonObject).map(([key,item])=>[key,emptyJsonValue(jsonKind(item))]));
 return emptyJsonValue(kind);
}

/** A draft stays on the screen exactly as typed when the parent accepts it. */
export function sourceMatchesValue(text:string,value:unknown):boolean {
 try{return JSON.stringify(JSON.parse(text))===JSON.stringify(value);}catch{return false;}
}
