"""Offline catalog, knowledge lookup, validation, and explicit isolated UAP import."""
from __future__ import annotations
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent
DEFAULT_PLATFORM = 'E:/屹通/项目/通用智能体平台'


def read(name):
    return json.loads((ROOT/name).read_text(encoding='utf-8'))


def emit(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def validate():
    lock = read('SOURCE-LOCK.json')
    for item in lock['files']:
        path = (ROOT/item['path']).resolve(strict=True)
        if not path.is_relative_to(ROOT) or path.is_symlink():
            raise ValueError('Source path escaped the pack')
        content = path.read_bytes()
        if len(content) != item['bytes'] or hashlib.sha256(content).hexdigest() != item['sha256']:
            raise ValueError('Source evidence changed: ' + item['path'])
    assets = read('assets.json')['assets']
    from integration_mvp.reusable_assets import preflight
    for item in assets:
        preflight(item['kind'], item['config'])
    return {'status':'PASS','sourceFiles':len(lock['files']),'assets':len(assets),'modelCalls':0,'toolExecution':'NOT_RUN'}


def search(query, limit):
    aliases = {'金融':'finance banking financial', '台账':'ledger table dashboard', '看板':'dashboard kanban',
               '深色':'dark', '无障碍':'accessibility contrast', '演示':'presentation slides', '配色':'color palette',
               '排版':'typography font', '表单':'form validation', '动效':'motion animation'}
    expanded = query + ' ' + ' '.join(value for key,value in aliases.items() if key in query)
    terms = [term for term in re.split(r'\s+',expanded.lower()) if term]
    found = []
    for item in read('assets.json')['assets']:
        cfg = item['config']
        text = ' '.join([item['id'],cfg['name'],cfg['description'],cfg.get('instructions','')]).lower()
        score = sum(text.count(term) for term in terms)
        if score:
            found.append({'type':'platform-asset','score':score,'id':item['id'],'version':item['version'],
                          'kind':item['kind'],'name':cfg['name'],'source':cfg['source']['url'],
                          'execution':'GUIDANCE_ONLY' if item['kind']=='skill' or cfg.get('assetSchema') else 'LOCAL_BROWSER_CHECKED; LIVE_PLATFORM_NOT_IMPORTED'})
    for table in read('knowledge-tables.json')['tables']:
        path = ROOT/table['file']
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=table['sha256']:
            raise ValueError('Knowledge table changed: '+table['file'])
        with path.open(encoding='utf-8-sig',newline='') as handle:
            for row_number,row in enumerate(csv.DictReader(handle),2):
                text=' '.join(str(value) for value in row.values()).lower()
                score=sum(text.count(term) for term in terms)
                if score:
                    found.append({'type':'design-knowledge-row','score':score,'table':table['name'],'row':row_number,
                                  'sourceFile':table['file'],'sha256':table['sha256'],'content':row})
    found.sort(key=lambda item:(-item['score'],item['type']))
    return {'query':query,'authority':'DESIGN_REFERENCE_ONLY_NOT_BUSINESS_RULES',
            'method':'local lexical lookup with explicit Chinese aliases; no embedding model',
            'matchCount':len(found),'items':found[:limit],'modelCalls':0}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--platform-root',default=DEFAULT_PLATFORM)
    commands=parser.add_subparsers(dest='command',required=True)
    cat=commands.add_parser('catalog');cat.add_argument('--category');cat.add_argument('--limit',type=int,default=48)
    lookup=commands.add_parser('search');lookup.add_argument('query');lookup.add_argument('--limit',type=int,default=10)
    commands.add_parser('validate')
    imp=commands.add_parser('import-local');imp.add_argument('--runtime-root',required=True)
    args=parser.parse_args()
    if args.command=='catalog':
        rows=read('catalog.json')['repositories']
        if args.category:rows=[row for row in rows if row['category']==args.category]
        emit({'items':[{key:row.get(key) for key in ['repository','category','stars','commit','licenseEvidenceStatus','adoptionDecision']} for row in rows[:max(0,args.limit)]]})
        return
    if args.command=='search':
        emit(search(args.query,max(1,min(args.limit,50))));return
    platform=Path(args.platform_root).resolve(strict=True)
    sys.path.insert(0,str(platform/'platform/worker'))
    result=validate()
    if args.command=='validate':
        emit(result);return
    runtime=Path(args.runtime_root)
    if not runtime.is_absolute():raise ValueError('An explicit absolute new runtime directory is required')
    # This command cannot point to an existing/live platform database.
    if runtime.exists():raise ValueError('Refusing an existing runtime directory; use a new isolated local path')
    if runtime.parent.resolve().is_relative_to(platform):raise ValueError('Runtime data must be outside product source')
    from integration_mvp.store import Store
    from integration_mvp.reusable_assets import AssetRegistry
    store=Store(runtime)
    registry=AssetRegistry(store)
    try:
        imported=[registry.save(item['kind'],item['id'],item['config']) for item in read('assets.json')['assets']]
        result.update({'runtime':str(runtime.resolve()),'imported':[{key:item[key] for key in ['kind','id','version','sha256']} for item in imported],
                       'livePlatformImported':False,'modelContextInjection':'NOT_RUN','supplierCredentialsUsed':False})
        (runtime/'IMPORT-RECEIPT.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        emit(result)
    finally:store.close()


if __name__=='__main__':
    main()
