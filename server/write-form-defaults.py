"""Publish only whitelisted, non-secret defaults from the running UAP worker."""
import datetime,json,pathlib,subprocess,sys

def snapshot():
    pid=int(subprocess.check_output(['systemctl','show','yitong-uap-full-worker.service','--property=MainPID','--value'],text=True).strip())
    if pid<=0:raise RuntimeError('Running worker is required for a verified default snapshot')
    environment=dict(item.split('=',1) for item in pathlib.Path('/proc/'+str(pid)+'/environ').read_text().split('\0') if '=' in item)
    specification={'maxSteps':('UAP_AGENT_MAX_STEPS',6,12),'maxToolCalls':('UAP_AGENT_MAX_TOOLS',16,32),'maxTokens':('UAP_AGENT_TOKEN_BUDGET',20000,100000),'timeoutSeconds':('UAP_AGENT_TIMEOUT',90,180)}
    return {'schemaVersion':1,'source':'running-uap-worker','generatedAt':datetime.datetime.now(datetime.timezone.utc).isoformat(),'agentBudget':{key:min(max(int(environment.get(name,str(default))),1),maximum) for key,(name,default,maximum) in specification.items()}}

if __name__=='__main__':
    destination=pathlib.Path(sys.argv[1]).resolve(strict=True)
    assert destination.is_relative_to(pathlib.Path('/opt/yitong-uap/full/releases').resolve())
    assert destination.name=='dist' and (destination/'index.html').is_file()
    record=snapshot();(destination/'form-defaults.json').write_text(json.dumps(record,indent=2)+'\n');print(json.dumps(record))
