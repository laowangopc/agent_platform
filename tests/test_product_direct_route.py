import pytest
from integration_mvp.network import validate_profile,resolve_route
from integration_mvp.store import MVPError

def profile():return {'internalOrigins':[],'externalOrigins':['https://api.deepseek.com'],
 'routePolicy':'explicit-direct-allowlist','directAuthorizationRef':'user-decision-20261104-product-deepseek-direct'}

def test_user_authorized_origin_only_no_fallback_or_other_origins():
    p=profile();validate_profile(p)
    binding={'networkProfiles':{'product-network:1':{'config':p,'id':'product-network','version':'1','digest':'TEST_ONLY'}}}
    config={'networkProfileRef':{'id':'product-network','version':'1'}}
    route=resolve_route(None,binding,config,'https://api.deepseek.com/chat/completions')
    assert route.public['routeMode']=='DIRECT_EXTERNAL_AUTHORIZED'
    assert route.public['directFallback'] is False
    assert 'proxy' not in route.client_options()
    with pytest.raises(MVPError):resolve_route(None,binding,config,'https://different.example/api')

@pytest.mark.parametrize('change',[{'directAuthorizationRef':''},{'proxyUrl':'http://127.0.0.1:9'},
 {'externalOrigins':['http://outside.example']}])
def test_explicit_authorization_and_https_are_mandatory(change):
    with pytest.raises(MVPError):validate_profile({**profile(),**change})
