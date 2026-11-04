"""Shape checks for the realistic synthetic banking fixture.

These checks validate fixture consistency only. They do not claim that any row
is a real bank fact or replace the concentrated integration acceptance.
"""
from banking.mock.app import DATA_CLASS_PUBLIC, DATA_CLASS_SYNTHETIC, fixtures


def test_fixture_has_scale_and_two_business_classes():
    data = fixtures()
    assert len(data['customers']) >= 100
    assert len(data['accounts']) >= 100
    assert len(data['facilities']) >= 50
    assert len(data['documents']) >= 300
    assert len(data['transactions']) >= 150
    assert len(data['relationships']) >= 100
    assert len(data['kyc_reviews']) >= 50
    assert len(data['business_events']) >= 100
    assert {row['dataClass'] for rows in data.values() for row in rows} >= {
        DATA_CLASS_PUBLIC, DATA_CLASS_SYNTHETIC
    }


def test_fixture_references_are_closed_and_ids_unique():
    data = fixtures()
    ids = {kind: {row['id'] for row in rows} for kind, rows in data.items()}
    assert all(len(row_ids) == len(data[kind]) for kind, row_ids in ids.items())

    customers = ids['customers']
    accounts = ids['accounts']
    facilities = ids['facilities']
    products = ids['products']
    for row in data['accounts'] + data['facilities']:
        assert row['customerId'] in customers
    for row in data['transactions']:
        assert row['accountId'] in accounts
        account = next(item for item in data['accounts'] if item['id'] == row['accountId'])
        assert row['customerId'] == account['customerId']
    for row in data['relationships']:
        assert row['fromCustomerId'] in customers and row['toCustomerId'] in customers
    for row in data['collaterals']:
        assert row['ownerCustomerId'] in customers
        assert set(row['securedFacilityIds']) <= facilities
    for row in data['documents'] + data['kyc_reviews'] + data['business_events']:
        assert row['customerId'] in customers
    for row in data['business_events']:
        for key, target in [('accountId', accounts), ('facilityId', facilities), ('productId', products)]:
            if key in row and row[key] is not None:
                assert row[key] in target


def test_public_reference_rows_are_read_only_and_synthetic_rows_are_business_data():
    data = fixtures()
    public = [row for rows in data.values() for row in rows if row['dataClass'] == DATA_CLASS_PUBLIC]
    synthetic = [row for rows in data.values() for row in rows if row['dataClass'] == DATA_CLASS_SYNTHETIC]
    assert public and synthetic
    assert all(row['dataOrigin'] == 'public_source' for row in public)
    assert all(row['dataClass'] == DATA_CLASS_SYNTHETIC for row in synthetic)
    assert all(row['dataOrigin'] in {'synthetic_fixture', 'public_derived_synthetic'} for row in synthetic)

