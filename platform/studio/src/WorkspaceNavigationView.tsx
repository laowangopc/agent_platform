import {useEffect,useId,useState,type ReactNode} from 'react';
import {Input} from 'antd';
import {DownOutlined,SearchOutlined} from '@ant-design/icons';
import {sectionForRoute,visibleWorkspaceGroups,type WorkspaceEntry,type WorkspaceGroup} from './workspaceNavigation';

export interface NavigationEntry extends WorkspaceEntry {icon?:ReactNode;badge?:number}
export default function WorkspaceNavigation({label,groups,entries,active,onNavigate}:{label:string;groups:readonly WorkspaceGroup[];entries:readonly NavigationEntry[];active:string;onNavigate:(id:string)=>void}){
 const [expanded,setExpanded]=useState(sectionForRoute(groups,active)?.id??''),[query,setQuery]=useState('');
 const id=useId(),entryMap=new Map(entries.map(entry=>[entry.id,entry]));
 useEffect(()=>{setExpanded(sectionForRoute(groups,active)?.id??'');},[active,groups]);
 const visible=visibleWorkspaceGroups(groups,entries,query);
 return <nav className="workspace-nav task-navigation" aria-label={label}>
  <Input className="nav-search" aria-label={'查找'+label+'功能'} prefix={<SearchOutlined aria-hidden="true"/>} placeholder="查找功能" allowClear value={query} onChange={e=>setQuery(e.target.value)} onKeyDown={e=>{if(e.key==='Escape'){e.stopPropagation();setQuery('');}}}/>
  {query&&<span className="nav-search-status" role="status">{visible.reduce((n,g)=>n+g.entries.length,0)} 个可用入口</span>}
  {visible.map(group=>{
   const single=group.routes.length===1,open=!!query.trim()||expanded===group.id,current=group.routes.includes(active),panelId=id+'-'+group.id,badge=group.entries.reduce((total,entry)=>total+(entryMap.get(entry.id)?.badge||0),0);
   if(single){const entry=entryMap.get(group.entries[0].id)!;return <button type="button" key={group.id} className={'nav-single '+(active===entry.id?'active':'')} aria-current={active===entry.id?'page':undefined} onClick={()=>{onNavigate(entry.id);setQuery('');}}>{entry.icon}<span>{entry.label}</span></button>;}
   return <div key={group.id} className={'nav-group '+(current?'contains-current':'')}>
    <button type="button" className="nav-group-toggle" title={group.description} aria-expanded={open} aria-controls={panelId} onClick={()=>{setExpanded(open?'':group.id);setQuery('');}}><span><strong>{group.label}</strong></span>{badge>0&&!open&&<em aria-label={badge+' 项待处理'}>{badge}</em>}<DownOutlined className={open?'expanded':''}/></button>
    <div id={panelId} className="nav-group-items" hidden={!open}>{group.entries.map(entry=>{const full=entryMap.get(entry.id)!;return <button type="button" key={entry.id} title={entry.description} aria-current={active===entry.id?'page':undefined} className={active===entry.id?'active':''} onClick={()=>{onNavigate(entry.id);setQuery('');}}>{full.icon}<span>{entry.label}</span>{!!full.badge&&<em aria-label={full.badge+' 项待处理'}>{full.badge}</em>}</button>;})}</div>
   </div>;
  })}
  {!visible.length&&<p className="nav-empty" role="status">没有匹配入口，请换个关键词。</p>}
 </nav>;
}
