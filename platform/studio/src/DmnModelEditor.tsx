import {useCallback,useEffect,useMemo,useRef,useState} from 'react';
import {Alert,Button,Input,Modal,Space,Tabs,Upload} from 'antd';
import dmnScriptUrl from '@kie-tools/kie-editors-standalone/dist/dmn/index.js?url';
import {dmnFrameDocument} from './dmnFrame';
import {executableDmn,INITIAL_DMN,modelDownload} from './dmnModel';
import DmnDecisionTables from './DmnDecisionTables';

export default function DmnModelEditor({value,onChange,onDirty,registerFlush}:{value:string;onChange:(xml:string)=>void;onDirty:()=>void;registerFlush:(flush:(()=>Promise<string>)|undefined)=>void}){
 const frame=useRef<HTMLIFrameElement>(null),latest=useRef(value),changed=useRef(false),ready=useRef(false),callbacks=useRef({onChange,onDirty});
 const pending=useRef(new Map<string,{resolve:(content:string)=>void;reject:(error:Error)=>void;timer:ReturnType<typeof setTimeout>}>());
 const [error,setError]=useState(''),[tab,setTab]=useState('table'),[opened,setOpened]=useState(false),[mount,setMount]=useState(0);
 const activeTab=useRef(tab);activeTab.current=tab;
 const channel=useMemo(()=>crypto.randomUUID(),[mount]);
 const document=useMemo(()=>dmnFrameDocument(dmnScriptUrl,channel,window.location.origin),[channel]);
 callbacks.current={onChange,onDirty};
 const post=useCallback((kind:string,next?:unknown)=>frame.current?.contentWindow?.postMessage({channel,kind,value:next},window.location.origin),[channel]);
 const flush=useCallback(async()=>{
  if(tab!=='diagram')return executableDmn(latest.current);
  if(!ready.current){if(!changed.current)return executableDmn(latest.current);throw new Error('编辑器正在载入，请稍后保存。');}
  const id=crypto.randomUUID();
  const xml=await new Promise<string>((resolve,reject)=>{const timer=setTimeout(()=>{pending.current.delete(id);reject(new Error('模型读取未完成，请稍后重试。'));},15000);pending.current.set(id,{resolve,reject,timer});post('content',id);});
  const canonical=executableDmn(xml);latest.current=canonical;callbacks.current.onChange(canonical);return canonical;
 },[post,tab]);
 useEffect(()=>{registerFlush(flush);return()=>registerFlush(undefined);},[flush,registerFlush]);
 useEffect(()=>{if(value===latest.current)return;latest.current=value;changed.current=false;setError('');if(ready.current)post('open',value);},[value,post]);
 useEffect(()=>{
  ready.current=false;setOpened(false);
  const receive=(event:MessageEvent)=>{
   if(event.source!==frame.current?.contentWindow||event.origin!==window.location.origin||event.data?.channel!==channel)return;
   const {kind,value:incoming}=event.data;
   if(kind==='ready'){ready.current=true;post('open',latest.current);}
   else if(kind==='opened')setOpened(true);
   else if(kind==='dirty'&&activeTab.current==='diagram'){changed.current=true;callbacks.current.onDirty();}
   else if(kind==='changed'&&activeTab.current==='diagram'&&typeof incoming==='string'){try{const xml=executableDmn(incoming);latest.current=xml;callbacks.current.onChange(xml);setError('');}catch(e){setError((e as Error).message);}}
   else if(kind==='content'&&incoming&&typeof incoming.id==='string'&&typeof incoming.content==='string'){const waiting=pending.current.get(incoming.id);if(waiting){clearTimeout(waiting.timer);pending.current.delete(incoming.id);waiting.resolve(incoming.content);}}
   else if(kind==='error')setError('模型未能载入，请检查文件或切换到源码编辑。');
  };
  window.addEventListener('message',receive);
  return()=>{window.removeEventListener('message',receive);ready.current=false;for(const entry of pending.current.values()){clearTimeout(entry.timer);entry.reject(new Error('编辑器已关闭，请重新打开模型。'));}pending.current.clear();};
 },[channel,post]);
 async function switchTab(next:string){try{const xml=await flush();latest.current=xml;if(next==='diagram'&&ready.current)post('open',xml);setError('');setTab(next);}catch(e){setError((e as Error).message);}}
 function editTable(xml:string){latest.current=xml;changed.current=false;onChange(xml);onDirty();}
 function replace(xml:string){try{const checked=executableDmn(xml);latest.current=checked;changed.current=false;onChange(checked);onDirty();if(ready.current)post('open',checked);setError('');}catch(e){setError((e as Error).message);}}
 return <div className="dmn-model-editor">
  <Space wrap style={{marginBottom:12}}>
   <Button onClick={()=>Modal.confirm({title:'使用决策表样例？',content:'当前模型将替换为虚构的金额复核样例，保存后写入当前草稿。',okText:'替换模型',cancelText:'保留当前模型',onOk:()=>replace(INITIAL_DMN)})}>使用决策表样例</Button>
   <Upload accept=".dmn,.xml" maxCount={1} showUploadList={false} beforeUpload={file=>{if(file.size>1_000_000){setError('模型文件超过大小限制，请选择小于 1 MB 的文件。');return false;}void file.text().then(xml=>{if(latest.current.trim())Modal.confirm({title:'导入并替换当前模型？',content:'保存前可使用工作台的还原编辑恢复原内容。',okText:'导入模型',cancelText:'取消',onOk:()=>replace(xml)});else replace(xml);}).catch(()=>setError('文件未能读取，请重新选择。'));return false;}}><Button>导入模型</Button></Upload>
   <Button onClick={()=>void flush().then(xml=>modelDownload('decision-model.dmn',xml)).catch(e=>setError(e.message))}>导出模型</Button>
   <Button disabled={!opened||tab!=='diagram'} onClick={()=>post('undo')}>撤销</Button><Button disabled={!opened||tab!=='diagram'} onClick={()=>post('redo')}>重做</Button>
   <Button onClick={()=>void flush().then(()=>{setError('');setMount(n=>n+1);}).catch(e=>setError(e.message))}>重新载入编辑器</Button>
  </Space>
  {error&&<Alert type="warning" showIcon message={error} style={{marginBottom:12}}/>}
  <p className="field-help">在决策表中填写条件与结果，保存草稿后保留修改。图形和源码使用同一个模型。</p>
  <Tabs activeKey={tab} onChange={next=>void switchTab(next)} items={[
   {key:'table',label:'决策表编辑',children:<DmnDecisionTables xml={value} onChange={editTable}/>},
   {key:'diagram',label:'图形与决策表',children:<iframe key={channel} ref={frame} title="决策图形编辑器" srcDoc={document} sandbox="allow-scripts allow-same-origin" style={{width:'100%',height:650,border:'1px solid #d9e2ef',borderRadius:8}}/>},
   {key:'source',label:'高级源码编辑',children:<><p>此入口供模型建设人员编辑完整决策定义。</p><Input.TextArea aria-label="决策模型源码" className="mono" rows={25} value={value} onChange={event=>{latest.current=event.target.value;onChange(event.target.value);onDirty();}}/></>},
  ]}/>
 </div>;
}
