"""Idempotent explicit asset installation; incompatible originals remain drafts."""
from __future__ import annotations
import json
import os
from pathlib import Path


def install_mvp_assets(store, settings):
    from integration_mvp.assets import import_package
    from integration_mvp.store import MVPError
    root = Path(__file__).resolve().parents[1]
    config = settings['mvpAssets']

    def find(kind, aid):
        try: return store.get_asset(kind, aid)
        except MVPError as exc:
            if exc.code != 'ASSET_NOT_FOUND': raise
            return None

    def save(kind, aid, body, status='AVAILABLE'):
        found = find(kind, aid)
        if found: return found
        item = store.put_asset(kind, aid, body)
        return store.set_asset_status(kind, aid, item['version'], status)

    internal = ['http://127.0.0.1:' + str(settings['fixturePort']), *config['businessOrigins']]
    network = save('network', 'server-network-r3', {'displayName': '服务器内网与受管出网',
        'internalOrigins': internal, 'externalOrigins': ['https://api.deepseek.com'],
        'proxyUrl': '', 'routePolicy': 'proxy-required-external',
        'differences': ['代理地址由用户后续提供；外部调用当前明确拒绝，不回退直连。']})
    ref = {'id': network['id'], 'version': network['version']}
    os.environ['UAP_DEFAULT_NETWORK_PROFILE'] = json.dumps(ref)
    os.environ['UAP_NETWORK_REQUIRE_POLICY'] = 'true'

    original = Path(config['originalRoot'])
    try: original_ontology = store.get_asset('ontology', 'bank_acceptance', '1')
    except MVPError: original_ontology = None
    if not original_ontology:
        original_ontology = import_package(store, 'ontology', 'bank_acceptance', original / 'bank_acceptance-v1.1.0',
                                           {'displayName': '原始本体 v1.1.0：85条，保留差异', 'status': 'DRAFT'})
    if not find('skill', 'bank-review-original'):
        import_package(store, 'skill', 'bank-review-original', original / 'bank-acceptance-review-v1-1', {
            'displayName': '原始 Skill v1.5.3：绑定差异待处理', 'entry': 'scripts/generate_report.py', 'trusted': False,
            'ontologyMode': 'pinned', 'status': 'DRAFT', 'ontologyBinding': {'id': original_ontology['id'],
                'version': original_ontology['version'], 'executionMode': 'script'}})
    derived = root / 'platform/banking/integration-candidates'
    ontology = next((asset for asset in store.list_assets('ontology') if asset['id'] == 'bank_acceptance' and
                     asset['config'].get('package', {}).get('internalVersion') == '1.1.1-candidate'), None)
    if not ontology:
        ontology = import_package(store, 'ontology', 'bank_acceptance', derived / 'bank_acceptance-1.1.1-candidate',
                                  {'displayName': '兼容候选本体 v1.1.1（保留原85/新增3条差异）', 'status': 'AVAILABLE'})
    data_token = Path(config['businessDataTokenFile']).read_text(encoding='utf-8').strip()
    if not any(c['id'] == 'acceptance-data-key' for c in store.list_credentials()):
        store.put_credential('acceptance-data-key', {'purpose': 'business', 'allowedTarget': config['businessOrigins'][0],
            'issuer': 'bank-acceptance TEST_ONLY instance', 'scope': {'read': True, 'verified': False},
            'businessSystemId': 'bank-acceptance-mvp', 'environment': 'TEST_ONLY', 'expiryKnown': False}, data_token)
    connection = save('connection', 'acceptance-business', {'displayName': '银承独立业务实例（TEST_ONLY）',
        'baseUrl': config['businessOrigins'][0] + '/api/business/v1',
        'businessSystemId': 'bank-acceptance-mvp', 'environment': 'TEST_ONLY', 'networkProfileRef': ref,
        'credentialRef': {'id': 'acceptance-data-key', 'version': '1'}})
    skill = find('skill', 'bank-review-candidate')
    if not skill:
        skill = import_package(store, 'skill', 'bank-review-candidate', derived / 'bank-acceptance-review-1.5.4-candidate', {
            'displayName': '银承审核候选 v1.5.4（全量支持清单，缺事实不判通过）',
            'entry': 'scripts/generate_report.py', 'name': 'bank_acceptance_review', 'trusted': True, 'status': 'AVAILABLE',
            'description': '读取当前客户、申请与固定业务修订，实际执行银承脚本、本体并生成报告。仍属候选和合成验证，不代表银行批准。',
            'adapter': 'bank-acceptance-family-v1', 'ontologyMode': 'pinned',
            'feedbackMode': 'evidence-summary-v1',
            'ontologyBinding': {'id': ontology['id'], 'version': ontology['version'], 'executionMode': 'rules'},
            'connection': {'id': connection['id'], 'version': connection['version']},
            'ontologyResponseAdapter': 'bank-acceptance-customer-v1', 'ontologyRevisionHeader': 'X-Application-Revision',
            'requiresBusinessFactMapping': True, 'ontologySelection': {'invoiceAggregation': 'sum-contract'},
            'timeout': 60})
    save('tool', 'acceptance-input', {'name': 'inspect_application', 'displayName': '银承固定版本只读取数',
        'connection': {'id': connection['id'], 'version': connection['version']},
        'path': '/applications/{applicationId}/input', 'method': 'GET', 'readOnly': True, 'businessInput': False,
        'inputSchema': {'type': 'object', 'properties': {'customerId': {'type': 'string'}, 'applicationId': {'type': 'string'},
            'revision': {'type': 'integer'}}, 'required': ['customerId', 'applicationId', 'revision'], 'additionalProperties': False},
        'identityMapping': {'customerId': 'reportScope.customerId', 'applicationId': 'reportScope.applicationIds.0'},
        'description': '独立检查固定修订业务输入；完整报告仍必须调用 bank_acceptance_review。'})
    for aid, model_id, classification in [('bank-acceptance-agent', 'generic-model', 'REAL_PROVIDER_TEST_DATA_PENDING_PROXY'),
                                        ('bank-acceptance-self-test', 'fixture-model', 'SYNTHETIC_MODEL_REAL_SKILL_TEST_ONLY')]:
        save('agent', aid, {'displayName': '银承候选联调' + ('（模拟模型）' if 'self-test' in aid else '（真实DeepSeek待代理）'),
            'model': {'id': model_id, 'version': '1'}, 'skills': [{'id': skill['id'], 'version': skill['version']}],
            'tools': [{'id': 'acceptance-input', 'version': '1'}], 'classification': classification,
            'systemPrompt': '仅使用本次客户、申请与固定修订号调用 bank_acceptance_review。读取实际报告和检查结果，缺事实或未完成规则必须说明，不宣称完整通过或银行批准。',
            'completionPolicy': {'requiredSkills': [skill['id']], 'reports': {'minimum': 2, 'types': {'html': 1, 'json': 1}}},
            'limits': {'maxRounds': 4, 'maxToolCalls': 4, 'maxTotalTokens': 150000, 'totalSeconds': 120, 'callTimeout': 30}})
    # Original package IDs differ deliberately: use explicit same-semantic ID only for comparison diagnostics.
    original_skill = find('skill', 'bank-review-original')
    gaps = original_skill['config'].get('bindingValidation', {}).get('gaps', [])
    return {'networkRef': ref, 'originalCompatibilityGaps': gaps,
            'candidateSkill': {'id': skill['id'], 'version': skill['version']}, 'businessApproval': 'NOT_ASSERTED'}
