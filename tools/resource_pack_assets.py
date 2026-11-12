"""Read the immutable, reviewed resource pack; build versioned knowledge inputs, never installers."""
from pathlib import Path
import csv,hashlib,json,copy

def assets_from_pack(root):
 root=Path(root).resolve(strict=True)
 lock=json.loads((root/'SOURCE-LOCK.json').read_text(encoding='utf-8'));files={row['path']:row for row in lock['files']}
 for row in files.values():
  p=(root/row['path']).resolve(strict=True)
  if not p.is_relative_to(root) or p.is_symlink():raise ValueError('Resource escaped locked pack')
  raw=p.read_bytes()
  if len(raw)!=row['bytes'] or hashlib.sha256(raw).hexdigest()!=row['sha256']:raise ValueError('Resource digest mismatch: '+row['path'])
 pack=json.loads((root/'assets.json').read_text(encoding='utf-8'));result=copy.deepcopy(pack['assets'])
 tables=json.loads((root/'knowledge-tables.json').read_text(encoding='utf-8'))['tables']
 sample=next(a for a in result if a['id']=='gh-uiux-design-selection')['config']['source']
 for table in tables:
  file=files[table['file']];source=copy.deepcopy(sample);source.update(file=copy.deepcopy(file),url=file['url'],commit=file['commit'])
  with (root/table['file']).open(encoding='utf-8-sig',newline='') as stream:records=[{'row':row,'content':{k:str(v or '') for k,v in content.items()}} for row,content in enumerate(csv.DictReader(stream),2)]
  assert len(records)==table['rows']
  config={'assetSchema':'uap-generic-asset/v1','status':'AVAILABLE','owner':'platform-resource-library','name':'设计参考 · '+table['name'],
   'description':'固定来源设计知识表。检索为参考依据，不是银行事实或自动质量通过证明。','source':source,'formats':['HTML','PPTX','XLSX','DOCX','TEXT','IMAGE','VIDEO'],
   'scope':['design-reference','cross-media'],'dependencies':[],'records':records,'retrieval':'lexical-fixed-records/v1','authority':'DESIGN_REFERENCE_ONLY_NOT_BUSINESS_FACTS'}
  result.append({'kind':'knowledge','id':'gh-design-knowledge-'+table['name'],'version':'1','config':config})
 return result
