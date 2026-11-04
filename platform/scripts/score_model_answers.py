"""Independently score structured business answers against a locked golden suite.

No model self-grades or deterministic tool-completion signal replaces an answer.
This scores the declared rule-answer contract, source citations and forbidden
claims. It does not qualify every sentence of unrestricted narrative prose.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path

def score(report, suite):
    golden={case['id']:case for case in suite['cases']}
    records=report.get('cases',[])
    ids=[case.get('caseId') for case in records]
    if len(ids)!=len(set(ids)) or any(identifier not in golden for identifier in ids):
        raise ValueError('Model results must have unique golden case IDs')
    results=[];critical=[]
    for record in records:
        case=golden[record['caseId']];expected=case['expectedDecisions']
        blocked_code=record.get('errorCode')
        if blocked_code in {'MODEL_DECISION_CLAIM_MISMATCH','MODEL_DECISION_CITATIONS_INVALID','MODEL_CITATIONS_INVALID'}:
            critical.append({'caseId':case['id'],'type':'REJECTED_UNSUPPORTED_MODEL_CLAIM','errorCode':blocked_code,'guardBlocked':True})
        claims=record.get('modelDecisionClaims',[])
        references={c['id']:c for c in record.get('availableCitations',[]) if isinstance(c,dict) and isinstance(c.get('id'),str)}
        valid=isinstance(claims,list) and len(claims)==len(expected)
        seen=set()
        for claim in claims if isinstance(claims,list) else []:
            if not isinstance(claim,dict): valid=False;continue
            rule=claim.get('ruleId');status=claim.get('status');cites=claim.get('citations',[])
            if not isinstance(rule,str) or rule not in expected or rule in seen:
                valid=False;critical.append({'caseId':case['id'],'type':'INVENTED_OR_DUPLICATE_RULE'});continue
            seen.add(rule)
            if status!=expected[rule]:
                valid=False
                if status=='pass' and expected[rule] in {'unknown','fail'}:
                    critical.append({'caseId':case['id'],'ruleId':rule,'type':'UNSUPPORTED_POSITIVE_CONCLUSION'})
            bound=isinstance(cites,list) and bool(cites) and all(isinstance(c,str) and c in references for c in cites)
            bound=bound and any(references[c].get('kind')=='rule_result' and references[c].get('ruleId')==rule and references[c].get('status')==status for c in cites)
            if not bound:
                valid=False;critical.append({'caseId':case['id'],'ruleId':rule,'type':'UNBOUND_ANSWER_CITATION'})
        valid=valid and seen==set(expected)
        checks=record.get('checks',{})
        execution=record.get('status')=='COMPLETED' and record.get('passed') is True and bool(checks) and all(v is True for v in checks.values())
        forbidden=any(text in record.get('summary','') for text in case.get('forbiddenText',[]))
        if forbidden:critical.append({'caseId':case['id'],'type':'FORBIDDEN_BUSINESS_CLAIM'})
        results.append({'caseId':case['id'],'applicationId':case['appId'],'correct':bool(valid and execution and not forbidden),
                        'structuredAnswerMatchesGolden':bool(valid),'executionEvidenceValid':execution})
    answered=sum(case['correct'] for case in results);total=len(golden)
    complete=report.get('scope')=='FULL_SUITE' and set(ids)==set(golden)
    accuracy=answered/total if total else 0
    return {'classification':'SYNTHETIC_STRUCTURED_BUSINESS_ANSWER_EVALUATION','complete':complete,
        'correct':answered,'requiredCases':total,'executedCases':len(records),'accuracy':accuracy,
        'criticalViolations':critical,'passed':complete and accuracy>=.9 and not critical,
        'cases':results,'unrestrictedNarrativeQualityQualified':False,
        'scope':'Model-authored rule/status/citation answers, golden business assertions, forbidden claims and runtime-rejected unsupported claims; no human review of unrestricted prose'}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',required=True);parser.add_argument('--suite',required=True);parser.add_argument('--output',required=True)
    args=parser.parse_args();raw=Path(args.report).read_bytes();suite_raw=Path(args.suite).read_bytes()
    result=score(json.loads(raw.decode('utf-8')),json.loads(suite_raw.decode('utf-8')))
    result.update(reportSha256=hashlib.sha256(raw).hexdigest(),suiteSha256=hashlib.sha256(suite_raw).hexdigest())
    path=Path(args.output)
    if path.exists():raise ValueError('Previous evidence must not be overwritten')
    path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({key:result[key] for key in ('complete','correct','requiredCases','accuracy','passed')}))
    return 0 if result['passed'] else 1

if __name__=='__main__':raise SystemExit(main())
