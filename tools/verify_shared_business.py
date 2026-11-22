"""Connect only the new TEST_ONLY bank instance and verify original report delivery."""
import hashlib
import json
import ssl
import time
import httpx
from shared_host_deploy import PRIVATE,PROJECT,WORK,connect,run,audit,write,stamp
from verify_shared_host import resolver

def main():
    folder=WORK/('business-chain-'+stamp());folder.mkdir()
    result={'status':'FAIL','classification':'TEST_ONLY','realModelInvoked':False,'checks':[]}
    def check(name,value):
        result['checks'].append({'name':name,'passed':bool(value)})
        if not value:raise AssertionError(name)
    ssh=connect();before=audit(ssh)
    context=ssl.create_default_context(cafile=str(PROJECT/'legacy/certs/124.221.210.78-ca.pem'))
    try:
        with resolver(19443),httpx.Client(base_url='https://acceptance.yitong.test:9443',verify=context,trust_env=False,timeout=40) as bank:
            bank.post('/api/auth/login',json={'username':'admin','password':(PRIVATE/'bank-acceptance-admin-password.txt').read_text()}).raise_for_status()
            previous=bank.get('/api/platform').json();write(folder/'prior-platform-config.json',previous)
            config={**previous['config'],'enabled':True,'protocol':'agent-chat','agentKey':'bank-acceptance-self-test',
                'baseUrl':'http://127.0.0.1:18095','primaryReportKind':'html','maxPolls':40,'timeoutSeconds':30}
            saved=bank.put('/api/platform',json=config);check('configure only new bank instance',saved.status_code==200)
            probe=bank.post('/api/platform/test-connection',json=config);write(folder/'connection-test.json',probe.json())
            check('internal API credentials and capabilities verified',probe.status_code==200 and probe.json().get('ok'))
            case=bank.get('/api/applications').json()['items'][0]
            response=bank.post('/api/applications/'+case['applicationId']+'/review',json={});response.raise_for_status()
            submitted=response.json();write(folder/'submitted.json',submitted)
            for _ in range(70):
                response=bank.get('/api/jobs/'+submitted['id']);response.raise_for_status();job=response.json()
                if job['state'] in ('COMPLETED','FAILED','UNKNOWN','NOT_CONFIGURED'):break
                time.sleep(1)
            write(folder/'job.json',job)
            check('business receives and stores generated original',job['state']=='COMPLETED' and job['report_digest'])
            original=bank.get('/api/jobs/'+job['id']+'/report');original.raise_for_status()
            check('business stored report digest matches bytes',hashlib.sha256(original.content).hexdigest()==job['report_digest'])
            (folder/'business-original.html').write_bytes(original.content)
            observations=job['observations']
            platform_status=observations.get('_platformExecution',{}).get('status')
            check('business retains PARTIAL platform status',platform_status=='PARTIAL')
            snapshot=job['snapshot'];check('business snapshot stays at submitted revision',snapshot['revision']==case['revision'])
            result.update(jobId=job['id'],snapshotId=job['snapshot_id'],platformStatus=platform_status,
                createdNewJob=submitted.get('created'),
                deliveryState=job['state'],reportSha256=job['report_digest'])
            restart=run(ssh,'set -e\nsystemctl restart yitong-uap-bank@small-loan.service\n',sudo=True)
            check('restart only newly created loan instance',restart['exitCode']==0)
            check('bank survives other new instance restart',bank.get('/healthz').status_code==200)
            check('bank report persists unchanged',hashlib.sha256(bank.get('/api/jobs/'+job['id']+'/report').content).hexdigest()==job['report_digest'])
        limits=run(ssh,"systemctl show yitong-uap-api.service yitong-uap-bank@bank-acceptance.service yitong-uap-bank@small-loan.service --property=Id,User,MemoryMax,CPUQuotaPerSecUSec,TasksMax\ndocker stats --no-stream --format '{{.Name}} {{.MemUsage}} {{.CPUPerc}}' yitong-uap-gateway\ndu -s -B1 /opt/yitong-uap\n",sudo=True,timeout=30)
        write(folder/'resource-limits.json',limits);check('resource limits inspected',limits['exitCode']==0)
        result['status']='PASS_TEST_ONLY_BUSINESS_REPORT_DELIVERY'
    except Exception as exc:
        result.update(failureType=type(exc).__name__,failedCheck=str(exc) if isinstance(exc,AssertionError) else None)
    finally:
        after=audit(ssh);write(folder/'metadata-after.json',after);ssh.close()
        result['protectedContainers']=len(before['containers'])
        result['existingBusinessMetadataUnchanged']=before['containers']==after['containers'] and before['configs']==after['configs']
        write(folder/'RESULT.json',result)
        print(json.dumps({**{k:v for k,v in result.items() if k!='checks'},'checks':len(result['checks']),'evidence':str(folder)},ensure_ascii=False))
    return 0 if result['status'].startswith('PASS') else 1

if __name__=='__main__':raise SystemExit(main())
