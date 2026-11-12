"""Register separate international image and mainland audio identities; no secret in asset config."""
from pathlib import Path
import json
from integration_mvp.store import MVPError

def install_siliconflow_assets(store,private_root):
    root=Path(private_root)
    def ensure(kind,ident,config):
        try:item=store.get_asset(kind,ident)
        except MVPError as exc:
            if exc.code!='ASSET_NOT_FOUND':raise
            item=store.put_asset(kind,ident,config)
        if item['config']!=config:item=store.put_asset(kind,ident,config)
        if item['status']!='AVAILABLE':item=store.set_asset_status(kind,ident,str(item['version']),'AVAILABLE')
        return item
    models={}
    for site,base,file,purpose,ident,model,protocol,capability in [
        ('com','https://api.siliconflow.com/v1','siliconflow-api-key.txt','image','siliconflow-image-com','Tongyi-MAI/Z-Image-Turbo','siliconflow-images','images:generate'),
        ('cn','https://api.siliconflow.cn/v1','siliconflow-cn-api-key.txt','audio','siliconflow-audio-cn','FunAudioLLM/SenseVoiceSmall','siliconflow-audio','audio:transcribe')]:
        path=root/file
        if not path.is_file():continue
        secret=path.read_text(encoding='utf-8').strip()
        if not secret or any(c.isspace() for c in secret):continue
        credential_id='siliconflow-'+purpose
        credential=None
        try:
            current=store.get_asset('model',ident)
            reference=current['config'].get('credentialRef')
            if reference and store.resolve_credential(reference,base,'model')==secret:
                credential=store.get_credential(reference)
        except MVPError:
            pass
        if credential is None:
            credential=store.put_credential(credential_id,{'purpose':'model','allowedTarget':base,
                'issuer':'SiliconFlow '+site+' site','environment':'CLOUD','scope':{'capability':capability},
                'expiryKnown':False,'providerSite':site},secret)
        network=ensure('network','siliconflow-'+site+'-network',{'displayName':'SiliconFlow '+site+' '+purpose+' HTTPS direct',
            'internalOrigins':[],'externalOrigins':[base.removesuffix('/v1')],'routePolicy':'explicit-direct-allowlist',
            'directAuthorizationRef':'user-20261104-product-siliconflow','differences':['User supplied a separate '+site+' API key. Each model is pinned to this site and cannot fail over.']})
        config={'baseUrl':base,'model':model,'protocol':protocol,'credentialRef':{'id':credential['id'],'version':credential['version']},
            'networkProfileRef':{'id':network['id'],'version':network['version']},'timeout':180}
        if purpose=='image':config.update(imageSize='512x512',downloadHosts=['s3.siliconflow.cn'])
        asset=ensure('model',ident,config)
        models[purpose]={'id':ident,'version':asset['version'],'site':site,'model':model,'capability':capability}
    if not models:return {'configured':False,'models':{},'references':{}}
    try:caller=store.get_asset('caller','product-studio')
    except MVPError:return {'configured':True,'models':models,'references':{},'callerScopeUpdated':False}
    media=set(caller['config'].get('mediaCapabilities',[]))
    if 'image' in models:media.add('images:generate')
    if 'audio' in models:media.add('audio:transcribe')
    required={k:v['model'] for k,v in models.items()}
    old=caller['config']
    if old.get('mediaCapabilities')!=sorted(media) or old.get('siliconflowModels')!=required:
        store.set_asset_status('caller','product-studio',str(caller['version']),'DISABLED')
        result=store.put_asset('caller','product-studio',{**old,'mediaCapabilities':sorted(media),'siliconflowModels':required})
        store.set_asset_status('caller','product-studio',str(result['version']),'AVAILABLE')
    target={'imageModelRef':{'id':models['image']['id'],'version':models['image']['version']} if 'image' in models else None,
        'audioModelRef':{'id':models['audio']['id'],'version':models['audio']['version']} if 'audio' in models else None}
    current=store.get_workspace_policy('siliconflow') or {}
    if current!=target:
        store.put_workspace_policy('siliconflow',target)
    return {'configured':True,'models':models,'references':target,'mediaCapabilities':sorted(media),
        'callerScopeUpdated':old.get('mediaCapabilities')!=sorted(media) or old.get('siliconflowModels')!=required}
