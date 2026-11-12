"""Import the audited local FDE guidance snapshot as versioned platform assets.

The ZIP is never extracted into the live service and no package script is executed.
Only SKILL.md text and source metadata become guidance-only assets; external tools
and connectors remain uninstalled until separately accepted.
"""
from pathlib import Path
import copy,hashlib,json,re,sys,zipfile

PROJECT=Path('E:/屹通/项目/通用智能体平台')
RUNTIME=Path('D:/CodexRuntime/yitong-universal-agent-platform')
WORK=RUNTIME/'local-fde-skill-audit-20261105'
CATALOG=PROJECT/'resources/local-fde-20261105/CATALOG.json'
ARCHIVE=Path('D:/codex-home/backups/fde-skills/FDE-Skills-20261105-20261105T070247Z.zip')
PRIVATE=RUNTIME/'private/generic-capabilities-20261105'
sys.path.insert(0,str(PROJECT/'tools'))
from verify_full_platform import api

def digest(raw):return hashlib.sha256(raw).hexdigest()
def load(path):return json.loads(path.read_text(encoding='utf-8'))
def save(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def safe_id(value):return 'fde-'+re.sub(r'[^A-Za-z0-9_.-]+','-',value.lower()).strip('-')

def skill_config(row,text,archive_sha):
 source={
  'type':'local-fde-skill-archive','archive':ARCHIVE.as_posix(),'archiveSha256':archive_sha,
  'entry':row['entry'],'entrySha256':row['entrySha256'],'entryBytes':row['entryBytes'],
  'recordedUpstream':row.get('recordedUpstream'),'recordedCommit':row.get('recordedCommit'),
  'license':{'status':row['licenseEvidenceState'],'evidence':row.get('licenseEvidence',[])},
  'licenseEvidenceState':row['licenseEvidenceState'],'licenseEvidence':row.get('licenseEvidence',[]),
 }
 return {
  'assetSchema':'uap-generic-asset/v1','status':'AVAILABLE','owner':'local-fde-skill-catalog',
  'name':'FDE · '+row['name'],'description':row['purpose']+'（本地迁移包作业指引；工具和外部服务另行验收）',
  'source':source,'formats':['HTML','PPTX','XLSX','DOCX','TEXT','IMAGE','VIDEO'],
  'scope':['guidance-only','local-fde',row['category'],row['priority']], 'dependencies':[],
  'adapter':'instructions-only-v1','functionSkill':True,'trusted':True,
  'instructions':text,'inputSchema':{'type':'object','additionalProperties':True,'properties':{'task':{'type':'string'},'context':{'type':'object'}}},
  'outputSchema':{'type':'object','additionalProperties':True,'properties':{'summary':{'type':'string'},'evidence':{'type':'array'},'notExecuted':{'type':'array'}}},
  'execution':{'runtime':'uap-guidance/v1','tools':[]},
  'subworkflow':[{'id':'apply','instructions':'按本指引完成作业；明确实际工具调用、未执行项和证据引用。','completionCriteria':'输出结果、限制和可核验来源。'}],
  'adoptionState':'CATALOGED_LOCAL_FDE','toolExecution':'NOT_RUN','externalInstallersExecuted':False,
  'formatsNote':'formats表示可能适用的作品类型，不代表对应媒介制作器已接入。'
 }

def template_config(name,entry,sha,bytes_,archive_sha,description,slides):
 return {'assetSchema':'uap-generic-asset/v1','status':'AVAILABLE','owner':'local-fde-template-catalog',
  'name':name,'description':description,'source':{'type':'local-fde-template','archive':ARCHIVE.as_posix(),'archiveSha256':archive_sha,'entry':entry,'entrySha256':sha,'entryBytes':bytes_,'license':{'status':'USER_INSTALLED_TEMPLATE_REVIEW_REQUIRED','evidence':'Template retained in user-provided private migration archive'}},
  'formats':['PPTX'],'scope':['template-input','local-fde','P2'],'dependencies':[],
  'inputStructure':{'type':'native-pptx','slides':slides,'sourceEntry':entry},'placeholders':[],'mutableRegions':[],
  'examples':[{'type':'reference-pptx','slides':slides}],'builtInDesign':{'preserveMasters':True,'preserveTypography':True},
  'compatibility':{'formats':['PPTX'],'executor':'NOT_INSTALLED','renderChecker':'NOT_INSTALLED'},
  'overridePolicy':{'allowed':[],'conflicts':'reject','protected':['masters','source-licensed-assets']},
  'adoptionState':'CATALOGED_LOCAL_FDE','executionReadiness':{'status':'NOT_INSTALLED','missingDependencies':['executor:pptx','checker:pptx']}}

def main():
  catalog=load(CATALOG);archive_sha=catalog['sourceArchiveSha256'];existing=api('/workbench/design/assets')['items'];by_key={(a['kind'],a['id'],str(a['version'])):a for a in existing};imported=[];created=[]
  with zipfile.ZipFile(ARCHIVE) as z:
   prefix=z.namelist()[0].split('/')[0]+'/'
   for row in catalog['skills']:
    entry=prefix+row['entry'];text=z.read(entry).decode('utf-8-sig');ident=safe_id(row['name']);config=skill_config(row,text,archive_sha);key=('skill',ident,'1');old=by_key.get(key)
    if old:
     if old['sha256']!=digest(json.dumps(config,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()):
      raise RuntimeError('Existing FDE asset differs: '+ident)
     result=old
    else:
     result=api('/workbench/design/assets/skill/'+ident,config);created.append(ident)
    imported.append({'kind':'skill','id':ident,'version':str(result['version']),'sha256':result['sha256'],'status':result['status'],'executionReadiness':result.get('executionReadiness')})
   templates=[('artifact-template-ms-solution','明数科技方案介绍 MS Solution',40),('artifact-template-work-report','工作汇报 Work Report',11)]
   for name,label,slides in templates:
    entry='skills/'+name+'/assets/reference.pptx';raw=z.read(prefix+entry);ident='fde-template-'+name.removeprefix('artifact-template-');config=template_config(label,entry,digest(raw),len(raw),archive_sha,'本地FDE迁移包中的原始PPTX模板；平台仅登记输入，不宣称已接通PPT执行器。',slides);key=('design-template',ident,'1');old=by_key.get(key)
    if old:
     result=old
    else:
     result=api('/workbench/design/assets/design-template/'+ident,config);created.append(ident)
    imported.append({'kind':'design-template','id':ident,'version':str(result['version']),'sha256':result['sha256'],'status':result['status'],'executionReadiness':result.get('executionReadiness')})
  grants={}
  for row in imported:grants.setdefault(row['kind'],[]).append(row['id'])
  # Keep the dedicated pilot caller's existing grants and add only these fixed IDs.
  callers=api('/workbench/callers');pilot=next(c for c in callers if c['id']=='generic-resource-pilot');cfg=copy.deepcopy(pilot['config'])
  for kind,ids in grants.items():cfg.setdefault('assetGrants',{}).setdefault(kind,[]);cfg['assetGrants'][kind]=sorted(set(cfg['assetGrants'][kind])|set(ids))
  if cfg!=pilot['config']:api('/workbench/callers',{'id':'generic-resource-pilot','config':cfg})
  result={'status':'PASS','archive':ARCHIVE.as_posix(),'archiveSha256':archive_sha,'imported':imported,'created':created,'count':len(imported),'caller':'generic-resource-pilot','callerPermissions':cfg.get('capabilities',[]),'executionBoundary':'All local FDE Skills GUIDANCE_ONLY; PPTX templates CATALOG_ONLY/NOT_INSTALLED; no source scripts or external connectors executed.'}
  save(WORK/'FDE-PLATFORM-IMPORT.json',result);save(WORK/'FDE-PLATFORM-CATALOG.json',{'schemaVersion':'uap-local-fde-platform/v1','archiveSha256':archive_sha,'assets':imported,'sourceReview':'resources/local-fde-20261105/CATALOG.json','caller':'generic-resource-pilot'})
  print(json.dumps({'status':'PASS','imported':len(imported),'created':len(created),'guidanceSkills':len([x for x in imported if x['kind']=='skill']),'pptxTemplates':len([x for x in imported if x['kind']=='design-template']),'secretValuesPrinted':False},ensure_ascii=False))

if __name__=='__main__':main()
