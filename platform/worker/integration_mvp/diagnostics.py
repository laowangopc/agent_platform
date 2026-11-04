"""Evidence-linked search and human diagnostic annotations; never rewrite execution evidence."""
from __future__ import annotations

import hashlib
import json

from .store import MVPError

PROBLEMS = {'FAILED', 'REJECTED', 'TIMED_OUT', 'INCOMPLETE', 'UNKNOWN'}
UNFINISHED = {'STARTED', 'RUNNING', 'CREATED', 'INCOMPLETE', 'UNKNOWN'}


def _error(event):
    data = event.get('data') or {}
    if not isinstance(data, dict):
        return {}
    output = data.get('output') if isinstance(data.get('output'), dict) else {}
    value = data.get('error') or output.get('error')
    if not value and data.get('code'):
        value = {'code': data['code'], 'message': data.get('message', '')}
    return value if isinstance(value, dict) else {'message': value} if isinstance(value, str) else {}


def event_matches(event, *, stage='', error_code='', only_errors=False, only_retries=False,
                  only_incomplete=False, span_ids=None):
    if span_ids is not None and event.get('spanId') not in span_ids:
        return False
    if stage and event.get('stage') != stage:
        return False
    error = _error(event)
    if error_code and error.get('code') != error_code:
        return False
    if only_errors and not (error or event.get('status') in PROBLEMS or event.get('eventType') in PROBLEMS):
        return False
    if only_retries and not (int(event.get('attemptNo') or 1) > 1 or 'RETR' in str(event.get('eventType', ''))):
        return False
    if only_incomplete and not (event.get('status') in UNFINISHED or event.get('eventType') in UNFINISHED):
        return False
    return True


def search_runs(store, *, q='', status='', business_no='', request_id='', task_id='', stage='',
                error_code='', asset_id='', asset_version='', only_errors=False,
                only_retries=False, only_incomplete=False):
    answer = []
    for run in store.list_runs():
        request = run.get('request', {})
        correlation = run.get('externalCorrelation', {}) or {}
        if status and run.get('status') != status:
            continue
        if task_id and run.get('taskId') != task_id:
            continue
        if business_no and business_no not in {run.get('businessNo'), request.get('businessNo'), correlation.get('businessNo')}:
            continue
        if request_id and request_id not in {run.get('clientRequestId'), request.get('clientRequestId'), correlation.get('clientRequestId')}:
            continue
        binding = run.get('binding', {})
        bound = []
        for key in ('agent', 'model'):
            if isinstance(binding.get(key), dict):
                bound.append(binding[key])
        for key in ('skills', 'tools', 'ontologies', 'connections'):
            values = binding.get(key, {})
            bound.extend(values.values() if isinstance(values, dict) else values if isinstance(values, list) else [])
        if asset_id or asset_version:
            if not any((not asset_id or a.get('id') == asset_id) and
                       (not asset_version or str(a.get('version')) == asset_version) for a in bound):
                continue
        events = store.events(run['runId']) if any((stage, error_code, only_errors, only_retries, only_incomplete, q)) else []
        if any((stage, error_code, only_errors, only_retries, only_incomplete)) and not any(
                event_matches(e, stage=stage, error_code=error_code, only_errors=only_errors,
                              only_retries=only_retries, only_incomplete=only_incomplete) for e in events):
            continue
        if q and q.casefold() not in json.dumps({'run': run, 'events': events}, ensure_ascii=False, default=str).casefold():
            continue
        answer.append(run)
    return answer


def _candidates(stage, code):
    code = str(code or '').upper()
    if any(part in code for part in ('CREDENTIAL', 'AUTH', '401', '403')):
        return ['连接与凭据', '业务服务权限']
    if any(part in code for part in ('RESOURCE', 'BUDGET', 'LIMIT', 'QUOTA')):
        return ['资源配置', '执行规模']
    if any(part in code for part in ('BUSINESS_REFERENCE', 'REVISION', 'OWNERSHIP')):
        return ['本次业务输入', '业务服务数据']
    if stage in {'ontology', 'ontology-rule', 'ontology-function'} or 'ONTOLOGY' in code:
        return ['本体定义', '实现映射', '事实来源']
    if stage in {'script', 'skill', 'skill-script'} or 'SKILL' in code or 'SCRIPT' in code:
        return ['Skill脚本', '实际输入', '运行环境']
    if stage == 'model' or 'MODEL' in code:
        return ['模型配置', '模型服务', '网络']
    if 'ARTIFACT' in code or stage in {'download', 'artifact'}:
        return ['文件生成', '存储', '下载映射']
    if stage == 'http' or 'HTTP' in code:
        return ['连接配置', '业务服务', '网络']
    if stage == 'tool' or 'TOOL' in code or 'BINDING' in code:
        return ['工具与绑定', '模型调用参数']
    return ['平台调度', '执行环境']


def diagnose(store, run_id):
    run = store.get_run(run_id)
    events = store.events(run_id)
    evidence, candidates, annotations = [], {}, []
    for event in events:
        if event.get('stage') == 'diagnosis' and event.get('eventType') == 'HUMAN_CONFIRMED':
            annotations.append(event['data'])
            continue
        error = _error(event)
        if not (error or event.get('status') in PROBLEMS or event.get('eventType') in PROBLEMS):
            continue
        item = {'seq': event['seq'], 'eventId': event['eventId'], 'spanId': event.get('spanId'),
                'parentSpanId': event.get('parentSpanId'), 'stage': event.get('stage'),
                'status': event.get('status') or event.get('eventType'), 'error': error,
                'sourceType': event.get('sourceType'), 'timestamp': event.get('timestamp')}
        evidence.append(item)
        for domain in _candidates(event.get('stage'), error.get('code')):
            candidates.setdefault(domain, []).append(event['seq'])
    digest = hashlib.sha256(json.dumps(evidence, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return store.safe({'runId': run_id, 'analysisType': 'evidence-index', 'automaticRootCauseConfirmed': False,
        'evidenceDigest': digest, 'evidenceNodes': evidence,
        'confirmedFacts': [{'statement': '记录保存了该节点的异常或未完成状态。', 'evidenceSeq': e['seq'],
                            'stage': e['stage'], 'errorCode': e['error'].get('code')} for e in evidence],
        'candidateDomains': [{'domain': domain, 'evidenceSeqs': seqs, 'confirmed': False} for domain, seqs in candidates.items()],
        'unconfirmedConditions': ['异常记录本身不能确认唯一责任方。', '上游输入、实际绑定与服务返回仍需结合核对。'] if evidence else [],
        'nextMinimumValidation': '先打开最早的直接异常节点，核对其上游输入与实际绑定，再只改变一个条件进行对照。' if evidence else
                                 '当前未发现已记录的异常；请结合完成条件、业务结论和报告检查结果。',
        'humanConfirmations': annotations, 'latestHumanConfirmation': annotations[-1] if annotations else None,
        'technicalStatus': run['status']})


def confirm_diagnosis(store, run_id, body):
    allowed = {'domain', 'conclusion', 'evidenceSeqs', 'unconfirmedConditions', 'nextAction'}
    if not isinstance(body, dict) or set(body) - allowed:
        raise MVPError('DIAGNOSIS_INVALID', '请填写判断、依据节点和下一步', 400)
    if any(not isinstance(body.get(key), str) or not body[key].strip() or len(body[key]) > limit
           for key, limit in (('domain', 80), ('conclusion', 4000), ('nextAction', 2000))):
        raise MVPError('DIAGNOSIS_INVALID', '请填写候选范围、判断依据和下一步', 400)
    seqs = body.get('evidenceSeqs')
    if not isinstance(seqs, list) or not seqs or len(seqs) > 100 or any(type(seq) is not int for seq in seqs):
        raise MVPError('DIAGNOSIS_EVIDENCE_REQUIRED', '请选择本次运行中已有的依据节点', 400)
    analysis = diagnose(store, run_id)
    valid = {event['seq'] for event in analysis['evidenceNodes']}
    if not set(seqs) <= valid:
        raise MVPError('DIAGNOSIS_EVIDENCE_INVALID', '所选依据不属于本次异常，请重新选择', 400)
    conditions = body.get('unconfirmedConditions', [])
    if not isinstance(conditions, list) or len(conditions) > 20 or any(not isinstance(value, str) or len(value) > 1000 for value in conditions):
        raise MVPError('DIAGNOSIS_INVALID', '待确认条件格式不正确', 400)
    annotation = {**body, 'evidenceSeqs': sorted(set(seqs)), 'unconfirmedConditions': conditions,
                  'evidenceDigest': analysis['evidenceDigest'], 'confirmedBy': 'administrator',
                  'sourceType': 'human-confirmation', 'originalEvidenceModified': False}
    event = store.event(run_id, 'diagnosis', 'HUMAN_CONFIRMED', annotation, caller_type='human_debug')
    return {'annotation': event['data'], 'eventId': event['eventId'], 'seq': event['seq']}
