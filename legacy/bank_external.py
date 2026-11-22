"""BFF facade over existing Core bank sessions. It owns routing receipts, never bank decisions.

Enabled only by a private server profile. Existing caller tokens and API routes pass through.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import sqlite3
import time
import uuid
from urllib.parse import urlencode
from functools import lru_cache
from datetime import datetime, timezone
from pathlib import Path

import httpx
from jsonschema import Draft202012Validator, FormatChecker
from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse
from .bank_followup import followup_fields, customer_question

AGENTS = {'bank-wealth-agent': 'wealth', 'bank-loan-agent': 'loan', 'bank-recommendation-agent': 'auto'}
PREFIX = '/api/open/v1'
TOKEN_PREFIX = 'mbf_'
PENDING = {'CREATED', 'RUNNING', 'APPROVED', 'WAITING_APPROVAL', 'CANCEL_REQUESTED'}
SAFE_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,100}')
USER_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:@-]{0,127}')
INTENT_FIELDS = {'amount', 'max_term_days', 'term_months', 'preference', 'principal_requirement', 'purpose',
                 'guarantee', 'channel', 'stage', 'purchase_stage', 'cash_need_date', 'account_id',
                 'repayment_method', 'decoration_house_relation', 'house_age_years', 'property_id',
                 'lot_id', 'redemption_units', 'external_share', 'entry', 'uses_existing_lots',
                 'uses_professional_treatment', 'requires_redemption', 'new_assessment_requested',
                 'compares_actual_cost', 'partial_redemption', 'uses_fast_redemption',
                 'fast_redemption_amount', 'special_protection_required', 'is_auction_house'}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def timestamp(value):
    try:
        dt = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if dt.tzinfo is None:
            raise ValueError()
        return dt.timestamp()
    except (ValueError, TypeError):
        raise ApiError('EXTERNAL_CONFIG_INVALID', '业务接入配置的到期时间无效', 503) from None


class ApiError(Exception):
    def __init__(self, code, message, status=422, **details):
        super().__init__(message)
        self.code, self.message, self.status, self.details = code, message, status, details


class Journal:
    """Private mapping/idempotency receipts only. Core remains the sole execution/evidence store."""
    def __init__(self, path, legacy_bindings=()):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.is_symlink() or self.path.parent.is_symlink():
            raise ApiError('EXTERNAL_STATE_INVALID', '业务接入记录目录无效', 503)
        if os.name != 'nt':
            self.path.parent.chmod(0o700)
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS conversations_v2(id TEXT PRIMARY KEY,caller TEXT NOT NULL,user_id TEXT NOT NULL,agent TEXT NOT NULL,source_id TEXT,client_key TEXT NOT NULL,legacy INTEGER NOT NULL DEFAULT 0)')
            db.execute('CREATE TABLE IF NOT EXISTS requests_v2(caller TEXT NOT NULL,user_id TEXT NOT NULL,request_id TEXT NOT NULL,request_digest TEXT NOT NULL,conversation TEXT NOT NULL,stage TEXT NOT NULL,payload TEXT NOT NULL,run_id TEXT,PRIMARY KEY(caller,user_id,request_id))')
            db.execute('CREATE INDEX IF NOT EXISTS request_run_v2 ON requests_v2(caller,user_id,run_id)')
            db.execute('CREATE TABLE IF NOT EXISTS audit_v2(id INTEGER PRIMARY KEY AUTOINCREMENT,created_at TEXT NOT NULL,caller TEXT,user_id TEXT,event TEXT NOT NULL,request_id TEXT,status TEXT)')
            # Keep old tables and evidence intact. Explicit migration scopes historical fixed-customer receipts.
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='conversations'").fetchone():
                for scope in legacy_bindings:
                    for old in db.execute('SELECT * FROM conversations WHERE caller=?', (scope['legacyCallerId'],)).fetchall():
                        db.execute('INSERT OR IGNORE INTO conversations_v2 VALUES(?,?,?,?,?,?,1)', (old['id'],scope['applicationId'],scope['userId'],old['agent'],old['source_id'],old['client_key']))
                    for old in db.execute('SELECT * FROM requests WHERE caller=?', (scope['legacyCallerId'],)).fetchall():
                        db.execute('INSERT OR IGNORE INTO requests_v2 VALUES(?,?,?,?,?,?,?,?)', (scope['applicationId'],scope['userId'],old['request_id'],old['request_digest'],old['conversation'],old['stage'],old['payload'],json.loads(old['payload']).get('runId')))
        if os.name != 'nt':
            self.path.chmod(0o600)

    def db(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def audit(self, caller, user_id, event, request_id='', status=''):
        with self.db() as db:
            db.execute('INSERT INTO audit_v2(created_at,caller,user_id,event,request_id,status) VALUES(?,?,?,?,?,?)',
                       (datetime.now(timezone.utc).isoformat(), caller, user_id, event, request_id, status))

    def find(self, caller, user_id, key):
        with self.db() as db:
            row = db.execute('SELECT * FROM requests_v2 WHERE caller=? AND user_id=? AND request_id=?', (caller, user_id, key)).fetchone()
        return dict(row) if row else None

    def run(self, caller, user_id, run_id):
        with self.db() as db:
            row = db.execute('SELECT * FROM requests_v2 WHERE caller=? AND user_id=? AND run_id=?', (caller,user_id,run_id)).fetchone()
            if row:return dict(row)
        raise ApiError('NOT_FOUND', '原运行不存在或无权访问', 404)

    def conversation(self, caller, user_id, cid):
        with self.db() as db:
            row = db.execute('SELECT * FROM conversations_v2 WHERE id=? AND caller=? AND user_id=?', (cid, caller, user_id)).fetchone()
        if not row:
            raise ApiError('NOT_FOUND', '会话不存在或无权访问', 404)
        return dict(row)

    def save(self, row, payload, stage=None):
        with self.db() as db:
            db.execute('UPDATE requests_v2 SET payload=?,stage=?,run_id=? WHERE caller=? AND user_id=? AND request_id=?',
                       (canonical(payload), stage or row['stage'], payload.get('runId'), row['caller'], row['user_id'], row['request_id']))


class CoreClient:
    def __init__(self, transport=None):
        self.transport = transport
        self.tokens = {}
        self.lock = asyncio.Lock()

    async def token(self, cfg, principal, force=False):
        credentials = Path(principal['credentialFile'])
        if credentials.is_symlink() or not credentials.is_file():
            raise ApiError('PLATFORM_PRINCIPAL_UNAVAILABLE', '业务调用身份尚未配置', 503)
        raw = credentials.read_bytes()
        key = hashlib.sha256(raw).hexdigest()
        async with self.lock:
            old = self.tokens.get(key)
            if not force and old and old['until'] > time.monotonic() + 30:
                return old['token']
            value = json.loads(raw)
            async with httpx.AsyncClient(transport=self.transport, timeout=15, follow_redirects=False, trust_env=False) as client:
                try:
                    response = await client.post(cfg['tokenEndpoint'], data={'grant_type': 'client_credentials',
                        'client_id': value['client_id'], 'client_secret': value['client_secret']})
                except httpx.HTTPError:
                    raise ApiError('PLATFORM_IDENTITY_UNAVAILABLE', '业务身份服务暂不可用', 503) from None
            if response.status_code != 200:
                raise ApiError('PLATFORM_IDENTITY_UNAVAILABLE', '业务调用身份认证未通过', 503)
            data = response.json()
            token = data.get('access_token')
            if not isinstance(token, str) or not token or not isinstance(data.get('expires_in'), int):
                raise ApiError('PLATFORM_IDENTITY_INVALID', '业务身份响应无效', 503)
            self.tokens[key] = {'token': token, 'until': time.monotonic() + data['expires_in']}
            return token

    async def request(self, cfg, principal, path, body=None, max_bytes=32_000_000, raw=False):
        token = await self.token(cfg, principal)
        method = 'POST' if body is not None else 'GET'
        async with httpx.AsyncClient(transport=self.transport, timeout=95, follow_redirects=False, trust_env=False) as client:
            for attempt in range(2):
                try:
                    async with client.stream(method, cfg['coreBase'] + path,
                                             headers={'Authorization': 'Bearer ' + token}, json=body) as response:
                        content = bytearray()
                        async for chunk in response.aiter_bytes():
                            content.extend(chunk)
                            if len(content) > max_bytes:
                                raise ApiError('RESULT_TOO_LARGE', '原结果超过本接口读取上限，未截断或重算', 413)
                        status = response.status_code
                except httpx.HTTPError:
                    raise ApiError('UPSTREAM_OUTCOME_UNKNOWN' if body is not None else 'UPSTREAM_UNAVAILABLE',
                                   '原请求结果尚未确认，请按原请求编号续查' if body is not None else '原运行暂不可读取，请稍后续查', 503) from None
                if status == 401 and method == 'GET' and attempt == 0:
                    token = await self.token(cfg, principal, True)
                    continue
                if not 200 <= status < 300:
                    code = 'UPSTREAM_REJECTED'
                    try:
                        given = json.loads(content).get('code', '')
                        if re.fullmatch('[A-Z][A-Z0-9_]{0,100}', given):
                            code = given
                    except (ValueError, AttributeError):
                        pass
                    raise ApiError(code, '平台当前权限或输入检查未通过' if status in {400, 401, 403, 404, 409, 422} else '原执行服务暂不可用', status if status in {400, 401, 403, 404, 409, 422, 503} else 502)
                try:
                    return bytes(content) if raw else json.loads(content)
                except ValueError:
                    raise ApiError('UPSTREAM_RESPONSE_INVALID', '原执行服务返回了无法核验的结果', 502) from None


class BankGateway:
    def __init__(self, profile_file, transport=None):
        self.profile_file = Path(profile_file)
        cfg = self.config()
        self.journal = Journal(cfg['journalFile'], cfg.get('legacyBindings', []))
        self.core = CoreClient(transport)
        self.locks = {}

    def config(self):
        p = self.profile_file
        if p.is_symlink() or not p.is_file() or p.stat().st_size > 100_000:
            raise ApiError('EXTERNAL_CONFIG_INVALID', '业务接入配置不可读取', 503)
        cfg = json.loads(p.read_text(encoding='utf-8'))
        if cfg.get('version') != '2' or cfg.get('enabled') is not True or cfg.get('coreBase') != 'http://127.0.0.1:19443/api' or cfg.get('tokenEndpoint') != 'http://127.0.0.1:19441/identity/realms/uap/protocol/openid-connect/token':
            raise ApiError('EXTERNAL_CONFIG_INVALID', '业务接入未启用或目标配置无效', 503)
        return cfg

    def authenticate(self, request):
        supplied = request.headers.get('authorization', '').removeprefix('Bearer ')
        cfg = self.config()
        given = hashlib.sha256(supplied.encode()).hexdigest()
        for caller in cfg['callers']:
            if hmac.compare_digest(caller['tokenSha256'], given):
                if caller.get('enabled') is not True or timestamp(caller['expiresAt']) <= time.time():
                    raise ApiError('CALLER_DISABLED_OR_EXPIRED', '业务凭据已停用或到期', 401)
                if 'agent:chat' not in caller.get('capabilities', []):
                    raise ApiError('CAPABILITY_DENIED', '业务凭据未授权调用智能体', 403)
                principal = cfg['principals'].get(caller['principalRef'])
                if not principal or not caller.get('applicationId') or principal.get('applicationId') != caller.get('applicationId'):
                    raise ApiError('APPLICATION_BINDING_INVALID', '服务端调用应用绑定无效', 403)
                return cfg, caller, principal
        raise ApiError('UNAUTHORIZED', '业务凭据无效', 401)

    async def authorize(self, request, agent=None, user_id=None):
        cfg, caller, principal = self.authenticate(request)
        if agent is not None and agent not in caller.get('agents', []):
            raise ApiError('AGENT_DENIED', '当前凭据未授权此智能体', 403)
        current = await self.core.request(cfg, principal, '/external/banking/capabilities' + ('?' + urlencode({'userId': user_id}) if user_id else ''))
        if current.get('applicationId') != caller['applicationId'] or current.get('identityBinding') != 'APPLICATION_AND_BANK_USER' or (user_id is not None and current.get('userId') != user_id):
            raise ApiError('APPLICATION_BINDING_INVALID', '平台应用或银行用户绑定与本次请求不一致', 403)
        return cfg, caller, principal

    async def me(self, request):
        _, caller, principal = await self.authorize(request)
        return {'id': caller['applicationId'], 'applicationId': caller['applicationId'], 'agents': caller['agents'], 'capabilities': caller['capabilities'],
                'expiresAt': caller['expiresAt'], 'identityBinding': 'APPLICATION_AND_BANK_USER',
                'bankUserRequired': True, 'platformCustomerAccountRequired': False, 'businessApproval': False,
                'protocolVersion': 'uap.external-bank-agent/2'}

    @staticmethod
    def bank_user(request):
        values = request.query_params.getlist('userId')
        if len(values) != 1 or not USER_ID.fullmatch(values[0]):
            raise ApiError('BANK_USER_ID_REQUIRED', '请传入手机银行当前登录用户的userId')
        return values[0]

    @staticmethod
    def validate(body):
        if not isinstance(body, dict) or not isinstance(body.get('userId'), str) or not USER_ID.fullmatch(body['userId']):
            raise ApiError('BANK_USER_ID_REQUIRED', '请传入手机银行当前登录用户的userId')
        errors = list(request_validator().iter_errors(body))
        if errors:
            raise ApiError('BAD_REQUEST', '请求字段、意图格式或金额期限不符合对外接口契约')
        if not isinstance(body, dict) or set(body) - {'agent', 'userId', 'question', 'requestId', 'conversationId', 'inputs'}:
            raise ApiError('BAD_REQUEST', '仅接受智能体、问题、原请求编号、会话及本次意图')
        if body.get('agent') not in AGENTS:
            raise ApiError('AGENT_NOT_FOUND', '未找到此银行智能体', 404)
        if not isinstance(body.get('userId'), str) or not USER_ID.fullmatch(body['userId']):
            raise ApiError('BANK_USER_ID_REQUIRED', '请传入手机银行当前登录用户的userId')
        if not isinstance(body.get('question'), str) or not body['question'].strip() or len(body['question']) > 16000:
            raise ApiError('QUESTION_INVALID', '问题须为1至16000字的文字')
        if not isinstance(body.get('requestId'), str) or not SAFE_ID.fullmatch(body['requestId']):
            raise ApiError('REQUEST_ID_REQUIRED', '请由后端提供稳定的原请求编号')
        if body.get('conversationId') is not None and (not isinstance(body['conversationId'], str) or not SAFE_ID.fullmatch(body['conversationId'])):
            raise ApiError('CONVERSATION_INVALID', '会话编号格式无效')
        intent = body.get('inputs', {})
        if not isinstance(intent, dict) or set(intent) - INTENT_FIELDS:
            raise ApiError('INPUT_FIELD_DENIED', '本次意图包含未支持字段；客户、身份及银行事实不能由消息覆盖')
        if len(canonical(intent)) > 20000:
            raise ApiError('INPUT_TOO_LARGE', '本次意图超过读取上限', 413)
        return body

    async def submit(self, request, body):
        self.validate(body)
        user = body['userId']
        cfg, caller, principal = await self.authorize(request, body['agent'], user)
        owner, key, binding = caller['applicationId'], body['requestId'], digest(body)
        lock = self.locks.setdefault((owner, user), asyncio.Lock())
        async with lock:
            old = self.journal.find(owner, user, key)
            if old:
                if old['request_digest'] != binding:
                    raise ApiError('IDEMPOTENCY_CONFLICT', '原请求编号已绑定不同内容', 409)
                return await self.view(request, old, cfg, caller, principal)
            cid = body.get('conversationId') or 'bankconv_' + uuid.uuid4().hex
            conversation = None
            if body.get('conversationId'):
                conversation = self.journal.conversation(owner, user, cid)
                if conversation['legacy']:
                    raise ApiError('LEGACY_CONVERSATION_READ_ONLY', '历史固定客户会话保留查询，请按新协议新建对话', 409)
                if conversation['agent'] != body['agent']:
                    raise ApiError('CONVERSATION_AGENT_MISMATCH', '此会话属于另一智能体，请新建对话', 409)
                with self.journal.db() as db:
                    previous = db.execute('SELECT * FROM requests_v2 WHERE caller=? AND user_id=? AND conversation=? ORDER BY rowid DESC LIMIT 1', (owner, user, cid)).fetchone()
                if previous:
                    state = await self.view(request, dict(previous), cfg, caller, principal)
                    if state['status'] in PENDING or state['status'] == 'UNKNOWN':
                        raise ApiError('CONVERSATION_BUSY', '上一轮尚未确认完成，请续查原运行', 409, runId=state.get('runId'), queryURL=state['queryURL'])
            with self.journal.db() as db:
                db.execute('BEGIN IMMEDIATE')
                if not conversation:
                    db.execute('INSERT INTO conversations_v2 VALUES(?,?,?,?,?,?,0)', (cid, owner, user, body['agent'], None, 'ext_' + uuid.uuid4().hex))
                db.execute('INSERT INTO requests_v2 VALUES(?,?,?,?,?,?,?,?)', (owner, user, key, binding, cid, 'PREPARING', canonical({}), None))
            row = self.journal.find(owner, user, key)
            data = {}
            try:
                conversation = self.journal.conversation(owner, user, cid)
                if not conversation['source_id']:
                    source = await self.core.request(cfg, principal, '/external/banking/sessions',
                        {'userId': user, 'clientSessionId': conversation['client_key'], 'mode': AGENTS[body['agent']]})
                    with self.journal.db() as db:
                        db.execute('UPDATE conversations_v2 SET source_id=? WHERE id=? AND caller=? AND user_id=?', (source['id'], cid, owner, user))
                else:
                    source = await self.core.request(cfg, principal, '/external/banking/sessions/' + conversation['source_id'] + '?' + urlencode({'userId': user}))
                source_body = {'userId': user, 'clientRequestId': 'ext_' + digest([owner, user, key])[:36], 'expectedRevision': source['revision'],
                               'message': body['question'], 'intent': body.get('inputs', {}), 'executionMode': 'model'}
                data = {'nativeSessionId': source['id'], 'priorRunId': source.get('lastRunId'),
                        'sourceRevision': source['revision'], 'sourceRequestDigest': digest(source_body)}
                self.journal.save(row, data, 'SUBMITTING')
                result = await self.core.request(cfg, principal, '/external/banking/sessions/' + source['id'] + '/messages', source_body)
                rid = result.get('runId')
                if not isinstance(rid, str) or not SAFE_ID.fullmatch(rid):
                    raise ApiError('UPSTREAM_OUTCOME_UNKNOWN', '原运行编号尚未确认，请续查原请求', 503)
                data['runId'] = rid
                self.journal.save(row, data, 'SUBMITTED')
                self.journal.audit(owner, user, 'BANK_AGENT_SUBMITTED', key, rid)
                return await self.view(request, self.journal.find(owner, user, key), cfg, caller, principal)
            except ApiError as error:
                submitted = self.journal.find(owner, user, key)['stage'] == 'SUBMITTING'
                stage = 'UNKNOWN' if submitted and error.status not in {400, 401, 403, 404, 409, 422} else 'REJECTED'
                data['errorCode'] = error.code
                self.journal.save(row, data, stage)
                self.journal.audit(owner, user, 'BANK_AGENT_SUBMISSION_' + stage, key, error.code)
                if stage == 'UNKNOWN':
                    return await self.view(request, self.journal.find(owner, user, key), cfg, caller, principal)
                raise

    async def view(self, request, row, cfg, caller, principal):
        data = json.loads(row['payload'])
        cid = row['conversation']
        user = row['user_id']
        conversation = self.journal.conversation(caller['applicationId'], user, cid)
        root = '/banking' if conversation['legacy'] else '/external/banking'
        query = '' if conversation['legacy'] else '?' + urlencode({'userId': user})
        if not data.get('runId') and row['stage'] in {'SUBMITTING', 'UNKNOWN'} and data.get('nativeSessionId'):
            # Recovery is GET-only. Never POST the original generation a second time.
            source = await self.core.request(cfg, principal, root + '/sessions/' + data['nativeSessionId'] + query)
            if source.get('revision') == data.get('sourceRevision', -1) + 1 and source.get('lastRunId') and source['lastRunId'] != data.get('priorRunId'):
                data['runId'] = source['lastRunId']
                self.journal.save(row, data, 'SUBMITTED')
        rid = data.get('runId')
        result = await self.core.request(cfg, principal, root + '/runs/' + rid + query) if rid else {}
        if result and not conversation['legacy'] and (result.get('userId') != user or result.get('applicationId') != caller['applicationId']):
            raise ApiError('BANK_USER_BINDING_INVALID', '原运行的银行用户与本次请求不一致', 403)
        original_status = result.get('status', 'UNKNOWN' if row['stage'] != 'REJECTED' else 'FAILED')
        status = 'SUCCEEDED' if original_status == 'COMPLETED' else original_status
        decision = result.get('decision') or {}
        business = {k: decision[k] for k in ('state', 'candidateCount', 'confirmedCount', 'unknownCount', 'candidateScopeComplete', 'missingQuestions', 'product_indices') if k in decision}
        state = decision.get('state', result.get('state', status))
        if state == 'NEED_INPUT':
            business['inputFields'] = followup_fields(decision.get('missingQuestions', []))
        summary = {'NEED_INPUT': '还需要补充本次需求，请按返回的问题继续对话。',
                   'NEED_DATA': '已完成本次检查，部分银行事实仍待补齐。',
                   'NO_MATCH': '本次完整范围内没有满足条件的产品。',
                   'RECOMMENDED': '已按本次条件生成产品索引，请在手机银行查看详情。'}.get(state, '正在处理本次请求。' if status in PENDING else '请核对本次运行状态与证据。')
        source_error = None
        explanation = None
        if rid and status not in PENDING:
            original = await self.core.request(cfg, principal, '/runs/' + rid)
            final_summary = (original.get('result') or {}).get('summary')
            explanation_record = (original.get('result') or {}).get('explanation')
            if isinstance(explanation_record, dict):
                explanation = {k: explanation_record[k] for k in ('origin', 'degraded', 'reasonCode', 'modelExplanationAccepted', 'businessState', 'toolsReexecuted', 'automaticModelRetry', 'toolResultDigest') if k in explanation_record}
            if isinstance(final_summary, str) and final_summary:
                summary = final_summary[:16000]
            error_code = (original.get('error') or {}).get('code')
            if isinstance(error_code, str) and re.fullmatch('[A-Z][A-Z0-9_]{0,100}', error_code):
                source_error = {'code': error_code, 'message': {
                    'BANK_REVISION_CONFLICT': '银行事实版本在本次读取期间发生变化，原运行失败；未使用混合版本结果。',
                    'BANK_CUSTOMER_DENIED': '当前服务端身份未获该客户授权。',
                    'BANK_AUTHORIZATION_EXPIRED': '银行客户授权已到期，刷新令牌不能恢复授权。',
                    'BANK_CALL_BUDGET': '本次银行事实读取达到预算，未将截断内容当作完整结果。'
                }.get(error_code, '原运行未能完成，请保留该编号核对执行记录。')}
        if state == 'NEED_INPUT':
            # Original model narrative remains in the immutable run/evidence; ask users only for missing input.
            summary = customer_question(decision.get('missingQuestions', []))
        items = decision.get('product_indices', [])
        if not isinstance(items, list) or len(items) > 3 or any(not isinstance(i, dict) or not isinstance(i.get('product_id'), str) for i in items):
            raise ApiError('RECOMMENDATION_RESPONSE_INVALID', '推荐结果未满足产品索引契约', 502)
        if len({i['product_id'] for i in items}) != len(items):
            raise ApiError('RECOMMENDATION_RESPONSE_INVALID', '推荐索引存在重复产品，未自动修补原结果', 502)
        cards = []
        evaluation = {e.get('product_id'): e for e in decision.get('evaluations', []) if isinstance(e, dict)}
        for index, item in enumerate(items):
            card = {**{k: item[k] for k in ('product_id', 'product_share_id', 'rank', 'mode', 'kind') if k in item},
                    'rank': index + 1, 'action': {'type': 'OPEN_BANK_PRODUCT', 'product_id': item['product_id']}}
            if item.get('product_share_id'):
                card['action']['product_share_id'] = item['product_share_id']
            actual = evaluation.get(item['product_id'], {})
            if actual.get('productName'):
                card['name'] = actual['productName']
            cards.append(card)
        out = {'protocolVersion': 'uap.external-bank-agent/2', 'applicationId': caller['applicationId'], 'userId': user, 'agent': conversation['agent'],
               'requestId': row['request_id'], 'conversationId': cid, 'runId': rid,
               'status': status, 'nativeStatus': original_status, 'businessState': state,
               'answer': summary, 'businessResult': business, 'cards': cards,
               'source': {'classification': (decision.get('quality') or {}).get('classification', 'SOURCE_LABELS_IN_ORIGINAL_EVIDENCE'),
                          'dataModes': (decision.get('quality') or {}).get('dataModes', []),
                          'sourceRevision': decision.get('sourceRevision'), 'authorizationRevision': decision.get('authorizationRevision'),
                          'ontologyBinding': {k: v for k, v in (decision.get('ontologyBinding') or {}).items()
                                              if k in {'id', 'version', 'sourceBundle', 'sourceZipSha256', 'runtimeSha256', 'ruleFileSha256', 'businessApproval'}},
                          'currentBankApproval': False},
               'queryURL': PREFIX + '/agent/runs/' + (rid or row['request_id']) + '?' + urlencode({'userId': user}),
               'reportFiles': [], 'businessApproval': False, 'resubmitAllowed': False}
        if data.get('errorCode') and not rid:
            out['error'] = {'code': data['errorCode'], 'message': '原请求结果尚未确认，请续查原请求，不要更换编号重发。'}
        if source_error:
            out['error'] = source_error
        if explanation is not None:
            out['explanation'] = explanation
        if result.get('evidencePath') and status not in PENDING and 'agent:chat/report' in caller['capabilities']:
            path = result['evidencePath']
            if not re.fullmatch(r'/artifacts/[A-Za-z0-9_-]+/evidence', path):
                raise ApiError('ARTIFACT_PATH_INVALID', '原证据地址无效', 502)
            if not data.get('artifact'):
                raw = await self.core.request(cfg, principal, path, raw=True)
                data['artifact'] = {'sourcePath': path, 'sha256': hashlib.sha256(raw).hexdigest(), 'bytes': len(raw)}
                self.journal.save(row, data, 'SUBMITTED')
            artifact = data['artifact']
            file_id = 'bank-evidence-' + rid + '.json'
            out['reportFiles'] = [{'file': file_id, 'runId': rid, 'sha256': artifact['sha256'], 'bytes': artifact['bytes'],
                                   'fileName': '本次核验依据.json', 'mediaType': 'application/json', 'kind': 'evidence',
                                   'url': PREFIX + '/report/download?' + urlencode({'file': file_id, 'userId': user})}]
        return out

    async def lookup(self, request, value, user_id=None):
        if not SAFE_ID.fullmatch(value):
            raise ApiError('NOT_FOUND', '原运行不存在或无权访问', 404)
        user_id = user_id or self.bank_user(request)
        cfg, caller, principal = await self.authorize(request, user_id=user_id)
        row = self.journal.find(caller['applicationId'], user_id, value)
        if row is None:
            row = self.journal.run(caller['applicationId'], user_id, value)
        conversation = self.journal.conversation(caller['applicationId'], user_id, row['conversation'])
        if conversation['agent'] not in caller['agents']:
            raise ApiError('AGENT_DENIED', '当前凭据已无权读取此智能体的运行', 403)
        return await self.view(request, row, cfg, caller, principal)

    async def download(self, request):
        user_id = self.bank_user(request)
        cfg, caller, principal = await self.authorize(request, user_id=user_id)
        if 'agent:chat/report' not in caller['capabilities']:
            raise ApiError('CAPABILITY_DENIED', '当前凭据没有成果下载权限', 403)
        name = request.query_params.get('file', '')
        match = re.fullmatch(r'bank-evidence-([A-Za-z0-9_-]{1,101})[.]json', name)
        if not match:
            raise ApiError('NOT_FOUND', '文件不存在或无权访问', 404)
        row = self.journal.run(caller['applicationId'], user_id, match[1])
        conversation = self.journal.conversation(caller['applicationId'], user_id, row['conversation'])
        if conversation['agent'] not in caller['agents']:
            raise ApiError('AGENT_DENIED', '当前凭据已无权下载此智能体的证据', 403)
        root = '/banking' if conversation['legacy'] else '/external/banking'
        result = await self.core.request(cfg, principal, root + '/runs/' + match[1] + ('' if conversation['legacy'] else '?' + urlencode({'userId': user_id})))
        if not conversation['legacy'] and (result.get('userId') != user_id or result.get('applicationId') != caller['applicationId']):
            raise ApiError('BANK_USER_BINDING_INVALID', '原文件所属用户与本次请求不一致', 403)
        artifact = json.loads(row['payload']).get('artifact')
        if not artifact:
            raise ApiError('ARTIFACT_NOT_READY', '原运行尚未返回证据描述符，请续查', 409)
        raw = await self.core.request(cfg, principal, artifact['sourcePath'], raw=True)
        if len(raw) != artifact['bytes'] or not hmac.compare_digest(hashlib.sha256(raw).hexdigest(), artifact['sha256']):
            raise ApiError('ARTIFACT_INTEGRITY_ERROR', '原证据摘要发生变化，下载已阻止', 409)
        self.journal.audit(caller['applicationId'], user_id, 'BANK_AGENT_EVIDENCE_DOWNLOADED', row['request_id'], match[1])
        return Response(raw, media_type='application/json', headers={'Content-Disposition': 'attachment; filename="' + name + '"',
                        'Cache-Control': 'no-store', 'X-Content-SHA256': artifact['sha256']})


class BankExternalMiddleware:
    def __init__(self, app, gateway):
        self.app, self.gateway = app, gateway

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        auth = dict(scope.get('headers', [])).get(b'authorization', b'').decode('latin-1')
        if not auth.startswith('Bearer ' + TOKEN_PREFIX):
            return await self.app(scope, receive, send)
        request = Request(scope, receive)
        path = scope['path']
        try:
            if path == PREFIX + '/me' and request.method == 'GET':
                response = JSONResponse(await self.gateway.me(request))
            elif path in {PREFIX + '/agent/chat', PREFIX + '/agent/chat/stream'} and request.method == 'POST':
                raw = bytearray()
                async for chunk in request.stream():
                    raw.extend(chunk)
                    if len(raw) > 64000:
                        raise ApiError('REQUEST_TOO_LARGE', '请求超过读取上限，未提交执行', 413)
                try:
                    def unique(pairs):
                        out = {}
                        for key, value in pairs:
                            if key in out:
                                raise ValueError('duplicate')
                            out[key] = value
                        return out
                    body = json.loads(raw, object_pairs_hook=unique, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                except (ValueError, UnicodeDecodeError):
                    raise ApiError('BAD_JSON', '请求须为有效且没有重复字段的JSON', 400) from None
                value = await self.gateway.submit(request, body)
                if path.endswith('/stream'):
                    async def events():
                        current = value
                        for _ in range(90):
                            yield ('event: status\ndata: ' + canonical(current) + '\n\n').encode()
                            if current['status'] not in PENDING:
                                yield ('event: done\ndata: ' + canonical(current) + '\n\n').encode()
                                return
                            await asyncio.sleep(1)
                            try:
                                current = await self.gateway.lookup(request, current['runId'] or current['requestId'], current['userId'])
                            except ApiError as error:
                                yield ('event: error\ndata: ' + canonical({'code': error.code, 'message': error.message, 'queryURL': current['queryURL']}) + '\n\n').encode()
                                return
                        yield ('event: pending\ndata: ' + canonical({'runId': current['runId'], 'queryURL': current['queryURL'], 'resubmitAllowed': False}) + '\n\n').encode()
                    response = StreamingResponse(events(), media_type='text/event-stream', headers={'X-Accel-Buffering': 'no'})
                else:
                    response = JSONResponse(value, status_code=response_status(value['status']))
            elif path.startswith(PREFIX + '/agent/runs/') and request.method == 'GET':
                value = await self.gateway.lookup(request, path[len(PREFIX + '/agent/runs/'):])
                response = JSONResponse(value, status_code=response_status(value['status']))
            elif path == PREFIX + '/report/download' and request.method == 'GET':
                response = await self.gateway.download(request)
            else:
                raise ApiError('CAPABILITY_DENIED', '该业务凭据只能调用已授权的智能体与原运行接口', 403)
        except ApiError as error:
            response = JSONResponse({'code': error.code, 'message': error.message, **error.details}, status_code=error.status)
        except Exception:
            response = JSONResponse({'code': 'EXTERNAL_GATEWAY_FAILED', 'message': '业务接入未完成，请按原请求编号核对，勿自动重新提交。'}, status_code=503)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        await response(scope, receive, send)


def install(app):
    path = os.getenv('UAP_EXTERNAL_BANK_PROFILE')
    if path:
        gateway = BankGateway(path)
        app.add_middleware(BankExternalMiddleware, gateway=gateway)
        app.state.external_bank_gateway = gateway

        @app.get('/api/open/v1/banking/openapi.json', include_in_schema=False)
        def bank_openapi():
            file = Path(__file__).resolve().parents[1] / 'resources/bank-external-api-20261112/openapi.json'
            return JSONResponse(json.loads(file.read_text(encoding='utf-8')), headers={'Cache-Control': 'no-store'})


def response_status(status):
    return 202 if status in PENDING else 503 if status in {'UNKNOWN', 'FAILED'} else 409 if status in {'CANCELED', 'CANCELLED'} else 200


@lru_cache(maxsize=1)
def request_validator():
    file = Path(__file__).resolve().parents[1] / 'resources/bank-external-api-20261112/openapi.json'
    schemas = json.loads(file.read_text(encoding='utf-8'))['components']['schemas']
    return Draft202012Validator({'components': {'schemas': schemas}, '$ref': '#/components/schemas/ChatRequest'}, format_checker=FormatChecker())
