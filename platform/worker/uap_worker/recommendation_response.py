"""Verified delivery stays authoritative when optional model explanation is rejected.

No selection, eligibility, ranking or retries are implemented here. Rejected model
text is retained as evidence; it never supplies product cards or business facts.
"""
from copy import deepcopy
import re
from .common import WorkerError, digest
from .narrative import verify_numbers

TOOLS=('bank.recommend.prepare','semantic.shacl.validate','strategy.rank','recommendation.deliver')
EXPLANATION_FAILURES=frozenset({'MODEL_TIMEOUT','MODEL_CALL_FAILED','MODEL_OUTPUT_EMPTY','MODEL_OUTPUT_INVALID','MODEL_OUTPUT_TRUNCATED','MODEL_OUTPUT_INCOMPLETE','MODEL_CITATIONS_INVALID','NARRATIVE_NUMBER_UNSUPPORTED'})


def numeric_view(value):
    # The shared verifier treats Chinese letters as word boundaries. Separate them
    # for this Chinese response contract so “收益999%” cannot evade the existing gate.
    if isinstance(value,str):return re.sub(r'[\u3400-\u9fff]',' ',value)
    if isinstance(value,dict):return {k:numeric_view(v) for k,v in value.items()}
    if isinstance(value,list):return [numeric_view(v) for v in value]
    return value


def gate_complete(tools):
    if [v.get('capabilityId') for v in tools]!=list(TOOLS) or any(v.get('status')!='COMPLETED' for v in tools):
        raise WorkerError('REQUIRED_TOOL_GATE_MISSING','实际核验工具链未全部完成，不能生成替代业务结果',409)
    value=tools[-1].get('result',{})
    state=value.get('state');items=value.get('product_indices')
    if state not in {'NEED_INPUT','NEED_DATA','NO_MATCH','RECOMMENDED'} or not isinstance(items,list) or len(items)>3 or any(not isinstance(x,dict) or not isinstance(x.get('product_id'),str) for x in items):
        raise WorkerError('RECOMMENDATION_RESPONSE_INVALID','原交付工具缺少有效状态或产品索引',502)
    if bool(items)!=(state=='RECOMMENDED'):
        raise WorkerError('RECOMMENDATION_RESPONSE_INVALID','原交付工具状态与产品索引矛盾',502)
    return value


def explanation_projection(tools):
    value=gate_complete(tools)
    keys=('state','mode','intent','candidateCount','confirmedCount','unknownCount','candidateScopeComplete','sourceRevision','businessApproval','summary')
    decision={k:deepcopy(value[k]) for k in keys if k in value}
    decision['product_indices']=[{k:deepcopy(p[k]) for k in ('product_id','product_share_id','kind','rank','score') if k in p} for p in value['product_indices']]
    decision['missingQuestions']=[q for q in value.get('missingQuestions',[])[:8] if isinstance(q,str) and len(q)<=500]
    return {'recommendation':decision,'toolReceipts':[{'citationId':'tool-'+str(n+1),'capabilityId':v['capabilityId'],'status':v['status'],'resultDigest':digest(v.get('result'))} for n,v in enumerate(tools)],'completeOriginalEvidencePreserved':True}


def verified_summary(value):
    state=value['state']
    if state=='NEED_INPUT':return '请补充本次计划金额、购买方式等尚未确认的信息，已确认内容会继续保留。'
    if state=='NEED_DATA':return '本次已核对您的需求，部分银行资料仍待核验，暂未形成可展示的推荐产品。您已提供的信息会继续保留。'
    if state=='NO_MATCH':return '本次在已核验范围内未找到符合当前条件的产品，可以调整需求后再查看。'
    count=len(value['product_indices']);text=f'已按本次条件核验并整理{count}款产品，详情和办理要求请查看下方产品卡片。'
    if value.get('candidateScopeComplete') is not True:text+='仍有候选资料待核实，仅展示当前已核验的范围。'
    return text+'这不代表购买、收益或授信审批。'


def checked_explanation(tools,narrative,error,citations):
    value=gate_complete(tools);data=explanation_projection(tools);rejected=deepcopy(narrative)
    if error is None:
        try:
            if not isinstance(narrative,dict) or not isinstance(narrative.get('summary'),str) or not narrative['summary'].strip() or not isinstance(narrative.get('citations'),list):
                raise WorkerError('MODEL_OUTPUT_INVALID','说明字段无效',502)
            if not narrative['citations'] or not set(narrative['citations']).issubset(set(citations)):
                raise WorkerError('MODEL_CITATIONS_INVALID','说明引用不属于原核验结果',502)
            verification=verify_numbers(numeric_view(narrative['summary']),numeric_view(data))
            return narrative['summary'],{'origin':'VALIDATED_MODEL_EXPLANATION','degraded':False,'businessState':value['state'],'numericValidation':verification,'toolResultDigest':digest(value),'projectionDigest':digest(data)}
        except WorkerError as failure:error=failure
    if not isinstance(error,WorkerError) or error.code not in EXPLANATION_FAILURES:raise error
    # This is not a successful model answer: rejected prose is sealed in evidence and explicitly marked.
    text=verified_summary(value)
    return text,{'origin':'DETERMINISTIC_VERIFIED_TOOL_RESULT','degraded':True,'businessState':value['state'],'reasonCode':error.code,'modelExplanationAccepted':False,'rejectedNarrative':rejected,'rejectedNarrativeDigest':digest(rejected) if rejected is not None else None,'toolResultDigest':digest(value),'projectionDigest':digest(data),'toolsReexecuted':False,'automaticModelRetry':False}
