import {useState} from 'react';
import {Button,Drawer,Dropdown} from 'antd';
import {BookOutlined,DownloadOutlined,DownOutlined,LogoutOutlined,QuestionCircleOutlined,UserOutlined} from '@ant-design/icons';
import {type Data} from './api';
import {uiLabel} from './display';
import {taskGuide} from './pageHelp';
import {manualAnchor} from '../manualSections.mjs';
import {deploymentPath} from './deployment';

type Workspace='business'|'studio';
const labels:Record<Workspace,string>={business:'业务工作台',studio:'建设工作台'};
const guides:Record<Workspace,Array<[string,string]>>={
 business:[['发起工作','选择业务应用或智能助理。'],['跟进事项','在我的任务中查看进度，处理补充信息。'],['审核与成果','核对待审事项，查看和下载成果。']],
 studio:[['员工与素材','维护数字员工、工作技能与设计资源，连接所需数据。'],['制作应用','创建应用，配置模型、规则、执行与页面。'],['运行交付','组织任务并核验原任务及交付文件。']]
};

/** Both workspaces share order, permissions, focus behavior and responsive controls. */
export default function WorkspaceHeaderActions({workspace,who,onSwitch,onLogout,pageTitle,pageDescription}:{workspace:Workspace;who:Data;onSwitch?:(next:Workspace)=>void;onLogout:()=>void;pageTitle:string;pageDescription:string}){
 const [helpOpen,setHelpOpen]=useState(false),displayName=who.displayName||uiLabel(who.subject);
 const switchTo=(next:Workspace)=>{if(next!==workspace)onSwitch?.(next);};
 const options=Object.entries(labels).map(([key,label])=>({key,label,disabled:key===workspace}));
 return <div className="workspace-header-actions unified-header-actions" data-workspace={workspace}>
  <Button className="workspace-help-button" type="text" icon={<QuestionCircleOutlined aria-hidden="true"/>} aria-label="使用指南" title="使用指南" onClick={()=>setHelpOpen(true)}/>
  {onSwitch?<>
   <div className="workspace-switch-desktop" role="group" aria-label="工作台切换">{(Object.keys(labels) as Workspace[]).map(value=><button key={value} type="button" aria-pressed={workspace===value} aria-label={labels[value]} onClick={()=>switchTo(value)}>{labels[value]}</button>)}</div>
   <Dropdown menu={{items:options,onClick:({key})=>switchTo(key as Workspace)}} trigger={['click']} placement="bottomRight"><Button className="workspace-switch-mobile" aria-label="切换工作台" aria-haspopup="menu">{workspace==='business'?'业务':'建设'}<DownOutlined aria-hidden="true"/></Button></Dropdown>
  </>:<span className="workspace-current">{labels[workspace]}</span>}
  <Dropdown menu={{items:[{key:'identity',disabled:true,label:<span className="account-menu-identity"><strong>{displayName}</strong>{who.tenantId&&<small>{who.tenantId}</small>}</span>},{type:'divider'},{key:'logout',icon:<LogoutOutlined aria-hidden="true"/>,label:'退出登录'}],onClick:({key})=>{if(key==='logout')onLogout();}}} trigger={['click']} placement="bottomRight">
   <Button className="workspace-account-button" type="text" aria-label="账户菜单" aria-haspopup="menu"><span className="workspace-avatar" aria-hidden="true"><UserOutlined aria-hidden="true"/></span><span className="workspace-account-name" title={displayName}>{displayName}</span><DownOutlined className="account-chevron"/></Button>
  </Dropdown>
  <Drawer title="使用指南" width="min(440px,100vw)" open={helpOpen} onClose={()=>setHelpOpen(false)} rootClassName="workspace-help-drawer" extra={<Button type="text" onClick={()=>setHelpOpen(false)}>关闭指南</Button>}>
   <section><h2>{pageTitle}</h2><p>{pageDescription}</p></section>
   <ol className="workspace-help-steps">{taskGuide(pageTitle,guides[workspace]).map(([title,description])=><li key={title}><strong>{title}</strong><p>{description}</p></li>)}</ol>
   <div className="workspace-manual-actions"><Button href={deploymentPath('/manual/index.html#'+manualAnchor(workspace,pageTitle))} target="_blank" rel="noopener noreferrer" icon={<BookOutlined aria-hidden="true"/>}>完整操作手册</Button><Button href={deploymentPath('/manual/manual.pdf')} download="本元通用智能体平台操作手册-图文版.pdf" icon={<DownloadOutlined aria-hidden="true"/>}>下载手册</Button></div>
   <p className="workspace-help-note">合成数据与实际业务分别标注。运行状态、限制和依据以原记录为准。</p>
  </Drawer>
 </div>;
}
