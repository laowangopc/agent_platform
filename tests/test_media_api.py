"""TEST_ONLY API fixtures; never an image-generation/transcription provider acceptance."""
import base64
import io
import json
import time
import wave
from PIL import Image
from fastapi.testclient import TestClient
from integration_mvp.app import create_app
from integration_mvp.media_api import install_media_routes
import integration_mvp.media_api as media

ADMIN='TEST_ONLY_admin_'+('a'*36)
TOKEN='TEST_ONLY_media_'+('b'*36)

def app(tmp_path,configured=False,allowed=True):
    value=create_app(tmp_path/'data',ADMIN);s=value.state.store
    credential=s.put_credential('p',{'purpose':'platform','allowedTarget':'http://testserver'},TOKEN)
    s.put_asset('caller','TEST_ONLY_owner',{'credentialRef':{'id':'p','version':credential['version']},'agents':[],
        'capabilities':['agent:chat','agent:chat/report'],'mediaCapabilities':['images:generate','audio:transcribe'] if allowed else []})
    s.set_asset_status('caller','TEST_ONLY_owner','1','AVAILABLE')
    config={}
    if configured:
        s.put_credential('m',{'purpose':'model','allowedTarget':'https://api.siliconflow.com'},'TEST_ONLY_KEY')
        s.put_asset('network','TEST_ONLY_network',{'internalOrigins':[],'externalOrigins':['https://api.siliconflow.com'],
            'routePolicy':'explicit-direct-allowlist','directAuthorizationRef':'TEST_ONLY_local-fixture'})
        s.set_asset_status('network','TEST_ONLY_network','1','AVAILABLE')
        s.put_asset('model','TEST_ONLY_image',{'baseUrl':'https://api.siliconflow.com/v1','model':'TEST_ONLY_IMAGE_MODEL',
            'protocol':'siliconflow-images','credentialRef':{'id':'m','version':'1'},'networkProfileRef':{'id':'TEST_ONLY_network','version':'1'}})
        s.set_asset_status('model','TEST_ONLY_image','1','AVAILABLE');config={'imageModelRef':{'id':'TEST_ONLY_image','version':'1'}}
    install_media_routes(value,{'siliconflow':config});return value

def test_missing_key_or_model_explicitly_blocks_no_run(tmp_path):
    value=app(tmp_path)
    with TestClient(value) as c:
        r=c.post('/api/open/v1/images/generations',headers={'Authorization':'Bearer '+TOKEN},json={'requestId':'TEST_ONLY_image_01','prompt':'TEST_ONLY'})
        assert r.status_code==503
        assert value.state.store.list_runs()==[]
    value.state.store.close()

def test_business_token_requires_explicit_media_scope(tmp_path):
    value=app(tmp_path,allowed=False)
    with TestClient(value) as c:
        r=c.post('/api/open/v1/images/generations',headers={'Authorization':'Bearer '+TOKEN},json={'requestId':'TEST_ONLY_image_01','prompt':'TEST_ONLY'})
        assert r.status_code==403
    value.state.store.close()

def test_persistent_async_run_idempotence_artifact_query_and_foreign_denial(tmp_path,monkeypatch):
    raw=io.BytesIO();Image.new('RGB',(16,16),'blue').save(raw,format='PNG');calls=[]
    class Fixture:
        def __init__(self,*args,**kwargs):pass
        async def image(self,model,prompt,**kwargs):calls.append(prompt);return {'bytes':raw.getvalue(),'model':model}
    monkeypatch.setattr(media,'SiliconFlow',Fixture);value=app(tmp_path,configured=True)
    with TestClient(value) as c:
        h={'Authorization':'Bearer '+TOKEN};body={'requestId':'TEST_ONLY_image_01','prompt':'TEST_ONLY synthetic image transport fixture'}
        r=c.post('/api/open/v1/images/generations',headers=h,json=body);assert r.status_code==202;rid=r.json()['runId']
        for _ in range(100):
            response=c.get('/api/open/v1/agent/runs/'+rid,headers=h)
            if response.status_code!=202:break
            time.sleep(.01)
        assert response.status_code==200 and response.json()['status']=='SUCCEEDED'
        artifact=response.json()['reportFiles'][0]
        assert c.get('/api/open/v1/report/download',params={'file':artifact['file']},headers=h).content==raw.getvalue()
        repeated=c.post('/api/open/v1/images/generations',headers=h,json=body)
        assert repeated.json()['runId']==rid and len(calls)==1
        changed=c.post('/api/open/v1/images/generations',headers=h,json={**body,'prompt':'different'})
        assert changed.status_code==409
        assert c.get('/api/open/v1/agent/runs/'+rid).status_code==401
    value.state.store.close()


def test_audio_silence_is_partial_and_provider_failure_is_durable(tmp_path,monkeypatch):
    from integration_mvp.store import MVPError
    value=app(tmp_path,configured=True)
    model=value.state.store.get_asset('model','TEST_ONLY_image')
    config={**model['config'],'protocol':'siliconflow-audio'}
    value.state.store.put_asset('model','TEST_ONLY_audio',config)
    value.state.store.set_asset_status('model','TEST_ONLY_audio','1','AVAILABLE')
    # Install a separate application so the configured audio binding is captured
    # by the same routes a server starts, without patching their closure.
    value.state.store.close()
    value=create_app(tmp_path/'audio-data',ADMIN);store=value.state.store
    credential=store.put_credential('p',{'purpose':'platform','allowedTarget':'http://testserver'},TOKEN)
    store.put_asset('caller','TEST_ONLY_owner',{'credentialRef':{'id':'p','version':credential['version']},'agents':[],
        'capabilities':['agent:chat','agent:chat/report'],'mediaCapabilities':['audio:transcribe']})
    store.set_asset_status('caller','TEST_ONLY_owner','1','AVAILABLE')
    store.put_credential('m',{'purpose':'model','allowedTarget':'https://api.siliconflow.com'},'TEST_ONLY_KEY')
    store.put_asset('network','TEST_ONLY_network',{'internalOrigins':[],'externalOrigins':['https://api.siliconflow.com'],
        'routePolicy':'explicit-direct-allowlist','directAuthorizationRef':'TEST_ONLY_fixture'})
    store.set_asset_status('network','TEST_ONLY_network','1','AVAILABLE')
    store.put_asset('model','TEST_ONLY_audio',config)
    store.set_asset_status('model','TEST_ONLY_audio','1','AVAILABLE')
    install_media_routes(value,{'siliconflow':{'audioModelRef':{'id':'TEST_ONLY_audio','version':'1'}}})
    class Fixture:
        def __init__(self,*args,**kwargs):pass
        async def transcribe(self,model,raw,name):
            return {'text':'','silence':True,'model':model,'provider':'TEST_ONLY'}
    monkeypatch.setattr(media,'SiliconFlow',Fixture)
    raw=io.BytesIO()
    with wave.open(raw,'wb') as output:
        output.setnchannels(1);output.setsampwidth(2);output.setframerate(16000);output.writeframes(b'\0\0'*16000)
    body={'requestId':'TEST_ONLY_silence_01','fileName':'test.wav','contentBase64':base64.b64encode(raw.getvalue()).decode()}
    with TestClient(value) as client:
        headers={'Authorization':'Bearer '+TOKEN}
        result=client.post('/api/open/v1/audio/transcriptions',headers=headers,json=body).json()
        for _ in range(100):
            result=client.get('/api/open/v1/agent/runs/'+result['runId'],headers=headers).json()
            if result['status'] not in {'CREATED','RUNNING'}:break
            time.sleep(.01)
        assert result['status']=='PARTIAL'
        assert result['completion']['complete'] is False
        assert json.loads(result['answer'])['silence'] is True
        async def fail(*args,**kwargs):raise MVPError('PROVIDER_UNAUTHORIZED','TEST_ONLY provider failure',502)
        Fixture.transcribe=fail
        failed=client.post('/api/open/v1/audio/transcriptions',headers=headers,json={**body,'requestId':'TEST_ONLY_failure_01'}).json()
        for _ in range(100):
            failed=client.get('/api/open/v1/agent/runs/'+failed['runId'],headers=headers).json()
            if failed['status'] not in {'CREATED','RUNNING'}:break
            time.sleep(.01)
        assert failed['status']=='FAILED'
        assert failed['error']['code']=='PROVIDER_UNAUTHORIZED'
        assert not failed['reportFiles']
        async def timeout(*args,**kwargs):raise MVPError('PROVIDER_TIMEOUT','TEST_ONLY timeout; provider result unknown',504)
        Fixture.transcribe=timeout
        unknown=client.post('/api/open/v1/audio/transcriptions',headers=headers,json={**body,'requestId':'TEST_ONLY_timeout_01'}).json()
        for _ in range(100):
            unknown=client.get('/api/open/v1/agent/runs/'+unknown['runId'],headers=headers).json()
            if unknown['status'] not in {'CREATED','RUNNING'}:break
            time.sleep(.01)
        assert unknown['status']=='UNKNOWN'
        assert unknown['error']['code']=='PROVIDER_TIMEOUT'
        assert not unknown['reportFiles']
    store.close()
