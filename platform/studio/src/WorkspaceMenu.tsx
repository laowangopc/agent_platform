import {useEffect,useId,useState,type ReactNode} from 'react';
import {Button,Drawer} from 'antd';
import {MenuOutlined} from '@ant-design/icons';

/** CSS keeps the desktop navigation and reveals this control at <=1100px.
 * AntD owns the dialog's focus trap, Escape handling and focus restoration. */
export default function WorkspaceMenu({title,children}:{title:string;children:(close:()=>void)=>ReactNode}){
 const [open,setOpen]=useState(false),id=useId();
 const close=()=>setOpen(false);
 useEffect(()=>{
  const viewport=window.matchMedia('(max-width: 1100px)');
  const changed=()=>{if(!viewport.matches)setOpen(false);};
  viewport.addEventListener('change',changed);
  return()=>viewport.removeEventListener('change',changed);
 },[]);
 return <>
  <Button className="mobile-menu-toggle" aria-label="打开导航" aria-expanded={open} aria-controls={id} icon={<MenuOutlined aria-hidden="true"/>} onClick={()=>setOpen(true)}><span className="nav-toggle-label">导航</span></Button>
  <Drawer rootClassName="workspace-drawer" title={title} placement="left" width="min(360px, 100vw)" open={open} onClose={close} keyboard forceRender closable={false} extra={<Button type="text" onClick={close}>关闭导航</Button>}>
   <div id={id} className="workspace-drawer-content">{children(close)}</div>
  </Drawer>
 </>;
}
