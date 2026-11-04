"""TEST_ONLY external contract, authorization and independent evidence export checks."""
import asyncio
import hashlib
import io
import json
import zipfile
from pathlib import Path

import httpx
import pytest

from integration_mvp.app import create_app

ADMIN = 'TEST_ONLY-admin-'+'a'*40
BUSINESS = 'TEST_ONLY-business-'+'b'*40

@pytest.fixture
def application(tmp_path):
    return create_app(tmp_path/'TEST_ONLY-app',ADMIN)

@pytest.mark.asyncio
async def test_management_requires_admin_business_token_cannot_read_diagnostics(application):
    store=application.state.store
    credential=store.put_credential('caller-key',{'purpose':'platform','allowedTarget':'http://testserver',
        'businessSystemId':'TEST_ONLY','environment':'TEST_ONLY'},BUSINESS)
    store.put_asset('caller','TEST_ONLY-caller',{'status':'AVAILABLE','credentialRef':{'id':credential['id'],'version':credential['version']},
        'agents':['TEST_ONLY-agent'],'capabilities':['agent:chat','report:download']})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://testserver') as client:
        assert (await client.get('/health')).json()['service']=='integration-mvp'
        assert (await client.get('/api/admin/overview')).status_code==401
        assert (await client.get('/api/admin/overview',headers={'Authorization':'Bearer '+BUSINESS})).status_code==401
        me=await client.get('/api/open/v1/me',headers={'Authorization':'Bearer '+BUSINESS})
        assert me.status_code==200 and me.json()['id']=='TEST_ONLY-caller'
        assert store.list_runs()==[]

@pytest.mark.asyncio
async def test_compat_body_only_and_grants_checked_before_execution(application):
    store=application.state.store
    credential=store.put_credential('caller-key',{'purpose':'platform','allowedTarget':'http://testserver'},BUSINESS)
    store.put_asset('caller','TEST_ONLY-caller',{'status':'AVAILABLE','credentialRef':{'id':credential['id'],'version':credential['version']},
        'agents':['permitted'],'capabilities':['agent:chat']})
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://testserver',headers={'Authorization':'Bearer '+BUSINESS}) as client:
        bad=await client.post('/api/open/v1/agent/chat',json={'agent':'permitted','question':'x','traceId':'invented'})
        assert bad.status_code==400 and bad.json()['code']=='BAD_REQUEST'
        forbidden=await client.post('/api/open/v1/agent/chat',json={'agent':'other','question':'x'})
        assert forbidden.status_code==403
        assert (await client.get('/api/open/v1/report/download?file=arbitrary')).status_code==403
        assert not store.list_runs()

@pytest.mark.asyncio
async def test_evidence_export_survives_missing_artifact_and_contains_no_secret(application):
    store=application.state.store
    store.put_credential('secret-key',{'purpose':'business','allowedTarget':'http://127.0.0.1:19999'},'TEST_ONLY-never-export-this-secret')
    run=store.create_run({'question':'TEST_ONLY'}, {}, 'administrator')
    span=store.start_span(run['runId'],'script',{'authorization':'Bearer TEST_ONLY-never-export-this-secret'})
    path=Path(run['outputDir'])/'report.html'
    path.write_text('<p>TEST_ONLY report</p>',encoding='utf-8')
    artifact=store.register_artifact(run['runId'],span,path)
    store.finish_span(run['runId'],span,'SUCCEEDED',{'report':artifact['artifactId']})
    store.update_run(run['runId'],status='SUCCEEDED')
    path.unlink()  # TEST_ONLY simulate file loss, registration and original events must remain.
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://testserver',headers={'Authorization':'Bearer '+ADMIN}) as client:
        detail=await client.get('/api/admin/runs/'+run['runId'])
        assert detail.status_code==200 and detail.json()['artifacts']
        export=await client.get('/api/admin/runs/'+run['runId']+'/export')
        assert export.status_code==200
        with zipfile.ZipFile(io.BytesIO(export.content)) as package:
            manifest=json.loads(package.read('manifest.json'))
            assert manifest['gaps'] and len(manifest['files'])>=6
            for item in manifest['files']:
                raw=package.read(item['path'])
                assert hashlib.sha256(raw).hexdigest()==item['sha256']
            assert 'TEST_ONLY-never-export-this-secret' not in ''.join(package.read(n).decode('utf-8') for n in package.namelist())

@pytest.mark.asyncio
async def test_same_request_concurrent_submissions_create_single_execution(application, monkeypatch):
    store=application.state.store
    credential=store.put_credential('caller-key',{'purpose':'platform','allowedTarget':'http://testserver'},BUSINESS)
    store.put_asset('caller','TEST_ONLY-caller',{'status':'AVAILABLE','credentialRef':{'id':credential['id'],'version':credential['version']},
        'agents':['permitted'],'capabilities':['agent:chat'],'waitSeconds':1})
    store.put_asset('agent','permitted',{'status':'AVAILABLE'})
    calls=[]
    monkeypatch.setattr(application.state.engine,'resolve_binding',lambda *a: {'testOnly':True})
    async def execute(rid):
        calls.append(rid)
        store.update_run(rid,status='RUNNING')
        await asyncio.sleep(.03)
        store.update_run(rid,status='SUCCEEDED',result={'answer':'TEST_ONLY'})
    monkeypatch.setattr(application.state.engine,'execute',execute)
    body={'agent':'permitted','question':'本次请求编号：TEST_ONLY-duplicate；TEST_ONLY'}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://testserver',headers={'Authorization':'Bearer '+BUSINESS}) as client:
        a,b=await asyncio.gather(client.post('/api/open/v1/agent/chat',json=body),client.post('/api/open/v1/agent/chat',json=body))
        assert a.status_code==b.status_code==200
        assert a.json()['runId']==b.json()['runId']
        assert len(calls)==1
        conflict=await client.post('/api/open/v1/agent/chat',json={**body,'question':body['question']+'changed'})
        assert conflict.status_code==409

@pytest.mark.asyncio
async def test_download_authorization_and_no_reexecution(application,monkeypatch):
    store=application.state.store
    credential=store.put_credential('caller-key',{'purpose':'platform','allowedTarget':'http://testserver'},BUSINESS)
    store.put_asset('caller','TEST_ONLY-caller',{'status':'AVAILABLE','credentialRef':{'id':credential['id'],'version':credential['version']},
        'agents':['permitted'],'capabilities':['report:download']})
    run=store.create_run({'question':'TEST_ONLY'}, {}, 'TEST_ONLY-caller')
    span=store.start_span(run['runId'],'script',{})
    path=Path(run['outputDir'])/'report.html'; path.write_text('<p>TEST_ONLY</p>',encoding='utf-8')
    artifact=store.register_artifact(run['runId'],span,path)
    store.finish_span(run['runId'],span,'SUCCEEDED')
    store.update_run(run['runId'],status='SUCCEEDED')
    async def forbidden_execution(*args):
        pytest.fail('Download must never execute model or Skill')
    monkeypatch.setattr(application.state.engine,'execute',forbidden_execution)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://testserver',headers={'Authorization':'Bearer '+BUSINESS}) as client:
        first=await client.get('/api/open/v1/report/download',params={'file':artifact['artifactId']})
        again=await client.get('/api/reports/download',params={'runId':run['runId'],'file':artifact['artifactId']})
        assert first.status_code==again.status_code==200
        assert hashlib.sha256(first.content).hexdigest()==hashlib.sha256(again.content).hexdigest()==artifact['sha256']
        assert len(store.list_runs())==1

@pytest.mark.asyncio
async def test_cross_origin_browser_mutation_rejected(application):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://testserver',headers={'Authorization':'Bearer '+ADMIN,'Origin':'http://untrusted.example'}) as client:
        assert (await client.post('/api/admin/credentials',json={})).status_code==403


@pytest.mark.asyncio
async def test_static_ui_self_hosted_fonts_are_served_without_changing_api_auth(application):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://testserver') as client:
        stylesheet = await client.get('/ui/fonts.css')
        assert stylesheet.status_code == 200
        assert 'text/css' in stylesheet.headers.get('content-type', '')
        assert 'IBM Plex Sans' in stylesheet.text and 'IBM Plex Mono' in stylesheet.text
        for name in ('IBMPlexSans-Variable.ttf', 'IBMPlexMono-Regular.ttf'):
            font = await client.get('/ui/fonts/'+name)
            assert font.status_code == 200
            assert font.content[:4] == b'\x00\x01\x00\x00'
            assert len(font.content) > 10_000
        for name in ('OFL-IBMPlexSans.txt', 'OFL-IBMPlexMono.txt'):
            license_file = await client.get('/ui/fonts/'+name)
            assert license_file.status_code == 200
            assert 'SIL OPEN FONT LICENSE Version 1.1' in license_file.text
        assert (await client.get('/api/admin/overview')).status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize('path', [
    '/ui/fonts/TEST_ONLY-MISSING.woff2',
    '/ui/%2e%2e%2fapp.py',
    '/ui/..%2fstore.py',
    '/ui/%2e%2e%5cstore.py',
])
async def test_static_ui_missing_or_parent_paths_do_not_escape_web(application, path):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application),base_url='http://testserver') as client:
        response = await client.get(path)
        assert response.status_code == 404
        assert 'class Store' not in response.text
