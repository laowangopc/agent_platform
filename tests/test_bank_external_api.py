"""TEST_ONLY facade contract/authority tests; MockTransport is never cloud-bank evidence."""
import asyncio
import hashlib
import json
import sys
from urllib.parse import parse_qs
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.bank_external import BankGateway, BankExternalMiddleware, canonical

TOKEN = 'mbf_test_only_caller_credential_1234567890'
OTHER_TOKEN = 'mbf_test_only_other_credential_1234567890'


class Environment:
    def __init__(self, tmp):
        self.tmp = tmp
        self.calls = []
        self.stage = 'RUNNING'
        self.revision = 1
        self.message_count = 0
        self.authorized = True
        self.unauthorized_gets = 0
        self.unauthorized_posts = 0
        self.timeout_after_submission = False
        self.evidence = {'classification': 'TEST_ONLY', 'runId': 'original-run-1', 'values': [1, False, None]}
        self.sessions = {}
        self.run_owners = {}
        for app in ['bff-one','bff-two']:
            (tmp / (app+'.json')).write_text(json.dumps({'client_id': app, 'client_secret': 'TEST_ONLY_NOT_REAL'}))
        self.profile = {'version': '2', 'enabled': True, 'coreBase': 'http://127.0.0.1:19443/api',
            'tokenEndpoint': 'http://127.0.0.1:19441/identity/realms/uap/protocol/openid-connect/token',
            'journalFile': str(tmp / 'journal' / 'routes.sqlite'),
            'principals': {app: {'credentialFile': str(tmp / (app+'.json')), 'coreSubject': 'subject-'+app, 'applicationId': app} for app in ['bff-one','bff-two']},
            'callers': [self.caller('bff-one', TOKEN), self.caller('bff-two', OTHER_TOKEN)]}
        self.write()
        self.gateway = BankGateway(tmp / 'profile.json', httpx.MockTransport(self.backend))
        self.app = FastAPI()

        @self.app.get('/legacy')
        async def legacy():
            return {'legacy': 'unchanged'}

        @self.app.post('/api/open/v1/agent/chat')
        async def legacy_chat():
            return {'legacy': 'same handler'}

        self.app.add_middleware(BankExternalMiddleware, gateway=self.gateway)

    def caller(self, identity, token):
        return {'id': identity, 'tokenSha256': hashlib.sha256(token.encode()).hexdigest(), 'enabled': True,
            'agents': ['bank-wealth-agent', 'bank-loan-agent', 'bank-recommendation-agent'],
            'capabilities': ['agent:chat', 'agent:chat/report'], 'expiresAt': (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(),
            'principalRef': identity, 'applicationId': identity}

    def write(self):
        (self.tmp / 'profile.json').write_text(json.dumps(self.profile), encoding='utf-8')

    async def backend(self, request):
        path = request.url.path
        self.calls.append((request.method, path, bytes(request.content)))
        if path.endswith('/token'):
            return httpx.Response(200, json={'access_token': 'TEST_ONLY_'+parse_qs(request.content.decode())['client_id'][0], 'expires_in': 300})
        application=request.headers.get('Authorization','').removeprefix('Bearer TEST_ONLY_')
        data=json.loads(request.content) if request.method=='POST' else {}
        user=data.get('userId') or request.url.params.get('userId')
        if path.endswith('/banking/capabilities'):
            if not self.authorized or (user and user not in {'P3401000002','bank-user-B'}):return httpx.Response(403,json={'code':'BANK_USER_DENIED'})
            return httpx.Response(200, json={'identityBinding': 'APPLICATION_AND_BANK_USER', 'applicationId': application, **({'userId':user} if user else {})})
        if request.method == 'GET' and self.unauthorized_gets:
            self.unauthorized_gets -= 1
            return httpx.Response(401, json={'code': 'UNAUTHENTICATED'})
        if path.endswith('/messages'):
            if self.unauthorized_posts:
                self.unauthorized_posts -= 1
                return httpx.Response(401, json={'code': 'UNAUTHENTICATED'})
            self.message_count += 1
            self.revision += 1
            rid='original-run-1' if self.message_count==1 else 'original-run-'+str(self.message_count)
            self.run_owners[rid]=(application,user)
            self.sessions[path.rsplit('/',1)[0].split('/')[-1]]['lastRunId']=rid
            if self.timeout_after_submission:
                raise httpx.ReadTimeout('TEST_ONLY interrupted response')
            return httpx.Response(200, json=self.run(rid))
        if path.endswith('/banking/sessions'):
            sid='bank-native-'+str(len(self.sessions)+1);self.sessions[sid]={'id':sid,'userId':user,'applicationId':application}
            return httpx.Response(200, json={**self.sessions[sid],'revision':self.revision})
        if '/banking/sessions/' in path:
            data=self.sessions[path.split('/')[-1]]
            return httpx.Response(200, json={**data,'revision':self.revision})
        if '/banking/runs/' in path:
            rid=path.split('/')[-1]
            if self.run_owners[rid]!=(application,user):return httpx.Response(404,json={'code':'NOT_FOUND'})
            return httpx.Response(200, json=self.run(rid))
        if '/runs/' in path:
            return httpx.Response(200, json={'result': {'summary': 'TEST_ONLY 模型实际对外回答'}, 'error': {'code': 'BANK_REVISION_CONFLICT'} if self.stage == 'FAILED' else {}})
        if path.endswith('/artifacts/artifact-1/evidence'):
            return httpx.Response(200, json=self.evidence)
        return httpx.Response(404, json={'code': 'NOT_FOUND'})

    def run(self, rid):
        app,user=self.run_owners[rid]
        return {'runId': rid, 'userId':user,'applicationId':app,'status': self.stage,
            'decision': {} if self.stage == 'RUNNING' else {'state': 'RECOMMENDED', 'product_indices': [{'product_id': 'TEST_ONLY_PRODUCT', 'product_share_id': 'TEST_ONLY_SHARE'}], 'candidateScopeComplete': True, 'evaluations': [{'product_id': 'TEST_ONLY_PRODUCT', 'productName': '合成产品'}]},
            'evidencePath': '' if self.stage == 'RUNNING' else '/artifacts/artifact-1/evidence'}

    def client(self, token=TOKEN):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test', headers={'Authorization': 'Bearer ' + token})


def body(**patch):
    return {'agent': 'bank-wealth-agent', 'userId':'P3401000002', 'question': 'TEST_ONLY 帮我查看本次理财条件', 'requestId': 'request-001', **patch}


@pytest.mark.asyncio
async def test_legacy_tokens_and_routes_are_unchanged(tmp_path):
    env = Environment(tmp_path)
    async with env.client('legacy-caller') as c:
        assert (await c.get('/legacy')).json() == {'legacy': 'unchanged'}
        assert (await c.post('/api/open/v1/agent/chat', json={'agent': 'product-research-agent'})).json() == {'legacy': 'same handler'}
    assert env.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize('field,value', [('enabled', False), ('expiresAt', '2020-01-01T00:00:00+00:00')])
async def test_disabled_and_expired_credentials_fail_before_any_source_request(tmp_path, field, value):
    env = Environment(tmp_path)
    env.profile['callers'][0][field] = value
    env.write()
    async with env.client() as c:
        assert (await c.get('/api/open/v1/me')).status_code == 401
    assert env.calls == []


@pytest.mark.asyncio
async def test_unknown_token_cannot_fall_back_to_legacy_chat(tmp_path):
    env = Environment(tmp_path)
    async with env.client('mbf_unknown') as c:
        response = await c.post('/api/open/v1/agent/chat', json=body())
        assert response.status_code == 401
        assert response.json()['code'] == 'UNAUTHORIZED'


@pytest.mark.asyncio
@pytest.mark.parametrize('patch', [{'customer_id': 'P3401000001'}, {'inputs': {'customerId': 'P3401000001'}}, {'inputs': {'facts': {'approved': True}}}, {'inputs': {'url': 'https://example.invalid'}}])
async def test_model_or_client_cannot_override_identity_or_bank_facts(tmp_path, patch):
    env = Environment(tmp_path)
    async with env.client() as c:
        assert (await c.post('/api/open/v1/agent/chat', json=body(**patch))).status_code == 422
    assert env.message_count == 0


@pytest.mark.asyncio
async def test_revoked_bank_user_scope_is_rejected(tmp_path):
    env = Environment(tmp_path)
    env.authorized = False
    async with env.client() as c:
        response = await c.post('/api/open/v1/agent/chat', json=body())
        assert response.status_code == 403
    assert env.message_count == 0


@pytest.mark.asyncio
async def test_bank_user_and_question_are_separate_and_forwarded_to_trusted_core_bridge(tmp_path):
    env = Environment(tmp_path)
    async with env.client() as c:
        response = await c.post('/api/open/v1/agent/chat', json=body())
        assert response.status_code == 202
        assert response.json()['runId'] == 'original-run-1'
        assert response.headers['cache-control'] == 'no-store'
    sent = [json.loads(raw) for method, path, raw in env.calls if path.endswith('/messages')][0]
    assert sent['executionMode'] == 'model'
    assert sent['userId'] == 'P3401000002' and sent['message'] == body()['question']
    assert 'customerId' not in sent and 'customer_id' not in sent


@pytest.mark.asyncio
async def test_idempotency_reuses_original_run_and_conflicting_payload_is_rejected(tmp_path):
    env = Environment(tmp_path)
    async with env.client() as c:
        one = (await c.post('/api/open/v1/agent/chat', json=body())).json()
        two = (await c.post('/api/open/v1/agent/chat', json=body())).json()
        assert one['runId'] == two['runId'] and one['conversationId'] == two['conversationId']
        assert (await c.post('/api/open/v1/agent/chat', json=body(question='changed'))).status_code == 409
    assert env.message_count == 1


@pytest.mark.asyncio
async def test_concurrent_repeated_submission_executes_once(tmp_path):
    env = Environment(tmp_path)
    async with env.client() as c:
        results = await asyncio.gather(*[c.post('/api/open/v1/agent/chat', json=body()) for _ in range(5)])
    assert all(r.status_code == 202 for r in results) and env.message_count == 1


@pytest.mark.asyncio
async def test_conversation_is_bound_to_caller_and_agent(tmp_path):
    env = Environment(tmp_path)
    async with env.client() as c:
        first = (await c.post('/api/open/v1/agent/chat', json=body())).json()
    async with env.client(OTHER_TOKEN) as other:
        assert (await other.get('/api/open/v1/agent/runs/' + first['runId'],params={'userId':'P3401000002'})).status_code == 404
        assert (await other.post('/api/open/v1/agent/chat', json=body(requestId='request-002', conversationId=first['conversationId']))).status_code == 404
    async with env.client() as c:
        assert (await c.post('/api/open/v1/agent/chat', json=body(requestId='request-003', conversationId=first['conversationId'], agent='bank-loan-agent'))).status_code == 409


@pytest.mark.asyncio
async def test_busy_conversation_does_not_start_another_model_job(tmp_path):
    env = Environment(tmp_path)
    async with env.client() as c:
        first = (await c.post('/api/open/v1/agent/chat', json=body())).json()
        assert (await c.post('/api/open/v1/agent/chat', json=body(requestId='request-002', conversationId=first['conversationId']))).status_code == 409
    assert env.message_count == 1


@pytest.mark.asyncio
async def test_interrupted_submission_is_recovered_using_only_original_gets(tmp_path):
    env = Environment(tmp_path)
    env.timeout_after_submission = True
    async with env.client() as c:
        first = await c.post('/api/open/v1/agent/chat', json=body())
        assert first.json()['runId'] == 'original-run-1'
        value = await c.get('/api/open/v1/agent/runs/request-001',params={'userId':'P3401000002'})
        assert value.json()['runId'] == 'original-run-1'
    assert env.message_count == 1


@pytest.mark.asyncio
async def test_explicit_401_on_post_does_not_refresh_or_retry_submission(tmp_path):
    env = Environment(tmp_path)
    env.unauthorized_posts = 1
    async with env.client() as c:
        result = await c.post('/api/open/v1/agent/chat', json=body())
        assert result.status_code == 401
    posts = [x for x in env.calls if x[1].endswith('/messages')]
    assert len(posts) == 1


@pytest.mark.asyncio
async def test_exact_original_artifact_bytes_are_bound_and_download_tampering_is_rejected(tmp_path):
    env = Environment(tmp_path)
    env.stage = 'COMPLETED'
    async with env.client() as c:
        value = (await c.post('/api/open/v1/agent/chat', json=body())).json()
        assert value['status'] == 'SUCCEEDED' and value['businessApproval'] is False
        assert value['cards'][0]['action']['type'] == 'OPEN_BANK_PRODUCT'
        artifact = value['reportFiles'][0]
        response = await c.get(artifact['url'])
        assert response.status_code == 200 and len(response.content) == artifact['bytes']
        assert hashlib.sha256(response.content).hexdigest() == artifact['sha256']
        env.evidence = {'tampered': True}
        assert (await c.get(artifact['url'])).status_code == 409


@pytest.mark.asyncio
async def test_revocation_and_agent_scope_are_rechecked_for_query_and_download(tmp_path):
    env = Environment(tmp_path)
    env.stage = 'COMPLETED'
    async with env.client() as c:
        value = (await c.post('/api/open/v1/agent/chat', json=body())).json()
        env.profile['callers'][0]['agents'] = ['bank-loan-agent']
        env.write()
        assert (await c.get(value['queryURL'])).status_code == 403
        assert (await c.get(value['reportFiles'][0]['url'])).status_code == 403


@pytest.mark.asyncio
async def test_report_permission_is_independent_of_agent_chat(tmp_path):
    env = Environment(tmp_path)
    env.stage = 'COMPLETED'
    env.profile['callers'][0]['capabilities'] = ['agent:chat']
    env.write()
    async with env.client() as c:
        value = (await c.post('/api/open/v1/agent/chat', json=body())).json()
        assert value['reportFiles'] == []
        assert (await c.get('/api/open/v1/report/download?file=bank-evidence-original-run-1.json&userId=P3401000002')).status_code == 403


@pytest.mark.asyncio
async def test_sse_uses_existing_run_without_second_execution(tmp_path):
    env = Environment(tmp_path)
    env.stage = 'PARTIAL'
    async with env.client() as c:
        response = await c.post('/api/open/v1/agent/chat/stream', json=body())
        assert response.status_code == 200 and 'event: done' in response.text
        assert '"status":"PARTIAL"' in response.text and 'original-run-1' in response.text
    assert env.message_count == 1


@pytest.mark.asyncio
async def test_duplicate_json_fields_and_oversized_requests_never_execute(tmp_path):
    env = Environment(tmp_path)
    async with env.client() as c:
        assert (await c.post('/api/open/v1/agent/chat', content='{"agent":"a","agent":"b"}')).status_code == 400
        assert (await c.post('/api/open/v1/agent/chat', content=b' ' * 64001)).status_code == 413
    assert env.message_count == 0


@pytest.mark.asyncio
async def test_known_source_version_failure_preserves_its_code_and_never_becomes_unknown(tmp_path):
    env = Environment(tmp_path)
    env.stage = 'FAILED'
    async with env.client() as c:
        response = await c.post('/api/open/v1/agent/chat', json=body())
        value = response.json()
        assert response.status_code == 503 and value['status'] == 'FAILED'
        assert value['error']['code'] == 'BANK_REVISION_CONFLICT'
        assert value['answer'] == 'TEST_ONLY 模型实际对外回答'
        assert value['resubmitAllowed'] is False
    assert env.message_count == 1


@pytest.mark.asyncio
async def test_optional_explanation_warning_is_explicit_and_never_exposes_rejected_text(tmp_path):
    env=Environment(tmp_path);env.stage='COMPLETED';backend=env.backend
    async def with_explanation(request):
        if '/runs/' in request.url.path and '/banking/runs/' not in request.url.path:
            return httpx.Response(200,json={'result':{'summary':'已按原工具结果整理产品。','explanation':{'origin':'DETERMINISTIC_VERIFIED_TOOL_RESULT','degraded':True,'reasonCode':'NARRATIVE_NUMBER_UNSUPPORTED','modelExplanationAccepted':False,'rejectedNarrative':{'summary':'错误秘密解释'},'toolsReexecuted':False,'automaticModelRetry':False}}})
        return await backend(request)
    env.gateway.core.transport=httpx.MockTransport(with_explanation)
    async with env.client() as c:
        r=await c.post('/api/open/v1/agent/chat',json=body());v=r.json()
        assert v['status']=='SUCCEEDED' and v['explanation']['degraded'] is True
        assert v['explanation']['reasonCode']=='NARRATIVE_NUMBER_UNSUPPORTED'
        assert 'rejectedNarrative' not in v['explanation'] and '错误秘密解释' not in r.text
        assert v['reportFiles'][0]['fileName']=='本次核验依据.json'
    assert env.message_count==1


@pytest.mark.asyncio
async def test_same_app_users_cannot_share_sessions_runs_or_original_files(tmp_path):
    env=Environment(tmp_path);env.stage='COMPLETED'
    async with env.client() as c:
        a=(await c.post('/api/open/v1/agent/chat',json=body())).json()
        assert a['userId']=='P3401000002' and a['applicationId']=='bff-one'
        # user B is separately authorized to the same application in this TEST_ONLY fixture.
        assert (await c.get('/api/open/v1/agent/runs/'+a['runId'],params={'userId':'bank-user-B'})).status_code==404
        assert (await c.get('/api/open/v1/report/download',params={'userId':'bank-user-B','file':a['reportFiles'][0]['file']})).status_code==404
        assert (await c.post('/api/open/v1/agent/chat',json=body(userId='bank-user-B',requestId='other',conversationId=a['conversationId']))).status_code==404
        b=(await c.post('/api/open/v1/agent/chat',json=body(userId='bank-user-B'))).json()
        # The same original request key is independent for each bank user.
        assert b['runId']!=a['runId'] and b['conversationId']!=a['conversationId'] and b['userId']=='bank-user-B'
        assert (await c.get(a['queryURL'])).json()['runId']==a['runId']
        assert (await c.get(b['queryURL'])).json()['runId']==b['runId']
    assert env.message_count==2


@pytest.mark.asyncio
@pytest.mark.parametrize('user',[None,'','bad user','a/b',123])
async def test_bank_user_is_required_and_cannot_be_inferred_from_question_or_platform_login(tmp_path,user):
    env=Environment(tmp_path)
    async with env.client() as c:
        data=body(userId=user,question='客户P3401000002帮我推荐')
        if user is None:data.pop('userId')
        assert (await c.post('/api/open/v1/agent/chat',json=data)).status_code==422
        assert (await c.get('/api/open/v1/agent/runs/any')).status_code==422
        assert (await c.get('/api/open/v1/report/download?file=any')).status_code==422
    assert env.calls==[]


@pytest.mark.asyncio
async def test_unknown_bank_user_rejected_before_session_creation(tmp_path):
    env=Environment(tmp_path)
    async with env.client() as c:
        r=await c.post('/api/open/v1/agent/chat',json=body(userId='not-authorized'))
        assert r.status_code==403 and r.json()['code']=='BANK_USER_DENIED'
    assert not [x for x in env.calls if x[1].endswith('/sessions')]


@pytest.mark.asyncio
async def test_response_schema_and_app_identity_do_not_expose_fixed_customer_binding(tmp_path):
    from jsonschema import Draft202012Validator
    env=Environment(tmp_path)
    async with env.client() as c:
        me=(await c.get('/api/open/v1/me')).json()
        assert me['platformCustomerAccountRequired'] is False and 'authorizedCustomer' not in me
        result=(await c.post('/api/open/v1/agent/chat',json=body())).json()
    for name,value in [('Me',me),('ChatResponse',result)]:
        spec=json.loads((Path(__file__).resolve().parents[1]/'resources/bank-external-api-20261112/openapi.json').read_text(encoding='utf-8'));root={'$ref':'#/components/schemas/'+name,'components':spec['components']}
        assert list(Draft202012Validator(root).iter_errors(value))==[]


@pytest.mark.asyncio
async def test_running_sse_poll_preserves_bank_user_without_resubmission(tmp_path):
    env=Environment(tmp_path);reads=0
    async def backend(request):
        nonlocal reads
        if '/banking/runs/' in request.url.path:
            reads+=1
            if reads>=2:env.stage='PARTIAL'
            assert request.url.params['userId']=='P3401000002'
        return await env.backend(request)
    env.gateway.core.transport=httpx.MockTransport(backend)
    async with env.client() as c:
        r=await c.post('/api/open/v1/agent/chat/stream',json=body())
        assert 'event: status' in r.text and 'event: done' in r.text and 'event: error' not in r.text
    assert env.message_count==1


def test_legacy_receipt_migration_preserves_original_tables_and_scopes_bank_user(tmp_path):
    import sqlite3
    from server.bank_external import Journal,ApiError
    path=tmp_path/'old.sqlite'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE conversations(id TEXT PRIMARY KEY,caller TEXT,agent TEXT,source_id TEXT,client_key TEXT)')
        db.execute('CREATE TABLE requests(caller TEXT,request_id TEXT,request_digest TEXT,conversation TEXT,stage TEXT,payload TEXT)')
        db.execute('INSERT INTO conversations VALUES(?,?,?,?,?)',('historical-conversation','old-fixed-caller','bank-wealth-agent','native-old','key-old'))
        db.execute('INSERT INTO requests VALUES(?,?,?,?,?,?)',('old-fixed-caller','old-request','old-digest','historical-conversation','SUBMITTED',canonical({'runId':'old-original-run'})))
    journal=Journal(path,[{'legacyCallerId':'old-fixed-caller','applicationId':'bank-app','userId':'bank-user-A'}])
    assert journal.run('bank-app','bank-user-A','old-original-run')['request_digest']=='old-digest'
    assert journal.conversation('bank-app','bank-user-A','historical-conversation')['legacy']==1
    with pytest.raises(ApiError):journal.run('bank-app','bank-user-B','old-original-run')
    with sqlite3.connect(path) as db:
        assert db.execute('SELECT payload FROM requests').fetchone()[0]==canonical({'runId':'old-original-run'})
    # Repeat startup does not duplicate or rebind old records.
    Journal(path,[{'legacyCallerId':'old-fixed-caller','applicationId':'bank-app','userId':'bank-user-A'}])
    with sqlite3.connect(path) as db:assert db.execute('SELECT count(*) FROM requests_v2').fetchone()[0]==1
