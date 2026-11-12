import {usePageRefresh} from './PageRefresh';
import {useEffect,useMemo,useState} from 'react';
import {Alert,Button,Card,Input,Modal,Select,Space,Switch,Table,Tag} from 'antd';
import {PlusOutlined,ReloadOutlined} from '@ant-design/icons';
import {api,Data,enc} from './api';
import {FieldLabel,EditorModal} from './EditorParts';
import {errorMessage} from './display';

const roles=['ADMIN','BUILDER','OPERATOR','REVIEWER','BUSINESS_USER','READER'];
const roleLabels:Record<string,string>={ADMIN:'系统管理员',BUILDER:'平台建设人员',OPERATOR:'业务操作人员',REVIEWER:'审核人员',BUSINESS_USER:'业务用户',READER:'只读用户'};
type UserDraft={subject:string;displayName:string;email:string;roles:string[];enabled:boolean;identityIssuer:string;externalSubject:string};
type UserEdit={subject?:string;revision:number;draft:UserDraft};
const emptyDraft=():UserDraft=>({subject:'',displayName:'',email:'',roles:[],enabled:true,identityIssuer:'',externalSubject:''});
const subjectOf=(row:Data)=>String(row.subject||row.subjectId||'');
const roleName=(role:string)=>roleLabels[role]||role;

export default function Users({canManage,currentSubject,active=true}:{canManage:boolean;currentSubject?:string;active?:boolean}){
 const [rows,setRows]=useState<Data[]>([]),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[query,setQuery]=useState(''),[editing,setEditing]=useState<UserEdit>();
 async function load(){
  if(!canManage)return;
  setBusy(true);setError('');
  try{setRows(await api<Data[]>('/users'));}catch(e){setRows([]);setError(errorMessage(e));}finally{setBusy(false);}
 }
 useEffect(()=>{void load();},[canManage]);
 const visible=useMemo(()=>{const q=query.trim().toLocaleLowerCase();if(!q)return rows;return rows.filter(row=>[subjectOf(row),row.displayName,row.email,row.issuer,...(row.roles||[])].some(value=>String(value||'').toLocaleLowerCase().includes(q)));},[rows,query]);
 function open(row?:Data){setError('');setEditing(row?{subject:subjectOf(row),revision:Number(row.revision||0),draft:{subject:subjectOf(row),displayName:String(row.displayName||''),email:String(row.email||''),roles:Array.isArray(row.roles)?row.roles:[],enabled:row.enabled!==false,identityIssuer:'',externalSubject:''}}:{revision:0,draft:emptyDraft()});}
 async function save(){
  if(!editing)return;
  const subject=editing.draft.subject.trim();
  if(editing.subject&&!subject)throw new Error('平台用户编号不能为空');
  if(subject.length>180)throw new Error('平台用户编号不能超过 180 个字符');
  if(editing.draft.roles.some(role=>!roles.includes(role)))throw new Error('包含不支持的平台角色');
  const payload={...(subject?{subject}:{}),displayName:editing.draft.displayName.trim(),email:editing.draft.email.trim(),roles:editing.draft.roles,enabled:editing.draft.enabled,identityIssuer:editing.draft.identityIssuer.trim(),externalSubject:editing.draft.externalSubject.trim()};
  if(Boolean(payload.identityIssuer)!==Boolean(payload.externalSubject))throw new Error('身份发行方和身份编号必须同时填写');
  if(editing.subject){
   await api('/users/'+enc(editing.subject),{...payload,expectedRevision:editing.revision},'PUT');
   if(payload.identityIssuer&&payload.externalSubject)await api('/users/'+enc(editing.subject)+'/identities',{issuer:payload.identityIssuer,externalSubject:payload.externalSubject},'POST');
   setNotice('用户资料与角色已更新');
  }else{
   const identity=payload.identityIssuer&&payload.externalSubject?{issuer:payload.identityIssuer,externalSubject:payload.externalSubject}:undefined;
   delete (payload as Data).identityIssuer;delete (payload as Data).externalSubject;
   await api('/users',identity?{...payload,identity}:payload,'POST');
   setNotice('平台用户已建立。身份凭证仍由本地身份服务或企业身份系统管理。');
  }
  setEditing(undefined);await load();
 }
 const columns=[
  {title:'用户',key:'user',render:(_:unknown,row:Data)=><div><strong>{row.displayName||subjectOf(row)}</strong><div className="muted">{row.email||'未提供邮箱'}</div></div>},
  {title:'身份编号',dataIndex:'subject',key:'subject',render:(_:unknown,row:Data)=><span className="mono" title={subjectOf(row)}>{subjectOf(row)}</span>},
  {title:'登录身份',key:'identities',render:(_:unknown,row:Data)=><Space direction="vertical" size={0}>{(row.identities||[]).length?(row.identities||[]).map((identity:Data)=><span key={String(identity.issuer)+'/'+String(identity.externalSubject)} className="muted" title={String(identity.issuer)}>{String(identity.issuer).replace(/^https?:\/\//,'')} · {identity.externalSubject}</span>):<span className="muted">尚未关联</span>}</Space>},
  {title:'平台角色',dataIndex:'roles',key:'roles',render:(value:string[])=><Space wrap>{(value||[]).length?(value||[]).map(role=><Tag key={role}>{roleName(role)}</Tag>):<Tag>未分配</Tag>}</Space>},
  {title:'状态',dataIndex:'enabled',key:'enabled',render:(value:boolean)=><Tag color={value===false?'red':'green'}>{value===false?'已停用':'启用'}</Tag>},
  {title:'修订',dataIndex:'revision',key:'revision'},
  {title:'操作',key:'action',render:(_:unknown,row:Data)=><Button size="small" disabled={!canManage||busy} onClick={()=>open(row)}>编辑</Button>}
 ];
 if(!canManage)return <Alert type="warning" showIcon message="仅系统管理员可以管理平台用户与角色。"/>;
 const pageRefreshManaged=usePageRefresh(load,busy,false,active);
 return <>
  {error&&<Alert className="error-alert" type="error" showIcon message="用户目录读取或保存失败" description={error} closable onClose={()=>setError('')}/>}
  {notice&&<Alert className="error-alert" type="success" message={notice} closable onClose={()=>setNotice('')}/>}
  <Card title="平台用户与角色" extra={<Space>{!pageRefreshManaged&&<Button icon={<ReloadOutlined aria-hidden="true"/>} loading={busy} onClick={()=>void load()}>刷新</Button>}<Button type="primary" icon={<PlusOutlined aria-hidden="true"/>} disabled={busy} onClick={()=>open()}>登记用户</Button></Space>}>
   <p className="muted">平台保存租户成员、平台角色、启停状态和数据范围；密码与多因素认证由身份服务管理。新登录身份默认无平台角色，由管理员按职责授权。</p>
   <Alert type="info" showIcon message="企业身份接入" description="客户 OIDC/SAML/LDAP 身份通过 Keycloak 联邦接入；Core 只接受配置的受信令牌发行方。关联时填写 Core 实际验证的 issuer 与 文字用量 subject（通常是本地 Keycloak realm issuer 和 Keycloak 用户 ID），不要直接填客户系统中未经 Core 信任的 issuer。" style={{marginBottom:16}}/>
   <Space style={{width:'100%',marginBottom:16}} wrap><Input.Search aria-label="搜索用户" placeholder="搜索姓名、邮箱、身份编号或角色" allowClear value={query} onChange={event=>setQuery(event.target.value)} style={{maxWidth:420}}/><span className="muted">共 {visible.length} 位用户</span></Space>
   <Table rowKey={row=>String(row.issuer||'')+'/'+subjectOf(row)} loading={busy} dataSource={visible} columns={columns} pagination={{pageSize:10,showSizeChanger:true}} locale={{emptyText:query?'没有匹配的用户':'尚无平台用户记录'}}/>
  </Card>
  <EditorModal flow="user" title={editing?.subject?'编辑平台用户':'登记平台用户'} open={!!editing} width={680} onCancel={()=>!busy&&setEditing(undefined)} confirmLoading={busy} onOk={()=>{setBusy(true);setError('');void save().catch(e=>setError(errorMessage(e))).finally(()=>setBusy(false));}} okText="保存" okButtonProps={{disabled:!editing||(!editing.draft.enabled&&editing.subject===currentSubject)}}>
   {error&&<Alert type="error" message={error} showIcon/>}
   {editing?.subject&&<Tag style={{marginBottom:16}}>基于修订 {editing.revision} · 保存时执行并发版本校验</Tag>}
   {!editing?.subject&&<Alert type="info" message="登记平台用户，不创建登录密码。" description="可先创建本地 Keycloak 账户或配置客户身份联邦，再使用 /api/me 返回的 issuer 与 subject 关联；也可由用户首次登录后再分配平台角色。" style={{marginBottom:16}}/>}
   <FieldLabel name="平台用户编号" required={!!editing?.subject} help="平台内部稳定编号；留空时由系统生成。"><Input maxLength={180} value={editing?.draft.subject||''} disabled={busy||!!editing?.subject} onChange={event=>editing&&setEditing({...editing,draft:{...editing.draft,subject:event.target.value}})} placeholder="留空由系统生成"/></FieldLabel>
   <FieldLabel name="显示名称"><Input maxLength={240} value={editing?.draft.displayName||''} disabled={busy} onChange={event=>editing&&setEditing({...editing,draft:{...editing.draft,displayName:event.target.value}})} placeholder="例如：张三"/></FieldLabel>
   <FieldLabel name="邮箱"><Input type="email" maxLength={320} value={editing?.draft.email||''} disabled={busy} onChange={event=>editing&&setEditing({...editing,draft:{...editing.draft,email:event.target.value}})} placeholder="user@example.com"/></FieldLabel>
   <FieldLabel name="登录身份发行方（可选）" required={!!editing?.draft.externalSubject.trim()} help="必须是当前 Core 已配置并验证的 JWT issuer。"><Input maxLength={500} value={editing?.draft.identityIssuer||''} disabled={busy} onChange={event=>editing&&setEditing({...editing,draft:{...editing.draft,identityIssuer:event.target.value}})} placeholder="例如：https://identity.example.internal/realms/uap"/></FieldLabel>
   <FieldLabel name="登录账号编号（可选）" required={!!editing?.draft.identityIssuer.trim()} help="使用可信登录令牌里的稳定 subject；客户身份联邦用户通常对应 Keycloak 本地用户 subject。"><Input maxLength={180} value={editing?.draft.externalSubject||''} disabled={busy} onChange={event=>editing&&setEditing({...editing,draft:{...editing.draft,externalSubject:event.target.value}})} placeholder="可信身份令牌中的 subject"/></FieldLabel>
   <FieldLabel name="平台角色" help="角色决定平台功能权限；数据范围仍由服务端策略单独控制。"><Select mode="multiple" style={{width:'100%'}} value={editing?.draft.roles||[]} disabled={busy} onChange={value=>editing&&setEditing({...editing,draft:{...editing.draft,roles:value}})} options={roles.map(value=>({value,label:roleName(value)}))}/></FieldLabel>
   <FieldLabel name="账户状态"><Switch checkedChildren="启用" unCheckedChildren="停用" checked={editing?.draft.enabled!==false} disabled={busy||editing?.subject===currentSubject} onChange={enabled=>editing&&setEditing({...editing,draft:{...editing.draft,enabled}})}/></FieldLabel>
   {editing?.subject===currentSubject&&<Alert type="warning" message="不能在此界面停用当前登录账户。"/>}
  </EditorModal>
 </>;
}
