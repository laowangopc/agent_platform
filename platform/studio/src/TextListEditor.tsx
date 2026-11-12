import {useRef,useState} from 'react';
import {Alert,Button,Input} from 'antd';
import {DeleteOutlined,PlusOutlined} from '@ant-design/icons';

/** One free-text entry per row; no dictionary lookup or implicit example/default. */
export default function TextListEditor({value,onChange,label='示例业务问题',addLabel='添加示例问题'}:{value:unknown;onChange:(value:string[])=>void;label?:string;addLabel?:string}){
 const root=useRef<HTMLDivElement>(null),[chosen,setChosen]=useState(0);
 if(!Array.isArray(value)||value.some(item=>typeof item!=='string'))return <div data-guidance-issue={label+'须为文本列表，请在完整定义中修正。'}><Alert type="warning" showIcon message={label+'的原始配置已保留，请在完整定义中修正为文本列表。'}/></div>;
 const items:string[]=value,page=Math.min(chosen,Math.max(0,Math.ceil(items.length/10)-1));
 const rows=items.slice(page*10,(page+1)*10);
 function add(){const index=items.length;setChosen(Math.floor(index/10));onChange([...items,'']);requestAnimationFrame(()=>root.current?.querySelector<HTMLTextAreaElement>('[data-text-list-index="'+index+'"] textarea')?.focus());}
 return <div ref={root} className="text-list-editor" aria-label={label+'列表'}>
  {rows.map((item,offset)=>{const index=page*10+offset;return <div key={index} className="text-list-row" data-text-list-index={index}>
   <Input.TextArea aria-label={label+' '+(index+1)} value={item} autoSize={{minRows:2,maxRows:6}} onChange={event=>onChange(value.map((old,at)=>at===index?event.target.value:old))}/>
   <Button type="text" danger icon={<DeleteOutlined aria-hidden="true"/>} aria-label={'删除'+label+' '+(index+1)} onClick={()=>onChange(value.filter((_,at)=>at!==index))}/>
  </div>;})}
  {value.length>10&&<div className="collection-pager"><span>第 {page+1} 页 · 共 {value.length} 条</span><span><Button size="small" disabled={!page} onClick={()=>setChosen(page-1)}>上一页</Button><Button size="small" disabled={(page+1)*10>=value.length} onClick={()=>setChosen(page+1)}>下一页</Button></span></div>}
  <Button size="small" type="dashed" icon={<PlusOutlined aria-hidden="true"/>} onClick={add}>{addLabel}</Button>
 </div>;
}
