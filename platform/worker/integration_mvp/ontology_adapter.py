"""Source-bound ontology adaptation and explicit function-input provenance."""
from __future__ import annotations

from copy import deepcopy
from decimal import InvalidOperation
import hashlib
import json
from pathlib import Path

from . import ontology_functions as functions
from .store import MVPError

MISSING = object()
BANK_RESPONSE_ADAPTER = 'bank-acceptance-customer-v1-source-adapter-v1'


def transform_source(value,operation):
    """Closed transform vocabulary; arbitrary expressions are never evaluated."""
    if operation in (None,'identity'):return value
    if operation in {'minor-to-major','basis-points-to-percent'}:
        return str(functions.number(value)/100)
    if operation=='sum-minor-to-major':
        return str(sum((functions.number(item) for item in value),functions.number(0))/100)
    if operation=='business-date':
        if value in {'长期','长期有效','永久'}:return '长期'
        return functions.calendar(value).isoformat()
    if operation=='resolution-role':
        roles={'董事会':'董事会决议','股东会':'股东会决议','法定代表人':'法定代表人决定','执行董事':'执行董事决定'}
        return roles.get(value,value)
    raise ValueError('不支持的来源转换')


def bank_facts_from_snapshot(payload,expected,response_revision=None,selection=None):
    """A conservative partial mapping transcribed from original data_api.py.

    No first-row/latest fallback. A caller must provide the observed revision;
    absence of a source field or an unambiguous selection leaves the fact absent.
    Source names are never converted into party IDs. Missing inputs are data gaps,
    not missing function implementations.
    """
    selection=selection or {}
    if not isinstance(payload,dict) or payload.get('schemaVersion')!='bank-acceptance-customer/v1':
        raise MVPError('BANK_SNAPSHOT_SCHEMA_MISMATCH','快照不是已明确适配的业务输入版本')
    scope=payload.get('reportScope',{});business=payload.get('businessData',{})
    if not isinstance(scope,dict) or not isinstance(business,dict) or not isinstance(selection,dict):
        raise MVPError('BANK_SNAPSHOT_SCHEMA_MISMATCH','快照范围、业务数据或显式选择不是对象')
    applications=business.get('applications',[])
    if (not isinstance(expected,dict) or not all(expected.get(key) is not None for key in ('customerId','applicationId','revision'))
            or str(response_revision)!=str(expected['revision']) or response_revision is None
            or scope.get('customerId')!=expected['customerId'] or scope.get('applicationIds')!=[expected['applicationId']]
            or not isinstance(applications,list) or len(applications)!=1 or not isinstance(applications[0],dict) or applications[0].get('applicationId')!=expected['applicationId']):
        raise MVPError('BANK_SNAPSHOT_IDENTITY_MISMATCH','快照客户、申请或实际响应修订号与本次固定请求不一致')
    app=applications[0];prefix='businessData.applications.0.'
    facts,sources,gaps={},{},[]
    def put(target,path,operation='identity'):
        value=lookup(payload,path)
        if value is MISSING or value is None:return
        transformed=transform_source(value,operation)
        assign(facts,target,transformed)
        sources[target]={'sourcePath':path,'transform':operation,'sourceDefinition':BANK_RESPONSE_ADAPTER,
                         'schemaVersion':payload['schemaVersion'],'observedRevision':str(response_revision)}
    def choose(collection,choice=None,key='id'):
        rows=app.get(collection,[])
        if not isinstance(rows,list):gaps.append({'collection':collection,'reason':'NOT_A_LIST'});return None
        matches=[(index,row) for index,row in enumerate(rows) if isinstance(row,dict) and (choice is None or row.get(key)==choice)]
        if len(matches)!=1:
            gaps.append({'collection':collection,'reason':'MISSING_OR_AMBIGUOUS','requiredSelection':collection+' selector'});return None
        return prefix+collection+'.'+str(matches[0][0])+'.'
    for target,path,operation in (
        ('context.asOfDate','reportScope.asOf','business-date'),
        ('acceptanceBusiness.applicantRef','businessData.customer.id','identity'),
        ('acceptanceBusiness.payeeRef',prefix+'application.payeeId','identity'),
        ('acceptanceBusiness.billAmount',prefix+'application.billAmount.amountMinor','minor-to-major'),
        ('acceptanceBusiness.marginRatio',prefix+'application.marginRatioBp','basis-points-to-percent'),
        ('acceptanceBusiness.applicationSignDate',prefix+'application.submittedAt','business-date'),
        ('acceptanceBusiness.dueDate',prefix+'application.maturityDate','business-date'),
        ('marginDeposit.depositAmount',prefix+'margin.depositedAmount.amountMinor','minor-to-major')):
        put(target,path,operation)
    applicant=choose('parties',expected['customerId'])
    if applicant:
        put('customer.licenseExpiryDate',applicant+'licenseExpiresOn','business-date')
        put('customer.establishedDate',applicant+'foundedOn','business-date')
    for collection,selector,field_map in (
        ('contracts','contractId',{'tradeContract.contractAmount':('amount.amountMinor','minor-to-major'),
          'tradeContract.signDate':('signedOn','business-date'),'tradeContract.contractExpiryDate':('validUntil','business-date')}),
        ('articles','articleId',{'customer.charterAuthority':('decisionBody','identity')}),
        ('corporateResolutions','resolutionId',{'internalResolution.resolutionType':('body','resolution-role'),
          'internalResolution.signerName':('signer','identity')}),
        ('authorizations','authorizationId',{'authorizationLetter.authorizationExpiryDate':('validUntil','business-date')}),
        ('bills','billId',{'acceptanceBusiness.draftIssueDate':('issuedOn','business-date')}),
        ('logistics','evidenceId',{'tradeEvidence.evidenceDate':('deliveredOn','business-date')})):
        chosen=choose(collection,selection.get(selector))
        if chosen:
            for target,(field,operation) in field_map.items():put(target,chosen+field,operation)
    invoices=app.get('invoices') or []
    if not isinstance(invoices,list):raise MVPError('BANK_SNAPSHOT_SCHEMA_MISMATCH','发票明细不是数组')
    if selection.get('invoiceAggregation')=='sum-contract':
        contract_id=selection.get('contractId')
        contracts=app.get('contracts') or []
        if contract_id is None and isinstance(contracts,list) and len(contracts)==1 and isinstance(contracts[0],dict):contract_id=contracts[0].get('id')
        included=[(index,row) for index,row in enumerate(invoices) if isinstance(row,dict) and row.get('contractId')==contract_id] if contract_id else []
        paths=[prefix+'invoices.'+str(index)+'.amount.amountMinor' for index,row in included]
        amounts=[lookup(payload,path) for path in paths]
        if paths and all(value is not MISSING and value is not None for value in amounts):
            assign(facts,'invoice.invoiceAmount',transform_source(amounts,'sum-minor-to-major'))
            sources['invoice.invoiceAmount']={'sourcePaths':paths,'transform':'sum-minor-to-major','sourceDefinition':BANK_RESPONSE_ADAPTER,
                'aggregationPolicy':'explicit-sum-contract','contractId':contract_id,'observedRevision':str(response_revision)}
        else:gaps.append({'target':'invoice.invoiceAmount','reason':'INCOMPLETE_EXPLICIT_CONTRACT_INVOICE_SET'})
    invoice=choose('invoices',selection.get('invoiceId'))
    if invoice:
        if selection.get('invoiceAggregation')!='sum-contract':put('invoice.invoiceAmount',invoice+'amount.amountMinor','minor-to-major')
        put('invoice.issueDate',invoice+'issuedOn','business-date')
    financial=choose('financials',selection.get('financialPeriod'),key='period')
    if financial:
        for target,field in {'totalAssets':'assets','totalLiabilities':'liabilities','equityTotal':'equity',
                'currentAssetsTotal':'currentAssets','currentLiabilitiesTotal':'currentLiabilities','cashBalance':'cash',
                'operatingCashFlowNet':'operatingCashFlow','revenue':'revenue','operatingProfit':'operatingProfit',
                'netProfit':'netProfit'}.items():put('financialStatement.'+target,financial+field+'.amountMinor','minor-to-major')
    return facts,sources,gaps


def lookup(value, path):
    for part in str(path).split('.'):
        if isinstance(value,list) and part.isdigit() and int(part)<len(value):
            value=value[int(part)]
            continue
        if not isinstance(value, dict) or part not in value:
            return MISSING
        value = value[part]
    return value


def assign(value, path, result):
    pieces = str(path).split('.')
    for part in pieces[:-1]:
        if part not in value or not isinstance(value[part], dict):
            value[part] = {}
        value = value[part]
    value[pieces[-1]] = result


def verify_package(config, path_converter=Path):
    package = config.get('package')
    if not package:
        return {'status':'CONFIGURATION_ONLY','sourceType':'versioned-configuration', 'verifiedFiles':0}
    root = path_converter(package.get('originalRoot', '')).resolve()
    inventory = package.get('files')
    if not root.is_dir() or not isinstance(inventory,list) or not inventory:
        raise MVPError('ONTOLOGY_PACKAGE_MISSING','固定本体原件不可用，请重新导入明确版本')
    verified = {}
    for item in inventory:
        relative = item.get('path') if isinstance(item,dict) else None
        if not isinstance(relative,str) or not relative or Path(relative).is_absolute() or '\\' in relative:
            raise MVPError('ONTOLOGY_PACKAGE_PATH_INVALID','本体原件清单路径无效')
        candidate = root/relative
        if '..' in Path(relative).parts or candidate.is_symlink() or not candidate.resolve().is_relative_to(root):
            raise MVPError('ONTOLOGY_PACKAGE_PATH_INVALID','本体原件路径超出固定目录')
        current = root
        for part in Path(relative).parts:
            current = current/part
            if current.is_symlink() or (hasattr(current,'is_junction') and current.is_junction()):
                raise MVPError('ONTOLOGY_PACKAGE_PATH_INVALID','本体原件不能通过链接替换')
        try:
            body = candidate.read_bytes()
        except OSError as exc:
            raise MVPError('ONTOLOGY_PACKAGE_CHANGED','本体原件缺失或不可读，已停止执行') from exc
        digest = hashlib.sha256(body).hexdigest()
        if digest != item.get('sha256') or len(body) != item.get('bytes'):
            raise MVPError('ONTOLOGY_PACKAGE_CHANGED','本体原件摘要或大小已变更，已停止执行')
        if relative in verified:
            raise MVPError('ONTOLOGY_PACKAGE_PATH_INVALID','本体原件清单包含重复路径')
        verified[relative] = {'path':relative,'sha256':digest,'bytes':len(body)}
    digest = hashlib.sha256(json.dumps(verified,sort_keys=True).encode()).hexdigest()
    if package.get('packageDigest') and digest != package['packageDigest']:
        raise MVPError('ONTOLOGY_PACKAGE_CHANGED','本体原件总摘要与固定版本不一致')
    return {'status':'VERIFIED','sourceType':'actual-package-files','verifiedFiles':len(verified),
            'packageDigest':digest,'files':list(verified.values())}


def mappings(config):
    return {**functions.compile_mappings(config.get('functions', []), config.get('rules', [])),
            **config.get('functionMappings', {})}


def function_support(function, mapping=None):
    digest = functions.declaration_digest(function)
    ready = functions.supported(function) and isinstance(mapping,dict) and (
        mapping.get('implementationId') == functions.VERSION+'/'+function['functionId']
        and mapping.get('declarationDigest') == digest)
    return {'functionId':function.get('functionId',function.get('id')), 'declaredStatus':function.get('status','unknown'),
            'status':'IMPLEMENTED' if ready else ('DESIGNED' if function.get('status') == 'designed' else 'UNSUPPORTED'),
            'declarationDigest':digest, 'implementationId':functions.VERSION+'/'+function.get('functionId','') if ready else None,
            'executionEvidence':False}


def execute_function(function, mapping, arguments, facts):
    fid = function.get('functionId',function.get('id'))
    support = function_support(function,mapping)
    result = {**support,'value':None,'outputs':{},'fieldEvidence':[], 'sourceEvidence':{
        'declarationDigest':support['declarationDigest'], 'definitionSource':'versioned functions.json declaration',
        'implementationId':support['implementationId'],
        'implementationSha256':hashlib.sha256(Path(functions.__file__).read_bytes()).hexdigest(),
        'inputMapping':deepcopy(mapping), 'businessApproval':'NOT_ASSERTED'}}
    if support['status'] != 'IMPLEMENTED':
        result['reason'] = '没有与本次固定函数声明完全匹配的已安装执行器'
        return result
    explicit = arguments.get('functionInputs',{}).get(fid,{}) if isinstance(arguments.get('functionInputs',{}),dict) else {}
    if arguments.get('functionId') == fid:
        explicit = {**explicit,**arguments.get('inputs',{})} if isinstance(arguments.get('inputs',{}),dict) else explicit
    values = {}
    for name, path in mapping.get('inputPaths',{}).items():
        constant=mapping.get('constants',{}).get(name)
        if constant is not None and arguments.get('functionId') != fid:
            supplied=explicit.get(name,lookup(facts,path))
            if supplied is not MISSING and supplied is not None and supplied!=constant['value']:
                result.update(status='ERROR',reason='函数输入不能改写固定版本的参数：'+name)
                return result
            value,source=constant['value'],'versioned-function-mapping.constant'
        elif name in explicit:
            value,source = explicit[name],'arguments.inputs.'+name if arguments.get('functionId') == fid else 'arguments.functionInputs.'+fid+'.'+name
        else:
            value,source = lookup(facts,path),'arguments.facts.'+path
            if value is MISSING and name in mapping.get('constants',{}):
                constant = mapping['constants'][name]
                value,source = constant['value'], 'versioned-function-mapping.constant'
        if value is MISSING:
            continue
        values[name] = value
        result['fieldEvidence'].append({'input':name,'fieldPath':path,'value':value,'source':source,
                                       'origin':arguments.get('_verifiedFactSources',{}).get(path,arguments.get('_verifiedFactSources',{}).get('*')) if source.startswith('arguments.facts.') else None,
                                       'constantSource':mapping.get('constants',{}).get(name) if source.endswith('.constant') else None})
    # An additional explicit charter signatory is required for personal names;
    # it is not invented from the name or from the model's interpretation.
    extra = explicit.get('章程要求签署人',lookup(facts,'functionInputs.'+str(fid)+'.章程要求签署人'))
    if fid == 'FN-7' and extra is not MISSING:
        values['章程要求签署人'] = extra
        result['fieldEvidence'].append({'input':'章程要求签署人','value':extra,'source':'explicit-function-input'})
    try:
        value = functions.compute(fid,values)
        result.update(status='COMPUTED',value=value,executionEvidence=True,
                      outputs={path:value for path in mapping.get('outputPaths',[])})
    except functions.FunctionInputMissing as exc:
        result.update(status='MISSING_FACTS',missingInputs=exc.names,reason='缺少明确输入，未将未知当作不通过或通过')
    except (ValueError,TypeError,KeyError,InvalidOperation,OverflowError) as exc:
        result.update(status='ERROR',reason=str(exc))
    return result


def verify_fact_sources(store,run,arguments):
    """Check source pointers against this run; a caller cannot attest itself by a label."""
    claims=arguments.get('factSources',{})
    if not isinstance(claims,dict) or not claims:return {}
    facts=arguments.get('facts',{})
    verified={}
    captures=None
    for target,claim in claims.items():
        if not isinstance(claim,dict):continue
        proof={**claim,'verified':False,'verification':'UNVERIFIED_CALLER_REFERENCE'}
        if claim.get('source')=='explicit-current-request-input':
            original=lookup(run,claim.get('path',''))
            if original is not MISSING and original==facts:
                proof.update(verified=True,verification='MATCHED_FROZEN_CURRENT_REQUEST')
        elif claim.get('source')=='captured-http':
            if captures is None:
                from .skill_runtime import capture_http_events
                captures=capture_http_events(store.events(run['runId']))
            for captured in captures:
                if (captured.get('originalEventId')!=claim.get('eventId') or captured.get('originalSpanId')!=claim.get('spanId')
                        or claim.get('sourceRunId')!=run['runId'] or captured.get('captureRedacted')
                        or captured.get('captureCompleteness')!='COMPLETE'):
                    continue
                paths=claim.get('sourcePaths')
                observed=[lookup(captured.get('response'),path) for path in paths] if isinstance(paths,list) else lookup(captured.get('response'),claim.get('sourcePath',''))
                actual=lookup(facts,target)
                digest=hashlib.sha256(json.dumps(captured['response'],ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
                if observed is MISSING or isinstance(observed,list) and any(value is MISSING for value in observed):continue
                try:observed=transform_source(observed,claim.get('transform','identity'))
                except (ValueError,TypeError,InvalidOperation):continue
                if actual is not MISSING and observed==actual and digest==claim.get('responseDigest',{}).get('value'):
                    proof.update(verified=True,verification='MATCHED_CURRENT_RUN_HTTP_VALUE_AND_DIGEST')
                    break
        verified[target]=proof
    return verified
