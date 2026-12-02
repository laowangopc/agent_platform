"""Versioned deterministic strategy execution. Weight changes are domain data."""
from __future__ import annotations
from decimal import Decimal,InvalidOperation
import re
from .common import WorkerError,digest

METRICS={'document_available','risk_headroom','purpose_match','credit_path','yield_score','term_match'}
# Marketing or sales-priority signals are not customer utility and may never enter the score.
NON_UTILITY_METRICS={'marketing_priority'}
DIVERSITY_KEYS={'issuer_id','product_family'}

def validate_diversity(rows):
    if not isinstance(rows,list) or not 1<=len(rows)<=2:raise WorkerError('STRATEGY_INVALID','多样性约束数量无效',422)
    seen=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'key','maxPerKey','missing'} or row['key'] not in DIVERSITY_KEYS or row['key'] in seen:raise WorkerError('STRATEGY_INVALID','多样性约束字段无效',422)
        if isinstance(row['maxPerKey'],bool) or row['maxPerKey'] not in {1,2,3} or row['missing'] not in {'exclude','ignore'}:raise WorkerError('STRATEGY_INVALID','多样性约束上限或缺值处理无效',422)
        seen.add(row['key'])

def validate_policy(policy):
    if not isinstance(policy,dict) or set(policy)-{'id','version','baseScore','components','topK','dedupe','tieBreakers','classification','diversityConstraints'}:raise WorkerError('STRATEGY_INVALID','排序策略含未支持字段',422)
    if not policy.get('id') or not policy.get('version') or policy.get('topK') not in {1,2,3} or policy.get('dedupe') not in {'registered_product','product'}:raise WorkerError('STRATEGY_INVALID','排序策略版本、数量或去重配置无效',422)
    rows=policy.get('components');seen=set()
    if not isinstance(rows,list) or not 1<=len(rows)<=16:raise WorkerError('STRATEGY_INVALID','排序维度数量无效',422)
    for row in rows:
        if isinstance(row,dict) and row.get('metric') in NON_UTILITY_METRICS:raise WorkerError('STRATEGY_INVALID','营销指标不得计入客户效用分',422)
        if set(row)!={'metric','weight','missing'} or row['metric'] not in METRICS or row['metric'] in seen or row['missing'] not in {'zero','exclude'}:raise WorkerError('STRATEGY_INVALID','排序维度或缺值处理无效',422)
        seen.add(row['metric'])
        try:w=Decimal(str(row['weight']))
        except InvalidOperation:raise WorkerError('STRATEGY_INVALID','排序权重不是有效十进制数',422) from None
        if not w.is_finite() or w<0 or w>1000:raise WorkerError('STRATEGY_INVALID','排序权重超出允许范围',422)
    if 'diversityConstraints' in policy:validate_diversity(policy['diversityConstraints'])
    if policy.get('tieBreakers')!=['fee_description','cash_available_at','product_id']:raise WorkerError('STRATEGY_INVALID','需要明确且稳定的同分处理顺序',422)
    try:base=Decimal(str(policy.get('baseScore','0')))
    except InvalidOperation:raise WorkerError('STRATEGY_INVALID','基础分无效',422) from None
    if not base.is_finite() or abs(base)>1000:raise WorkerError('STRATEGY_INVALID','基础分超出允许范围',422)

def validate_config(config):
    """A whole strategy configuration (id, version, profiles, rollout); returns its canonical digest. Used by the
    strategy registry (/strategies/validate) before a version can be registered, and by the package build helper."""
    if not isinstance(config,dict) or set(config)-{'id','version','profiles','rollout'}:raise WorkerError('STRATEGY_INVALID','策略配置含未支持字段',422)
    if not isinstance(config.get('id'),str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}',config['id']) or not isinstance(config.get('version'),str) or not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)',config['version']):raise WorkerError('STRATEGY_INVALID','策略标识或版本无效',422)
    profiles=config.get('profiles')
    if not isinstance(profiles,dict) or not profiles:raise WorkerError('STRATEGY_INVALID','策略没有任何排序配置',422)
    for policy in profiles.values():validate_policy(policy)
    rollout=config.get('rollout',{})
    if not isinstance(rollout,dict) or set(rollout)-{'percent','cohort'}:raise WorkerError('STRATEGY_ROLLOUT_INVALID','灰度设置含未支持字段',422)
    percent=rollout.get('percent',0)
    if isinstance(percent,bool) or not isinstance(percent,int) or not 0<=percent<=100 or not isinstance(rollout.get('cohort',''),str):raise WorkerError('STRATEGY_ROLLOUT_INVALID','灰度比例无效',422)
    return digest(config)

def select_policy(config,mode,context):
    profiles=config.get('profiles',{});rollout=config.get('rollout',{})
    baseline=profiles.get(mode);candidate=profiles.get(mode+'-candidate')
    if baseline is None:raise WorkerError('STRATEGY_MODE_MISSING','未配置当前业务方向的排序策略',422)
    percent=rollout.get('percent',0)
    if isinstance(percent,bool) or not isinstance(percent,int) or not 0<=percent<=100:raise WorkerError('STRATEGY_ROLLOUT_INVALID','灰度比例无效',422)
    bucket=int(digest([context.get('tenantId'),context.get('subject'),config['id'],rollout.get('cohort','')])[:8],16)%100
    active=candidate if candidate and bucket<percent else baseline;validate_policy(active)
    return active,{'bucket':bucket,'percent':percent,'cohort':rollout.get('cohort',''),'selected':'candidate' if active is candidate else 'baseline','strategyId':active['id'],'strategyVersion':active['version'],'strategyDigest':digest(active),'configDigest':digest(config)}

def rank(candidates,policy):
    """Rank every compliance-passed candidate. product_indices is the top K; ranked is the full ranking; notRanked gives
    a reason code for every candidate left out. excluded keeps its original meaning (missing inputs before the top K filled)."""
    validate_policy(policy);rows=[];excluded=[];not_ranked=[]
    for item in candidates:
        if item.get('compliancePassed') is not True:raise WorkerError('STRATEGY_COMPLIANCE_REQUIRED','排序只接受实际校验通过的候选',403)
        score=Decimal(str(policy.get('baseScore','0')));parts=[];missing=False
        for component in policy['components']:
            value=item.get('metrics',{}).get(component['metric'])
            if value is None:
                if component['missing']=='exclude':missing=True
                number=Decimal(0)
            else:
                try:number=Decimal(str(value))
                except InvalidOperation:raise WorkerError('STRATEGY_METRIC_INVALID','策略输入不是有效十进制数',422) from None
                if not number.is_finite() or abs(number)>1000000:raise WorkerError('STRATEGY_METRIC_INVALID','策略输入超出范围',422)
            contribution=number*Decimal(str(component['weight']));score+=contribution
            parts.append({'metric':component['metric'],'value':None if value is None else str(number),'weight':str(component['weight']),'contribution':str(contribution),'missingPolicy':component['missing']})
        if missing:
            excluded.append({'product_id':item['product_id'],'reason':'RANKING_METRIC_MISSING'});not_ranked.append({'product_id':item['product_id'],'reason':'RANKING_METRIC_MISSING'});continue
        rows.append((score,item,parts))
    rows.sort(key=lambda row:(-row[0],not row[1].get('fee_description'),row[1].get('cash_available_at') or '9999',row[1]['product_id']))
    constraints=policy.get('diversityConstraints',[]);seen={};counts={};ranked=[]
    for score,item,parts in rows:
        pid=item['product_id'];key=item.get('registration_id') if policy['dedupe']=='registered_product' else pid
        if not key:
            if len(ranked)<policy['topK']:excluded.append({'product_id':pid,'reason':'DEDUPE_ID_MISSING'})
            not_ranked.append({'product_id':pid,'reason':'DEDUPE_ID_MISSING'});continue
        if key in seen:not_ranked.append({'product_id':pid,'reason':'DUPLICATE','duplicateOf':seen[key]});continue
        blocked=None
        for rule in constraints:
            value=item.get(rule['key'])
            if value is None or value=='':
                if rule['missing']=='exclude':blocked={'product_id':pid,'reason':'DIVERSITY_KEY_MISSING','constraintKey':rule['key']};break
            elif counts.get((rule['key'],value),0)>=rule['maxPerKey']:blocked={'product_id':pid,'reason':'DIVERSITY_LIMIT','constraintKey':rule['key']};break
        if blocked:not_ranked.append(blocked);continue
        seen[key]=pid
        for rule in constraints:
            value=item.get(rule['key'])
            if value is not None and value!='':counts[(rule['key'],value)]=counts.get((rule['key'],value),0)+1
        ranked.append({'product_id':pid,'product_share_id':item.get('product_share_id'),'kind':item['kind'],'rank':len(ranked)+1,'score':str(score),'scoreComponents':parts,'dedupeKey':key})
    return {'product_indices':ranked[:policy['topK']],'ranked':ranked,'notRanked':not_ranked,'excluded':excluded,'evaluatedCount':len(candidates),'strategyId':policy['id'],'strategyVersion':policy['version'],'strategyDigest':digest(policy)}
