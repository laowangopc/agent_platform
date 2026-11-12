"""Customer-facing fields are a presentation of actual missing user inputs, never bank facts."""
from copy import deepcopy


RULES=[
 ('本金',{'field':'principal_requirement','label':'是否接受本金随市场波动？','type':'select','options':[{'value':'accept_fluctuation','label':'接受本金波动'},{'value':'no_loss','label':'不接受本金损失'}]}),
 ('首次购买',{'field':'purchase_stage','label':'本次是首次购买、追加购买还是赎回？','type':'select','options':[{'value':'initial','label':'首次购买'},{'value':'additional','label':'追加购买'},{'value':'redemption','label':'赎回'}]}),
 ('金额',{'field':'investment_amount','label':'计划投入金额（元）','type':'number','minimum':0.01,'maximum':90071992547409.9,'options':[]}),
 ('用途',{'field':'loan_purpose','label':'贷款用途','type':'select','options':[{'value':'consumption','label':'日常消费'},{'value':'decoration','label':'住房装修'},{'value':'business','label':'经营周转'},{'value':'other','label':'其他用途'}]}),
 ('多少个月',{'field':'term_months','label':'借款期限（月）','type':'number','minimum':1,'maximum':1200,'options':[]}),
 ('担保',{'field':'guarantee','label':'希望采用哪种担保方式？','type':'select','options':[{'value':'credit','label':'信用，无抵押'},{'value':'mortgage','label':'房产抵押'},{'value':'pledge','label':'权利质押'},{'value':'guarantee','label':'保证担保'}]}),
 ('理财产品还是个人贷款',{'field':'intent','label':'希望了解哪类产品？','type':'select','options':[{'value':'wealth','label':'理财产品'},{'value':'loan','label':'个人贷款'}]})
]


def followup_fields(questions):
    fields=[];seen=set()
    for index,question in enumerate(questions[:8] if isinstance(questions,list) else []):
        if not isinstance(question,str) or not 0<len(question)<=500:continue
        field=next((deepcopy(f) for match,f in RULES if match in question),{'field':'platform_question_'+str(index),'label':question,'type':'text','options':[]})
        if field['field'] in seen:field={'field':'platform_question_'+str(index),'label':question,'type':'text','options':[]}
        field['required']=True;seen.add(field['field']);fields.append(field)
    return fields


def customer_question(questions):
    labels=[f['label'] for f in followup_fields(questions)]
    if not labels:return '请说说本次希望办理的事项，我会继续帮您确认。'
    if len(labels)==1:return '还差一项信息：'+labels[0]
    return '请补充以下信息：\n'+'\n'.join('· '+q for q in labels)
