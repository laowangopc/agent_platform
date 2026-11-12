"""Understand short user replies with the preceding server-bound question; never infer bank facts."""
from copy import deepcopy
from .bank_intent import merge_extraction


def clarification_context(context):
    value=context.get('bankClarification',{})
    questions=value.get('questions',[]) if isinstance(value,dict) else []
    if not isinstance(questions,list):questions=[]
    return {'questions':[q for q in questions[:8] if isinstance(q,str) and 0<len(q)<=500]}


def contextual_extraction(previous,parsed,message,clarification):
    parsed=deepcopy(parsed)
    reply=(message or '').strip().rstrip('。！! .')
    affirmative={'是','是的','可以','接受','同意','yes','Yes'}
    negative={'否','不是','不可以','不接受','不能接受','不愿意','no','No'}
    if reply in affirmative|negative:
        questions=clarification_context({'bankClarification':clarification})['questions']
        # "Yes" does not select first purchase from a categorical question, or answer every question.
        parsed['intent']={};parsed['mode']=previous.get('mode','unknown')
        if len(questions)==1 and '本金' in questions[0] and '波动' in questions[0]:
            parsed['intent']['principal_requirement']='accept_fluctuation' if reply in affirmative else 'no_loss'
    return merge_extraction(previous,parsed,message)
