"""TEST_ONLY: trusted bank-user scope is independent of the application's legacy platform binding."""
import copy
import httpx
import pytest
from uap_worker.bank_data import BankClient
from uap_worker.common import WorkerError


def fixture():
    app={'applicationId':'mobile-bank','enabled':True,'revision':'1','expiresAt':'2099-01-01T00:00:00Z','userCustomers':{'bank-user-A':'C1','bank-user-B':'C2'}}
    config={'tenantId':'bank','subjectCustomers':{'service-app':'LEGACY_MUST_NOT_BE_USED'},'externalApplications':{'service-app':app}}
    context={'tenantId':'bank','subject':'service-app','businessSubject':{'protocolVersion':'uap.bank-business-subject/1','tenantId':'bank','applicationId':'mobile-bank','applicationSubject':'service-app','userId':'bank-user-A','customerId':'C1','grantRevision':'1','expiresAt':app['expiresAt'],'identitySource':'MOBILE_BANK_BFF_SESSION'}}
    return BankClient(config,{}),context


def test_bank_user_selects_authorized_customer_without_a_uap_customer_account():
    client,context=fixture();assert client.customer(context)=='C1'
    context['businessSubject'].update(userId='bank-user-B',customerId='C2')
    assert client.customer(context)=='C2'
    assert set(client.config['subjectCustomers'])=={'service-app'}


@pytest.mark.parametrize('field,value',[('customerId','OTHER'),('userId','unknown-user'),('applicationId','other-app'),('applicationSubject','other-subject'),('tenantId','other-tenant'),('grantRevision','old'),('identitySource','MODEL_INPUT')])
def test_tampering_never_falls_back_to_legacy_subject_customer(field,value):
    client,context=fixture();context['businessSubject'][field]=value
    with pytest.raises(WorkerError):client.customer(context)


@pytest.mark.parametrize('change',[{'enabled':False},{'expiresAt':'2020-01-01T00:00:00Z'},{'userCustomers':{}}])
def test_each_tool_access_rechecks_current_business_grant(change):
    client,context=fixture();assert client.customer(context)=='C1'
    client.config['externalApplications']['service-app'].update(change)
    with pytest.raises(WorkerError):client.customer(context)


@pytest.mark.asyncio
async def test_tool_customer_override_rejected_before_any_outbound_request():
    client,context=fixture();calls=[]
    client.operations={'bank.customer.get':{'method':'GET','path':'/customers/{id}'}}
    client.transport=httpx.MockTransport(lambda request:calls.append(request))
    with pytest.raises(WorkerError):await client.call('bank.customer.get',{'id':'C2','customer_id':'C2'},context)
    assert calls==[]


def test_legacy_internal_platform_binding_remains_compatible():
    client,context=fixture();context.pop('businessSubject')
    assert client.customer(context)=='LEGACY_MUST_NOT_BE_USED'
