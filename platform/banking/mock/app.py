"""Persistent contract-compatible bank fixture API with atomic source CAS.

Run from source root: python -m uvicorn banking.mock.app:app --host 127.0.0.1 --port 8094
BANKING_MOCK_DATA and BANKING_MOCK_TOKEN must be provisioned by the launcher.
Every business response is labelled mock; this server has no live-bank adapter.
"""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import hmac
import json
import os
from pathlib import Path
import sqlite3
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request

SCENARIO_VERSION = '1.0.0'
FIXTURE_REVISION = '1.4.0-100-customer-portfolio'
DATA_ORIGIN_PUBLIC = 'public_source'
DATA_ORIGIN_DERIVED = 'public_derived_synthetic'
DATA_ORIGIN_SYNTHETIC = 'synthetic_fixture'
DATA_CLASS_PUBLIC = 'public_reference'
DATA_CLASS_SYNTHETIC = 'synthetic_business'
READ_ONLY_ORIGINS = {DATA_ORIGIN_PUBLIC, DATA_ORIGIN_DERIVED}
MIXED_CLASSIFICATION = 'MOCK_PUBLIC_REFERENCE_AND_SYNTHETIC_FIXTURE'
CHANGE_FIELDS = {'contact', 'identity', 'legalRepresentative', 'actualController', 'beneficialOwners'}
FAULTS = {'normal', 'missing_data', 'invalid_schema', 'auth_denied', 'timeout_before_commit',
          'timeout_after_commit', 'fail_before_commit', 'receipt_missing', 'version_conflict'}


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value).encode('utf-8')).hexdigest()


def timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction() as db:
            db.execute('CREATE TABLE IF NOT EXISTS records (kind TEXT NOT NULL,id TEXT NOT NULL,revision INTEGER NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(kind,id))')
            db.execute('CREATE TABLE IF NOT EXISTS effects (idempotency_key TEXT PRIMARY KEY,request_digest TEXT NOT NULL,receipt TEXT NOT NULL,created_at TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT,event_type TEXT NOT NULL,payload TEXT NOT NULL,created_at TEXT NOT NULL)')
            # Merge newly added public-reference rows into an existing local fixture DB.
            # Existing records and their revisions remain unchanged so CAS/replay evidence
            # stays valid when the fixture is upgraded in place.
            for kind, rows in fixtures().items():
                for row in rows:
                    existing = db.execute('SELECT payload FROM records WHERE kind=? AND id=?',
                                          (kind, row['id'])).fetchone()
                    if existing is None:
                        db.execute('INSERT INTO records VALUES (?,?,1,?)', (kind, row['id'], canonical(row)))
                    else:
                        payload = json.loads(existing['payload'])
                        changed = False
                        # Upgrade metadata from the 1.1 public-reference fixture
                        # without rewriting business values or source revisions.
                        old_origin = payload.get('dataOrigin')
                        if old_origin == 'synthetic':
                            payload['dataOrigin'] = DATA_ORIGIN_SYNTHETIC
                            changed = True
                        elif old_origin == 'public_reference':
                            payload['dataOrigin'] = DATA_ORIGIN_PUBLIC if kind == 'customers' else DATA_ORIGIN_DERIVED
                            changed = True
                        elif old_origin is None and 'publicReference' in payload:
                            payload['dataOrigin'] = DATA_ORIGIN_PUBLIC if kind == 'customers' else DATA_ORIGIN_DERIVED
                            changed = True
                        if payload.get('recordClass') == 'synthetic_fixture':
                            payload['recordClass'] = DATA_CLASS_SYNTHETIC
                            changed = True
                        if 'dataClass' not in payload:
                            payload['dataClass'] = (DATA_CLASS_PUBLIC
                                                    if payload.get('dataOrigin') == DATA_ORIGIN_PUBLIC
                                                    else DATA_CLASS_SYNTHETIC)
                            changed = True
                        for key in ('dataOrigin', 'provenance', 'recordClass', 'dataClass'):
                            if key not in payload and key in row:
                                payload[key] = row[key]
                                changed = True
                        if changed:
                            db.execute('UPDATE records SET payload=? WHERE kind=? AND id=?',
                                       (canonical(payload), kind, row['id']))

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(str(self.path), timeout=15, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL')
        db.execute('PRAGMA busy_timeout=15000')
        db.execute('BEGIN IMMEDIATE')
        try:
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    def rows(self, kind: str, identifier: str | None = None, customer_id: str | None = None):
        with self.transaction() as db:
            records = db.execute('SELECT * FROM records WHERE kind=?' + (' AND id=?' if identifier else '') + ' ORDER BY id', (kind, identifier) if identifier else (kind,)).fetchall()
            result = [{**json.loads(row['payload']), 'sourceVersion': row['revision']} for row in records]
            if customer_id:
                result = [item for item in result if (
                    item.get('customerId') == customer_id
                    or kind == 'customers' and item.get('id') == customer_id
                    or kind == 'relationships' and customer_id in {item.get('fromCustomerId'), item.get('toCustomerId')}
                    or kind == 'collaterals' and item.get('ownerCustomerId') == customer_id
                )]
            return result

    def effect(self, key: str):
        with self.transaction() as db:
            row = db.execute('SELECT * FROM effects WHERE idempotency_key=?', (key,)).fetchone()
            if row:
                return {**json.loads(row['receipt']), 'effectQuery': True, 'definitive': True}
            return {'status': 'NOT_FOUND', 'idempotencyKey': key, 'definitive': False, 'effectQuery': True}

    def update(self, key: str, request: dict, fault: str):
        request_hash = digest(request)
        with self.transaction() as db:
            prior = db.execute('SELECT * FROM effects WHERE idempotency_key=?', (key,)).fetchone()
            if prior:
                if not hmac.compare_digest(prior['request_digest'], request_hash):
                    raise HTTPException(409, detail={'code': 'IDEMPOTENCY_CONFLICT'})
                return {**json.loads(prior['receipt']), 'replayedReceipt': True}
            identifier = request['customerId']
            row = db.execute("SELECT * FROM records WHERE kind='customers' AND id=?", (identifier,)).fetchone()
            if not row:
                raise HTTPException(404, detail={'code': 'SOURCE_OBJECT_NOT_FOUND'})
            current = json.loads(row['payload'])
            if current.get('dataOrigin') in READ_ONLY_ORIGINS:
                raise HTTPException(409, detail={'code': 'PUBLIC_REFERENCE_READ_ONLY',
                                                 'dataOrigin': current.get('dataOrigin')})
            if fault == 'version_conflict' or row['revision'] != request['expectedSourceVersion']:
                raise HTTPException(409, detail={'code': 'SOURCE_VERSION_CONFLICT', 'actualVersion': row['revision']})
            if fault == 'fail_before_commit':
                raise HTTPException(503, detail={'code': 'SYNTHETIC_FAILURE_BEFORE_COMMIT'})
            changed = {**json.loads(row['payload']), **request['changes']}
            revision = row['revision'] + 1
            updated = db.execute("UPDATE records SET revision=?,payload=? WHERE kind='customers' AND id=? AND revision=?", (revision, canonical(changed), identifier, row['revision']))
            if updated.rowcount != 1:
                raise HTTPException(409, detail={'code': 'SOURCE_VERSION_CONFLICT'})
            receipt = {'receiptId': 'mock-receipt-' + digest([key, request_hash])[:32], 'status': 'APPLIED',
                       'idempotencyKey': key, 'requestDigest': request_hash, 'customerId': identifier,
                       'previousSourceVersion': row['revision'], 'sourceVersion': revision,
                       'changeRequestId': request['changeRequestId'], 'templateDigest': request['templateDigest'],
                       'approvalDigest': request['approvalDigest'], 'changedFields': sorted(request['changes']),
                       'appliedAt': timestamp(), 'replayedReceipt': False, 'sourceMode': 'mock'}
            db.execute('INSERT INTO effects VALUES (?,?,?,?)', (key, request_hash, canonical(receipt), timestamp()))
            db.execute('INSERT INTO events(event_type,payload,created_at) VALUES (?,?,?)', ('customer-updated', canonical(receipt), timestamp()))
            return receipt


def fixtures() -> dict[str, list[dict]]:
    # Public-reference rows contain only organization-level information from public
    # disclosure pages. They are replayed through this Mock API and never represent
    # actual bank customers, accounts, facilities, or KYC evidence.
    def public_provenance(reference_id: str, provider: str, url: str, as_of: str,
                          verification_status: str = 'url_registered_not_value_verified'):
        return {'dataOrigin': DATA_ORIGIN_PUBLIC, 'dataClass': DATA_CLASS_PUBLIC, 'sourceMode': 'mock',
                'provider': provider, 'referenceId': reference_id,
                'sourceUrl': url, 'licenseStatus': 'review_required',
                'verificationStatus': verification_status,
                'acquiredAt': '2026-10-25T00:00:00Z', 'businessAsOf': as_of,
                'snapshotRevision': FIXTURE_REVISION,
                'sourceDigestKind': 'source_descriptor_not_raw_file',
                'sourceDigest': 'sha256:' + digest({'referenceId': reference_id, 'url': url, 'asOf': as_of})}

    def derived_provenance(source: dict, note: str):
        return {**source, 'dataOrigin': DATA_ORIGIN_DERIVED, 'dataClass': DATA_CLASS_SYNTHETIC,
                'transformVersion': 'public-derived-fixture-1.0.0',
                'derivedFrom': source['referenceId'], 'derivationNote': note,
                'sourceDigest': 'sha256:' + digest({'source': source['sourceDigest'], 'note': note})}

    synthetic_source = {
        'dataOrigin': DATA_ORIGIN_SYNTHETIC, 'dataClass': DATA_CLASS_SYNTHETIC,
        'sourceMode': 'mock', 'provider': 'banking-mock',
        'referenceId': 'synthetic-bank-business-fixture-1.3',
        'licenseStatus': 'internal_fixture', 'verificationStatus': 'synthetic',
        'acquiredAt': '2026-10-25T00:00:00Z', 'businessAsOf': '2026-10-24',
        'snapshotRevision': FIXTURE_REVISION,
        'sourceDigestKind': 'synthetic_fixture_digest',
    }

    def synthetic_provenance(note: str, as_of: str = '2026-10-24'):
        source = {**synthetic_source, 'businessAsOf': as_of,
                  'derivationNote': note}
        source['sourceDigest'] = 'sha256:' + digest(source)
        return source

    byd_source = public_provenance(
        'public-cn-byd-2024', 'BYD official investor disclosure',
        'https://www.bydglobal.com/cn/InvestorRelations.html', '2024-12-31')
    haier_source = public_provenance(
        'public-cn-haier-2024', 'Haier Smart Home official investor disclosure',
        'https://www.haier.com/cn/about-haier/investor/', '2024-12-31')
    catl_source = public_provenance(
        'public-cn-catl-2024', 'CATL official investor disclosure',
        'https://www.catl.com/investor/', '2024-12-31')
    pboc_source = public_provenance(
        'public-cn-pboc-lpr-2025-10', 'People\'s Bank of China public rate release',
        'http://www.pbc.gov.cn/zhengcehuobisi/125207/125213/125440/3876551/index.html', '2025-10-20')
    boc_account_source = public_provenance(
        'boc-corporate-account-service', '中国银行官网企业账户服务公开页面',
        'https://www.boc.cn/cbservice/cb1/202010/t20201010_18548699.html', 'not_stated',
        'local_snapshot_present_business_review_pending')
    boc_wealth_source = public_provenance(
        'boc-personal-wealth-distribution', '中国银行官网理财产品代销公开页面',
        'https://www.boc.cn/pbservice/pb3/202409/t20240912_25152706.html', 'not_stated',
        'local_snapshot_present_business_review_pending')

    data = {
        # Synthetic customers retain complete identity/KYC fields for write and
        # failure-path validation. No identifier is copied from a bank system.
        'customers': [
            {'id': 'synthetic-enterprise-001', 'name': '合成小微企业甲', 'customerType': 'enterprise', 'active': True,
             'identity': {'documentType': 'synthetic-registration', 'documentNumber': 'TEST-COMPANY-001', 'validUntil': '2030-12-31'},
             'contact': {'phone': 'TEST-PHONE-001', 'address': '合成地址甲'},
             'legalRepresentative': {'name': '合成代表甲', 'documentNumber': 'TEST-ID-A'},
             'actualController': {'name': '合成控制人甲', 'documentNumber': 'TEST-ID-B'},
             'beneficialOwners': [{'name': '合成受益人甲', 'ownershipPercent': 60, 'documentNumber': 'TEST-ID-C'}],
             'riskLevel': 'medium', 'documentComplete': True, 'asOf': '2026-10-24T00:00:00Z'},
            {'id': 'synthetic-person-001', 'name': '合成个人甲', 'customerType': 'individual', 'active': True,
             'identity': {'documentType': 'synthetic-id', 'documentNumber': 'TEST-INDIVIDUAL-001', 'validUntil': '2030-12-31'},
             'contact': {'phone': 'TEST-PHONE-002'}, 'riskTolerance': 3, 'professionalInvestor': False,
             'assessmentValidUntil': '2027-01-01','maximumTermMonths':24, 'asOf': '2026-10-24T00:00:00Z'}],
        'accounts': [{'id': 'synthetic-account-001', 'customerId': 'synthetic-enterprise-001', 'currency': 'CNY', 'balance': 250000, 'availableBalance': 200000, 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'}],
        'facilities': [{'id': 'synthetic-facility-001', 'customerId': 'synthetic-enterprise-001', 'currency': 'CNY', 'limit': 1000000, 'drawnAmount': 600000, 'guaranteeAmount': 100000, 'asOf': '2026-10-24T00:00:00Z'}],
        'products': [
            {'id': 'synthetic-product-001', 'name': '合成代销产品甲', 'riskLevel': 2, 'minimumAmount': 10000, 'currency': 'CNY', 'status': 'available', 'requiresProfessionalInvestor': False, 'termMonths':12,'disclosureVersion': 'synthetic-1.0.0', 'validUntil': '2027-01-01'},
            {'id': 'public-boc-corporate-account-service-001', 'name': '中国银行企业账户服务（公开参考）',
             'productType': 'public_service_reference', 'status': 'reference_only',
             'publicReference': boc_account_source},
            {'id': 'public-boc-wealth-distribution-001', 'name': '中国银行理财产品代销业务（公开参考）',
             'productType': 'public_service_reference', 'status': 'reference_only',
             'publicReference': boc_wealth_source}],
        'rates': [{'id': 'synthetic-rate-001', 'productId': 'synthetic-product-001', 'currency': 'CNY', 'annualRate': '0.031', 'rateType': 'illustrative-only', 'validFrom': '2026-10-01', 'validUntil': '2026-12-31'}],
        'documents': [{**{'id': 'mock-material-'+kind, 'customerId': 'synthetic-enterprise-001', 'kind':kind, 'digest': digest('mock-material-'+kind), 'validUntil': '2030-12-31', 'status': 'SYNTHETIC_VERIFICATION_FIXTURE'},
                       **({'period':'2025-12-31','assets':1200000,'liabilities':700000,'equity':500000} if kind=='financial-statement' else {}),
                       **({'relatedSubjectId':'synthetic-enterprise-001'} if kind=='guarantee-proof' else {})}
                      for kind in ['registration-proof','identity-proof','authority-proof','ownership-proof','financial-statement','guarantee-proof','guarantee-title-proof']],

        # Organization-level public snapshots are deliberately missing personal
        # identity, contact, and bank-internal approval fields. This exercises the
        # product's unknown/missing-evidence paths while preserving realistic shapes.
        'public_reference_customers': [
            {'id': 'synthetic-public-byd-001', 'name': '比亚迪股份有限公司（公开参考档案）',
             'customerType': 'enterprise', 'active': True, 'listed': True,
             'ticker': '002594.SZ', 'exchange': 'SZSE', 'industryCode': 'C36',
             'registeredRegion': '广东省深圳市', 'documentComplete': False,
             'bankCustomerStatus': 'not_asserted',
             'publicReference': byd_source, 'asOf': '2024-12-31'},
            {'id': 'synthetic-public-haier-001', 'name': '海尔智家股份有限公司（公开参考档案）',
             'customerType': 'enterprise', 'active': True, 'listed': True,
             'ticker': '600690.SH', 'exchange': 'SSE', 'industryCode': 'C38',
             'registeredRegion': '山东省青岛市', 'documentComplete': False,
             'bankCustomerStatus': 'not_asserted',
             'publicReference': haier_source, 'asOf': '2024-12-31'},
            {'id': 'synthetic-public-catl-001', 'name': '宁德时代新能源科技股份有限公司（公开参考档案）',
             'customerType': 'enterprise', 'active': True, 'listed': True,
             'ticker': '300750.SZ', 'exchange': 'SZSE', 'industryCode': 'C38',
             'registeredRegion': '福建省宁德市', 'documentComplete': False,
             'bankCustomerStatus': 'not_asserted',
             'publicReference': catl_source, 'asOf': '2024-12-31'}],
        'public_reference_accounts': [
            {'id': 'synthetic-public-account-byd-001', 'customerId': 'synthetic-public-byd-001',
             'currency': 'CNY', 'balance': 0, 'availableBalance': 0, 'status': 'reference_only',
             'accountKind': 'public_profile_placeholder', 'bankRelationshipStatus': 'not_established',
             'dataStatus': 'PUBLIC_DERIVED_SYNTHETIC_NOT_BANK_ACCOUNT', 'asOf': '2024-12-31',
             'publicReference': derived_provenance(byd_source, '账户形态仅用于页面和映射测试，公开披露未证明该账户或余额存在。')},
            {'id': 'synthetic-public-account-haier-001', 'customerId': 'synthetic-public-haier-001',
             'currency': 'CNY', 'balance': 0, 'availableBalance': 0, 'status': 'reference_only',
             'accountKind': 'public_profile_placeholder', 'bankRelationshipStatus': 'not_established',
             'dataStatus': 'PUBLIC_DERIVED_SYNTHETIC_NOT_BANK_ACCOUNT', 'asOf': '2024-12-31',
             'publicReference': derived_provenance(haier_source, '账户形态仅用于页面和映射测试，公开披露未证明该账户或余额存在。')},
            {'id': 'synthetic-public-account-catl-001', 'customerId': 'synthetic-public-catl-001',
             'currency': 'CNY', 'balance': 0, 'availableBalance': 0, 'status': 'reference_only',
             'accountKind': 'public_profile_placeholder', 'bankRelationshipStatus': 'not_established',
             'dataStatus': 'PUBLIC_DERIVED_SYNTHETIC_NOT_BANK_ACCOUNT', 'asOf': '2024-12-31',
             'publicReference': derived_provenance(catl_source, '账户形态仅用于页面和映射测试，公开披露未证明该账户或余额存在。')}],
        'public_reference_facilities': [
            {'id': 'synthetic-public-facility-byd-001', 'customerId': 'synthetic-public-byd-001',
             'currency': 'CNY', 'limit': 500000000, 'drawnAmount': 275000000, 'guaranteeAmount': 0,
             'status': 'reference_only', 'bankRelationshipStatus': 'not_established',
             'dataStatus': 'PUBLIC_DERIVED_SYNTHETIC_NOT_BANK_FACILITY', 'asOf': '2024-12-31',
             'publicReference': derived_provenance(byd_source, '额度、用信和担保金额为公开企业画像衍生的合成压力样本，不是该企业在中国银行的授信事实。')},
            {'id': 'synthetic-public-facility-haier-001', 'customerId': 'synthetic-public-haier-001',
             'currency': 'CNY', 'limit': 300000000, 'drawnAmount': 120000000, 'guaranteeAmount': 0,
             'status': 'reference_only', 'bankRelationshipStatus': 'not_established',
             'dataStatus': 'PUBLIC_DERIVED_SYNTHETIC_NOT_BANK_FACILITY', 'asOf': '2024-12-31',
             'publicReference': derived_provenance(haier_source, '额度、用信和担保金额为公开企业画像衍生的合成压力样本，不是该企业在中国银行的授信事实。')},
            {'id': 'synthetic-public-facility-catl-001', 'customerId': 'synthetic-public-catl-001',
             'currency': 'CNY', 'limit': 800000000, 'drawnAmount': 420000000, 'guaranteeAmount': 0,
             'status': 'reference_only', 'bankRelationshipStatus': 'not_established',
             'dataStatus': 'PUBLIC_DERIVED_SYNTHETIC_NOT_BANK_FACILITY', 'asOf': '2024-12-31',
             'publicReference': derived_provenance(catl_source, '额度、用信和担保金额为公开企业画像衍生的合成压力样本，不是该企业在中国银行的授信事实。')}],
        'public_reference_documents': [
            {'id': 'public-financial-byd-2024', 'customerId': 'synthetic-public-byd-001', 'kind': 'public-annual-report',
             'period': '2024-12-31', 'assets': 783000000000, 'liabilities': 530000000000, 'equity': 253000000000,
             'validUntil': None,
             'status': 'PUBLIC_DERIVED_SYNTHETIC_NOT_BANK_EVIDENCE', 'illustrative': True,
             'digest': digest(['public-financial-byd-2024', byd_source]),
             'publicReference': derived_provenance(byd_source, '金额为待核对的公开年报形态样本，当前只验证期间、勾稽、缺口和报告链路。')},
            {'id': 'public-financial-haier-2024', 'customerId': 'synthetic-public-haier-001', 'kind': 'public-annual-report',
             'period': '2024-12-31', 'assets': 260000000000, 'liabilities': 165000000000, 'equity': 95000000000,
             'validUntil': None,
             'status': 'PUBLIC_DERIVED_SYNTHETIC_NOT_BANK_EVIDENCE', 'illustrative': True,
             'digest': digest(['public-financial-haier-2024', haier_source]),
             'publicReference': derived_provenance(haier_source, '金额为待核对的公开年报形态样本，当前只验证期间、勾稽、缺口和报告链路。')},
            {'id': 'public-financial-catl-2024', 'customerId': 'synthetic-public-catl-001', 'kind': 'public-annual-report',
             'period': '2024-12-31', 'assets': 670000000000, 'liabilities': 395000000000, 'equity': 275000000000,
             'validUntil': None,
             'status': 'PUBLIC_DERIVED_SYNTHETIC_NOT_BANK_EVIDENCE', 'illustrative': True,
             'digest': digest(['public-financial-catl-2024', catl_source]),
             'publicReference': derived_provenance(catl_source, '金额为待核对的公开年报形态样本，当前只验证期间、勾稽、缺口和报告链路。')}],
        'public_reference_rates': [
            {'id': 'public-rate-lpr-1y-2025-10', 'productId': 'public-reference-lpr', 'currency': 'CNY',
             'annualRate': '0.0300', 'rateType': 'public-reference-indicative', 'validFrom': '2025-10-20',
             'validUntil': '2025-11-19', 'status': 'PUBLIC_SOURCE_PENDING_VALUE_VERIFICATION',
             'publicReference': pboc_source}]
    }

    # The business fixture uses bank-like entity and event shapes while keeping
    # every customer-level value synthetic.  Relationships are explicit so an
    # Agent can reason over legal representatives, controllers, owners and
    # guarantors instead of inferring them from names.
    def synthetic_row(row: dict, note: str = '合成银行业务链样例'):
        row.setdefault('dataOrigin', DATA_ORIGIN_SYNTHETIC)
        row.setdefault('dataClass', DATA_CLASS_SYNTHETIC)
        row.setdefault('provenance', synthetic_provenance(note, row.get('asOf', '2026-10-24')))
        return row

    data['customers'].extend([
        synthetic_row({
            'id': 'synthetic-enterprise-002', 'name': '合成华东精密制造有限公司',
            'customerType': 'enterprise', 'active': True, 'customerNo': 'TEST-CIF-000002',
            'customerSegment': 'SME', 'industryCode': 'C34', 'branchCode': 'TEST-BR-0201',
            'registeredCapital': 12000000, 'customerSince': '2021-03-18',
            'onboardingStatus': 'ACTIVE', 'kycStatus': 'CURRENT', 'taxResidency': 'CN',
            'identity': {'documentType': 'synthetic-registration', 'documentNumber': 'TEST-COMPANY-002', 'validUntil': '2030-12-31'},
            'contact': {'phone': 'TEST-PHONE-003', 'address': '合成华东地址乙'},
            'legalRepresentative': {'customerId': 'synthetic-person-002', 'name': '合成法人乙', 'documentNumber': 'TEST-ID-D'},
            'actualController': {'customerId': 'synthetic-person-003', 'name': '合成控制人丙', 'documentNumber': 'TEST-ID-E'},
            'beneficialOwners': [
                {'customerId': 'synthetic-person-003', 'name': '合成控制人丙', 'ownershipPercent': 72, 'documentNumber': 'TEST-ID-E'},
                {'customerId': 'synthetic-person-007', 'name': '合成受益人庚', 'ownershipPercent': 28, 'documentNumber': 'TEST-ID-I'}],
            'riskLevel': 'low', 'documentComplete': True, 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({
            'id': 'synthetic-enterprise-003', 'name': '合成跨境供应链有限公司',
            'customerType': 'enterprise', 'active': True, 'customerNo': 'TEST-CIF-000003',
            'customerSegment': 'TRADE_FINANCE', 'industryCode': 'F51', 'branchCode': 'TEST-BR-0301',
            'registeredCapital': 8000000, 'customerSince': '2023-07-06',
            'onboardingStatus': 'ACTIVE', 'kycStatus': 'REVIEW_REQUIRED', 'taxResidency': 'CN',
            'identity': {'documentType': 'synthetic-registration', 'documentNumber': 'TEST-COMPANY-003', 'validUntil': '2029-07-05'},
            'contact': {'phone': 'TEST-PHONE-004', 'address': '合成跨境地址丙'},
            'legalRepresentative': {'customerId': 'synthetic-person-004', 'name': '合成法人丁', 'documentNumber': 'TEST-ID-F'},
            'actualController': {'customerId': 'synthetic-person-005', 'name': '合成控制人戊', 'documentNumber': 'TEST-ID-G'},
            'beneficialOwners': [
                {'customerId': 'synthetic-person-005', 'name': '合成控制人戊', 'ownershipPercent': 55, 'documentNumber': 'TEST-ID-G'},
                {'customerId': 'synthetic-person-007', 'name': '合成受益人庚', 'ownershipPercent': 45, 'documentNumber': 'TEST-ID-I'}],
            'riskLevel': 'high', 'documentComplete': False, 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({
            'id': 'synthetic-enterprise-004', 'name': '合成新能源设备有限公司',
            'customerType': 'enterprise', 'active': True, 'customerNo': 'TEST-CIF-000004',
            'customerSegment': 'SME', 'industryCode': 'C35', 'branchCode': 'TEST-BR-0401',
            'registeredCapital': 5000000, 'customerSince': '2024-02-12',
            'onboardingStatus': 'PENDING_REVIEW', 'kycStatus': 'INCOMPLETE', 'taxResidency': 'CN',
            'identity': {'documentType': 'synthetic-registration', 'documentNumber': 'TEST-COMPANY-004', 'validUntil': '2028-02-11'},
            'contact': {'phone': 'TEST-PHONE-005', 'address': '合成新能源地址丁'},
            'legalRepresentative': {'customerId': 'synthetic-person-006', 'name': '合成经办人己', 'documentNumber': 'TEST-ID-H'},
            'actualController': {'customerId': 'synthetic-person-007', 'name': '合成受益人庚', 'documentNumber': 'TEST-ID-I'},
            'beneficialOwners': [{'customerId': 'synthetic-person-007', 'name': '合成受益人庚', 'ownershipPercent': 100, 'documentNumber': 'TEST-ID-I'}],
            'riskLevel': 'medium', 'documentComplete': False, 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({
            'id': 'synthetic-person-002', 'name': '合成法人乙', 'customerType': 'individual', 'active': True,
            'customerNo': 'TEST-PERSON-000002', 'customerSegment': 'RELATED_PERSON', 'branchCode': 'TEST-BR-0201',
            'identity': {'documentType': 'synthetic-id', 'documentNumber': 'TEST-ID-D', 'validUntil': '2031-04-30'},
            'contact': {'phone': 'TEST-PHONE-006'}, 'riskTolerance': 3, 'professionalInvestor': False,
            'assessmentValidUntil': '2027-04-30', 'maximumTermMonths': 36, 'role': 'legal_representative',
            'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({
            'id': 'synthetic-person-003', 'name': '合成控制人丙', 'customerType': 'individual', 'active': True,
            'customerNo': 'TEST-PERSON-000003', 'customerSegment': 'RELATED_PERSON', 'branchCode': 'TEST-BR-0201',
            'identity': {'documentType': 'synthetic-id', 'documentNumber': 'TEST-ID-E', 'validUntil': '2031-06-30'},
            'contact': {'phone': 'TEST-PHONE-007'}, 'riskTolerance': 4, 'professionalInvestor': False,
            'assessmentValidUntil': '2027-06-30', 'maximumTermMonths': 48, 'role': 'actual_controller',
            'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({
            'id': 'synthetic-person-004', 'name': '合成法人丁', 'customerType': 'individual', 'active': True,
            'customerNo': 'TEST-PERSON-000004', 'customerSegment': 'RELATED_PERSON', 'branchCode': 'TEST-BR-0301',
            'identity': {'documentType': 'synthetic-id', 'documentNumber': 'TEST-ID-F', 'validUntil': '2028-12-31'},
            'contact': {'phone': 'TEST-PHONE-008'}, 'riskTolerance': 2, 'professionalInvestor': False,
            'assessmentValidUntil': '2026-12-31', 'maximumTermMonths': 24, 'role': 'legal_representative',
            'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({
            'id': 'synthetic-person-005', 'name': '合成控制人戊', 'customerType': 'individual', 'active': True,
            'customerNo': 'TEST-PERSON-000005', 'customerSegment': 'RELATED_PERSON', 'branchCode': 'TEST-BR-0301',
            'identity': {'documentType': 'synthetic-id', 'documentNumber': 'TEST-ID-G', 'validUntil': '2027-03-31'},
            'contact': {'phone': 'TEST-PHONE-009'}, 'riskTolerance': 1, 'professionalInvestor': False,
            'assessmentValidUntil': '2026-11-30', 'maximumTermMonths': 12, 'role': 'actual_controller',
            'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({
            'id': 'synthetic-person-006', 'name': '合成经办人己', 'customerType': 'individual', 'active': True,
            'customerNo': 'TEST-PERSON-000006', 'customerSegment': 'RELATED_PERSON', 'branchCode': 'TEST-BR-0401',
            'identity': {'documentType': 'synthetic-id', 'documentNumber': 'TEST-ID-H', 'validUntil': '2028-08-31'},
            'contact': {'phone': 'TEST-PHONE-010'}, 'riskTolerance': 3, 'professionalInvestor': False,
            'assessmentValidUntil': '2027-08-31', 'maximumTermMonths': 36, 'role': 'authorized_agent',
            'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({
            'id': 'synthetic-person-007', 'name': '合成受益人庚', 'customerType': 'individual', 'active': True,
            'customerNo': 'TEST-PERSON-000007', 'customerSegment': 'RELATED_PERSON', 'branchCode': 'TEST-BR-0301',
            'identity': {'documentType': 'synthetic-id', 'documentNumber': 'TEST-ID-I', 'validUntil': '2027-09-30'},
            'contact': {'phone': 'TEST-PHONE-011'}, 'riskTolerance': 4, 'professionalInvestor': False,
            'assessmentValidUntil': '2027-09-30', 'maximumTermMonths': 60, 'role': 'beneficial_owner',
            'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({
            'id': 'synthetic-person-008', 'name': '合成保证人辛', 'customerType': 'individual', 'active': True,
            'customerNo': 'TEST-PERSON-000008', 'customerSegment': 'GUARANTOR', 'branchCode': 'TEST-BR-0201',
            'identity': {'documentType': 'synthetic-id', 'documentNumber': 'TEST-ID-J', 'validUntil': '2030-05-31'},
            'contact': {'phone': 'TEST-PHONE-012'}, 'riskTolerance': 2, 'professionalInvestor': False,
            'assessmentValidUntil': '2027-05-31', 'maximumTermMonths': 24, 'role': 'guarantor',
            'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({
            'id': 'synthetic-person-009', 'name': '合成理财客户壬', 'customerType': 'individual', 'active': True,
            'customerNo': 'TEST-PERSON-000009', 'customerSegment': 'RETAIL', 'branchCode': 'TEST-BR-0101',
            'identity': {'documentType': 'synthetic-id', 'documentNumber': 'TEST-ID-K', 'validUntil': '2032-01-31'},
            'contact': {'phone': 'TEST-PHONE-013'}, 'riskTolerance': 1, 'professionalInvestor': False,
            'assessmentValidUntil': '2026-10-30', 'maximumTermMonths': 6, 'role': 'retail_investor',
            'asOf': '2026-10-24T00:00:00Z'})
    ])

    data['accounts'].extend([
        synthetic_row({'id': 'synthetic-account-002', 'customerId': 'synthetic-enterprise-001', 'accountNo': 'TEST-ACCT-000002', 'accountType': 'basic_settlement', 'currency': 'USD', 'balance': 85000, 'availableBalance': 70000, 'holdAmount': 15000, 'status': 'active', 'branchCode': 'TEST-BR-0101', 'openingDate': '2023-01-12', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-account-003', 'customerId': 'synthetic-enterprise-001', 'accountNo': 'TEST-ACCT-000003', 'accountType': 'loan_settlement', 'currency': 'CNY', 'balance': 0, 'availableBalance': 0, 'holdAmount': 0, 'status': 'active', 'branchCode': 'TEST-BR-0101', 'openingDate': '2024-02-20', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-account-004', 'customerId': 'synthetic-enterprise-002', 'accountNo': 'TEST-ACCT-000004', 'accountType': 'basic_settlement', 'currency': 'CNY', 'balance': 680000, 'availableBalance': 620000, 'holdAmount': 60000, 'status': 'active', 'branchCode': 'TEST-BR-0201', 'openingDate': '2021-04-02', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-account-005', 'customerId': 'synthetic-enterprise-002', 'accountNo': 'TEST-ACCT-000005', 'accountType': 'trade_settlement', 'currency': 'EUR', 'balance': 42000, 'availableBalance': 42000, 'holdAmount': 0, 'status': 'active', 'branchCode': 'TEST-BR-0201', 'openingDate': '2022-08-17', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-account-006', 'customerId': 'synthetic-enterprise-003', 'accountNo': 'TEST-ACCT-000006', 'accountType': 'basic_settlement', 'currency': 'CNY', 'balance': 210000, 'availableBalance': 180000, 'holdAmount': 30000, 'status': 'active', 'branchCode': 'TEST-BR-0301', 'openingDate': '2023-08-14', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-account-007', 'customerId': 'synthetic-enterprise-003', 'accountNo': 'TEST-ACCT-000007', 'accountType': 'trade_settlement', 'currency': 'USD', 'balance': 125000, 'availableBalance': 100000, 'holdAmount': 25000, 'status': 'active', 'branchCode': 'TEST-BR-0301', 'openingDate': '2023-09-21', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-account-008', 'customerId': 'synthetic-enterprise-004', 'accountNo': 'TEST-ACCT-000008', 'accountType': 'basic_settlement', 'currency': 'CNY', 'balance': 95000, 'availableBalance': 95000, 'holdAmount': 0, 'status': 'restricted_pending_kyc', 'branchCode': 'TEST-BR-0401', 'openingDate': '2024-03-01', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-account-009', 'customerId': 'synthetic-person-009', 'accountNo': 'TEST-ACCT-000009', 'accountType': 'personal_settlement', 'currency': 'CNY', 'balance': 186000, 'availableBalance': 186000, 'holdAmount': 0, 'status': 'active', 'branchCode': 'TEST-BR-0101', 'openingDate': '2020-06-05', 'asOf': '2026-10-24T00:00:00Z'})
    ])

    data['facilities'].extend([
        synthetic_row({'id': 'synthetic-facility-002', 'customerId': 'synthetic-enterprise-001', 'facilityNo': 'TEST-FAC-000002', 'facilityType': 'trade_finance', 'productCode': 'TEST-TRADE-01', 'currency': 'USD', 'limit': 300000, 'drawnAmount': 150000, 'guaranteeAmount': 50000, 'availableAmount': 150000, 'interestRate': 0.041, 'status': 'active', 'riskGrade': 'A', 'startDate': '2026-01-10', 'maturityDate': '2027-01-10', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-facility-003', 'customerId': 'synthetic-enterprise-002', 'facilityNo': 'TEST-FAC-000003', 'facilityType': 'equipment_loan', 'productCode': 'TEST-SME-02', 'currency': 'CNY', 'limit': 2400000, 'drawnAmount': 1100000, 'guaranteeAmount': 600000, 'availableAmount': 1300000, 'interestRate': 0.0385, 'status': 'active', 'riskGrade': 'A-', 'startDate': '2025-06-01', 'maturityDate': '2028-06-01', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-facility-004', 'customerId': 'synthetic-enterprise-002', 'facilityNo': 'TEST-FAC-000004', 'facilityType': 'export_finance', 'productCode': 'TEST-TRADE-02', 'currency': 'EUR', 'limit': 500000, 'drawnAmount': 210000, 'guaranteeAmount': 100000, 'availableAmount': 290000, 'interestRate': 0.035, 'status': 'active', 'riskGrade': 'BBB+', 'startDate': '2026-03-15', 'maturityDate': '2027-03-15', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-facility-005', 'customerId': 'synthetic-enterprise-003', 'facilityNo': 'TEST-FAC-000005', 'facilityType': 'working_capital', 'productCode': 'TEST-SME-03', 'currency': 'CNY', 'limit': 5000000, 'drawnAmount': 2700000, 'guaranteeAmount': 1500000, 'availableAmount': 2300000, 'interestRate': 0.047, 'status': 'active', 'riskGrade': 'BBB', 'startDate': '2025-09-01', 'maturityDate': '2027-09-01', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-facility-006', 'customerId': 'synthetic-enterprise-003', 'facilityNo': 'TEST-FAC-000006', 'facilityType': 'trade_finance', 'productCode': 'TEST-TRADE-03', 'currency': 'USD', 'limit': 800000, 'drawnAmount': 400000, 'guaranteeAmount': 200000, 'availableAmount': 400000, 'interestRate': 0.043, 'status': 'watchlist', 'riskGrade': 'BB+', 'startDate': '2026-02-01', 'maturityDate': '2027-02-01', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-facility-007', 'customerId': 'synthetic-enterprise-004', 'facilityNo': 'TEST-FAC-000007', 'facilityType': 'startup_credit', 'productCode': 'TEST-SME-04', 'currency': 'CNY', 'limit': 900000, 'drawnAmount': 0, 'guaranteeAmount': 0, 'availableAmount': 900000, 'interestRate': 0.052, 'status': 'pending_kyc', 'riskGrade': 'UNRATED', 'startDate': '2026-04-01', 'maturityDate': '2027-04-01', 'asOf': '2026-10-24T00:00:00Z'})
    ])

    transaction_rows = [
        ('synthetic-transaction-001', 'synthetic-account-001', '2026-10-01', 'CNY', 'credit', 350000, '客户回款', 'synthetic-enterprise-002'),
        ('synthetic-transaction-002', 'synthetic-account-001', '2026-10-03', 'CNY', 'debit', 120000, '采购付款', 'synthetic-enterprise-002'),
        ('synthetic-transaction-003', 'synthetic-account-001', '2026-10-08', 'CNY', 'debit', 80000, '工资代发', 'synthetic-payroll-batch-001'),
        ('synthetic-transaction-004', 'synthetic-account-002', '2026-10-04', 'USD', 'credit', 48000, '出口收汇', 'synthetic-counterparty-us-001'),
        ('synthetic-transaction-005', 'synthetic-account-002', '2026-10-07', 'USD', 'debit', 12000, '进口结算', 'synthetic-counterparty-us-002'),
        ('synthetic-transaction-006', 'synthetic-account-004', '2026-10-02', 'CNY', 'credit', 720000, '销售回款', 'synthetic-enterprise-001'),
        ('synthetic-transaction-007', 'synthetic-account-004', '2026-10-05', 'CNY', 'debit', 260000, '原材料采购', 'synthetic-supplier-001'),
        ('synthetic-transaction-008', 'synthetic-account-005', '2026-10-06', 'EUR', 'credit', 18000, '跨境订单回款', 'synthetic-counterparty-eu-001'),
        ('synthetic-transaction-009', 'synthetic-account-006', '2026-10-03', 'CNY', 'credit', 430000, '平台客户结算', 'synthetic-platform-001'),
        ('synthetic-transaction-010', 'synthetic-account-006', '2026-10-09', 'CNY', 'debit', 220000, '供应商付款', 'synthetic-supplier-002'),
        ('synthetic-transaction-011', 'synthetic-account-007', '2026-10-10', 'USD', 'credit', 65000, '出口收汇', 'synthetic-counterparty-us-003'),
        ('synthetic-transaction-012', 'synthetic-account-007', '2026-10-11', 'USD', 'debit', 25000, '物流结算', 'synthetic-logistics-001'),
        ('synthetic-transaction-013', 'synthetic-account-008', '2026-10-02', 'CNY', 'credit', 100000, '股东注资', 'synthetic-person-007'),
        ('synthetic-transaction-014', 'synthetic-account-009', '2026-10-01', 'CNY', 'credit', 30000, '工资收入', 'synthetic-employer-001'),
        ('synthetic-transaction-015', 'synthetic-account-009', '2026-10-09', 'CNY', 'debit', 6800, '理财申购待确认', 'synthetic-product-001'),
    ]
    data['transactions'] = [synthetic_row({
        'id': tx_id, 'accountId': account_id, 'customerId': next((a['customerId'] for a in data['accounts'] if a['id'] == account_id), None),
        'bookingDate': booking_date, 'valueDate': booking_date, 'currency': currency,
        'direction': direction, 'amount': amount, 'purpose': purpose, 'counterpartyId': counterparty,
        'status': 'posted', 'reference': 'TEST-TXN-' + tx_id.rsplit('-', 1)[-1],
        'asOf': '2026-10-24T00:00:00Z'
    }) for tx_id, account_id, booking_date, currency, direction, amount, purpose, counterparty in transaction_rows]

    data['relationships'] = [
        synthetic_row({'id': 'synthetic-relationship-001', 'fromCustomerId': 'synthetic-enterprise-001', 'toCustomerId': 'synthetic-person-001', 'relationshipType': 'legal_representative', 'ownershipPercent': None, 'effectiveFrom': '2022-06-15', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-relationship-002', 'fromCustomerId': 'synthetic-enterprise-001', 'toCustomerId': 'synthetic-person-001', 'relationshipType': 'actual_controller', 'ownershipPercent': 70, 'effectiveFrom': '2022-06-15', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-relationship-003', 'fromCustomerId': 'synthetic-enterprise-001', 'toCustomerId': 'synthetic-person-006', 'relationshipType': 'authorized_agent', 'ownershipPercent': None, 'effectiveFrom': '2026-01-01', 'effectiveUntil': '2026-12-31', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-relationship-004', 'fromCustomerId': 'synthetic-enterprise-001', 'toCustomerId': 'synthetic-enterprise-002', 'relationshipType': 'guarantee_provider', 'ownershipPercent': None, 'effectiveFrom': '2026-01-10', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-relationship-005', 'fromCustomerId': 'synthetic-enterprise-002', 'toCustomerId': 'synthetic-person-002', 'relationshipType': 'legal_representative', 'ownershipPercent': None, 'effectiveFrom': '2021-03-18', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-relationship-006', 'fromCustomerId': 'synthetic-enterprise-002', 'toCustomerId': 'synthetic-person-003', 'relationshipType': 'actual_controller', 'ownershipPercent': 72, 'effectiveFrom': '2021-03-18', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-relationship-007', 'fromCustomerId': 'synthetic-enterprise-003', 'toCustomerId': 'synthetic-person-004', 'relationshipType': 'legal_representative', 'ownershipPercent': None, 'effectiveFrom': '2023-07-06', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-relationship-008', 'fromCustomerId': 'synthetic-enterprise-003', 'toCustomerId': 'synthetic-person-005', 'relationshipType': 'actual_controller', 'ownershipPercent': 55, 'effectiveFrom': '2023-07-06', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-relationship-009', 'fromCustomerId': 'synthetic-enterprise-003', 'toCustomerId': 'synthetic-person-008', 'relationshipType': 'guarantor', 'ownershipPercent': None, 'effectiveFrom': '2026-02-01', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-relationship-010', 'fromCustomerId': 'synthetic-enterprise-004', 'toCustomerId': 'synthetic-person-006', 'relationshipType': 'legal_representative', 'ownershipPercent': None, 'effectiveFrom': '2024-02-12', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-relationship-011', 'fromCustomerId': 'synthetic-enterprise-004', 'toCustomerId': 'synthetic-person-007', 'relationshipType': 'beneficial_owner', 'ownershipPercent': 100, 'effectiveFrom': '2024-02-12', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'})
    ]

    data['collaterals'] = [
        synthetic_row({'id': 'synthetic-collateral-001', 'collateralType': 'commercial_property', 'ownerCustomerId': 'synthetic-enterprise-002', 'securedFacilityIds': ['synthetic-facility-003'], 'appraisedValue': 3600000, 'currency': 'CNY', 'haircut': 0.7, 'status': 'pledged', 'effectiveFrom': '2025-06-01', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-collateral-002', 'collateralType': 'machinery', 'ownerCustomerId': 'synthetic-enterprise-002', 'securedFacilityIds': ['synthetic-facility-003'], 'appraisedValue': 1200000, 'currency': 'CNY', 'haircut': 0.6, 'status': 'pledged', 'effectiveFrom': '2025-06-01', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-collateral-003', 'collateralType': 'receivables', 'ownerCustomerId': 'synthetic-enterprise-003', 'securedFacilityIds': ['synthetic-facility-005'], 'appraisedValue': 2600000, 'currency': 'CNY', 'haircut': 0.5, 'status': 'pledged', 'effectiveFrom': '2025-09-01', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-collateral-004', 'collateralType': 'guarantee_deposit', 'ownerCustomerId': 'synthetic-person-008', 'securedFacilityIds': ['synthetic-facility-006'], 'appraisedValue': 240000, 'currency': 'USD', 'haircut': 0.9, 'status': 'pledged', 'effectiveFrom': '2026-02-01', 'asOf': '2026-10-24T00:00:00Z'})
    ]

    financials = {
        'synthetic-enterprise-002': (88000000, 52000000, 36000000),
        'synthetic-enterprise-003': (46000000, 35000000, 11000000),
        'synthetic-enterprise-004': (21000000, 12000000, 9000000),
    }
    for customer_id, (assets, liabilities, equity) in financials.items():
        data['documents'].append(synthetic_row({
            'id': f'synthetic-material-{customer_id}-financial-statement', 'customerId': customer_id,
            'kind': 'financial-statement', 'period': '2025-12-31', 'assets': assets,
            'liabilities': liabilities, 'equity': equity, 'validUntil': '2027-06-30',
            'status': 'SYNTHETIC_VERIFICATION_FIXTURE', 'digest': digest([customer_id, 'financial-statement', assets, liabilities, equity]),
            'asOf': '2026-10-24T00:00:00Z'}, '资产负债表勾稽通过的合成材料'))

    for customer_id in ['synthetic-enterprise-002', 'synthetic-enterprise-003', 'synthetic-enterprise-004']:
        for kind in ['registration-proof', 'identity-proof', 'authority-proof', 'ownership-proof', 'tax-registration', 'bank-account-proof', 'beneficial-owner-declaration']:
            data['documents'].append(synthetic_row({
                'id': f'synthetic-material-{customer_id}-{kind}', 'customerId': customer_id,
                'kind': kind, 'digest': digest([customer_id, kind]), 'validUntil': '2027-06-30',
                'status': 'SYNTHETIC_VERIFICATION_FIXTURE', 'asOf': '2026-10-24T00:00:00Z'},
                f'{customer_id} 的 {kind} 合成材料'))
        data['documents'].append(synthetic_row({
            'id': f'synthetic-material-{customer_id}-guarantee-proof', 'customerId': customer_id,
            'kind': 'guarantee-proof', 'relatedSubjectId': 'synthetic-person-008',
            'digest': digest([customer_id, 'guarantee-proof']), 'validUntil': '2027-06-30',
            'status': 'SYNTHETIC_VERIFICATION_FIXTURE', 'asOf': '2026-10-24T00:00:00Z'}, '担保关系合成材料'))

    for customer_id in ['synthetic-enterprise-001', 'synthetic-enterprise-002', 'synthetic-enterprise-003', 'synthetic-enterprise-004']:
        data['documents'].append(synthetic_row({
            'id': f'synthetic-material-{customer_id}-risk-assessment', 'customerId': customer_id,
            'kind': 'risk-assessment', 'riskLevel': next(c['riskLevel'] for c in data['customers'] if c['id'] == customer_id),
            'validUntil': '2027-01-31', 'digest': digest([customer_id, 'risk-assessment']),
            'status': 'SYNTHETIC_VERIFICATION_FIXTURE', 'asOf': '2026-10-24T00:00:00Z'}, '客户风险分类合成材料'))

    for customer_id in ['synthetic-person-001', 'synthetic-person-002', 'synthetic-person-003', 'synthetic-person-004', 'synthetic-person-005', 'synthetic-person-006', 'synthetic-person-007', 'synthetic-person-008', 'synthetic-person-009']:
        for kind in ['identity-proof', 'address-proof', 'risk-assessment']:
            person = next(c for c in data['customers'] if c['id'] == customer_id)
            data['documents'].append(synthetic_row({
                'id': f'synthetic-material-{customer_id}-{kind}', 'customerId': customer_id,
                'kind': kind, 'digest': digest([customer_id, kind]),
                'validUntil': person.get('assessmentValidUntil', '2027-12-31') if kind == 'risk-assessment' else person['identity']['validUntil'],
                'status': 'SYNTHETIC_VERIFICATION_FIXTURE', 'asOf': '2026-10-24T00:00:00Z'}, f'{customer_id} 的 {kind} 合成材料'))

    data['kyc_reviews'] = [
        synthetic_row({'id': 'synthetic-kyc-review-001', 'customerId': 'synthetic-enterprise-001', 'reviewType': 'periodic', 'status': 'approved', 'reviewedAt': '2026-05-10', 'reviewerId': 'synthetic-reviewer-001', 'checks': ['identity', 'beneficial_owner', 'sanctions', 'adverse_media'], 'nextReviewAt': '2027-05-10', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-kyc-review-002', 'customerId': 'synthetic-enterprise-002', 'reviewType': 'periodic', 'status': 'approved', 'reviewedAt': '2026-04-18', 'reviewerId': 'synthetic-reviewer-002', 'checks': ['identity', 'beneficial_owner', 'sanctions', 'adverse_media'], 'nextReviewAt': '2027-04-18', 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-kyc-review-003', 'customerId': 'synthetic-enterprise-003', 'reviewType': 'enhanced_due_diligence', 'status': 'pending_materials', 'reviewedAt': '2026-10-20', 'reviewerId': 'synthetic-reviewer-003', 'checks': ['identity', 'beneficial_owner', 'sanctions', 'cross_border'], 'missingEvidence': ['beneficial-owner-declaration', 'latest-financial-statement'], 'nextReviewAt': None, 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-kyc-review-004', 'customerId': 'synthetic-enterprise-004', 'reviewType': 'onboarding', 'status': 'incomplete', 'reviewedAt': '2026-10-22', 'reviewerId': 'synthetic-reviewer-004', 'checks': ['identity', 'beneficial_owner'], 'missingEvidence': ['authority-proof', 'tax-registration'], 'nextReviewAt': None, 'asOf': '2026-10-24T00:00:00Z'}),
        synthetic_row({'id': 'synthetic-kyc-review-005', 'customerId': 'synthetic-person-009', 'reviewType': 'risk_reassessment', 'status': 'approved', 'reviewedAt': '2026-04-01', 'reviewerId': 'synthetic-reviewer-005', 'checks': ['identity', 'risk_profile', 'product_knowledge'], 'nextReviewAt': '2027-04-01', 'asOf': '2026-10-24T00:00:00Z'})
    ]

    data['business_events'] = [
        synthetic_row({'id': 'synthetic-event-001', 'eventType': 'customer_onboarded', 'customerId': 'synthetic-enterprise-001', 'eventAt': '2022-06-15T09:00:00Z', 'status': 'completed', 'actorId': 'synthetic-operator-001'}),
        synthetic_row({'id': 'synthetic-event-002', 'eventType': 'account_opened', 'customerId': 'synthetic-enterprise-001', 'accountId': 'synthetic-account-001', 'eventAt': '2022-06-20T09:00:00Z', 'status': 'completed', 'actorId': 'synthetic-operator-001'}),
        synthetic_row({'id': 'synthetic-event-003', 'eventType': 'facility_approved', 'customerId': 'synthetic-enterprise-002', 'facilityId': 'synthetic-facility-003', 'eventAt': '2025-06-01T09:00:00Z', 'status': 'completed', 'actorId': 'synthetic-approval-001'}),
        synthetic_row({'id': 'synthetic-event-004', 'eventType': 'drawdown', 'customerId': 'synthetic-enterprise-003', 'facilityId': 'synthetic-facility-005', 'eventAt': '2026-10-09T11:30:00Z', 'status': 'completed', 'amount': 450000, 'currency': 'CNY', 'actorId': 'synthetic-operator-002'}),
        synthetic_row({'id': 'synthetic-event-005', 'eventType': 'kyc_review_requested', 'customerId': 'synthetic-enterprise-003', 'eventAt': '2026-10-20T10:00:00Z', 'status': 'pending_materials', 'actorId': 'synthetic-agent-001'}),
        synthetic_row({'id': 'synthetic-event-006', 'eventType': 'customer_change_requested', 'customerId': 'synthetic-enterprise-001', 'eventAt': '2026-10-24T08:30:00Z', 'status': 'awaiting_approval', 'changeRequestId': 'synthetic-change-001', 'actorId': 'synthetic-agent-002'}),
        synthetic_row({'id': 'synthetic-event-007', 'eventType': 'wealth_suitability_assessed', 'customerId': 'synthetic-person-009', 'productId': 'synthetic-product-001', 'eventAt': '2026-10-24T09:00:00Z', 'status': 'review_required', 'actorId': 'synthetic-agent-003'})
    ]

    # Keep the fixture useful for list, search and relationship workflows by
    # scaling it to a small portfolio rather than repeating one customer. The
    # generated values are deterministic and intentionally use TEST identifiers.
    branches = ['0101', '0201', '0301', '0401', '0501', '0601', '0701', '0801']
    industries = [('C29', '装备制造'), ('C30', '汽车零部件'), ('C34', '通用设备'),
                  ('C35', '专用设备'), ('F51', '批发供应链'), ('G54', '物流服务'),
                  ('I65', '软件服务'), ('M74', '专业服务')]
    regions = ['北京市', '上海市', '江苏省苏州市', '浙江省宁波市', '广东省东莞市',
               '山东省济南市', '湖北省武汉市', '四川省成都市']
    risk_levels = ['low', 'medium', 'medium', 'high']
    generated_enterprises = []
    generated_people = []
    for offset in range(20):
        number = offset + 10
        enterprise_id = f'synthetic-enterprise-{number:03d}'
        branch = branches[offset % len(branches)]
        industry_code, industry_name = industries[offset % len(industries)]
        region = regions[offset % len(regions)]
        rep_id = f'synthetic-person-{10 + offset * 3:03d}'
        controller_id = f'synthetic-person-{11 + offset * 3:03d}'
        owner_id = f'synthetic-person-{12 + offset * 3:03d}'
        risk = risk_levels[offset % len(risk_levels)]
        complete = offset % 5 != 4
        enterprise = synthetic_row({
            'id': enterprise_id, 'name': f'合成第{number:02d}号{industry_name}企业',
            'customerType': 'enterprise', 'active': True, 'customerNo': f'TEST-CIF-{number:06d}',
            'customerSegment': 'TRADE_FINANCE' if offset % 4 == 4 else 'SME',
            'industryCode': industry_code, 'industryName': industry_name,
            'branchCode': f'TEST-BR-{branch}', 'registeredRegion': region,
            'registeredCapital': 3000000 + offset * 750000,
            'customerSince': f'{2020 + offset % 5:04d}-{(offset % 9) + 1:02d}-15',
            'onboardingStatus': 'ACTIVE' if complete else 'PENDING_REVIEW',
            'kycStatus': 'CURRENT' if complete else 'REVIEW_REQUIRED', 'taxResidency': 'CN',
            'identity': {'documentType': 'synthetic-registration', 'documentNumber': f'TEST-COMPANY-{number:03d}',
                         'validUntil': f'{2028 + offset % 3:04d}-12-31'},
            'contact': {'phone': f'TEST-PHONE-{100 + number:03d}', 'address': f'{region}合成业务地址{number:02d}'},
            'legalRepresentative': {'customerId': rep_id, 'name': f'合成第{number:02d}号法人', 'documentNumber': f'TEST-ID-{10 + offset * 3:03d}'},
            'actualController': {'customerId': controller_id, 'name': f'合成第{number:02d}号控制人', 'documentNumber': f'TEST-ID-{11 + offset * 3:03d}'},
            'beneficialOwners': [
                {'customerId': controller_id, 'name': f'合成第{number:02d}号控制人', 'ownershipPercent': 65, 'documentNumber': f'TEST-ID-{11 + offset * 3:03d}'},
                {'customerId': owner_id, 'name': f'合成第{number:02d}号受益人', 'ownershipPercent': 35, 'documentNumber': f'TEST-ID-{12 + offset * 3:03d}'}],
            'riskLevel': risk, 'documentComplete': complete, 'asOf': '2026-10-24T00:00:00Z'
        }, '规模化合成企业客户主数据')
        data['customers'].append(enterprise)
        generated_enterprises.append(enterprise_id)

        person_specs = [
            (rep_id, '法人', 'legal_representative', 3 + offset % 2),
            (controller_id, '控制人', 'actual_controller', 4 if offset % 3 else 5),
            (owner_id, '受益人', 'beneficial_owner', 2 + offset % 3),
        ]
        for person_id, role_name, role, tolerance in person_specs:
            person_number = int(person_id.rsplit('-', 1)[1])
            person = synthetic_row({
                'id': person_id, 'name': f'合成第{number:02d}号{role_name}',
                'customerType': 'individual', 'active': True,
                'customerNo': f'TEST-PERSON-{person_number:06d}', 'customerSegment': 'RELATED_PERSON',
                'branchCode': f'TEST-BR-{branch}', 'role': role,
                'identity': {'documentType': 'synthetic-id', 'documentNumber': f'TEST-ID-{person_number:03d}',
                             'validUntil': f'{2028 + offset % 3:04d}-{(offset % 9) + 1:02d}-28'},
                'contact': {'phone': f'TEST-PHONE-{200 + person_number:03d}'},
                'riskTolerance': tolerance, 'professionalInvestor': False,
                'assessmentValidUntil': f'{2027 + offset % 2:04d}-{(offset % 9) + 1:02d}-28',
                'maximumTermMonths': 12 + (offset % 5) * 6,
                'asOf': '2026-10-24T00:00:00Z'
            }, f'{enterprise_id} 的 {role_name} 合成档案')
            data['customers'].append(person)
            generated_people.append(person_id)

            data['documents'].extend([
                synthetic_row({'id': f'synthetic-material-{person_id}-identity-proof', 'customerId': person_id,
                               'kind': 'identity-proof', 'digest': digest([person_id, 'identity-proof']),
                               'validUntil': person['identity']['validUntil'], 'status': 'SYNTHETIC_VERIFICATION_FIXTURE',
                               'asOf': '2026-10-24T00:00:00Z'}, f'{person_id} 身份材料'),
                synthetic_row({'id': f'synthetic-material-{person_id}-risk-assessment', 'customerId': person_id,
                               'kind': 'risk-assessment', 'riskTolerance': tolerance,
                               'validUntil': person['assessmentValidUntil'], 'digest': digest([person_id, 'risk-assessment']),
                               'status': 'SYNTHETIC_VERIFICATION_FIXTURE', 'asOf': '2026-10-24T00:00:00Z'}, f'{person_id} 风险测评材料')
            ])
            data['relationships'].append(synthetic_row({
                'id': f'synthetic-relationship-{enterprise_id}-{role}', 'fromCustomerId': enterprise_id,
                'toCustomerId': person_id, 'relationshipType': role,
                'ownershipPercent': 65 if role == 'actual_controller' else 35 if role == 'beneficial_owner' else None,
                'effectiveFrom': '2024-01-01', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'
            }, f'{enterprise_id} 与 {person_id} 的客户关系'))

        data['relationships'].append(synthetic_row({
            'id': f'synthetic-relationship-{enterprise_id}-guarantor', 'fromCustomerId': enterprise_id,
            'toCustomerId': 'synthetic-person-008', 'relationshipType': 'guarantor',
            'ownershipPercent': None, 'effectiveFrom': '2026-01-01', 'status': 'active',
            'asOf': '2026-10-24T00:00:00Z'
        }, f'{enterprise_id} 的合成保证关系'))

        account_cny = f'synthetic-account-{100 + number:03d}'
        account_fx = f'synthetic-account-{130 + number:03d}'
        data['accounts'].extend([
            synthetic_row({'id': account_cny, 'customerId': enterprise_id, 'accountNo': f'TEST-ACCT-{100 + number:06d}',
                           'accountType': 'basic_settlement', 'currency': 'CNY',
                           'balance': 120000 + offset * 27000, 'availableBalance': 105000 + offset * 25000,
                           'holdAmount': 15000 + offset * 2000, 'status': 'active',
                           'branchCode': f'TEST-BR-{branch}', 'openingDate': f'{2021 + offset % 4:04d}-03-12',
                           'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 人民币结算账户'),
            synthetic_row({'id': account_fx, 'customerId': enterprise_id, 'accountNo': f'TEST-ACCT-{130 + number:06d}',
                           'accountType': 'trade_settlement', 'currency': 'USD' if offset % 2 == 0 else 'EUR',
                           'balance': 18000 + offset * 3500, 'availableBalance': 16000 + offset * 3200,
                           'holdAmount': 2000 + offset * 300, 'status': 'active' if complete else 'restricted_pending_kyc',
                           'branchCode': f'TEST-BR-{branch}', 'openingDate': f'{2022 + offset % 3:04d}-08-17',
                           'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 外币结算账户')
        ])
        for account_id, currency, base_amount, account_index in [
            (account_cny, 'CNY', 80000 + offset * 5000, 1),
            (account_fx, 'USD' if offset % 2 == 0 else 'EUR', 12000 + offset * 1500, 2)]:
            for tx_index, direction in enumerate(['credit', 'debit'], 1):
                data['transactions'].append(synthetic_row({
                    'id': f'synthetic-transaction-{1000 + offset * 10 + account_index * 2 + tx_index:04d}',
                    'accountId': account_id, 'customerId': enterprise_id,
                    'bookingDate': f'2026-10-{2 + tx_index + account_index:02d}',
                    'valueDate': f'2026-10-{2 + tx_index + account_index:02d}', 'currency': currency,
                    'direction': direction, 'amount': base_amount if direction == 'credit' else base_amount // 3,
                    'purpose': '销售回款' if direction == 'credit' else '供应商结算',
                    'counterpartyId': f'synthetic-counterparty-{number:03d}-{tx_index}',
                    'status': 'posted', 'reference': f'TEST-TXN-{1000 + offset * 10 + account_index * 2 + tx_index:04d}',
                    'asOf': '2026-10-24T00:00:00Z'
                }, f'{enterprise_id} 账户交易样例'))

        cny_limit = 700000 + offset * 60000
        fx_limit = 180000 + offset * 15000
        facility_cny = f'synthetic-facility-{100 + number:03d}'
        facility_fx = f'synthetic-facility-{130 + number:03d}'
        data['facilities'].extend([
            synthetic_row({'id': facility_cny, 'customerId': enterprise_id, 'facilityNo': f'TEST-FAC-{100 + number:06d}',
                           'facilityType': 'working_capital', 'productCode': 'TEST-SME-01', 'currency': 'CNY',
                           'limit': cny_limit, 'drawnAmount': int(cny_limit * (0.35 + offset % 3 * 0.08)),
                           'guaranteeAmount': int(cny_limit * 0.08), 'availableAmount': int(cny_limit * 0.57),
                           'interestRate': round(0.036 + offset * 0.0004, 5), 'status': 'active' if complete else 'pending_kyc',
                           'riskGrade': ['A', 'A-', 'BBB+', 'BBB'][offset % 4], 'startDate': '2026-01-15',
                           'maturityDate': f'{2027 + offset % 2:04d}-01-15', 'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 人民币授信样例'),
            synthetic_row({'id': facility_fx, 'customerId': enterprise_id, 'facilityNo': f'TEST-FAC-{130 + number:06d}',
                           'facilityType': 'trade_finance', 'productCode': 'TEST-TRADE-01',
                           'currency': 'USD' if offset % 2 == 0 else 'EUR', 'limit': fx_limit,
                           'drawnAmount': int(fx_limit * 0.4), 'guaranteeAmount': int(fx_limit * 0.1),
                           'availableAmount': int(fx_limit * 0.6), 'interestRate': round(0.032 + offset * 0.0003, 5),
                           'status': 'active' if complete else 'watchlist', 'riskGrade': ['A-', 'BBB+', 'BBB'][offset % 3],
                           'startDate': '2026-03-01', 'maturityDate': f'{2027 + offset % 2:04d}-03-01',
                           'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 外币贸易授信样例')
        ])
        data['collaterals'].extend([
            synthetic_row({'id': f'synthetic-collateral-{100 + number:03d}', 'collateralType': 'commercial_property',
                           'ownerCustomerId': enterprise_id, 'securedFacilityIds': [facility_cny],
                           'appraisedValue': int(cny_limit * 1.4), 'currency': 'CNY', 'haircut': 0.7,
                           'status': 'pledged' if complete else 'pending_registration', 'effectiveFrom': '2026-01-15',
                           'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 不动产担保物样例'),
            synthetic_row({'id': f'synthetic-collateral-{130 + number:03d}', 'collateralType': 'receivables',
                           'ownerCustomerId': enterprise_id, 'securedFacilityIds': [facility_fx],
                           'appraisedValue': int(fx_limit * 1.2), 'currency': 'USD' if offset % 2 == 0 else 'EUR',
                           'haircut': 0.5, 'status': 'pledged' if complete else 'pending_registration',
                           'effectiveFrom': '2026-03-01', 'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 应收账款担保物样例')
        ])

        financial_assets = 26000000 + offset * 2400000
        financial_liabilities = 15000000 + offset * 1500000
        data['documents'].extend([
            synthetic_row({'id': f'synthetic-material-{enterprise_id}-registration-proof', 'customerId': enterprise_id,
                           'kind': 'registration-proof', 'digest': digest([enterprise_id, 'registration-proof']),
                           'validUntil': '2029-12-31', 'status': 'SYNTHETIC_VERIFICATION_FIXTURE',
                           'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 登记材料'),
            synthetic_row({'id': f'synthetic-material-{enterprise_id}-identity-proof', 'customerId': enterprise_id,
                           'kind': 'identity-proof', 'digest': digest([enterprise_id, 'identity-proof']),
                           'validUntil': '2029-12-31', 'status': 'SYNTHETIC_VERIFICATION_FIXTURE',
                           'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 法人身份材料'),
            synthetic_row({'id': f'synthetic-material-{enterprise_id}-authority-proof', 'customerId': enterprise_id,
                           'kind': 'authority-proof', 'digest': digest([enterprise_id, 'authority-proof']),
                           'validUntil': '2027-12-31', 'status': 'SYNTHETIC_VERIFICATION_FIXTURE',
                           'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 授权材料'),
            synthetic_row({'id': f'synthetic-material-{enterprise_id}-ownership-proof', 'customerId': enterprise_id,
                           'kind': 'ownership-proof', 'digest': digest([enterprise_id, 'ownership-proof']),
                           'validUntil': '2027-12-31', 'status': 'SYNTHETIC_VERIFICATION_FIXTURE',
                           'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 控制关系材料'),
            synthetic_row({'id': f'synthetic-material-{enterprise_id}-financial-statement', 'customerId': enterprise_id,
                           'kind': 'financial-statement', 'period': '2025-12-31', 'assets': financial_assets,
                           'liabilities': financial_liabilities, 'equity': financial_assets - financial_liabilities,
                           'validUntil': '2027-06-30', 'status': 'SYNTHETIC_VERIFICATION_FIXTURE',
                           'digest': digest([enterprise_id, 'financial-statement', financial_assets, financial_liabilities]),
                           'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 财务报表样例'),
            synthetic_row({'id': f'synthetic-material-{enterprise_id}-guarantee-proof', 'customerId': enterprise_id,
                           'kind': 'guarantee-proof', 'relatedSubjectId': enterprise_id,
                           'digest': digest([enterprise_id, 'guarantee-proof']), 'validUntil': '2027-12-31',
                           'status': 'SYNTHETIC_VERIFICATION_FIXTURE', 'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 担保关系材料'),
            synthetic_row({'id': f'synthetic-material-{enterprise_id}-guarantee-title-proof', 'customerId': enterprise_id,
                           'kind': 'guarantee-title-proof', 'digest': digest([enterprise_id, 'guarantee-title-proof']),
                           'validUntil': '2027-12-31', 'status': 'SYNTHETIC_VERIFICATION_FIXTURE',
                           'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 担保权属材料'),
            synthetic_row({'id': f'synthetic-material-{enterprise_id}-risk-assessment', 'customerId': enterprise_id,
                           'kind': 'risk-assessment', 'riskLevel': risk, 'validUntil': '2027-06-30',
                           'digest': digest([enterprise_id, 'risk-assessment']),
                           'status': 'SYNTHETIC_VERIFICATION_FIXTURE', 'asOf': '2026-10-24T00:00:00Z'}, f'{enterprise_id} 风险分类材料')
        ])
        review_status = 'pending_materials' if offset % 7 == 6 else 'incomplete' if offset % 11 == 10 else 'approved'
        data['kyc_reviews'].append(synthetic_row({
            'id': f'synthetic-kyc-review-{100 + number:03d}', 'customerId': enterprise_id,
            'reviewType': 'enhanced_due_diligence' if risk == 'high' else 'periodic',
            'status': review_status, 'reviewedAt': f'2026-{(offset % 9) + 1:02d}-20',
            'reviewerId': f'synthetic-reviewer-{100 + number:03d}',
            'checks': ['identity', 'beneficial_owner', 'sanctions', 'adverse_media'],
            'missingEvidence': ['guarantee-title-proof'] if review_status != 'approved' else [],
            'nextReviewAt': None if review_status != 'approved' else f'2027-{(offset % 9) + 1:02d}-20',
            'asOf': '2026-10-24T00:00:00Z'
        }, f'{enterprise_id} KYC 审查记录'))
        event_base = 100 + number * 4
        data['business_events'].extend([
            synthetic_row({'id': f'synthetic-event-{event_base:04d}', 'eventType': 'customer_onboarded',
                           'customerId': enterprise_id, 'eventAt': f'2024-{(offset % 9) + 1:02d}-15T09:00:00Z',
                           'status': 'completed' if complete else 'pending_materials', 'actorId': f'synthetic-operator-{number:03d}'}),
            synthetic_row({'id': f'synthetic-event-{event_base + 1:04d}', 'eventType': 'account_opened',
                           'customerId': enterprise_id, 'accountId': account_cny, 'eventAt': '2026-01-16T09:00:00Z',
                           'status': 'completed' if complete else 'blocked', 'actorId': f'synthetic-operator-{number:03d}'}),
            synthetic_row({'id': f'synthetic-event-{event_base + 2:04d}', 'eventType': 'facility_approved',
                           'customerId': enterprise_id, 'facilityId': facility_cny, 'eventAt': '2026-01-15T10:00:00Z',
                           'status': 'completed' if complete else 'review_required', 'actorId': f'synthetic-approval-{number:03d}'}),
            synthetic_row({'id': f'synthetic-event-{event_base + 3:04d}', 'eventType': 'kyc_review_requested',
                           'customerId': enterprise_id, 'eventAt': '2026-10-20T10:00:00Z',
                           'status': review_status, 'actorId': f'synthetic-agent-{number:03d}'})
        ])

    for offset in range(4):
        number = 70 + offset
        person_id = f'synthetic-person-{number:03d}'
        person = synthetic_row({
            'id': person_id, 'name': f'合成零售客户{number:02d}', 'customerType': 'individual', 'active': True,
            'customerNo': f'TEST-PERSON-{number:06d}', 'customerSegment': 'RETAIL',
            'branchCode': f'TEST-BR-{branches[(offset + 2) % len(branches)]}', 'role': 'retail_investor',
            'identity': {'documentType': 'synthetic-id', 'documentNumber': f'TEST-ID-{number:03d}', 'validUntil': '2032-12-31'},
            'contact': {'phone': f'TEST-PHONE-{300 + number:03d}'}, 'riskTolerance': 1 + offset,
            'professionalInvestor': offset == 3, 'assessmentValidUntil': f'2026-{11 + offset:02d}-30',
            'maximumTermMonths': 6 + offset * 6, 'asOf': '2026-10-24T00:00:00Z'
        }, '规模化合成零售客户主数据')
        data['customers'].append(person)
        account_id = f'synthetic-account-{170 + number:03d}'
        data['accounts'].append(synthetic_row({
            'id': account_id, 'customerId': person_id, 'accountNo': f'TEST-ACCT-{170 + number:06d}',
            'accountType': 'personal_settlement', 'currency': 'CNY', 'balance': 42000 + offset * 18000,
            'availableBalance': 42000 + offset * 18000, 'holdAmount': 0, 'status': 'active',
            'branchCode': person['branchCode'], 'openingDate': f'2021-{offset + 1:02d}-05',
            'asOf': '2026-10-24T00:00:00Z'
        }, f'{person_id} 个人结算账户'))
        data['documents'].extend([
            synthetic_row({'id': f'synthetic-material-{person_id}-identity-proof', 'customerId': person_id,
                           'kind': 'identity-proof', 'digest': digest([person_id, 'identity-proof']),
                           'validUntil': person['identity']['validUntil'], 'status': 'SYNTHETIC_VERIFICATION_FIXTURE',
                           'asOf': '2026-10-24T00:00:00Z'}, f'{person_id} 身份材料'),
            synthetic_row({'id': f'synthetic-material-{person_id}-risk-assessment', 'customerId': person_id,
                           'kind': 'risk-assessment', 'riskTolerance': person['riskTolerance'],
                           'validUntil': person['assessmentValidUntil'], 'digest': digest([person_id, 'risk-assessment']),
                           'status': 'SYNTHETIC_VERIFICATION_FIXTURE', 'asOf': '2026-10-24T00:00:00Z'}, f'{person_id} 风险测评材料')
        ])
        for tx_index, direction in enumerate(['credit', 'debit', 'debit'], 1):
            data['transactions'].append(synthetic_row({
                'id': f'synthetic-transaction-{1800 + offset * 10 + tx_index:04d}', 'accountId': account_id,
                'customerId': person_id, 'bookingDate': f'2026-10-{10 + tx_index:02d}',
                'valueDate': f'2026-10-{10 + tx_index:02d}', 'currency': 'CNY', 'direction': direction,
                'amount': 26000 if direction == 'credit' else 3200 + offset * 400,
                'purpose': '工资收入' if direction == 'credit' else '消费支付',
                'counterpartyId': f'synthetic-retail-counterparty-{number:03d}-{tx_index}',
                'status': 'posted', 'reference': f'TEST-TXN-{1800 + offset * 10 + tx_index:04d}',
                'asOf': '2026-10-24T00:00:00Z'
            }, f'{person_id} 个人交易样例'))
        review_status = 'approved' if offset != 2 else 'pending_materials'
        data['kyc_reviews'].append(synthetic_row({
            'id': f'synthetic-kyc-review-{170 + number:03d}', 'customerId': person_id,
            'reviewType': 'risk_reassessment', 'status': review_status, 'reviewedAt': '2026-04-01',
            'reviewerId': f'synthetic-reviewer-{170 + number:03d}',
            'checks': ['identity', 'risk_profile', 'product_knowledge'],
            'missingEvidence': ['risk-assessment'] if review_status != 'approved' else [],
            'nextReviewAt': '2027-04-01' if review_status == 'approved' else None,
            'asOf': '2026-10-24T00:00:00Z'
        }, f'{person_id} KYC 审查记录'))
        data['business_events'].append(synthetic_row({
            'id': f'synthetic-event-{1900 + offset:04d}', 'eventType': 'wealth_suitability_assessed',
            'customerId': person_id, 'accountId': account_id, 'productId': 'synthetic-product-001',
            'eventAt': '2026-10-24T09:00:00Z', 'status': 'completed' if review_status == 'approved' else 'review_required',
            'actorId': f'synthetic-agent-{number:03d}'
        }, f'{person_id} 理财适当性事件'))

    # Complete the customer portfolio for individual roles that do not yet
    # have a personal account. These rows exercise retail/account activity
    # without turning a public reference company into a bank customer.
    account_customers = {row['customerId'] for row in data['accounts']}
    for person in [row for row in data['customers']
                   if row['customerType'] == 'individual'
                   and row.get('dataClass') == DATA_CLASS_SYNTHETIC
                   and row['id'] not in account_customers]:
        person_number = int(person['id'].rsplit('-', 1)[1])
        account_id = f'synthetic-account-person-{person_number:03d}'
        data['accounts'].append(synthetic_row({
            'id': account_id, 'customerId': person['id'],
            'accountNo': f'TEST-ACCT-P{person_number:06d}', 'accountType': 'personal_settlement',
            'currency': 'CNY', 'balance': 28000 + person_number * 1300,
            'availableBalance': 26000 + person_number * 1200, 'holdAmount': 2000,
            'status': 'active' if person_number % 5 else 'restricted_pending_kyc',
            'branchCode': person.get('branchCode', 'TEST-BR-0101'),
            'openingDate': '2025-06-05', 'asOf': '2026-10-24T00:00:00Z'
        }, f"{person['id']} 个人账户补充样例"))
        for index, direction in enumerate(['credit', 'debit'], 1):
            amount = 18000 + person_number * 500 if direction == 'credit' else 2500 + person_number * 90
            data['transactions'].append(synthetic_row({
                'id': f'synthetic-transaction-person-{person_number:03d}-{index}',
                'accountId': account_id, 'customerId': person['id'],
                'bookingDate': f'2026-10-{12 + index:02d}', 'valueDate': f'2026-10-{12 + index:02d}',
                'currency': 'CNY', 'direction': direction, 'amount': amount,
                'purpose': '工资收入' if direction == 'credit' else '生活消费',
                'counterpartyId': f'synthetic-person-counterparty-{person_number:03d}-{index}',
                'status': 'posted', 'reference': f'TEST-TXN-P{person_number:03d}-{index}',
                'asOf': '2026-10-24T00:00:00Z'
            }, f"{person['id']} 个人账户交易补充样例"))

    # Add a small explicit enterprise network. This is useful for related-party
    # and exposure traversal tests, while every endpoint remains a known customer.
    for offset in range(20):
        enterprise_id = f'synthetic-enterprise-{offset + 10:03d}'
        data['relationships'].append(synthetic_row({
            'id': f'synthetic-relationship-network-{offset + 10:03d}',
            'fromCustomerId': enterprise_id, 'toCustomerId': 'synthetic-enterprise-001',
            'relationshipType': 'supply_chain_partner', 'ownershipPercent': None,
            'effectiveFrom': '2025-01-01', 'status': 'active', 'asOf': '2026-10-24T00:00:00Z'
        }, f'{enterprise_id} 与合成核心企业的供应链关系'))

    # Ensure each synthetic customer has a current or explicitly pending KYC
    # checkpoint and at least one timeline event for list/detail/report views.
    reviewed_customers = {row['customerId'] for row in data['kyc_reviews']}
    event_customers = {row['customerId'] for row in data['business_events']}
    for customer in [row for row in data['customers'] if row.get('dataClass') == DATA_CLASS_SYNTHETIC]:
        customer_id = customer['id']
        number = int(customer_id.rsplit('-', 1)[1])
        if customer_id not in reviewed_customers:
            status = 'pending_materials' if number % 7 == 0 else 'approved'
            data['kyc_reviews'].append(synthetic_row({
                'id': f'synthetic-kyc-review-customer-{number:03d}', 'customerId': customer_id,
                'reviewType': 'periodic' if customer['customerType'] == 'enterprise' else 'risk_reassessment',
                'status': status, 'reviewedAt': '2026-10-20',
                'reviewerId': f'synthetic-reviewer-customer-{number:03d}',
                'checks': ['identity', 'beneficial_owner'] if customer['customerType'] == 'enterprise' else ['identity', 'risk_profile'],
                'missingEvidence': ['identity-proof'] if status != 'approved' else [],
                'nextReviewAt': '2027-10-20' if status == 'approved' else None,
                'asOf': '2026-10-24T00:00:00Z'
            }, f'{customer_id} 补充 KYC 时间点'))
        if customer_id not in event_customers:
            data['business_events'].append(synthetic_row({
                'id': f"synthetic-event-customer-{customer_id}", 'eventType': 'customer_profile_synced',
                'customerId': customer_id, 'eventAt': '2026-10-24T08:00:00Z',
                'status': 'completed', 'actorId': 'synthetic-sync-worker-001'
            }, f'{customer_id} 客户资料同步事件'))

    # Keep one stable endpoint contract while making origin visible at row level.
    # The keys above use distinct internal fixture kinds so package mappings continue
    # to consume only customers/accounts/facilities/products/rates/documents.
    for kind in ('public_reference_customers', 'public_reference_accounts', 'public_reference_facilities',
                 'public_reference_documents', 'public_reference_rates'):
        target = kind.removeprefix('public_reference_')
        data.setdefault(target, []).extend(data.pop(kind))
    for rows in data.values():
        for row in rows:
            if 'dataOrigin' not in row:
                row['dataOrigin'] = row.get('publicReference', {}).get('dataOrigin', DATA_ORIGIN_SYNTHETIC) if 'publicReference' in row else DATA_ORIGIN_SYNTHETIC
            if 'provenance' not in row:
                row['provenance'] = row.get('publicReference', {
                    'dataOrigin': DATA_ORIGIN_SYNTHETIC, 'sourceMode': 'mock', 'provider': 'banking-mock',
                    'classification': 'SYNTHETIC_NOT_BANK_FACT', 'snapshotRevision': FIXTURE_REVISION})
            row.setdefault('dataClass', DATA_CLASS_PUBLIC if row['dataOrigin'] == DATA_ORIGIN_PUBLIC else DATA_CLASS_SYNTHETIC)
            row.setdefault('recordClass', row['dataClass'])
    return data


def fixture_source_summary() -> dict:
    counts = {origin: 0 for origin in (DATA_ORIGIN_PUBLIC, DATA_ORIGIN_DERIVED, DATA_ORIGIN_SYNTHETIC)}
    for rows in fixtures().values():
        for row in rows:
            origin = row.get('dataOrigin', DATA_ORIGIN_SYNTHETIC)
            counts[origin] = counts.get(origin, 0) + 1
    return counts


def fixture_class_summary() -> dict:
    counts = {DATA_CLASS_PUBLIC: 0, DATA_CLASS_SYNTHETIC: 0}
    for rows in fixtures().values():
        for row in rows:
            data_class = row.get('dataClass', DATA_CLASS_SYNTHETIC)
            counts[data_class] = counts.get(data_class, 0) + 1
    return counts


def source_catalog() -> list[dict]:
    catalog = {}
    for rows in fixtures().values():
        for row in rows:
            source = row.get('provenance', {})
            reference_id = source.get('referenceId')
            if reference_id:
                catalog[reference_id] = {key: source[key] for key in (
                    'referenceId', 'dataOrigin', 'dataClass', 'provider', 'sourceUrl', 'licenseStatus',
                    'verificationStatus', 'acquiredAt', 'businessAsOf', 'snapshotRevision',
                    'sourceDigestKind'
                ) if key in source}
    catalog['banking-mock-synthetic-fixture'] = {
        'referenceId': 'banking-mock-synthetic-fixture', 'dataOrigin': DATA_ORIGIN_SYNTHETIC,
        'dataClass': DATA_CLASS_SYNTHETIC,
        'provider': 'banking-mock', 'licenseStatus': 'internal_fixture',
        'verificationStatus': 'synthetic', 'snapshotRevision': FIXTURE_REVISION}
    return [catalog[key] for key in sorted(catalog)]


def create_app(data_path: str | Path | None = None, token: str | None = None, fault_delay: float | None = None) -> FastAPI:
    api = FastAPI(title='Banking Mock Contract', version=SCENARIO_VERSION)
    location = Path(data_path or os.getenv('BANKING_MOCK_DATA', 'D:/CodexRuntime/universal-agent-platform/data/banking-mock.sqlite'))
    secret_file = Path('/run/secrets/BANKING_MOCK_TOKEN')  # Docker secret file in the Compose delivery
    configured_token = token if token is not None else (secret_file.read_text(encoding='utf-8').rstrip('\r\n') if secret_file.is_file() else os.getenv('BANKING_MOCK_TOKEN', ''))
    delay = min(max(float(fault_delay if fault_delay is not None else os.getenv('BANKING_MOCK_FAULT_DELAY', '5')), .01), 120)
    store: Store | None = None

    def database():
        nonlocal store
        if store is None:
            store = Store(location)
        return store

    def authorize(authorization: str | None):
        if not configured_token:
            raise HTTPException(503, detail={'code': 'MOCK_TOKEN_UNCONFIGURED'})
        if not authorization or not hmac.compare_digest(authorization, 'Bearer ' + configured_token):
            raise HTTPException(401, detail={'code': 'MOCK_AUTH_REQUIRED'})

    def source():
        return {'mode': 'mock', 'sourceMode': 'mock', 'provider': 'banking-mock', 'providerId': 'banking-mock', 'dataVersion': SCENARIO_VERSION, 'scenarioVersion': SCENARIO_VERSION,
                'acquiredAt': timestamp(), 'fixtureRevision': FIXTURE_REVISION,
                'dataOrigin': 'mixed_fixture', 'dataClass': 'mixed_fixture',
                'dataClasses': fixture_class_summary(), 'dataOrigins': fixture_source_summary(),
                'classification': MIXED_CLASSIFICATION, 'licenseStatus': 'review_required', 'complete': True}

    def response(value: dict):
        return {**value, 'sourceMode': 'mock', 'source': source()}

    @api.get('/health')
    def health():
        return {'status': 'UP', 'sourceMode': 'mock', 'dataOrigin': 'mixed_fixture',
                'dataClass': 'mixed_fixture', 'dataClasses': fixture_class_summary(),
                'dataOrigins': fixture_source_summary(), 'fixtureRevision': FIXTURE_REVISION,
                'authenticationConfigured': bool(configured_token), 'version': SCENARIO_VERSION}

    @api.get('/v1/source-catalog')
    def source_catalog_endpoint(authorization: str | None = Header(default=None)):
        authorize(authorization)
        return response({'sources': source_catalog(), 'dataClasses': fixture_class_summary(), 'dataOrigins': fixture_source_summary()})

    @api.get('/v1/{kind}')
    async def read(kind: str, id: str | None = None, customerId: str | None = None, idempotencyKey: str | None = None,
                   authorization: str | None = Header(default=None), x_mock_scenario: str = Header(default='normal')):
        authorize(authorization)
        if x_mock_scenario not in FAULTS:
            raise HTTPException(400, detail={'code': 'MOCK_SCENARIO_UNKNOWN'})
        if x_mock_scenario == 'auth_denied':
            raise HTTPException(403, detail={'code': 'SYNTHETIC_SOURCE_DENIED'})
        if x_mock_scenario == 'invalid_schema':
            return response({'rows': 'deliberately-invalid-schema'})
        if x_mock_scenario == 'timeout_before_commit':
            await asyncio.sleep(delay)
        if kind == 'effects':
            if not idempotencyKey:
                raise HTTPException(422, detail={'code': 'IDEMPOTENCY_KEY_REQUIRED'})
            return response(database().effect(idempotencyKey))
        if kind not in fixtures():
            raise HTTPException(404, detail={'code': 'MOCK_RESOURCE_UNKNOWN'})
        return response({'rows': [] if x_mock_scenario == 'missing_data' else database().rows(kind, id, customerId), 'complete': x_mock_scenario != 'missing_data'})

    @api.post('/v1/customer-updates')
    async def update(body: dict, authorization: str | None = Header(default=None),
                     idempotency_key: str | None = Header(default=None), x_mock_scenario: str = Header(default='normal')):
        authorize(authorization)
        if x_mock_scenario not in FAULTS:
            raise HTTPException(400, detail={'code': 'MOCK_SCENARIO_UNKNOWN'})
        if x_mock_scenario == 'auth_denied':
            raise HTTPException(403, detail={'code': 'SYNTHETIC_SOURCE_DENIED'})
        if not idempotency_key or not 16 <= len(idempotency_key) <= 200:
            raise HTTPException(422, detail={'code': 'IDEMPOTENCY_KEY_REQUIRED'})
        required = {'customerId', 'expectedSourceVersion', 'changes', 'changeRequestId', 'templateDigest', 'approvalDigest'}
        if not required.issubset(body) or set(body) - required - {'expectedRevision'}:
            raise HTTPException(422, detail={'code': 'CHANGE_COMMAND_INVALID'})
        version = body['expectedSourceVersion']
        if isinstance(version, bool) or not isinstance(version, int) or version < 1:
            raise HTTPException(422, detail={'code': 'SOURCE_VERSION_REQUIRED'})
        if not isinstance(body['changes'], dict) or not body['changes'] or not set(body['changes']).issubset(CHANGE_FIELDS):
            raise HTTPException(422, detail={'code': 'CHANGE_FIELD_INVALID'})
        if any(not isinstance(body[k], str) or not body[k] for k in ('customerId', 'changeRequestId', 'templateDigest', 'approvalDigest')):
            raise HTTPException(422, detail={'code': 'CHANGE_COMMAND_INVALID'})
        if len(canonical(body).encode()) > 200000:
            raise HTTPException(413, detail={'code': 'CHANGE_COMMAND_TOO_LARGE'})
        if x_mock_scenario == 'timeout_before_commit':
            await asyncio.sleep(delay)
            # A timeout before commit intentionally never writes, even after the caller leaves.
            raise HTTPException(504, detail={'code': 'SYNTHETIC_TIMEOUT_BEFORE_COMMIT'})
        receipt = database().update(idempotency_key, body, x_mock_scenario)
        if x_mock_scenario == 'timeout_after_commit':
            await asyncio.sleep(delay)
        if x_mock_scenario == 'receipt_missing':
            return response({'status': 'EFFECT_UNKNOWN', 'idempotencyKey': idempotency_key})
        return response(receipt)

    api.state.database = database
    return api


app = create_app()
