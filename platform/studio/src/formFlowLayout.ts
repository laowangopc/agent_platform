import {Children,Fragment,cloneElement,isValidElement,type ReactElement,type ReactNode} from 'react';
import {ConfigProvider} from 'antd';
import {cleanFieldName,flowGroupFor,type FormFlow} from './formFlows';

/** Stable React keys keep source drafts alive when feedback is inserted or removed. */
export function partitionFlowChildren(children:ReactNode,flow:FormFlow,fieldType:unknown,sharedType:unknown){
 const groups:Record<string,ReactNode[]>={},shared:ReactNode[]=[];
 const walk=(nodes:ReactNode,path=''):Record<string,ReactNode[]>=>{
  const result:Record<string,ReactNode[]>={};const add=(key:string,node:ReactNode)=>(result[key]??=[]).push(node);
  Children.toArray(nodes).forEach((node,index)=>{
   if(!isValidElement(node)){if(node)add(flow.contentGroup,node);return;}
   const item=node as ReactElement<any>,props=item.props,location=path+'.'+String(item.key??index),label=typeof props.name==='string'?cleanFieldName(props.name):typeof props.label==='string'?props.label:typeof props.title==='string'?props.title:'';
   if(item.type===sharedType){shared.push(item);return;}
   if(item.type===fieldType){add(flowGroupFor(flow,label),cloneElement(item,{key:location+':'+label,required:props.required||flow.required.includes(label)}));return;}
   if((item.type===Fragment||item.type===ConfigProvider||typeof item.type==='string'&&['div','section','fieldset'].includes(item.type))&&props.children&&!props.id&&!props['data-flow-opaque']){
    for(const [key,content] of Object.entries(walk(props.children,location)))add(key,cloneElement(item,{key:location+':'+key},content));return;
   }
   add(flowGroupFor(flow,label),cloneElement(item,{key:location}));
  });return result;
 };
 const important=(node:ReactNode):boolean=>isValidElement(node)&&(!!(node.props as any).required||Children.toArray((node.props as any).children).some(important));
 Object.assign(groups,walk(children));for(const content of Object.values(groups))content.sort((a,b)=>Number(important(b))-Number(important(a)));return {groups,shared};
}
