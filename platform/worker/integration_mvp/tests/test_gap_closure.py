"""Deferred TEST_ONLY regression definitions for the source-completion phase."""
import asyncio
import hashlib
import json
from pathlib import Path

import httpx
import pytest

from integration_mvp.app import create_app
from integration_mvp.configuration import preflight_asset
from integration_mvp.diagnostics import diagnose, confirm_diagnosis, search_runs
from integration_mvp.store import Store, MVPError
from integration_mvp.transfers import prepare_download, prepare_export, remove_prepared

ADMIN='TEST_ONLY-gap-admin-'+'a'*40
CALLER='TEST_ONLY-gap-caller-'+'b'*40


def test_protocol_records_are_owner_scoped_and_survive_restart(tmp_path):
    root=tmp_path/'r'
    with Store(root) as store:
        store.protocol_put('a2a_task','same-id','owner-a',{'runId':'run-a'})
        store.protocol_put('a2a_task','same-id','owner-b',{'runId':'run-b'})
        assert store.protocol_get('a2a_task','same-id','owner-c') is None
    with Store(root) as store:
        assert store.protocol_get('a2a_task','same-id','owner-a')['runId']=='run-a'
        assert store.protocol_get('a2a_task','same-id','owner-b')['runId']=='run-b'
        assert not store.protocol_delete('a2a_task','same-id','owner-c')
        assert store.protocol_delete('a2a_task','same-id','owner-a')
        assert store.protocol_get('a2a_task','same-id','owner-b')['runId']=='run-b'


def test_trace_budget_stops_new_work_but_preserves_close_receipt_and_original_download(tmp_path):
    with Store(tmp_path/'r') as store:
        run=store.create_run({'question':'TEST_ONLY'}, {'agent':{'config':{'limits':{'maxEventCount':5}}}}, 'owner')
        span=store.start_span(run['runId'],'script',{})
        path=Path(run['outputDir'])/'report.txt';path.write_text('TEST_ONLY report',encoding='utf-8')
        item=store.register_artifact(run['runId'],span,path)
        store.finish_span(run['runId'],span,'SUCCEEDED')
        store.event(run['runId'],'execution','BEFORE_NEXT_STEP',{})
        with pytest.raises(MVPError) as failure:
            store.start_span(run['runId'],'http',{'url':'http://127.0.0.1:19999/not-called'})
        assert failure.value.code=='EVENT_BUDGET_EXCEEDED'
        store.update_run(run['runId'],status='UNKNOWN',error={'code':failure.value.code,'message':'TEST_ONLY budget stop'})
        assert store.get_run(run['runId'])['traceCompleteness']=='INCOMPLETE'
        download=store.start_span(run['runId'],'download',{'artifactId':item['artifactId']})
        prepared,verified=prepare_download(store,item['artifactId'])
        try:
            assert hashlib.sha256(prepared.read_bytes()).hexdigest()==verified['sha256']
        finally:
            remove_prepared(prepared)
        store.finish_span(run['runId'],download,'SUCCEEDED')
        assert store.run_resource_usage(run['runId'])['maintenanceEventCount']==2
        assert any(event.get('resourceControl') for event in store.events(run['runId']))


def test_artifact_quota_refusal_cannot_leave_registration_or_counter(tmp_path):
    with Store(tmp_path/'r') as store:
        run=store.create_run({'question':'TEST_ONLY'}, {'agent':{'config':{'limits':{'maxArtifactBytes':3}}}}, 'owner')
        span=store.start_span(run['runId'],'script',{})
        large=Path(run['outputDir'])/'large.txt';large.write_bytes(b'1234')
        with pytest.raises(MVPError) as failure:store.register_artifact(run['runId'],span,large)
        assert failure.value.code=='ARTIFACT_BUDGET_EXCEEDED'
        assert store.artifact_records(run['runId'])==[]
        assert store.run_resource_usage(run['runId'])['artifactBytes']==0
        small=Path(run['outputDir'])/'small.txt';small.write_bytes(b'12')
        store.register_artifact(run['runId'],span,small)
        assert store.run_resource_usage(run['runId'])['artifactBytes']==2


def test_human_diagnosis_is_evidence_linked_and_cannot_rewrite_original(tmp_path):
    with Store(tmp_path/'r') as store:
        run=store.create_run({'question':'TEST_ONLY'}, {}, 'administrator')
        span=store.start_span(run['runId'],'http',{'applicationId':'TEST_ONLY-A'})
        store.finish_span(run['runId'],span,'FAILED',error={'code':'HTTP_401','message':'TEST_ONLY upstream refused'})
        store.update_run(run['runId'],status='FAILED')
        original=store.events(run['runId'])
        report=diagnose(store,run['runId'])
        assert not report['automaticRootCauseConfirmed'] and len(report['candidateDomains'])>=2
        seq=report['evidenceNodes'][0]['seq']
        with pytest.raises(MVPError):
            confirm_diagnosis(store,run['runId'],{'domain':'其他','conclusion':'TEST_ONLY','nextAction':'核对','evidenceSeqs':[999]})
        confirm_diagnosis(store,run['runId'],{'domain':'连接与凭据','conclusion':'TEST_ONLY 人工核对结论',
            'nextAction':'核对目标环境','evidenceSeqs':[seq],'unconfirmedConditions':['业务端是否撤销待确认']})
        assert store.events(run['runId'])[:len(original)]==original
        assert diagnose(store,run['runId'])['latestHumanConfirmation']['confirmedBy']=='administrator'
        assert search_runs(store,stage='http',error_code='HTTP_401',only_errors=True)[0]['runId']==run['runId']
        assert search_runs(store,stage='model',error_code='HTTP_401')==[]


def test_download_preparation_streams_original_without_read_bytes(tmp_path,monkeypatch):
    with Store(tmp_path/'r') as store:
        run=store.create_run({'question':'TEST_ONLY'}, {}, 'owner')
        span=store.start_span(run['runId'],'script',{})
        path=Path(run['outputDir'])/'report.bin';path.write_bytes(b'TEST_ONLY'*150000)
        item=store.register_artifact(run['runId'],span,path)
        def forbidden(*_):raise AssertionError('Download preparation must not read a whole original into memory')
        monkeypatch.setattr(Path,'read_bytes',forbidden)
        prepared,verified=prepare_download(store,item['artifactId'])
        assert prepared.stat().st_size==verified['bytes']
        remove_prepared(prepared)
        assert not prepared.exists()


@pytest.mark.asyncio
async def test_cancel_waits_for_running_task_cleanup_and_does_not_change_history(tmp_path,monkeypatch):
    app=create_app(tmp_path/'r',ADMIN)
    store=app.state.store
    key=store.put_credential('caller-key',{'purpose':'platform','allowedTarget':'http://testserver'},CALLER)
    store.put_asset('caller','owner',{'status':'AVAILABLE','agents':['agent'], 'capabilities':['agent:chat'],
        'waitSeconds':0,'credentialRef':{'id':key['id'],'version':key['version']}})
    store.put_asset('agent','agent',{'status':'AVAILABLE'})
    monkeypatch.setattr(app.state.engine,'resolve_binding',lambda *_:{'agent':store.get_asset('agent','agent')})
    entered,cleaned=asyncio.Event(),asyncio.Event()
    async def execute(rid):
        store.update_run(rid,status='RUNNING');entered.set()
        try:await asyncio.Event().wait()
        finally:cleaned.set()
    monkeypatch.setattr(app.state.engine,'execute',execute)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://testserver') as client:
        response=await client.post('/api/open/v1/agent/chat',headers={'Authorization':'Bearer '+CALLER},json={'agent':'agent','question':'TEST_ONLY'})
        assert response.status_code==202
        await asyncio.wait_for(entered.wait(),2)
        rid=response.json()['runId']
        canceled=await client.post('/api/admin/runs/'+rid+'/cancel',headers={'Authorization':'Bearer '+ADMIN})
        assert canceled.status_code==200 and canceled.json()['status']=='CANCELED' and cleaned.is_set()
        assert store.conversation_history(response.json()['conversationId'],'owner','agent')==[]
        assert len(store.list_runs())==1
        assert (await client.post('/api/admin/callers/owner/disable',headers={'Authorization':'Bearer '+ADMIN})).status_code==200
        assert (await client.get('/api/open/v1/me',headers={'Authorization':'Bearer '+CALLER})).status_code==401
    store.close()


def test_unsupported_tool_may_be_drafted_but_never_activated(tmp_path):
    app=create_app(tmp_path/'r',ADMIN)
    config={'method':'PUT','readOnly':False,'path':'/not-executed','status':'DRAFT'}
    result=preflight_asset(app.state.store,app.state.engine,'tool','tool',config)
    assert not result['supported'] and result['networkCalled'] is False
    with pytest.raises(MVPError):preflight_asset(app.state.store,app.state.engine,'tool','tool',config,activating=True)
    assert app.state.store.list_assets('tool')==[]
    app.state.store.close()


@pytest.mark.asyncio
async def test_debug_cancel_is_shared_until_cleanup_finishes(tmp_path,monkeypatch):
    app=create_app(tmp_path/'r',ADMIN)
    store=app.state.store
    store.put_asset('ontology','o',{'rules':[],'functions':[]})
    entered,cleaning,release,cleaned=asyncio.Event(),asyncio.Event(),asyncio.Event(),asyncio.Event()
    cleanup_attempts=[]
    async def debug_body(run,*_):
        store.update_run(run['runId'],status='RUNNING');entered.set()
        try:await asyncio.Event().wait()
        finally:
            cleanup_attempts.append(True);cleaning.set()
            await release.wait()
            cleaned.set()
    monkeypatch.setattr(app.state.engine,'_debug_body',debug_body)
    headers={'Authorization':'Bearer '+ADMIN}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://testserver',headers=headers) as client:
        submitted=asyncio.create_task(client.post('/api/admin/debug',json={'kind':'ontology','id':'o','version':'1','inputs':{}}))
        await asyncio.wait_for(entered.wait(),2)
        rid=store.list_runs()[0]['runId']
        first=asyncio.create_task(client.post('/api/admin/runs/'+rid+'/cancel'))
        await asyncio.wait_for(cleaning.wait(),2)
        second=asyncio.create_task(client.post('/api/admin/runs/'+rid+'/cancel'))
        await asyncio.sleep(.02)
        assert not first.done() and not second.done() and not cleaned.is_set()
        assert store.get_run(rid)['status']=='RUNNING'
        release.set()
        responses=await asyncio.wait_for(asyncio.gather(first,second,submitted),3)
        assert all(response.status_code==200 and response.json()['status']=='CANCELED' for response in responses)
        assert cleaned.is_set() and len(cleanup_attempts)==1
        assert len(store.list_runs())==1
    store.close()
