"""Product-studio agents for Core `/api/v1` channels.

Core authenticates the channel's own OIDC principal and forwards the call through the service-token bridge
(`X-UAP-Workbench-Mode: channel`). The bridge places `{'channel': ..., 'tenant': ...}` in
``trusted_workbench_identity``; these routes exist only for that identity. The caller registered here under
the same id as the Core channel still decides which agents and capabilities apply, so the frozen product
output contract, validation, artifact sealing and ownership are exactly those of `/api/open/v1`.
"""
from __future__ import annotations

from fastapi import Depends, Request

from .gateway import PENDING
from .product_output import PROTOCOL
from .store import MVPError

PREFIX = '/api/channel/v1'
MAX_TURN_ID = 128


def _missing():
    return MVPError('NOT_FOUND', '找不到此接口。', 404)


def product_agent(store, agent_id):
    """The agent asset when it is an AVAILABLE product-studio agent, else None."""
    try:
        asset = store.get_asset('agent', agent_id)
    except MVPError as exc:
        if exc.code == 'ASSET_NOT_FOUND':
            return None
        raise
    contract = asset.get('config', {}).get('outputContract')
    if asset.get('status') != 'AVAILABLE' or not isinstance(contract, dict) or contract.get('protocol') != PROTOCOL:
        return None
    return asset


def install_channel_routes(app, store, gateway, download):
    def channel_caller(request: Request):
        identity = request.scope.get('state', {}).get('trusted_workbench_identity')
        if not isinstance(identity, dict) or not isinstance(identity.get('channel'), str) or not identity['channel']:
            raise _missing()
        seen = set()
        for asset in store.list_assets('caller'):
            # Same rule as the token caller: only the current configuration of an id counts.
            if asset['id'] in seen:
                continue
            seen.add(asset['id'])
            if asset['id'] != identity['channel']:
                continue
            if asset.get('status') != 'AVAILABLE':
                break
            return {**asset['config'], 'id': asset['id']}
        raise MVPError('CHANNEL_CALLER_UNAVAILABLE', '此渠道没有可用的产研调用方登记，或已停用。', 403)

    def guard(identity, agent_id):
        gateway.guard_agent(identity, agent_id)
        if product_agent(store, agent_id) is None:
            raise MVPError('FORBIDDEN', '该智能体不是产研智能体。', 403)

    def conversation(identity, cid):
        if not isinstance(cid, str) or not cid or len(cid) > 128:
            raise MVPError('NOT_FOUND', '找不到此会话。', 404)
        row = store.channel_conversation(cid, identity['id'])
        if row is None:
            raise MVPError('NOT_FOUND', '找不到此会话。', 404)
        return row

    def runs_of(identity, cid):
        return [run for run in store.list_runs() if run.get('owner') == identity['id']
                and run.get('request', {}).get('conversationId') == cid]

    def state(identity, row):
        runs = runs_of(identity, row['conversationId'])
        # Revisions start at 1 like every /api/v1 session source; each created run adds one.
        return {'conversationId': row['conversationId'], 'agent': row['agent'], 'revision': len(runs) + 1,
                'busy': any(run.get('status') in PENDING for run in runs)}

    def protocol_ref(cid, client_turn_id):
        if not isinstance(client_turn_id, str) or not client_turn_id.strip() or len(client_turn_id) > MAX_TURN_ID:
            raise MVPError('BAD_REQUEST', 'clientTurnId 须为不超过 128 字符的非空文本。', 400)
        return 'channel-turn:' + cid + ':' + client_turn_id

    def owned(identity, run_id):
        run = gateway.own_run(run_id, identity)
        if product_agent(store, run.get('request', {}).get('agent', '')) is None:
            raise MVPError('NOT_FOUND', '找不到此运行。', 404)
        return run

    @app.get(PREFIX + '/agents')
    def agents(identity=Depends(channel_caller)):
        gateway.require_chat(identity)
        out = []
        for agent_id in identity.get('agents', []):
            asset = product_agent(store, agent_id) if isinstance(agent_id, str) else None
            if asset is None:
                continue
            config = asset['config']
            out.append({'id': agent_id, 'name': config.get('displayName') or agent_id,
                        'mode': config['outputContract'].get('mode'), 'version': asset.get('version'),
                        'reports': bool(set(identity.get('capabilities', [])) & {'agent:chat/report', 'report:download'})})
        return {'agents': out}

    @app.post(PREFIX + '/conversations')
    async def create_conversation(request: Request, identity=Depends(channel_caller)):
        body = await request.json()
        if not isinstance(body, dict) or set(body) != {'agent'} or not isinstance(body['agent'], str):
            raise MVPError('BAD_REQUEST', '请求只支持 agent。', 400)
        guard(identity, body['agent'])
        row = store.get_or_create_conversation(identity['id'], body['agent'])
        return state(identity, row)

    @app.get(PREFIX + '/conversations/{cid}')
    def read_conversation(cid: str, identity=Depends(channel_caller)):
        gateway.require_chat(identity)
        return state(identity, conversation(identity, cid))

    @app.post(PREFIX + '/conversations/{cid}/turns')
    async def submit_turn(cid: str, request: Request, identity=Depends(channel_caller)):
        body = await request.json()
        if not isinstance(body, dict) or set(body) != {'question', 'clientTurnId', 'expectedRevision'}:
            raise MVPError('BAD_REQUEST', '请求只支持 question、clientTurnId 和 expectedRevision。', 400)
        question, expected = body['question'], body['expectedRevision']
        if not isinstance(question, str) or not question.strip():
            raise MVPError('BAD_REQUEST', 'question 须为非空文本。', 400)
        if isinstance(expected, bool) or not isinstance(expected, int) or expected < 1:
            raise MVPError('BAD_REQUEST', 'expectedRevision 须为正整数。', 400)
        row = conversation(identity, cid)
        guard(identity, row['agent'])
        ref = protocol_ref(cid, body['clientTurnId'])
        replay = next((run for run in store.list_runs() if run.get('owner') == identity['id']
                       and run.get('request', {}).get('protocolRef') == ref), None)
        if replay is None and state(identity, row)['revision'] != expected:
            raise MVPError('REVISION_CONFLICT', '会话已有更新，请刷新后再提交。', 409)
        run = await gateway.submit({'agent': row['agent'], 'question': question, 'conversationId': cid}, identity, ref)
        if not isinstance(run, dict):
            return run  # CONVERSATION_BUSY response of the gateway, unchanged.
        return gateway.payload(gateway.own_run(run['runId'], identity))

    @app.get(PREFIX + '/conversations/{cid}/turns/{client_turn_id}')
    def resolve_turn(cid: str, client_turn_id: str, identity=Depends(channel_caller)):
        gateway.require_chat(identity)
        conversation(identity, cid)
        ref = protocol_ref(cid, client_turn_id)
        run = next((run for run in store.list_runs() if run.get('owner') == identity['id']
                    and run.get('request', {}).get('protocolRef') == ref), None)
        return {'runId': run['runId'] if run else ''}

    @app.get(PREFIX + '/runs/{run_id}')
    def read_run(run_id: str, identity=Depends(channel_caller)):
        return gateway.payload(owned(identity, run_id))

    @app.get(PREFIX + '/runs/{run_id}/events')
    def run_events(run_id: str, after: int = 0, identity=Depends(channel_caller)):
        owned(identity, run_id)
        if after < 0:
            raise MVPError('BAD_REQUEST', '执行事件位置无效。', 400)
        events, cursor = [], after
        for event in store.events(run_id, after):
            cursor = max(cursor, event['seq'])
            data = event.get('data', {}) if isinstance(event.get('data'), dict) else {}
            name = data.get('input', {}).get('name') if isinstance(data.get('input'), dict) else None
            events.append({'seq': event['seq'], 'stage': event.get('stage'), 'type': event.get('eventType'),
                           'status': event.get('status'), 'name': name if isinstance(name, str) else None,
                           'createdAt': event.get('createdAt')})
        return {'events': events, 'nextCursor': cursor}

    @app.get(PREFIX + '/files/{file}')
    def file_download(file: str, identity=Depends(channel_caller)):
        gateway.require_report(identity)
        try:
            artifact = store.find_public_report(file, identity['id'])
        except MVPError as exc:
            if exc.status == 404:
                raise MVPError('NOT_FOUND', '找不到此报告文件。', 404) from None
            raise
        run = owned(identity, artifact['runId'])
        return download(artifact, run, store.public_report_file(artifact['artifactId']))
