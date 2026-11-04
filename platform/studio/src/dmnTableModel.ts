import {executableDmn} from './dmnModel';

export type DecisionTableRow={id:string;inputs:string[];outputs:string[]};
export type DecisionTableView={key:string;name:string;hitPolicy:string;aggregation:string;inputs:string[];outputs:string[];outputTypes:string[];rows:DecisionTableRow[]};
export type DecisionTableEdit=
 | {kind:'cell';row:number;column:number;side:'input'|'output';value:string}
 | {kind:'add-row'}|{kind:'remove-row';row:number}
 | {kind:'policy';value:string}|{kind:'aggregation';value:string};

const policies=new Set(['UNIQUE','FIRST','ANY','COLLECT']);
const aggregations=new Set(['','SUM','MIN','MAX','COUNT']);
function children(element:Element,name:string):Element[]{return Array.from(element.childNodes).filter((node):node is Element=>node.nodeType===1&&(node as Element).localName===name&&(node as Element).namespaceURI===element.namespaceURI);}
function text(element:Element|undefined):string{return element?.textContent||'';}
function entryText(element:Element):string{const entries=children(element,'text');if(entries.length>1)throw new Error('表格单元格包含多段表达式，请使用高级源码检查。');return text(entries[0]);}
function documentFor(xml:string):Document{executableDmn(xml);return new DOMParser().parseFromString(xml,'application/xml');}
function tables(document:Document){
 const root=document.documentElement;
 return children(root,'decision').flatMap((decision,index)=>{
  const values=children(decision,'decisionTable');
  if(values.length>1)throw new Error('同一决策包含多个表格定义，请使用高级源码检查。');
  return values.map(table=>({key:'decision-'+index,decision,table}));
 });
}
function view(key:string,decision:Element,table:Element):DecisionTableView{
 const inputs=children(table,'input'),outputs=children(table,'output'),rules=children(table,'rule');
 if(!outputs.length||inputs.length>30||outputs.length>10||rules.length>200)throw new Error('此表格超出当前编辑范围，请使用图形或高级源码编辑。');
 return {key,name:decision.getAttribute('name')||decision.getAttribute('id')||'未命名决策',hitPolicy:table.getAttribute('hitPolicy')||'UNIQUE',aggregation:table.getAttribute('aggregation')||'',
  inputs:inputs.map((input,index)=>input.getAttribute('label')||text(children(children(input,'inputExpression')[0]||input,'text')[0])||'条件 '+(index+1)),
  outputs:outputs.map((output,index)=>output.getAttribute('label')||output.getAttribute('name')||'结果 '+(index+1)),
  outputTypes:outputs.map(output=>output.getAttribute('typeRef')||''),
  rows:rules.map((rule,index)=>{const inputEntries=children(rule,'inputEntry'),outputEntries=children(rule,'outputEntry');
   if(inputEntries.length!==inputs.length||outputEntries.length!==outputs.length)throw new Error('表格行与输入输出列不一致，请使用高级源码检查。');
   return {id:rule.getAttribute('id')||'row-'+index,inputs:inputEntries.map(entryText),outputs:outputEntries.map(entryText)};
  })};
}
export function readDecisionTables(xml:string):DecisionTableView[]{if(!xml.trim())return [];const document=documentFor(xml);return tables(document).map(({key,decision,table})=>view(key,decision,table));}

/** Change a specific standard decision table while retaining the rest of the XML DOM. */
export function editDecisionTable(xml:string,key:string,change:DecisionTableEdit):string{
 const document=documentFor(xml),selected=tables(document).find(table=>table.key===key);
 if(!selected)throw new Error('所选决策表已改变，请重新选择后编辑。');
 const model=view(selected.key,selected.decision,selected.table),table=selected.table,rules=children(table,'rule');
 const at=(items:Element[],index:number)=>{if(!Number.isInteger(index)||index<0||index>=items.length)throw new Error('所选行或列已改变，请重新选择。');return items[index];};
 if(change.kind==='cell'){
  if(change.value.length>50_000)throw new Error('单元格表达式过长，请缩短后重试。');
  const rule=at(rules,change.row),entry=at(children(rule,change.side==='input'?'inputEntry':'outputEntry'),change.column);
  let target=children(entry,'text')[0];if(!target){target=document.createElementNS(table.namespaceURI,(table.prefix?table.prefix+':':'')+'text');entry.appendChild(target);}target.textContent=change.value;
 }else if(change.kind==='add-row'){
  if(rules.length>=200)throw new Error('当前最多支持 200 行，请拆分决策后再添加。');
  const known=new Set(Array.from(document.getElementsByTagNameNS('*','*')).map(element=>element.getAttribute('id')).filter(Boolean));
  const node=(name:string)=>document.createElementNS(table.namespaceURI,(table.prefix?table.prefix+':':'')+name);
  const id=(name:string)=>{let value:string;do{value=name+'_'+crypto.randomUUID().replace(/-/g,'');}while(known.has(value));known.add(value);return value;};
  const rule=node('rule');rule.setAttribute('id',id('rule'));
  for(const [kind,count,initial] of [['inputEntry',model.inputs.length,'-'],['outputEntry',model.outputs.length,'null'],['annotationEntry',children(table,'annotation').length,'']] as const){
   for(let i=0;i<count;i++){const entry=node(kind);entry.setAttribute('id',id(kind));const value=node('text');value.textContent=initial;entry.appendChild(value);rule.appendChild(entry);}
  }
  table.appendChild(rule);
 }else if(change.kind==='remove-row'){
  table.removeChild(at(rules,change.row));
 }else if(change.kind==='policy'){
  if(!policies.has(change.value))throw new Error('请选择当前支持的命中策略。');
  table.setAttribute('hitPolicy',change.value);if(change.value!=='COLLECT')table.removeAttribute('aggregation');
 }else{
  if(model.hitPolicy!=='COLLECT'||!aggregations.has(change.value))throw new Error('汇总方式只适用于收集命中策略。');
  if(change.value&&model.outputs.length!==1)throw new Error('汇总命中只支持单个结果列。');
  if(change.value)table.setAttribute('aggregation',change.value);else table.removeAttribute('aggregation');
 }
 const result=new XMLSerializer().serializeToString(document);executableDmn(result);return result;
}
