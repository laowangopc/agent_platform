"""Independent expected values, never passed to the agent input."""
from .adapter import at

def score(gold,job):
    if gold.get('status')!='CONFIRMED': return {'eligible':False,'reason':'标准答案待复核','correct':False,'checks':[]}
    report=job.get('observations') or {}
    delivered=job['state']=='COMPLETED' and bool(job.get('report_digest'))
    checks=[]
    if gold.get('disposition') is not None:
        checks.append({'field':'disposition','expected':gold['disposition'],'actual':report.get('disposition'),'correct':delivered and report.get('disposition')==gold['disposition']})
    if gold.get('riskCodes') is not None:
        actual=report.get('riskCodes',[])
        checks.append({'field':'riskCodes','expected':gold['riskCodes'],'actual':actual,'correct':delivered and report.get('riskListObservable') is True and sorted(actual)==sorted(gold['riskCodes'])})
    for key,value in gold.get('facts',{}).items():
        actual=at(report,'facts.'+key)
        checks.append({'field':'facts.'+key,'expected':value,'actual':actual,'correct':delivered and actual==value})
    return {'eligible':bool(checks),'correct':bool(checks) and all(c['correct'] for c in checks),'checks':checks,'reason':None if delivered else '执行失败、结果未知或报告缺失计入分母'}

def summarize(results):
    eligible=[r for r in results if r['score']['eligible']]
    correct=sum(r['score']['correct'] for r in eligible)
    return {'total':len(results),'eligible':len(eligible),'pending':len(results)-len(eligible),'correct':correct,
            'accuracy':round(correct*100/len(eligible),2) if eligible else None,
            'failedOrMissing':sum(r['state']!='COMPLETED' for r in results),
            'scope':'仅依据本批次独立标准答案；合成模板样例不代表银行制度或业务质量达标'}
