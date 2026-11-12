import {usePageRefresh} from './PageRefresh';
import {useEffect,useRef,useState} from 'react';
import {Alert,Button,Card,Descriptions,Empty,Input,Modal,Select,Space,Table,Tabs,Tag} from 'antd';
import {api,Data,enc} from './api';
import {FieldLabel,JsonEditor,EditorModal} from './EditorParts';
import {errorMessage,uiLabel} from './display';
import Users from './Users';

type RegistryKind='projects'|'environments';
type EditState={kind:RegistryKind;id?:string;revision:number;payload:Data};
type Proposal={environmentId:string;operation:'deploy'|'rollback';packageId:string;version:string;digest:string;expectedRevision:number};
function payloadOf(value:Data){const payload=structuredClone(value);for(const key of ['revision','expectedRevision','createdAt','updatedAt'])delete payload[key];return payload;}
function errorText(error:unknown){const text=errorMessage(error),original=error instanceof Error?error.message:String(error);return /409|CONFLICT|revision changed/i.test(original)?text+'。服务器记录已变化，请重新加载并核对后提交；当前编辑已保留。':text;}
const shortDigest=(value:unknown)=>String(value||'').slice(0,16)||'—';

export default function Governance(){
 const [section,setSection]=useState('');
 const [policies,setPolicies]=useState<Data[]>([]),[projects,setProjects]=useState<Data[]>([]),[environments,setEnvironments]=useState<Data[]>([]),[packages,setPackages]=useState<Data[]>([]),[who,setWho]=useState<Data>({});
 const [policy,setPolicy]=useState<Data>(),[editing,setEditing]=useState<EditState>(),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[loadErrors,setLoadErrors]=useState<Record<string,string>>({}),[editError,setEditError]=useState(''),[policyError,setPolicyError]=useState('');
 const [environment,setEnvironment]=useState<Data>(),[deployments,setDeployments]=useState<Data[]>([]),[history,setHistory]=useState<Data[]>([]),[deploymentLoading,setDeploymentLoading]=useState(false),[deploymentErrors,setDeploymentErrors]=useState<Record<string,string>>({}),[proposal,setProposal]=useState<Proposal>(),[proposalError,setProposalError]=useState('');
 const deploymentRequest=useRef(0);
 const canManage=(who.roles||[]).some((role:string)=>['ADMIN','BUILDER'].includes(role)),canSetPolicy=(who.roles||[]).includes('ADMIN');
 async function work(fn:()=>Promise<unknown>,report:(value:string)=>void=setError){setBusy(true);report('');try{await fn();}catch(e){report(errorText(e));}finally{setBusy(false);}}
 async function load(){
  const endpoints=['/governance/policies','/projects','/environments','/packages','/me'],keys=['policies','projects','environments','packages','identity'];
  const results=await Promise.allSettled(endpoints.map(path=>api(path))),errors:Record<string,string>={};
  results.forEach((result,index)=>{if(result.status==='rejected'){errors[keys[index]]=errorText(result.reason);if(index===4)setWho({});return;}if(index===0)setPolicies(result.value);else if(index===1)setProjects(result.value);else if(index===2)setEnvironments(result.value);else if(index===3)setPackages(result.value);else setWho(result.value);});
  setLoadErrors(errors);
 }
 useEffect(()=>{void work(load);return ()=>{deploymentRequest.current++;};},[]);
 function openEdit(kind:RegistryKind,row?:Data){setEditError('');setEditing({kind,id:row?.id,revision:Number(row?.revision||0),payload:row?payloadOf(row):{id:'',name:'',description:'',...(kind==='environments'?{projectId:projects[0]?.id||'',kind:'development'}:{})}});}
 function patchEdit(value:Data){setEditing(current=>current?{...current,payload:{...current.payload,...value}}:current);}
 async function saveEdit(){
  if(!editing)return;const current=editing,payload=payloadOf(current.payload);
  if(!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$/.test(String(payload.id||'')))throw new Error('编号须为 1–120 位英文字母、数字、点、下划线或连字符，并以字母或数字开头');
  if(!String(payload.name||'').trim())throw new Error('名称不能为空');
  if(current.id&&payload.id!==current.id)throw new Error('已有记录的编号不能修改');
  if(current.kind==='environments'&&(loadErrors.projects||!projects.some(project=>project.id===payload.projectId)))throw new Error('请先成功加载并选择当前租户中的有效项目');
  const saved=await api<Data>('/'+current.kind+(current.id?'/'+enc(current.id):''),{...payload,...(current.id?{expectedRevision:current.revision}:{})},current.id?'PUT':'POST');
  (current.kind==='projects'?setProjects:setEnvironments)(rows=>[saved,...rows.filter(row=>row.id!==saved.id)]);setEditing(undefined);setNotice((current.kind==='projects'?'项目':'环境')+'已保存，当前修订 '+saved.revision);await load();
 }
 async function reloadEdit(){
  if(!editing?.id)return;const current=editing,rows=await api<Data[]>('/'+current.kind),latest=rows.find(row=>row.id===current.id);
  if(!latest)throw new Error('记录已不可访问，请关闭编辑窗口并刷新列表');
  (current.kind==='projects'?setProjects:setEnvironments)(rows);setEditing({...current,revision:Number(latest.revision),payload:payloadOf(latest)});
 }
 async function loadDeployments(environmentId:string){
  const request=++deploymentRequest.current;setDeploymentLoading(true);setDeploymentErrors({});
  const keys=['current','history','packages'],results=await Promise.allSettled([api<Data[]>('/environments/'+enc(environmentId)+'/deployments'),api<Data[]>('/environments/'+enc(environmentId)+'/deployment-history'),api<Data[]>('/packages')]);
  if(request!==deploymentRequest.current)return;const errors:Record<string,string>={};
  results.forEach((result,index)=>{if(result.status==='rejected'){errors[keys[index]]=errorText(result.reason);if(index===0)setDeployments([]);else if(index===1)setHistory([]);return;}if(index===0)setDeployments(result.value);else if(index===1)setHistory(result.value);else setPackages(result.value);});
  setDeploymentErrors(errors);setDeploymentLoading(false);
 }
 function openEnvironment(row:Data){setEnvironment(row);setDeployments([]);setHistory([]);setProposal(undefined);setProposalError('');void loadDeployments(row.id);}
 function closeEnvironment(){deploymentRequest.current++;setEnvironment(undefined);setProposal(undefined);setDeploymentLoading(false);}
 const published=packages.filter(pkg=>pkg.status==='PUBLISHED');
 function currentDeployment(packageId:string){return deployments.find(row=>row.package_id===packageId);}
 function proposeDeployment(target?:Data){
  if(!environment)return;const pkg=target?published.find(pkg=>pkg.id===target.package_id&&pkg.version===target.package_version&&pkg.digest===target.package_digest):published[0];
  if(!pkg){setError(target?'该历史版本当前不可访问，或已发布摘要与历史记录不一致':'当前没有可部署的已发布应用');return;}
  const current=currentDeployment(pkg.id);setProposalError('');setProposal({environmentId:environment.id,operation:target?'rollback':'deploy',packageId:pkg.id,version:pkg.version,digest:pkg.digest,expectedRevision:Number(current?.revision||0)});
 }
 function selectPackage(packageId:string){const pkg=published.find(item=>item.id===packageId);if(proposal&&pkg)setProposal({...proposal,packageId,version:pkg.version,digest:pkg.digest,expectedRevision:Number(currentDeployment(packageId)?.revision||0)});}
 function selectVersion(version:string){const pkg=published.find(item=>item.id===proposal?.packageId&&item.version===version);if(proposal&&pkg)setProposal({...proposal,version,digest:pkg.digest});}
 async function submitDeployment(){
  if(!proposal||!environment)return;const current=proposal;if(current.environmentId!==environment.id)throw new Error('环境选择已变化，请重新选择部署目标');
  if(deploymentLoading||deploymentErrors.current||deploymentErrors.packages)throw new Error('请先成功加载当前部署和应用列表');
  if(!published.some(pkg=>pkg.id===current.packageId&&pkg.version===current.version&&pkg.digest===current.digest))throw new Error('目标须为摘要一致的已发布应用，请刷新后重新选择');
  if(current.operation==='rollback'&&(deploymentErrors.history||!history.some(row=>row.package_id===current.packageId&&row.package_version===current.version&&row.package_digest===current.digest)))throw new Error('回滚目标必须是当前环境中曾部署过的同摘要版本');
  if(Number(currentDeployment(current.packageId)?.revision||0)!==current.expectedRevision)throw new Error('当前部署修订已变化，请重新选择目标后提交');
  const saved=await api<Data>('/environments/'+enc(current.environmentId)+'/'+current.operation,{packageId:current.packageId,version:current.version,expectedRevision:current.expectedRevision});
  setProposal(undefined);setNotice((current.operation==='rollback'?'回滚':'部署')+'已登记：'+current.packageId+' @ '+current.version+'，部署修订 '+saved.revision);await loadDeployments(current.environmentId);
 }
 const deploymentReady=!deploymentLoading&&!deploymentErrors.current&&!deploymentErrors.packages;
 const digestCell=(_:unknown,row:Data)=><span className="mono" title={row.package_digest}>{shortDigest(row.package_digest)}</span>;
 function management(kind:RegistryKind,data:Data[]){return <Card title={kind==='projects'?'项目':'环境'} extra={<Space>{!pageRefreshManaged&&<Button disabled={busy} onClick={()=>work(load)} loading={busy}>刷新</Button>}<Button type="primary" disabled={!canManage||busy||(kind==='environments'&&(!projects.length||!!loadErrors.projects))} onClick={()=>openEdit(kind)}>新建{kind==='projects'?'项目':'环境'}</Button></Space>}>
  {loadErrors[kind]&&<Alert type="error" message={loadErrors[kind]} showIcon/>}{kind==='environments'&&!projects.length&&!loadErrors.projects&&<Alert type="info" message="先创建项目，再添加环境。"/>}
  <Table rowKey="id" loading={busy} dataSource={data} columns={[{title:'名称',dataIndex:'name'},{title:'编号',dataIndex:'id'},{title:'说明',dataIndex:'description'},...(kind==='environments'?[{title:'所属项目',render:(_:unknown,row:Data)=>projects.find(project=>project.id===row.projectId)?.name||row.projectId},{title:'用途',dataIndex:'kind',render:(v:string)=>uiLabel(v)}]:[]),{title:'修订',dataIndex:'revision'},{title:'操作',render:(_:unknown,row:Data)=><Space wrap><Button size="small" disabled={!canManage||busy} onClick={()=>openEdit(kind,row)}>编辑</Button>{kind==='environments'&&<Button size="small" disabled={busy} onClick={()=>openEnvironment(row)}>部署与历史</Button>}</Space>}]}/>
 </Card>;}
 const pageRefreshManaged=usePageRefresh(()=>work(load),busy,false,(section||(canSetPolicy?'users':'policies'))!=='users');
 return <>
  {error&&<Alert className="error-alert" type="error" message={error} closable onClose={()=>setError('')}/>}{notice&&<Alert className="error-alert" type="success" message={notice} closable onClose={()=>setNotice('')}/>}{loadErrors.identity&&<Alert type="error" message={'身份读取失败：'+loadErrors.identity}/>}
  <Tabs activeKey={section||(canSetPolicy?'users':'policies')} onChange={setSection} items={[
   ...(canSetPolicy?[{key:'users',label:'用户与角色',children:<Users active={(section||'users')==='users'} canManage={canSetPolicy} currentSubject={who.subject}/> }]:[]),
   {key:'policies',label:'权限与数据范围',children:<Card title="当前租户的访问策略" extra={<Space>{!pageRefreshManaged&&<Button onClick={()=>work(load)} loading={busy}>刷新</Button>}<Button type="primary" disabled={!canSetPolicy||busy} onClick={()=>{setPolicyError('');setPolicy({subject_id:'',revision:0,policy:{enabled:true,deniedActions:[]}});}}>配置用户权限</Button></Space>}>
    <p className="muted">策略在服务端生效。检索、数据版本、推理、工具、长任务与成果访问都重新检查授权。</p>{loadErrors.policies&&<Alert type="warning" message={'权限策略未读取：'+loadErrors.policies}/>}
    <Table rowKey="subject_id" dataSource={policies} columns={[{title:'用户',dataIndex:'subject_id'},{title:'启用',render:(_:unknown,row:Data)=><Tag color={row.policy?.enabled?'green':'red'}>{row.policy?.enabled?'启用':'已撤权'}</Tag>},{title:'策略修订',dataIndex:'revision'},{title:'范围',render:(_:unknown,row:Data)=>row.policy?.packageIds?(row.policy.packageIds.length?row.policy.packageIds.join(' · '):'不授予应用'):'按租户授权'},{title:'操作',render:(_:unknown,row:Data)=><Button disabled={!canSetPolicy||busy} onClick={()=>{setPolicyError('');setPolicy(structuredClone(row));}}>编辑策略</Button>}]}/>
   </Card>},
   {key:'projects',label:'项目',children:management('projects',projects)},{key:'environments',label:'环境',children:management('environments',environments)}
  ]}/>
  <EditorModal flow="policy" title="服务端访问策略" open={!!policy} width={800} onCancel={()=>!busy&&setPolicy(undefined)} confirmLoading={busy} onOk={()=>work(async()=>{if(!String(policy?.subject_id||'').trim())throw new Error('用户编号不能为空');await api('/governance/policies/'+enc(policy!.subject_id),{expectedRevision:policy!.revision,policy:policy!.policy},'PUT');setPolicy(undefined);setNotice('访问策略已保存');await load();},setPolicyError)}>
   {policyError&&<Alert type="error" message={policyError}/>}<FieldLabel name="账号编号"><Input value={policy?.subject_id||''} disabled={!!policy?.revision||busy} onChange={e=>setPolicy({...policy,subject_id:e.target.value})}/></FieldLabel><FieldLabel name="策略定义" help="省略范围表示沿用租户授权；空数组表示不授予该范围。enabled=false 撤销当前用户访问。"><JsonEditor guide="access-policy" label="用户访问范围" rows={18} value={policy?.policy||{}} onChange={value=>setPolicy({...policy,policy:value})}/></FieldLabel>
  </EditorModal>
  <EditorModal title={(editing?.id?'编辑':'新建')+(editing?.kind==='projects'?'项目':'环境')} open={!!editing} width={700} onCancel={()=>!busy&&setEditing(undefined)} confirmLoading={busy} onOk={()=>work(saveEdit,setEditError)} okButtonProps={{disabled:!canManage}}>
   {editError&&<Alert type="error" message={editError}/>}<>{editing?.id&&<Space style={{marginBottom:16}}><Tag>基于修订 {editing.revision}</Tag><Button size="small" disabled={busy} onClick={()=>Modal.confirm({title:'重新读取服务器记录？',content:'当前窗口的未保存修改将由服务器最新记录替换。',onOk:()=>work(reloadEdit,setEditError)})}>重新载入服务器版本</Button></Space>}</>
   <FieldLabel name="编号" required><Input value={editing?.payload.id||''} disabled={!!editing?.id||busy} onChange={e=>patchEdit({id:e.target.value})}/></FieldLabel><FieldLabel name="名称" required><Input value={editing?.payload.name||''} disabled={busy} onChange={e=>patchEdit({name:e.target.value})}/></FieldLabel><FieldLabel name="说明"><Input.TextArea rows={3} value={editing?.payload.description||''} disabled={busy} onChange={e=>patchEdit({description:e.target.value})}/></FieldLabel>
   {editing?.kind==='environments'&&<><FieldLabel name="所属项目" required><Select style={{width:'100%'}} value={editing.payload.projectId||undefined} disabled={busy||!!loadErrors.projects} onChange={projectId=>patchEdit({projectId})} options={projects.map(project=>({value:project.id,label:(project.name||project.id)+' · '+project.id}))}/></FieldLabel><FieldLabel name="环境用途"><Select style={{width:'100%'}} value={editing.payload.kind||'development'} disabled={busy} onChange={kind=>patchEdit({kind})} options={[{value:'development',label:'开发'},{value:'test',label:'测试'},{value:'staging',label:'预发布'},{value:'production',label:'生产'}]}/></FieldLabel></>}
  </EditorModal>
  <EditorModal title={'环境部署 · '+(environment?.name||environment?.id||'')} open={!!environment} width={1150} onCancel={()=>!busy&&closeEnvironment()} footer={<Button disabled={busy} onClick={closeEnvironment}>关闭</Button>}>
   <p>部署更新环境引用的已发布应用版本。提交使用当前部署修订；回滚目标须与历史记录中的包摘要一致。</p>
   <Space wrap style={{marginBottom:16}}><Tag>{environment?.id}</Tag><Tag>{uiLabel(environment?.kind)}</Tag><Button loading={deploymentLoading} disabled={busy} onClick={()=>environment&&loadDeployments(environment.id)}>刷新部署与历史</Button><Button type="primary" disabled={!canManage||busy||!deploymentReady||!published.length} onClick={()=>proposeDeployment()}>部署已发布版本</Button></Space>
   {Object.entries(deploymentErrors).map(([key,value])=><Alert key={key} type="error" message={({current:'当前部署',history:'部署历史',packages:'应用列表'}[key as 'current'|'history'|'packages'])+'读取失败：'+value}/>)}
   <h3>当前部署</h3><Table rowKey="package_id" size="small" loading={deploymentLoading} dataSource={deployments} columns={[{title:'应用',dataIndex:'package_id'},{title:'版本',dataIndex:'package_version'},{title:'包摘要',render:digestCell},{title:'部署修订',dataIndex:'revision'},{title:'更新时间',dataIndex:'updated_at'}]}/>
   <h3>部署历史</h3><Table rowKey="id" size="small" loading={deploymentLoading} dataSource={history} locale={{emptyText:<Empty description="当前环境尚无可访问的部署历史"/>}} columns={[{title:'应用',dataIndex:'package_id'},{title:'版本',dataIndex:'package_version'},{title:'包摘要',render:digestCell},{title:'修订',dataIndex:'revision'},{title:'操作人',dataIndex:'subject_id'},{title:'时间',dataIndex:'created_at'},{title:'操作',render:(_:unknown,row:Data)=>{const current=currentDeployment(row.package_id),same=current?.package_version===row.package_version&&current?.package_digest===row.package_digest,available=published.some(pkg=>pkg.id===row.package_id&&pkg.version===row.package_version&&pkg.digest===row.package_digest);return same?<Tag>当前版本</Tag>:<Button size="small" disabled={!canManage||busy||!deploymentReady||!!deploymentErrors.history||!available} title={available?'以当前部署修订回滚到此摘要':'历史包版本当前不可访问，或摘要不一致'} onClick={()=>proposeDeployment(row)}>回滚到此版本</Button>;}}]}/>
  </EditorModal>
  <EditorModal title={proposal?.operation==='rollback'?'确认回滚应用':'部署已发布应用'} open={!!proposal} width={700} onCancel={()=>!busy&&setProposal(undefined)} confirmLoading={busy} okText={proposal?.operation==='rollback'?'提交回滚':'提交部署'} okButtonProps={{disabled:!canManage||!deploymentReady}} onOk={()=>work(submitDeployment,setProposalError)}>
   {proposalError&&<Alert type="error" message={proposalError}/>}
   <FieldLabel name="应用"><Select style={{width:'100%'}} value={proposal?.packageId} disabled={busy||proposal?.operation==='rollback'} onChange={selectPackage} options={[...new Set(published.map(pkg=>String(pkg.id)))].map(id=>({value:id,label:(published.find(pkg=>pkg.id===id)?.name||id)+' · '+id}))}/></FieldLabel>
   <FieldLabel name="已发布版本"><Select style={{width:'100%'}} value={proposal?.version} disabled={busy||proposal?.operation==='rollback'} onChange={selectVersion} options={published.filter(pkg=>pkg.id===proposal?.packageId).map(pkg=>({value:pkg.version,label:pkg.version+' · '+shortDigest(pkg.digest)}))}/></FieldLabel>
   <Descriptions size="small" column={1} items={[{key:'environment',label:'环境',children:environment?.name||proposal?.environmentId},{key:'current',label:'当前版本',children:currentDeployment(proposal?.packageId||'')?.package_version||'尚未部署'},{key:'revision',label:'预期部署修订',children:proposal?.expectedRevision===0?'0（首次部署）':proposal?.expectedRevision},{key:'digest',label:'目标包摘要',children:<span className="mono" style={{overflowWrap:'anywhere'}}>{proposal?.digest}</span>}]}/>
   <Alert type="info" style={{marginTop:16}} message={proposal?.operation==='rollback'?'回滚只接受此环境曾部署过的同摘要已发布版本。':'提交后环境将引用所选的已发布应用。'}/>
  </EditorModal>
 </>;
}
