"""Rebuild the versioned import package from its preserved local OpenAPI; no credentials/network."""
from pathlib import Path
from datetime import datetime,timezone
import copy,hashlib,json,sys,zipfile

ROOT=Path(__file__).resolve().parent
PROJECT=ROOT.parents[1]
def digest(raw):return hashlib.sha256(raw).hexdigest()
def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def bundled(schema,components):
    needed={}
    def visit(value):
        if isinstance(value,list):return [visit(x) for x in value]
        if not isinstance(value,dict):return value
        out={}
        for key,item in value.items():
            if key=='$ref':
                prefix='#/components/schemas/'
                if not item.startswith(prefix):raise ValueError('Unexpected reference: '+item)
                name=item[len(prefix):]
                if name not in needed:
                    needed[name]={}
                    needed[name]=visit(copy.deepcopy(components['schemas'][name]))
                out[key]='#/$defs/'+name
            else:out[key]=visit(item)
        return out
    out=visit(copy.deepcopy(schema));out['$schema']='https://json-schema.org/draft/2020-12/schema'
    if needed:out['$defs']=needed
    return out

def main():
    operations=json.loads((ROOT/'operations.json').read_text('utf-8'));tools=[]
    for key,op in operations['operations'].items():
        tools.append({'id':key,'version':'1.2.0','effect':'read','adapter':'banking','operationId':op['operation'],'method':op['method'],'path':op['path'],
            'inputSchema':bundled(op['inputSchema'],operations['components']),'outputSchema':bundled(op['outputSchema'],operations['components']),
            'credentialHandling':'Server application-auth and current fixed customer profile only',
            'sourceLabels':'PRESERVE_DATA_META_QUALITY_REVISION',
            'executionEvidence':'Supported operation; per-operation live acceptance and bank scopes are reported separately'})
    write(ROOT/'tool-definitions.json',{'id':'bank-data-read-tools','version':'1.2.0','contractVersion':'1.2.0','definitionCount':len(tools),'tools':tools,'oldVersionPreserved':True})
    files=[]
    for p in sorted(ROOT.rglob('*')):
        if p.is_file() and p.name!='manifest.json' and '__pycache__' not in p.parts:
            if p.is_symlink():raise ValueError('Linked resource input')
            raw=p.read_bytes();files.append({'path':p.relative_to(ROOT).as_posix(),'sha256':digest(raw),'bytes':len(raw)})
    runtime=[]
    for name in ['platform/worker/uap_worker/bank_data.py','platform/worker/uap_worker/bank_recommendation.py','resources/wealth-loan-runtime-20261112/model.json','resources/wealth-loan-runtime-20261112/package.json']:
        raw=(PROJECT/name).read_bytes();runtime.append({'path':name,'sha256':digest(raw),'bytes':len(raw)})
    write(ROOT/'manifest.json',{'id':'bank-data-read-tools','version':'1.2.0','contractVersion':'1.2.0','recordedAt':datetime.now(timezone.utc).isoformat(),'sourceOpenApiSha256':digest((ROOT/'sources/bank-data.openapi.json').read_bytes()),'operationCount':len(tools),'runtimeRefs':runtime,'files':files,'credentialsIncluded':False,'businessAcceptance':False})
    if len(sys.argv)>1:
        out=Path(sys.argv[1]);out.parent.mkdir(parents=True,exist_ok=True)
        if out.exists():raise FileExistsError('Versioned archive already exists')
        with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as z:
            for p in sorted(ROOT.rglob('*')):
                if p.is_file() and '__pycache__' not in p.parts:z.write(p,'bank-data-read-tools-1.2.0/'+p.relative_to(ROOT).as_posix())
        with zipfile.ZipFile(out) as z:
            assert z.testzip() is None
            for item in files:assert digest(z.read('bank-data-read-tools-1.2.0/'+item['path']))==item['sha256']
        print(json.dumps({'archive':str(out),'sha256':digest(out.read_bytes()),'bytes':out.stat().st_size,'operations':len(tools)}))

if __name__=='__main__':main()
