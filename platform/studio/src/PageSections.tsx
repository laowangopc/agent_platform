import {useId,useLayoutEffect,useRef,useState,type ReactNode,type KeyboardEvent} from 'react';

export interface PageSection {key:string;label:string;content:ReactNode;disabled?:boolean;}

/** Mount a section on first use, keep its draft, and restore that section's reading position. */
export default function PageSections({items,label,activeKey,defaultKey,onChange,keepAllMounted=false}:{items:PageSection[];label:string;activeKey?:string;defaultKey?:string;onChange?:(key:string)=>void;keepAllMounted?:boolean}){
 const id=useId(),root=useRef<HTMLElement>(null),[chosen,setChosen]=useState(defaultKey||items[0]?.key||'');
 const active=items.some(item=>item.key===(activeKey??chosen))?(activeKey??chosen):items.find(item=>!item.disabled)?.key||'';
 const visited=useRef(new Set<string>()),positions=useRef(new Map<string,number>());visited.current.add(active);
 const scrollRoot=()=>root.current?.closest<HTMLElement>('.ant-modal-body,.ant-drawer-body,.workspace-scroll,.business-content,.main > main');
 useLayoutEffect(()=>{const node=scrollRoot();if(node)node.scrollTop=positions.current.get(active)||0;},[active]);
 useLayoutEffect(()=>{const node=scrollRoot(),heading=node?.querySelector<HTMLElement>(':scope > .page-heading,:scope > .business-page-heading');if(!node||!heading)return;const update=()=>node.style.setProperty('--workspace-heading-height',heading.getBoundingClientRect().height+'px');update();const observer=new ResizeObserver(update);observer.observe(heading);return()=>observer.disconnect();},[]);
 function select(key:string){const item=items.find(item=>item.key===key);if(!item||key===active||item.disabled)return;const node=scrollRoot();if(node)positions.current.set(active,node.scrollTop);setChosen(key);onChange?.(key);}
 useLayoutEffect(()=>{const node=root.current;if(!node)return;const reveal=(event:Event)=>{const panel=Array.from(node.children).find(child=>child.hasAttribute('data-panel-key')&&child.contains(event.target as Node)) as HTMLElement|undefined;if(panel)select(panel.dataset.panelKey!);};node.addEventListener('uap-reveal-editor',reveal);return()=>node.removeEventListener('uap-reveal-editor',reveal);},[active,onChange]);
 function keyDown(event:KeyboardEvent<HTMLButtonElement>,key:string){
  const available=items.filter(item=>!item.disabled),index=available.findIndex(item=>item.key===key);
  const next=event.key==='ArrowRight'?available[(index+1)%available.length]:event.key==='ArrowLeft'?available[(index-1+available.length)%available.length]:event.key==='Home'?available[0]:event.key==='End'?available.at(-1):undefined;
  if(!next)return;event.preventDefault();select(next.key);root.current?.querySelector<HTMLButtonElement>('[data-section-key="'+CSS.escape(next.key)+'"]')?.focus();
 }
 return <section ref={root} className="page-sections" data-section-active={active}><div className="page-section-nav" role="tablist" aria-label={label}>{items.map(item=><button type="button" role="tab" key={item.key} id={id+'-tab-'+item.key} aria-controls={id+'-panel-'+item.key} aria-selected={item.key===active} tabIndex={item.key===active?0:-1} disabled={item.disabled} data-section-key={item.key} onClick={()=>select(item.key)} onKeyDown={event=>keyDown(event,item.key)}>{item.label}</button>)}</div>{items.map(item=>keepAllMounted||visited.current.has(item.key)?<div key={item.key} data-panel-key={item.key} id={id+'-panel-'+item.key} role="tabpanel" aria-labelledby={id+'-tab-'+item.key} hidden={item.key!==active} className="page-section-panel">{item.content}</div>:null)}</section>;
}
