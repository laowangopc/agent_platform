"""Synthetic contract tests; no bank system, live credentials or model are used."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

from fastapi.testclient import TestClient
import pytest

from banking.mock.app import Store, create_app


@pytest.fixture
def api(tmp_path):
    app=create_app(tmp_path/'source.sqlite','fixture-token',.01)
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer fixture-token'
        yield client


def command():
    return {'customerId':'synthetic-enterprise-001','expectedSourceVersion':1,
            'changes':{'contact':{'phone':'TEST-NEW-PHONE'}},'changeRequestId':'fixture-change-001',
            'templateDigest':'a'*64,'approvalDigest':'b'*64}


def test_authentication_and_source_labelling(api):
    assert api.get('/v1/customers',headers={'Authorization':'Bearer wrong'}).status_code==401
    result=api.get('/v1/customers').json()
    assert result['sourceMode']=='mock' and result['source']['classification']=='MOCK_PUBLIC_REFERENCE_AND_SYNTHETIC_FIXTURE'
    assert result['source']['dataOrigin']=='mixed_fixture'
    assert set(result['source']['dataOrigins']) >= {'public_source','public_derived_synthetic','synthetic_fixture'}
    assert all(row['id'].startswith('synthetic-') for row in result['rows'])


def test_public_reference_rows_are_visible_but_not_bank_customer_facts(api):
    customers=api.get('/v1/customers').json()['rows']
    public=next(row for row in customers if row['id']=='synthetic-public-byd-001')
    assert public['dataOrigin']=='public_source'
    assert public['bankCustomerStatus']=='not_asserted'
    assert public['provenance']['sourceUrl'].startswith('https://')
    assert public['provenance']['licenseStatus']=='review_required'
    assert 'documentNumber' not in public

    facilities=api.get('/v1/facilities').json()['rows']
    derived=next(row for row in facilities if row['id']=='synthetic-public-facility-byd-001')
    assert derived['dataOrigin']=='public_derived_synthetic'
    assert derived['bankRelationshipStatus']=='not_established'
    assert derived['dataStatus']=='PUBLIC_DERIVED_SYNTHETIC_NOT_BANK_FACILITY'

    products=api.get('/v1/products').json()['rows']
    product=next(row for row in products if row['id']=='public-boc-wealth-distribution-001')
    assert product['dataOrigin']=='public_source'
    assert product['status']=='reference_only'
    assert 'riskLevel' not in product


def test_public_reference_catalog_is_queryable(api):
    result=api.get('/v1/source-catalog').json()
    assert result['dataOrigins']['public_source'] >= 4
    assert {row['referenceId'] for row in result['sources']} >= {
        'public-cn-byd-2024','public-cn-haier-2024','public-cn-catl-2024','public-cn-pboc-lpr-2025-10'
    }


def test_customer_filter_limits_related_snapshot_rows(api):
    transactions = api.get('/v1/transactions', params={'customerId': 'synthetic-enterprise-010'}).json()['rows']
    assert transactions and all(row['customerId'] == 'synthetic-enterprise-010' for row in transactions)
    relationships = api.get('/v1/relationships', params={'customerId': 'synthetic-enterprise-010'}).json()['rows']
    assert relationships and all('synthetic-enterprise-010' in {row['fromCustomerId'], row['toCustomerId']} for row in relationships)
    assert api.get('/v1/customers', params={'customerId': 'synthetic-enterprise-010'}).json()['rows'][0]['id'] == 'synthetic-enterprise-010'


def test_public_reference_customer_is_read_only(api):
    body=command(); body['customerId']='synthetic-public-byd-001'
    response=api.post('/v1/customer-updates',json=body,headers={'Idempotency-Key':'public-reference-write-001'})
    assert response.status_code==409
    assert response.json()['detail']['code']=='PUBLIC_REFERENCE_READ_ONLY'


def test_same_idempotency_returns_same_receipt_and_only_one_version(api):
    body=command();headers={'Idempotency-Key':'fixture-idempotency-001'}
    first=api.post('/v1/customer-updates',json=body,headers=headers).json()
    again=api.post('/v1/customer-updates',json=body,headers=headers).json()
    assert first['receiptId']==again['receiptId'] and again['replayedReceipt'] is True
    assert api.get('/v1/customers',params={'id':body['customerId']}).json()['rows'][0]['sourceVersion']==2


def test_idempotency_rejects_changed_parameters(api):
    body=command();headers={'Idempotency-Key':'fixture-idempotency-002'}
    assert api.post('/v1/customer-updates',json=body,headers=headers).status_code==200
    body['changes']['contact']['phone']='DIFFERENT'
    assert api.post('/v1/customer-updates',json=body,headers=headers).status_code==409


def test_compare_and_set_is_atomic_under_competing_updates(tmp_path):
    store=Store(tmp_path/'cas.sqlite')
    def update(i):
        try:return store.update(f'fixture-concurrent-{i}',command(),'normal')['status']
        except Exception as exc:return getattr(exc,'status_code',type(exc).__name__)
    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes=list(pool.map(update,range(2)))
    assert sorted(map(str,outcomes))==['409','APPLIED']
    assert store.rows('customers','synthetic-enterprise-001')[0]['sourceVersion']==2


@pytest.mark.parametrize('fault',['fail_before_commit','timeout_before_commit','version_conflict'])
def test_before_commit_failure_has_no_effect(api,fault):
    key='fixture-failure-'+fault
    response=api.post('/v1/customer-updates',json=command(),headers={'Idempotency-Key':key,'X-Mock-Scenario':fault})
    assert response.status_code>=400
    effect=api.get('/v1/effects',params={'idempotencyKey':key}).json()
    assert effect['status']=='NOT_FOUND' and effect['definitive'] is False
    assert api.get('/v1/customers',params={'id':'synthetic-enterprise-001'}).json()['rows'][0]['sourceVersion']==1


def test_missing_receipt_can_be_reconciled_without_replay(api):
    key='fixture-uncertain-receipt'
    result=api.post('/v1/customer-updates',json=command(),headers={'Idempotency-Key':key,'X-Mock-Scenario':'receipt_missing'}).json()
    assert result['status']=='EFFECT_UNKNOWN' and 'receiptId' not in result
    receipt=api.get('/v1/effects',params={'idempotencyKey':key}).json()
    assert receipt['status']=='APPLIED' and receipt['sourceVersion']==2
    assert api.get('/v1/customers',params={'id':'synthetic-enterprise-001'}).json()['rows'][0]['sourceVersion']==2


def test_changed_fields_and_source_version_are_bounded(api):
    body=command();body['changes']['opensRealAccount']=True
    assert api.post('/v1/customer-updates',json=body,headers={'Idempotency-Key':'fixture-invalid-change'}).status_code==422
    body=command();body['expectedSourceVersion']=True
    assert api.post('/v1/customer-updates',json=body,headers={'Idempotency-Key':'fixture-invalid-version'}).status_code==422


def test_persistence_survives_new_store(tmp_path):
    path=tmp_path/'persistent.sqlite';first=Store(path)
    receipt=first.update('fixture-persisted-key',command(),'normal')
    reopened=Store(path)
    assert reopened.effect('fixture-persisted-key')['receiptId']==receipt['receiptId']
    assert reopened.rows('customers','synthetic-enterprise-001')[0]['sourceVersion']==2
