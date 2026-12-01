"""Actual Temporal-backed SME human approval exercises, deferred until fixture is ready.

Three authenticated identities are mandatory. This is synthetic fixture evidence,
not Keycloak, a licensed professional's review or real bank approval.
"""
from __future__ import annotations
import argparse
from copy import deepcopy
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
sys.path.insert(0,str(ROOT/'local'))
from release_common import digest, new_output, quote, save, utc
from verify_banking import _release, unique_fixture
from verified_http import Client, ApiFailure


TERMINAL={'COMPLETED','FAILED','REJECTED','CANCELLED','APPROVAL_EXPIRED','UNKNOWN_EFFECT'}
TOKEN_ENV={
    'builder':'UAP_VERIFY_BEARER_TOKEN',
    'operator':'UAP_VERIFY_OPERATOR_BEARER_TOKEN',
    'reviewer':'UAP_VERIFY_SECOND_BEARER_TOKEN',
    'second':'UAP_VERIFY_FINAL_REVIEWER_BEARER_TOKEN',
}
FIXTURE_STATE=ROOT.parent/'data'/'banking-fixture'/'state.json'


def load_tokens(path=None,environ=None):
    """Read exactly four fixture tokens without printing or archiving them."""
    environ=os.environ if environ is None else environ
    if path:
        raw=json.loads(Path(path).read_text(encoding='utf-8'))
        tokens=raw.get('tokens',raw) if isinstance(raw,dict) else None
    else:
        tokens={role:environ.get(name,'') for role,name in TOKEN_ENV.items()}
    if not isinstance(tokens,dict) or any(not isinstance(tokens.get(role),str) or not tokens[role] or '\n' in tokens[role] or '\r' in tokens[role] for role in TOKEN_ENV):
        raise ValueError('Provide four explicit fixture identities through --tokens-file or the documented environment variables')
    return {role:tokens[role] for role in TOKEN_ENV}


def make_clients(api_base,tokens,timeout=300,environ=None):
    """Construct clients while keeping credentials out of output and restoring env."""
    environ=os.environ if environ is None else environ
    clients={}
    for role,name in TOKEN_ENV.items():
        previous=environ.get(name)
        environ[name]=tokens[role]
        try:
            clients[role]=Client(api_base,name,timeout=timeout)
        finally:
            if previous is None:environ.pop(name,None)
            else:environ[name]=previous
    return clients


def validate_identities(identities,preparer):
    """Require least-privilege business roles and independent authenticated users."""
    if set(identities)!={'operator','reviewer','second'}:
        raise ValueError('Operator and two reviewer identities are required')
    business=[identities[name] for name in ('operator','reviewer','second')]
    if len({item.get('tenantId') for item in business})!=1 or len({item.get('subject') for item in business})!=3:
        raise ValueError('Business identities must be distinct users in one tenant')
    expected={'operator':{'OPERATOR'},'reviewer':{'REVIEWER'},'second':{'REVIEWER'}}
    if any(set(identities[name].get('roles',[]))!=roles for name,roles in expected.items()):
        raise ValueError('Business identities must have only their configured operator or reviewer role')
    if preparer.get('tenantId')!=business[0].get('tenantId') or 'ADMIN' not in preparer.get('roles',[]):
        raise ValueError('Fixture preparer must be an administrator in the same tenant')
    if preparer.get('subject') in {item.get('subject') for item in business}:
        raise ValueError('Fixture preparer must be independent from all business users')
    return True


def _loopback_url(value):
    parsed=urlsplit(value or '')
    return parsed.scheme=='http' and parsed.hostname in {'127.0.0.1','localhost','::1'} and parsed.port is not None and not parsed.username and not parsed.password and not parsed.query and not parsed.fragment and not parsed.path


def validate_fixture_target(state,api_base):
    """Prove the supplied Core URL points at the recorded isolated fixture."""
    urls=state.get('urls',{})
    if not _loopback_url(api_base) or not _loopback_url(urls.get('core','')):
        raise ValueError('Workflow qualification is restricted to a recorded loopback fixture')
    def canonical(value):
        part=urlsplit(value)
        return (part.scheme,part.hostname,part.port)
    if canonical(api_base)!=canonical(urls['core']):
        raise ValueError('API base does not match the Core URL in the selected fixture state')
    temporal=state.get('temporal',{})
    if not state.get('withTemporal') or temporal.get('address')!='127.0.0.1:7235' or temporal.get('namespace')!='default' or temporal.get('taskQueue')!='bank-fixture':
        raise ValueError('The selected fixture is not configured for its recorded durable Temporal backend')
    if not state.get('environmentId'):
        raise ValueError('The selected fixture has no environment identity')
    return {'environmentId':state['environmentId'],'coreUrl':urls['core'],'temporalAddress':temporal['address'],'temporalNamespace':temporal['namespace'],'taskQueue':temporal['taskQueue']}


def validate_restart_ready(state,api_base):
    """Verify recorded process ownership and health before any fixture mutation."""
    import banking_fixture as helper
    target=validate_fixture_target(state,api_base)
    if state.get('lifecycle')!='RUNNING':
        raise ValueError('The selected fixture must be RUNNING before workflow qualification')
    names=('core','semantic','worker','mock','temporal','temporal-worker')
    records=state.get('processes',{})
    for name in names:
        saved=records.get(name)
        if not isinstance(saved,dict) or not saved.get('pid') or not helper.same_process(saved):
            raise ValueError('A recorded fixture process identity is missing or changed: '+name)
        if not helper.health(name,state):
            raise ValueError('A recorded fixture service is not healthy: '+name)
    return target


def isolated_fixture(case,suffix,package):
    """Give each workflow case private object IDs without deleting tenant data."""
    actual=deepcopy(case)
    objects=actual.get('setup',{}).get('objects',[])
    refs={}
    for obj in objects:
        refs[(obj['type'],obj['id'])]=obj['id'][:90]+'-'+suffix
    type_fields={item['id']:{field['name']:field.get('refType') for field in item.get('fields',[]) if field.get('refType')} for item in package.get('objectTypes',[])}
    for obj in objects:
        fields=type_fields.get(obj['type'],{})
        for field,target_type in fields.items():
            old=obj.get('values',{}).get(field)
            if isinstance(old,str) and (target_type,old) in refs:
                obj['values'][field]=refs[(target_type,old)]
        obj['id']=refs[(obj['type'],obj['id'])]
    # The baseline's replaceTypes would soft-delete every existing object in
    # three business types. Unique IDs make this cleanup unnecessary.
    actual.get('setup',{})['replaceTypes']=[]
    return actual


def validate_deployment(app,pkg,settings,expected_version,expected_environment):
    """Lock workflow qualification to an assembled immutable 1.1.x release."""
    if settings.get('releaseMode')!='strict' or settings.get('environmentId')!=expected_environment or app.get('sourceMode')!='mock':
        raise ValueError('Human exercises require the selected strict Mock environment')
    if app.get('version')!=expected_version or pkg.get('version')!=expected_version or pkg.get('status')!='PUBLISHED':
        raise ValueError('The exact requested SME application release must be deployed and published')
    if app.get('packageDigest')!=pkg.get('digest') or pkg.get('id')!='bank-sme-presign':
        raise ValueError('Business route and immutable package digest do not match')
    if pkg.get('protocolVersion')!='2.0' or pkg.get('packageKind')!='application':
        raise ValueError('SME package must use the assembled application contract')
    manifest=pkg.get('assemblyManifest',{})
    source=manifest.get('sourceApplication',{})
    industry=manifest.get('industryPackages',[])
    profiles={ref.get('profileId') for ref in pkg.get('domainProfileReferences',[]) if isinstance(ref,dict)}
    mappings={ref.get('mappingId') for ref in pkg.get('semanticMappingReferences',[]) if isinstance(ref,dict)}
    ontology=pkg.get('ontologyReferences',[])
    workflows={item.get('id'):item for item in pkg.get('workflows',[]) if isinstance(item,dict)}
    workflow=workflows.get('presign-review',{})
    nodes={item.get('id'):item for item in workflow.get('nodes',[]) if isinstance(item,dict)}
    if (manifest.get('compilerVersion')!='uap-assembly-1.0' or not manifest.get('assemblyId') or
        source.get('version')!=expected_version or not industry or
        'banking-service-domains' not in profiles or 'banking-core-to-standards' not in mappings or
        not ontology or not {'professional-review','rectification','presign-decision'}.issubset(nodes) or
        any(nodes[name].get('type')!='human' for name in ('professional-review','rectification','presign-decision'))):
        raise ValueError('Published SME release lacks the expected industry assembly, semantic assets or human workflow')
    return {'packageDigest':pkg['digest'],'assemblyId':manifest['assemblyId'],'assemblyDigest':digest(manifest),'domainProfileCount':len(profiles),'semanticMappingCount':len(mappings),'workflowId':'presign-review'}


def diagnostics(run):
    """Retain structural failure evidence without credentials or business values."""
    execution=run.get('execution',{})
    workflow=run.get('workflow',{})
    result=run.get('result',{})
    if not isinstance(execution,dict):execution={}
    if not isinstance(workflow,dict):workflow={}
    if not isinstance(result,dict):result={}
    error=run.get('error',{})
    if not isinstance(error,dict):error={}
    bindings=execution.get('inputBindings',[])
    context=execution.get('context',{})
    if not isinstance(context,dict):context={}
    states=run.get('nodeStates') or workflow.get('nodeStates') or workflow.get('states') or result.get('nodeStates') or {}
    outputs=run.get('outputs') or workflow.get('outputs') or result.get('nodes') or {}
    return {'status':run.get('status'),
            'errorCode':error.get('code'),
            'errorType':run.get('errorType') or workflow.get('errorType') or result.get('errorType'),
            'publicFieldNames':sorted(run),
            'executionFieldNames':sorted(execution),
            'contextFieldNames':sorted(context),
            'contextHasSnapshotDigest':bool(context.get('snapshotDigest')),
            'inputBindings':[{'name':b.get('name'),'status':b.get('status'),'valueType':type(b.get('value')).__name__}
                             for b in bindings if isinstance(b,dict)] if isinstance(bindings,list) else [],
            'nodeStates':{key:{field:value.get(field) for field in ('nodeId','status','errorType') if field in value}
                          for key,value in states.items() if isinstance(value,dict)} if isinstance(states,dict) else {},
            'nodeOutputShapes':{key:{'fieldNames':sorted(value),
                                     'resultFieldNames':sorted(value['result']) if isinstance(value.get('result'),dict) else [],
                                     'formFieldNames':sorted(value['formData']) if isinstance(value.get('formData'),dict) else []}
                                for key,value in outputs.items() if isinstance(value,dict)} if isinstance(outputs,dict) else {}}


def wait(client,run_id,timeout,node=None):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        run=client.call('GET','/api/runs/'+quote(run_id))
        if node:
            pending=run.get('workflow',{}).get('pendingApprovals',{})
            found=[(key,value) for key,value in pending.items() if value.get('nodeId')==node]
            if len(found)==1:return run,found[0]
            if run.get('status') in TERMINAL:
                error=ValueError('Workflow ended before requested human stage: '+run.get('status','unknown'))
                error.workflow_diagnostics=diagnostics(run)
                raise error
        elif run.get('status') in TERMINAL:return run,None
        time.sleep(.5)
    raise TimeoutError('Workflow did not reach the expected durable state in the bounded interval')


def approve(client,run_id,pending,form):
    key,item=pending
    return client.call('POST','/api/runs/'+quote(run_id)+'/approve',{'nodeId':key,'expectedRevision':item['revision'],'decision':'approve','formData':form})


def denied(client,run_id,pending,form):
    try:
        approve(client,run_id,pending,form)
        return False
    except ApiFailure as exc:
        # A transport failure or server 5xx is never evidence that policy denied.
        return exc.operation['httpStatus'] in {400,403,409,422}


def forms(unresolved=False):
    return ({'reviewOpinion':'合成专业审查：固定快照需核对担保范围。','reviewedScope':'正文、主体、材料、担保与授信要素',
             'findings':[{'findingId':'synthetic-finding-001','severity':'blocking','description':'核验担保范围与支持材料的一致性。','evidenceReference':'synthetic-snapshot-material-reference'}],
             'materialReferences':['synthetic-snapshot-material-reference']},
            {'resolutionSummary':'合成整改闭环核验','resolutions':[{'findingId':'synthetic-finding-001','disposition':'unresolved' if unresolved else 'resolved','evidenceReference':'synthetic-resolution-evidence','explanation':'合成证据未补足。' if unresolved else '固定快照合成材料支持本项核验。'}]},
            {'decision':'ready-for-signing-process','decisionReason':'合成签前终审；不授权签署用印放款。','remainingConditions':[],
             'professionalReviewConfirmed':True,'rectificationConfirmed':True,'doesNotAuthorizeSigningOrDisbursement':True})


def setup(owner,preparer,case,timeout,expected_version,expected_environment,require_assembly=True):
    app=owner.call('GET','/api/business/apps/bank-sme-presign')
    settings=owner.call('GET','/api/environment-binding')
    pkg=owner.call('GET','/api/packages/bank-sme-presign/versions/'+quote(expected_version))
    deployment=validate_deployment(app,pkg,settings,expected_version,expected_environment) if require_assembly else None
    actual=isolated_fixture(case,uuid.uuid4().hex[:16],pkg)
    # Fixture preparation writes new, uniquely named rows and preserves all
    # existing business objects in the selected tenant.
    snap=_release.fixture(preparer,app,actual)
    if snap.get('status')!='READY' or snap.get('sourceMode')!='mock':
        raise ValueError('SME fixture snapshot is not READY Mock data')
    draft=next(o for o in snap['objects'] if o['type']=='ContractDraft')
    run=owner.call('POST','/api/workflows/start',{'packageId':app['id'],'version':app['version'],'snapshotId':snap['id'],'workflowId':'presign-review','mode':'deterministic','prompt':'合成签前审阅与异人复核，不签署用印放款。','inputs':{'draftObjectId':draft['id']}})
    return app,pkg,snap,run,deployment


def exercise(owner,reviewer,final_reviewer,preparer,case,timeout,variant,subjects,expected_version,expected_environment,fixture_state,require_assembly=True):
    record={'caseId':variant,'classification':'SYNTHETIC_TEMPORAL_HTTP_NOT_REAL_BANK_REVIEW','startedAt':utc(),'passed':False}
    try:
        case=deepcopy(case)
        if variant=='missing-template-field-keeps-not-ready':
            next(o for o in case['setup']['objects'] if o['type']=='ContractDraft')['values']['lenderName']=None
        app,pkg,snapshot,run,deployment=setup(owner,preparer,case,timeout,expected_version,expected_environment,require_assembly)
        run_id=run['id'];record.update(runId=run_id,snapshotId=snapshot['id'],snapshotDigest=snapshot['digest'],packageDigest=app['packageDigest'])
        if deployment:record['deployment']=deployment
        run,pending=wait(owner,run_id,timeout,'professional-review')
        record['boundInputDiagnostics']=diagnostics(run)
        professional,rectification,decision=forms(variant=='unresolved-blocking-finding')
        record['professionalRevision']=pending[1]['revision']
        checks={'pendingBoundToSnapshot':pending[1].get('snapshotDigest')==snapshot['digest'],
                'pendingHasInputAndEvidenceRevision':bool(pending[1].get('inputSchema')) and bool(pending[1].get('evidenceBinding')),
                'pendingBoundToGeneratedDraft':bool(pending[1].get('draftDigest') or pending[1].get('draftDigests'))}
        if variant=='changed-draft-invalidates-pending-review':
            draft=next(o for o in snapshot['objects'] if o['type']=='ContractDraft')
            base='/api/business/apps/bank-sme-presign/objects/ContractDraft/'+quote(draft['id'])+'?appVersion='+quote(app['version'])
            changed=dict(draft['values']);changed['draftText']+='\n【合成更新】正文已修改，旧快照审批必须失效。'
            owner.call('PUT',base,{'values':changed,'expectedVersion':draft['revision']})
            checks['oldSnapshotApprovalRejected']=denied(reviewer,run_id,pending,professional)
            current=owner.call('GET','/api/runs/'+quote(run_id))
            owner.call('POST','/api/runs/'+quote(run_id)+'/cancel',{'expectedRevision':current['revision'],'reason':'合成验收：正文已变化，关闭旧流程并保留证据。'})
            terminal,_=wait(owner,run_id,timeout)
            checks['oldWorkflowClosedWithoutSigning']=terminal.get('status')=='CANCELLED'
            record.update(status=terminal.get('status'),terminalDiagnostics=diagnostics(terminal),checks=checks,passed=all(checks.values()))
            return record
        if variant=='happy-path-with-role-and-schema-denials':
            checks['operatorCannotApproveOwnTask']=denied(owner,run_id,pending,professional)
            checks['missingProfessionalEvidenceRejected']=denied(reviewer,run_id,pending,{})
        approve(reviewer,run_id,pending,professional)
        run,pending=wait(owner,run_id,timeout,'rectification')
        checks['rectificationRevisionChanged']=pending[1]['revision']!=record.get('professionalRevision','')
        if variant=='worker-restart-preserves-human-evidence':
            import banking_fixture as helper
            before=helper.read();services=['worker','temporal-worker']
            target=validate_restart_ready(before,fixture_state['urls']['core'])
            if before.get('environmentId')!=expected_environment or before.get('urls',{}).get('core')!=fixture_state['urls']['core']:
                raise ValueError('Restart target differs from the selected fixture state')
            if any(name not in before.get('processes',{}) for name in services):
                raise ValueError('Recorded Worker and Temporal Worker processes are required before restart')
            old_pids={name:before['processes'][name]['pid'] for name in services}
            old_creation={name:before['processes'][name].get('creationDate') for name in services}
            old_pending=pending
            helper.stop(services)
            helper.start(names=services)
            after=helper.read()
            run,pending=wait(owner,run_id,timeout,'rectification')
            checks['restartTargetRecorded']=target['environmentId']==expected_environment and target['taskQueue']=='bank-fixture'
            checks['realWorkerProcessesReplaced']=all(after['processes'][name]['pid']!=old_pids[name] and after['processes'][name].get('creationDate')!=old_creation[name] for name in services)
            checks['restartedWorkersHealthy']=all(helper.health(name,after) for name in services)
            checks['sameDurableHumanRevisionAfterRestart']=pending[0]==old_pending[0] and pending[1]['revision']==old_pending[1]['revision'] and pending[1].get('evidenceBinding')==old_pending[1].get('evidenceBinding')
            record['restartScope']={'services':services,'oldPids':old_pids,'newPids':{name:after['processes'][name]['pid'] for name in services},'target':target}
        approve(reviewer,run_id,pending,rectification)
        run,pending=wait(owner,run_id,timeout,'presign-decision')
        if variant=='happy-path-with-role-and-schema-denials':
            checks['sameReviewerCannotFinalApprove']=denied(reviewer,run_id,pending,decision)
        approve(final_reviewer,run_id,pending,decision)
        terminal,_=wait(owner,run_id,timeout)
        record['terminalDiagnostics']=diagnostics(terminal)
        result=terminal.get('result',{});nodes=result.get('nodes',{})
        human={v.get('approval',{}).get('approvalSubject') for v in nodes.values() if v.get('type')=='human'}
        archived=any(k.split(':')[-2]=='archive' for k in nodes)
        not_ready=any(k.split(':')[-2]=='not-ready' for k in nodes)
        checks.update(completed=terminal.get('status')=='COMPLETED',reportGenerated=bool(terminal.get('artifactId')),
                      bothIndependentReviewersRecorded=set([subjects[1],subjects[2]])==human,
                      allHumanDataPersisted=sum(v.get('type')=='human' and bool(v.get('formData')) and v.get('approval',{}).get('snapshotDigest')==snapshot['digest'] for v in nodes.values())==3,
                      noSigningOrDisbursementNodes=not any('signing' in k or 'disbursement' in k or 'seal' in k for k in nodes),
                      expectedArchiveBranch=(not_ready and not archived) if variant in {'unresolved-blocking-finding','missing-template-field-keeps-not-ready'} else (archived and not not_ready))
        evidence=owner.call('GET','/api/artifacts/'+quote(terminal['artifactId'])+'/evidence') if terminal.get('artifactId') else {}
        checks['artifactSnapshotBound']=evidence.get('snapshotId')==snapshot['id'] and evidence.get('snapshotDigest')==snapshot['digest']
        draft=result.get('documentDraft',{})
        source=next(o['values'] for o in snapshot['objects'] if o['type']=='ContractDraft')
        checks.update(generatedDraftArchived=bool(draft.get('draftText')) and bool(draft.get('draftDigest')) and draft in result.get('documentDrafts',[]),
                      draftRemainsNonSignable=draft.get('signable') is False and draft.get('status')=='DRAFT_ONLY',
                      draftBoundToSnapshot=draft.get('snapshotDigest')==snapshot['digest'],
                      draftContainsActualTerms=str(source['principal']) in draft.get('draftText','') and str(source['termMonths']) in draft.get('draftText','') and source['borrowerName'] in draft.get('draftText',''),
                      missingFieldsPreserved=('lenderName' in draft.get('missingFields',[]) and draft.get('complete') is False) if variant=='missing-template-field-keeps-not-ready' else draft.get('complete') is True)
        html=owner.call('GET','/api/artifacts/'+quote(terminal['artifactId']),text=True) if terminal.get('artifactId') else ''
        checks['reportContainsActualGeneratedBody']=bool(draft.get('draftText')) and '模板生成的合同草稿' in html and draft.get('draftDigest','') in html and source['borrowerName'] in html
        record.update(status=terminal.get('status'),checks=checks,passed=all(checks.values()),artifactId=terminal.get('artifactId'),resultDigest=digest(result),evidenceDigest=digest(evidence),nodeIds=sorted(nodes))
    except Exception as exc:
        record.update(errorType=type(exc).__name__,message=str(exc)[:500],passed=False)
        if hasattr(exc,'workflow_diagnostics'):record['terminalDiagnostics']=exc.workflow_diagnostics
        if isinstance(exc,ApiFailure):record['failedOperation']=exc.operation
    finally:
        record['finishedAt']=utc()
    return record


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--api-base',required=True);parser.add_argument('--output',required=True)
    parser.add_argument('--timeout-seconds',type=int,default=180)
    parser.add_argument('--allow-fixture-mutation',action='store_true')
    parser.add_argument('--exercise-restart',action='store_true',help='Actually stop/restart the isolated recorded HTTP and Temporal workers during a pending human task')
    parser.add_argument('--case',action='append',default=[],help='Select exact workflow cases; partial scope cannot qualify the complete suite')
    parser.add_argument('--tokens-file',help='Restricted local JSON containing builder/operator/reviewer/second tokens; values are never printed or archived')
    parser.add_argument('--fixture-state',default=str(FIXTURE_STATE),help='Recorded isolated fixture state; must match local/banking_fixture.py')
    parser.add_argument('--expected-version',default=json.loads((ROOT/'domains/manifest.json').read_text(encoding='utf-8'))['version'])
    parser.add_argument('--require-assembly',action=argparse.BooleanOptionalAction,default=True,help='Require the sealed current-version application assembly and its industry/semantic references')
    args=parser.parse_args()
    if not args.allow_fixture_mutation:parser.error('Isolated synthetic fixture mutation must be explicit')
    try:
        state_path=Path(args.fixture_state).absolute()
        if state_path.resolve()!=Path(FIXTURE_STATE).resolve():
            raise ValueError('The fixture state must be the recorded state used by local/banking_fixture.py')
        fixture_state=json.loads(state_path.read_text(encoding='utf-8'))
        target=validate_fixture_target(fixture_state,args.api_base)
        tokens=load_tokens(args.tokens_file)
        clients=make_clients(args.api_base,tokens)
        identities={role:clients[role].call('GET','/api/me') for role in ('operator','reviewer','second')}
        preparation_identity=clients['builder'].call('GET','/api/me')
        validate_identities(identities,preparation_identity)
    except (OSError,ValueError,KeyError,json.JSONDecodeError,RuntimeError) as exc:
        parser.error(str(exc))
    suite=json.loads((ROOT/'banking/business_cases.json').read_text(encoding='utf-8'))
    case=next(c for c in suite['cases'] if c['appId']=='bank-sme-presign' and c['id'].endswith('complete-baseline'))
    output=new_output(args.output)
    report={'kind':'SME_TEMPORAL_HUMAN_CHAIN','createdAt':utc(),'classification':'SYNTHETIC_RSA_FIXTURE_NOT_KEYCLOAK_OR_CUSTOMER_ACCEPTANCE','realModelQualification':'NOT_RUN','expectedVersion':args.expected_version,'fixtureTarget':target,'requireAssembly':args.require_assembly,'cases':[],'passed':False}
    save(output/'sme-human-workflow.json',report)
    variants=['happy-path-with-role-and-schema-denials','unresolved-blocking-finding','changed-draft-invalidates-pending-review','missing-template-field-keeps-not-ready']
    if args.exercise_restart:variants.append('worker-restart-preserves-human-evidence')
    if set(args.case)-set(variants):parser.error('Unknown workflow case selection')
    if args.case:variants=[v for v in variants if v in args.case]
    report['scope']='PARTIAL' if args.case else 'FULL_SUITE'
    report['restartQualification']='PENDING_REAL_PROCESS_EXERCISE' if args.exercise_restart else 'NOT_RUN'
    for variant in variants:
        record=exercise(clients['operator'],clients['reviewer'],clients['second'],clients['builder'],case,args.timeout_seconds,variant,[identities['operator']['subject'],identities['reviewer']['subject'],identities['second']['subject']],args.expected_version,target['environmentId'],fixture_state,args.require_assembly)
        report['cases'].append(record);save(output/'sme-human-workflow.json',report)
        print(json.dumps({'caseId':variant,'passed':record['passed']},ensure_ascii=False),flush=True)
    report.update(finishedAt=utc(),passed=not args.case and all(c['passed'] for c in report['cases']),selectedCasesPassed=all(c['passed'] for c in report['cases']))
    if args.exercise_restart:report['restartQualification']='PASS' if next(c for c in report['cases'] if c['caseId']=='worker-restart-preserves-human-evidence')['passed'] else 'FAIL'
    save(output/'sme-human-workflow.json',report)
    print(json.dumps({'report':str(output/'sme-human-workflow.json'),'passed':report['passed']},ensure_ascii=False))
    if not report['selectedCasesPassed']:raise SystemExit(1)


if __name__=='__main__':main()
