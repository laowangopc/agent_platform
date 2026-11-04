"""Only the designated user's SSH material may be selected from the source chat."""
import importlib.util
from pathlib import Path

def load():
    path=Path(__file__).resolve().parents[1]/'tools/shared_host_deploy.py'
    spec=importlib.util.spec_from_file_location('shared_deploy_test',path)
    module=importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    return module

def test_user_message_format_and_authority_boundary():
    module=load()
    pem='-----BEGIN RSA PRIVATE KEY-----\nTEST_ONLY_NOT_A_KEY\n-----END RSA PRIVATE KEY-----'
    payload={'type':'message','role':'user','content':[{'type':'input_text','text':module.HOST+'\n'+pem}]}
    assert module.authorized_pem_from_record({'type':'response_item','payload':payload})==pem
    for role in ['assistant','tool','system']:
        assert module.authorized_pem_from_record({'type':'response_item','payload':{**payload,'role':role}}) is None
    unrelated={**payload,'content':[{'type':'input_text','text':'different host\n'+pem}]}
    assert module.authorized_pem_from_record({'type':'response_item','payload':unrelated}) is None
    assert module.authorized_pem_from_record({'type':'response_item','payload':{'type':'custom_tool_call','input':module.HOST+pem}}) is None
