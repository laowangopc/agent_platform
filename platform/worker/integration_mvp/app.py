from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import uuid
from urllib.parse import quote

from fastapi import FastAPI, Request, Depends
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from .transfers import prepare_download, prepare_export, remove_prepared
from .store import Store, MVPError
from .runtime import Engine, compare_runs
from .assets import import_package
from .connection_checks import check_connection
from .configuration import preflight_asset
from .diagnostics import search_runs, event_matches, diagnose, confirm_diagnosis
from .protocols import install_protocol_routes
from .retention import install_retention_routes
from .cluster_lock import AdmissionLock
from .gateway import OpenGateway, OpenAuditMiddleware, install_open_routes, is_open_path, REPORT_CAPABILITIES

KINDS = {'model', 'connection', 'tool', 'skill', 'ontology', 'agent', 'network'}


class BodyLimitMiddleware:
    """Enforce actual streamed bytes as well as the optional Content-Length header."""
    def __init__(self, app, maximum=8_000_000):
        self.app, self.maximum = app, maximum

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        count = 0

        async def limited_receive():
            nonlocal count
            message = await receive()
            if message['type'] == 'http.request':
                count += len(message.get('body', b''))
                if count > self.maximum:
                    raise MVPError('REQUEST_TOO_LARGE', '请求过大，请分批提交', 413)
            return message

        return await self.app(scope, limited_receive, send)


def create_app(root: Path, admin_token: str = '', *, integrated=False, allowed_hosts=None) -> FastAPI:
    if not integrated and len(admin_token) < 32:
        raise ValueError('An independent administrator token of at least 32 characters is required')
    if allowed_hosts is None:
        allowed_hosts = ('127.0.0.1', 'localhost', 'testserver')
    if not isinstance(allowed_hosts, (list, tuple, set, frozenset)) or not allowed_hosts:
        raise ValueError('Allowed hosts must be an explicit nonempty collection of hostnames')
    for host in allowed_hosts:
        if not isinstance(host, str) or (host != '::1' and (len(host) > 253 or any(
                not re.fullmatch(r'[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?', label)
                for label in host.split('.')))):
            raise ValueError('Allowed hosts must be exact hostnames without wildcards, schemes or ports')
    allowed_hosts = {host.lower() for host in allowed_hosts}
    from .workbench_auth import TenantStore, CoreAuthorization, current_identity, current_owner, visible_run
    store = TenantStore(root) if integrated else Store(root)
    engine = Engine(store)
    active: set[asyncio.Task] = set()
    run_tasks: dict[str, asyncio.Task] = {}
    managed_holders = {}
    cancellation_requests = set()
    cancellation_operations = {}
    submission_lock = AdmissionLock(store, 'submission')  # also across Worker replicas (cluster_lock)
    cancel_watcher = None

    @asynccontextmanager
    async def lifespan(app):
        yield
        for task in active:
            if not task.cancelling():
                task.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)
        submission_lock.close()

    app = FastAPI(title='智能体联调工作台', version='0.1.0', lifespan=lifespan)
    app.state.store, app.state.engine, app.state.active = store, engine, active
    if not integrated:
        app.mount('/ui', StaticFiles(directory=Path(__file__).parent/'web', follow_symlink=False), name='ui')

    @app.middleware('http')
    async def request_limits(request, call_next):
        if not integrated and request.url.hostname not in allowed_hosts:
            return JSONResponse({'message':'请使用已配置的平台服务地址访问'}, status_code=403)
        # No CORS and no cross-origin browser state mutation, including localhost pages.
        if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            origin = request.headers.get('origin')
            if origin and origin != str(request.base_url).rstrip('/'):
                return JSONResponse({'code':'ORIGIN_REJECTED', 'message':'请从当前工作台重新操作'}, status_code=403)
        try:
            size = int(request.headers.get('content-length', '0'))
        except ValueError:
            return JSONResponse({'message':'请求长度不正确'}, status_code=400)
        if size < 0:
            return JSONResponse({'code':'BAD_REQUEST','message':'请求长度不正确'}, status_code=400)
        if size > 8_000_000:
            return JSONResponse({'message':'请求过大，请分批提交'}, status_code=413)
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'no-referrer'
        return response

    @app.exception_handler(MVPError)
    async def known_error(request, error):
        if is_open_path(request.url.path) and error.status >= 500:
            return JSONResponse({'code':'ENGINE_UNAVAILABLE','message':'服务暂时无法完成本次请求，请查询已有运行或联系管理员。'}, status_code=503)
        return JSONResponse({'code':error.code, 'message':store.safe(error.message)}, status_code=error.status)

    @app.exception_handler(Exception)
    async def unexpected_error(request, error):
        if is_open_path(request.url.path):
            return JSONResponse({'code':'ENGINE_UNAVAILABLE','message':'服务暂时无法完成本次请求，请稍后查询已创建的运行。'}, status_code=503)
        return JSONResponse({'code':'INTERNAL_ERROR','message':'操作未完成，请检查运行记录后重试'}, status_code=500)

    async def invalid_payload(request, error):
        if is_open_path(request.url.path):
            return JSONResponse({'code':'BAD_REQUEST','message':'输入格式不正确，请检查请求字段和 JSON 内容。'},status_code=400)
        return JSONResponse({'code':'REQUEST_INVALID','message':'输入格式不完整，请检查必填字段和 JSON 内容'},status_code=422)

    for error_type in (KeyError, ValueError, TypeError):
        app.add_exception_handler(error_type,invalid_payload)

    def bearer(request):
        value = request.headers.get('authorization','')
        match = re.fullmatch(r'Bearer[ \t]+([^\s]+)', value, re.I)
        if not match:
            raise MVPError('UNAUTHORIZED','请使用获授权的访问凭据',401)
        return match[1]

    def admin(request: Request):
        if integrated:
            return current_identity()
        if not hmac.compare_digest(bearer(request).encode(), admin_token.encode()):
            raise MVPError('UNAUTHORIZED','请重新连接管理员工作台',401)
        return 'administrator'

    def caller(request: Request):
        supplied = bearer(request)
        target = str(request.base_url).rstrip('/')
        seen = set()
        for asset in store.list_assets('caller'):
            # Only the current caller configuration grants access. An older
            # AVAILABLE version must not revive revoked capabilities or tokens.
            if asset['id'] in seen:
                continue
            seen.add(asset['id'])
            config = asset['config']
            if asset.get('status') != 'AVAILABLE':
                continue
            try:
                secret = store.resolve_credential(config['credentialRef'], target, 'platform')
            except MVPError:
                continue
            if hmac.compare_digest(secret.encode(), supplied.encode()):
                request.state.open_caller_id = asset['id']
                return {**config, 'id':asset['id']}
        raise MVPError('UNAUTHORIZED','访问凭据无效或已停用',401)

    def owned(run_id, identity):
        run = store.get_run(run_id)
        if run.get('owner') != identity['id']:
            raise MVPError('FORBIDDEN','无权访问这次运行',403)
        return run

    app.state.open_caller = caller
    app.state.admin = admin
    @app.get('/api/open/v1/me')
    @app.get('/open/v1/me')
    def product_me(identity=Depends(caller)):
        return {'id':identity['id'],'capabilities':identity.get('capabilities',[]),
            'agents':identity.get('agents',[]),'mediaCapabilities':identity.get('mediaCapabilities',[])}

    async def execute(run_id):
        try:
            await engine.execute(run_id)
        except asyncio.CancelledError:
            explicit = run_id in cancellation_requests
            store.interrupt_run(run_id, canceled=explicit,
                                message='运行已取消，已保留此前记录。' if explicit else '运行中断，结果尚未确认')
            raise
        except Exception as error:
            try:
                run = store.get_run(run_id)
                if run.get('status') in {'CREATED','RUNNING'}:
                    store.update_run(run_id,status='UNKNOWN',traceCompleteness='INCOMPLETE',error={'code':getattr(error,'code','EXECUTION_INTERRUPTED'),'message':store.safe(str(error))})
            except Exception:
                pass  # Last persisted state remains unfinished; restart recovery marks UNKNOWN.
        finally:
            # Conversation completion belongs to the background run, including
            # when an HTTP/SSE client has disconnected. Querying can retry this
            # idempotent append if a transient persistence failure occurs.
            gateway.complete_run(run_id)

    def schedule(run_id):
        async def selected():
            run=store.get_run(run_id)
            if run.get('request',{}).get('executionKind') in {'plugin-workflow','design-preview','harness-capability'}:
                try:
                    if run['request']['executionKind']=='harness-capability':await app.state.direct_capabilities.execute(run_id)
                    else:await app.state.plugin_coordinator.execute(run_id)
                except asyncio.CancelledError:
                    store.interrupt_run(run_id,canceled=run_id in cancellation_requests,message='插件执行已中断，未自动重新生成');raise
            else:await execute(run_id)
        task = asyncio.create_task(selected())
        run_tasks[run_id] = task
        active.add(task)
        watch_cancel_requests()
        def finished(value):
            active.discard(value)
            if run_tasks.get(run_id) is value:
                run_tasks.pop(run_id, None)
            if not value.cancelled():
                # Run state is durable; conversation append can be retried by
                # the owner's query after a transient storage failure.
                value.exception()
        task.add_done_callback(finished)

    async def remote_cancel(run_id):
        """Another live Worker replica executes the run: it picks the recorded request up within about a second
        (watch_cancel_requests) and ends the run itself. Same 15 s bound as a local cancel."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 15
        while loop.time() < deadline:
            run = store.get_run(run_id)
            if run['status'] not in {'CREATED', 'RUNNING'}:
                return run
            await asyncio.sleep(0.2)
        return store.interrupt_run(run_id, message='取消尚未取得执行器结束回执，请稍后核对。')

    async def cancel_once(run_id):
        run = store.get_run(run_id)
        if run['status'] not in {'CREATED', 'RUNNING'}:
            return run
        task = run_tasks.get(run_id)
        if task is None:
            if store.request_cancel(run_id):
                return await remote_cancel(run_id)
            return store.interrupt_run(run_id, message='无法确认执行进程已停止，请联系管理员核对。')
        cancellation_requests.add(run_id)
        try:
            task.cancel()
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=15)
            except asyncio.CancelledError:
                if not task.done():
                    raise
            except asyncio.TimeoutError:
                return store.interrupt_run(run_id, message='取消尚未取得执行器结束回执，请稍后核对。')
            except Exception:
                return store.interrupt_run(run_id, message='取消时未完成清理，结果尚未确认。')
            return store.interrupt_run(run_id, canceled=True, message='运行已取消，已保留此前记录。')
        finally:
            if task.done():
                cancellation_requests.discard(run_id)
            else:
                task.add_done_callback(lambda _: cancellation_requests.discard(run_id))

    async def cancel_run(run_id, identity=None):
        run = owned(run_id, identity) if identity is not None else store.get_run(run_id)
        if run['status'] not in {'CREATED', 'RUNNING'}:
            return run
        operation = cancellation_operations.get(run_id)
        if operation is None:
            operation = asyncio.create_task(cancel_once(run_id))
            cancellation_operations[run_id] = operation
            def finished(value):
                if cancellation_operations.get(run_id) is value:
                    cancellation_operations.pop(run_id, None)
                if not value.cancelled():
                    value.exception()
            operation.add_done_callback(finished)
        return await asyncio.shield(operation)

    async def cancel_requested_runs():
        while run_tasks:
            await asyncio.sleep(1)
            try:
                requested = await asyncio.to_thread(store.cancel_requests)
            except Exception:  # noqa: BLE001 - the next poll retries
                continue
            for run_id in requested:
                if run_id not in cancellation_operations:
                    try:
                        await cancel_run(run_id)
                    except Exception:  # noqa: BLE001 - the requester reports an unconfirmed cancel after 15 s
                        pass

    def watch_cancel_requests():
        """PostgreSQL: while this process executes runs, poll for cancel requests that reached another replica."""
        nonlocal cancel_watcher
        if not getattr(store, '_pg', False) or (cancel_watcher is not None and not cancel_watcher.done()):
            return
        cancel_watcher = asyncio.create_task(cancel_requested_runs())
        active.add(cancel_watcher)
        cancel_watcher.add_done_callback(active.discard)

    def observe_run(run_id, task):
        if task is not None:
            run_tasks[run_id] = task
            watch_cancel_requests()
            if task in managed_holders:
                managed_holders[task]['runId'] = run_id

    engine.on_run_created = observe_run

    async def managed_call(operation):
        """Track debug/replay execution independently of its HTTP connection."""
        holder = {}

        async def work():
            task = asyncio.current_task()
            managed_holders[task] = holder
            try:
                return await operation
            except asyncio.CancelledError:
                if holder.get('runId'):
                    explicit = holder['runId'] in cancellation_requests
                    store.interrupt_run(holder['runId'], canceled=explicit,
                        message='运行已取消，已保留此前记录。' if explicit else '运行中断，结果尚未确认')
                raise
            except Exception:
                if holder.get('runId'):
                    store.interrupt_run(holder['runId'], message='执行器未返回完整结束回执，请核对运行记录。')
                raise

        task = asyncio.create_task(work())
        active.add(task)

        def finished(value):
            active.discard(value)
            managed_holders.pop(value, None)
            if holder.get('runId') and run_tasks.get(holder['runId']) is value:
                run_tasks.pop(holder['runId'], None)
            if not value.cancelled():
                value.exception()

        task.add_done_callback(finished)
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            if task.done() and task.cancelled() and holder.get('runId'):
                return store.get_run(holder['runId'])
            raise  # An HTTP disconnect leaves its independent task running.

    gateway = OpenGateway(store, engine, schedule, submission_lock)
    app.state.gateway = gateway
    app.state.run_tasks = run_tasks
    app.state.cancel_run = cancel_run

    @app.get('/', response_class=HTMLResponse)
    def index():
        if integrated:
            raise MVPError('NOT_FOUND', '请从平台工作台进入。', 404)
        return (Path(__file__).parent/'web'/'index.html').read_text(encoding='utf-8')

    @app.get('/health')
    def health():
        return {'status':'ok','service':'integration-mvp','version':'0.1.0','productionReady':False}

    @app.get('/api/admin/overview', dependencies=[Depends(admin)])
    def overview():
        runs = store.list_runs()
        identity = current_identity() if integrated else None
        if integrated:
            runs = [run for run in runs if visible_run(run, identity)]
        return {'runs':runs, 'assets':{k:store.list_assets(k) for k in sorted(KINDS|{'design-system','design-template','plugin-workflow'})},
                'credentials':store.list_credentials() if not integrated or 'ADMIN' in identity['roles'] else [],
                'identity':identity, 'publicPrefix': '', 'publicOrigin': getattr(app.state, 'public_origin', ''),
                'platform':{'build':'integration-mvp-0.1.0','productionReady':False},
                'verification':{'contract':'待验证','realModel':'待配置并实测','specifiedPackages':'以实际导入结果为准','externalPlatform':'未执行','bankAcceptance':'未执行'}}

    @app.get('/api/admin/assets/{kind}', dependencies=[Depends(admin)])
    def assets(kind: str):
        if kind not in KINDS:
            raise MVPError('ASSET_KIND_INVALID','请选择支持的资产类型')
        return store.list_assets(kind)

    @app.post('/api/admin/connections/check', dependencies=[Depends(admin)])
    async def connection_check(request: Request):
        return await check_connection(store, await request.json())

    @app.post('/api/admin/assets/{kind}', dependencies=[Depends(admin)])
    async def save_asset(kind: str, request: Request):
        if kind not in KINDS:
            raise MVPError('ASSET_KIND_INVALID','请选择支持的资产类型')
        body = await request.json()
        if kind in {'skill','ontology'} and body.get('path'):
            if integrated and 'ADMIN' not in current_identity()['roles']:
                raise MVPError('FORBIDDEN', '服务器文件导入需要平台管理员权限。', 403)
            return import_package(store,kind,body['id'],body['path'],body.get('config'))
        config = body['config']
        if any(k.lower() in {'secret','apikey','api_key','token','authorization','password'} for k in config):
            raise MVPError('SECRET_IN_CONFIG','请先保存凭据，再用凭据引用配置资产')
        validation = preflight_asset(store, engine, kind, body['id'], config)
        return {**store.put_asset(kind,body['id'],config), 'validation':validation}

    @app.post('/api/admin/assets/{kind}/preflight', dependencies=[Depends(admin)])
    async def asset_preflight(kind: str, request: Request):
        if kind not in KINDS:
            raise MVPError('ASSET_KIND_INVALID','请选择支持的资产类型')
        body = await request.json()
        return preflight_asset(store, engine, kind, body.get('id', 'proposed'), body['config'],
                               activating=bool(body.get('activating')))

    @app.post('/api/admin/assets/{kind}/{asset_id}/{version}/status', dependencies=[Depends(admin)])
    async def asset_status(kind: str, asset_id: str, version: str, request: Request):
        status = (await request.json())['status']
        if str(status).upper() == 'AVAILABLE':
            preflight_asset(store, engine, kind, asset_id, store.get_asset(kind,asset_id,version)['config'], activating=True)
        return store.set_asset_status(kind,asset_id,version,status)

    @app.get('/api/admin/credentials', dependencies=[Depends(admin)])
    def credentials():
        return store.list_credentials()

    @app.post('/api/admin/credentials', dependencies=[Depends(admin)])
    async def credential_save(request: Request):
        body = await request.json()
        result = store.put_credential(body['id'],body['metadata'],body['secret'])
        body['secret'] = ''
        return result

    @app.post('/api/admin/credentials/{credential_id}/{version}/status', dependencies=[Depends(admin)])
    async def credential_status(credential_id: str, version: str, request: Request):
        return store.set_credential_status({'id':credential_id,'version':version},(await request.json())['status'])

    @app.get('/api/admin/callers', dependencies=[Depends(admin)])
    def callers():
        return store.list_assets('caller')

    @app.post('/api/admin/callers', dependencies=[Depends(admin)])
    async def caller_save(request: Request):
        body = await request.json()
        config = body['config']
        caps = config.get('capabilities', [])
        agents = config.get('agents', [])
        if not isinstance(caps, list) or any(not isinstance(value, str) for value in caps) or not set(caps) <= {'agent:chat', 'assets:read','workflows:execute', *REPORT_CAPABILITIES}:
            raise MVPError('CAPABILITY_INVALID','请选择聊天或报告下载权限')
        if not isinstance(agents, list) or any(not isinstance(value, str) or not value.strip() for value in agents) or ('agent:chat' in caps and not agents):
            raise MVPError('CALLER_AGENTS_REQUIRED','问答权限须指定可使用的智能体；仅下载报告可留空')
        ref = config.get('credentialRef')
        if not isinstance(ref, dict) or not ref.get('id') or not ref.get('version'):
            raise MVPError('CALLER_CREDENTIAL_REQUIRED','请选择固定版本的平台访问凭据')
        credential = store.get_credential(ref)
        if credential.get('purpose') != 'platform':
            raise MVPError('CALLER_CREDENTIAL_PURPOSE','接入方须使用平台访问凭据')
        if 'assets:read' in caps or 'workflows:execute' in caps:
            from .reusable_assets import KINDS as REUSABLE_KINDS
            grants=config.get('assetGrants',{})
            if not isinstance(grants,dict) or set(grants)-REUSABLE_KINDS:raise MVPError('ASSET_GRANTS_INVALID','须按资产类型明确授权标识')
            for kind,ids in grants.items():
                if not isinstance(ids,list) or len(ids)>100 or any(not isinstance(i,str) for i in ids):raise MVPError('ASSET_GRANTS_INVALID','资产授权须为有限标识数组')
                for ident in ids:store.get_asset(kind,ident)
        return store.put_asset('caller',body['id'],{**config,'agents':agents,'status':'AVAILABLE'})

    @app.get('/api/admin/runs', dependencies=[Depends(admin)])
    def runs(q: str = '', status: str = '', businessNo: str = '', requestId: str = '', taskId: str = '',
             stage: str = '', errorCode: str = '', assetId: str = '', assetVersion: str = '',
             onlyErrors: bool = False, onlyRetries: bool = False, onlyIncomplete: bool = False):
        results = search_runs(store, q=q, status=status, business_no=businessNo, request_id=requestId,
                           task_id=taskId, stage=stage, error_code=errorCode, asset_id=assetId,
                           asset_version=assetVersion, only_errors=onlyErrors, only_retries=onlyRetries,
                           only_incomplete=onlyIncomplete)
        return [run for run in results if visible_run(run, current_identity())] if integrated else results

    @app.post('/api/admin/runs', dependencies=[Depends(admin)])
    async def new_run(request: Request):
        body = await request.json()
        binding = engine.resolve_binding(body['agent'],body.get('version'))
        run = store.create_run(body,binding,current_owner() if integrated else 'administrator')
        schedule(run['runId'])
        return run

    @app.post('/api/admin/debug', dependencies=[Depends(admin)])
    async def debug(request: Request):
        body = await request.json()
        return await managed_call(engine.debug(body['kind'],body['id'],body.get('version'),body.get('inputs',{}),current_owner() if integrated else 'administrator'))

    @app.get('/api/admin/runs/{run_id}', dependencies=[Depends(admin)])
    def run_detail(run_id: str):
        return store.safe({**store.get_run(run_id),'events':store.events(run_id),'artifacts':store.artifact_records(run_id),
                           'recordUsage':store.run_resource_usage(run_id)})

    @app.get('/api/admin/runs/{run_id}/events', dependencies=[Depends(admin)])
    def run_events(run_id: str, after: int = 0, stage: str = '', errorCode: str = '',
                   onlyErrors: bool = False, onlyRetries: bool = False, onlyIncomplete: bool = False):
        return [event for event in store.events(run_id,after) if event_matches(event,stage=stage,
                error_code=errorCode, only_errors=onlyErrors, only_retries=onlyRetries, only_incomplete=onlyIncomplete)]

    @app.get('/api/admin/runs/{run_id}/diagnosis', dependencies=[Depends(admin)])
    def run_diagnosis(run_id: str):
        return diagnose(store, run_id)

    @app.post('/api/admin/runs/{run_id}/diagnosis', dependencies=[Depends(admin)])
    async def diagnosis_confirm(run_id: str, request: Request):
        return confirm_diagnosis(store, run_id, await request.json())

    @app.post('/api/admin/runs/{run_id}/cancel', dependencies=[Depends(admin)])
    async def admin_cancel(run_id: str):
        return await cancel_run(run_id)

    @app.post('/api/admin/callers/{caller_id}/disable', dependencies=[Depends(admin)])
    def caller_disable(caller_id: str):
        current = store.get_asset('caller', caller_id)
        return store.set_asset_status('caller', caller_id, current['version'], 'DISABLED')

    @app.post('/api/admin/runs/{run_id}/replay', dependencies=[Depends(admin)])
    async def replay(run_id: str, request: Request):
        if store.get_run(run_id).get('request', {}).get('debugKind') == 'connection':
            raise MVPError('CONNECTION_CHECK_REPLAY_UNSUPPORTED', '请使用业务连接的“再次检查地址”重新检测。', 409)
        body = await request.json()
        return await managed_call(engine.replay(run_id,current_owner() if integrated else 'administrator',body.get('mode','isolated'),body.get('changes')))

    @app.get('/api/admin/compare', dependencies=[Depends(admin)])
    def compare(left: str, right: str):
        return compare_runs(store,left,right)

    @app.get('/api/admin/runs/{run_id}/export', dependencies=[Depends(admin)])
    def export(run_id: str):
        prepared = prepare_export(store, run_id)
        return FileResponse(prepared, media_type='application/zip', filename=f'evidence-{run_id}.zip',
                            background=BackgroundTask(remove_prepared, prepared))

    def download(artifact, run, public_name=None):
        span = store.start_span(run['runId'],'download',{'artifactId':artifact['artifactId']},caller_type='business')
        try:
            prepared, checked = prepare_download(store, artifact['artifactId'])
            try:
                store.finish_span(run['runId'],span,'SUCCEEDED',{'artifactId':checked['artifactId'],'sha256':checked['sha256'],
                    'bytes':checked['bytes'],'delivery':'SERVER_RESPONSE_PREPARED','originalReacquisition':True})
                actual_name = store.safe(public_name or checked.get('name') or 'report')
                ascii_name = re.sub(r'[^A-Za-z0-9_.-]', '_', actual_name)
                disposition = f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(actual_name, safe="")}'
                return FileResponse(prepared, media_type=checked.get('mediaType','application/octet-stream'),
                    filename=actual_name, headers={'X-Content-SHA256':checked['sha256'],'Content-Disposition':disposition},
                    background=BackgroundTask(remove_prepared,prepared))
            except BaseException:
                remove_prepared(prepared)
                raise
        except Exception as error:
            store.finish_span(run['runId'],span,'FAILED',error={'code':getattr(error,'code','DOWNLOAD_FAILED'),'message':str(error)})
            if getattr(error,'status',None) == 404 or isinstance(error, FileNotFoundError):
                raise MVPError('NOT_FOUND','找不到此报告文件。',404) from None
            raise

    @app.get('/api/admin/artifacts/{artifact_id}', dependencies=[Depends(admin)])
    def admin_download(artifact_id: str):
        item = store.artifact_record(artifact_id)
        return download(item,store.get_run(item['runId']))

    install_open_routes(app, gateway, caller, admin, download)
    from .channel_routes import install_channel_routes
    install_channel_routes(app, store, gateway, download)
    install_protocol_routes(app, gateway, caller, cancel_run)
    install_retention_routes(app, store, admin)
    if integrated:
        from .model_policy import install_model_routes
        install_model_routes(app, store, admin)

    @app.get('/api/reports/download')
    def report_download_run(runId: str, file: str, identity=Depends(caller)):
        gateway.require_report(identity)
        run = owned(runId,identity)
        matches = [a for a in store.artifact_records(runId) if file in {
            a['artifactId'], a.get('logicalPath'), Path(a.get('logicalPath','')).name,
            store.public_report_file(a['artifactId'])}]
        if len(matches) != 1:
            raise MVPError('ARTIFACT_NOT_UNIQUE','请使用本次运行清单中的唯一文件标识',404)
        return download(matches[0],run,store.public_report_file(matches[0]['artifactId']))

    from .design_routes import install as install_design_routes
    install_design_routes(app,store,engine,admin,caller,schedule,cancel_run,submission_lock)
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(OpenAuditMiddleware, store=store)
    if integrated:
        app.add_middleware(CoreAuthorization, store=store)
    return app


def application():
    raise RuntimeError('The standalone entry is retired; use the authenticated platform Worker/Studio entry')
