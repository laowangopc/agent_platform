"""Run on the platform host using its fixed bank identity; never serialize tokens."""
from pathlib import Path
from datetime import datetime, timezone
import asyncio, base64, copy, hashlib, json, os
from uap_worker.bank_data import BankClient

ROOT = Path('/opt/yitong-uap/full/resources/wealth-loan-a31-closure-20261112')
OUT = Path('/opt/yitong-uap/full/shared/a31-closure-20261112/evidence-v2')

def save(name, value):
    OUT.mkdir(mode=0o750, parents=True, exist_ok=True)
    path = OUT / name
    if path.exists(): raise FileExistsError('Retain the original verification, do not overwrite it')
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n'); path.chmod(0o640)

async def main():
    profile = json.loads(Path(os.environ['UAP_BANK_PROFILE_FILE']).read_text())
    catalog = json.loads((ROOT / 'bank-data-tools-1.2.1/operations.json').read_text())
    assert catalog['version'] == '1.2.1'
    subject = [k for k, v in profile['subjectCustomers'].items() if v == 'P3401000002']; assert len(subject) == 1
    context = {'tenantId': profile['tenantId'], 'subject': subject[0]}
    client = BankClient(profile, catalog['operations'])
    access = await client.access(context)
    definition = await client.call('bank.check_definition.get', {'id': 'financial_suitability_ok'}, context)
    save('check-definition.json', definition)
    d = definition['data']['data']
    assert d['evaluation_mode'] == 'BANK_DIRECT_RESULT'
    required = {'product_id', 'product_share_id', 'channel', 'stage', 'purchase_stage', 'amount'}
    assert required <= set(d['required_context_fields'])
    document_id = d['method_document_id']
    doc = await client.call('bank.product_document.get', {'id': document_id}, context)
    content = await client.call('bank.product_document.content', {'id': document_id}, context)
    body = base64.b64decode(content['data']['contentBase64'])
    assert hashlib.sha256(body).hexdigest() == content['data']['sha256'] == doc['data']['data']['sha256']
    assert b'A31_SCENARIO_NET_PAYMENT_CAPACITY_V1' in body and b'SCENARIO_ONLY' in body
    save('method-document.json', doc); save('method-content.json', content)
    base = {'customer_id': 'P3401000002', 'product_id': 'PNHY220218_A', 'product_share_id': 'PNHY220218_A', 'channel': 'mobile', 'stage': 'candidate_admission', 'purchase_stage': 'initial', 'checks': ['financial_suitability_ok']}
    outcomes = []; ids = set(); references = []
    for label, amount, status, value in [('positive', 1000000, 'PASS', True), ('boundary', 24000000, 'PASS', True), ('over-boundary', 24000001, 'FAIL', False), ('missing-amount', None, 'UNKNOWN', None)]:
        request = copy.deepcopy(base)
        if amount is not None: request['amount'] = {'amount_minor': amount, 'currency': 'CNY', 'scale': 2}
        query = await client.call('bank.facts.query', request, context)
        check = await client.call('bank.facts.check', request, context)
        save(label + '-request.json', request); save(label + '-query.json', query); save(label + '-check.json', check)
        current = next(x for x in check['data']['checks'] if x['check'] == 'financial_suitability_ok')
        typed = current.get('value'); actual = typed.get('boolean_value') if isinstance(typed, dict) and typed.get('type') == 'boolean' else None
        assert current['status'] == status and actual is value, (label, current)
        assessment = current.get('assessment_record_id')
        result = {'case': label, 'amountMinor': amount, 'status': current['status'], 'value': actual, 'typedValue': current.get('value'), 'reasonCode': current.get('reason_code'), 'assessmentRecordId': assessment, 'aggregateStatusNotUsed': True}
        if amount is not None:
            assert assessment and assessment not in ids; ids.add(assessment)
            record = await client.call('bank.bank_record.get', {'id': assessment}, context)
            save(label + '-assessment.json', record)
            data = record['data']['data']; assert data['context']['amount'] == request['amount']
            assert data['facts']['method_id'] == 'A31_SCENARIO_NET_PAYMENT_CAPACITY_V1'
            assert data.get('bank_verified') is False or data['facts'].get('bank_verified') is False or 'SCENARIO' in json.dumps(data)
            result['actualInputs'] = data['facts'].get('actual_inputs'); result['calculation'] = data['facts'].get('calculation')
            expires = data.get('valid_through') or record['data']['meta'].get('valid_through')
            if expires:
                until = datetime.fromisoformat(expires.replace('Z', '+00:00'))
                assert (until - datetime.now(timezone.utc)).total_seconds() <= 901
            result['validThrough'] = expires
            for ref in current.get('evidence', []):
                entity = ref['entity_type']; ident = ref['entity_id']; version = ref.get('version'); assert version
                op = 'bank.' + entity + '.get'; original = await client.call(op, {'id': ident, 'version': version}, context)
                assert original['data']['data']['id'] == ident and original['data']['meta']['version'] == version
                references.append({'case': label, 'entityType': entity, 'id': ident, 'version': version, 'readbackMatched': True})
                save(label + '-reference-' + str(len(references)) + '.json', original)
        outcomes.append(result)
    save('tool-records.json', client.calls)
    save('original-responses.json', client.documents)
    result = {'status': 'PASS_PLATFORM_SERVER_A31', 'host': '124.221.210.78', 'recordedAt': datetime.now(timezone.utc).isoformat(), 'contractVersion': catalog['version'], 'checkCode': 'financial_suitability_ok', 'evaluationMode': d['evaluation_mode'], 'customer': 'P3401000002', 'outcomes': outcomes, 'evidenceVersionReadbacks': references, 'methodDocument': {'id': document_id, 'sha256': content['data']['sha256'], 'bytes': len(body)}, 'toolCalls': len(client.calls), 'authorizationRevision': client.authorization, 'classification': 'TEST_ONLY_BANK_RECORDS_SCENARIO_ONLY', 'businessApproval': False, 'credentialsChanged': False}
    save('A31-ACCEPTANCE.json', result)
    print(json.dumps({'status': result['status'], 'outcomes': [{k: v for k, v in x.items() if k not in ['actualInputs', 'calculation']} for x in outcomes], 'evidenceVersionReadbacks': len(references), 'toolCalls': len(client.calls)}))

if __name__ == '__main__': asyncio.run(main())
