"""Incremental data and accessibility tools; fixed inputs, no arbitrary URLs or files."""
TOOLS={'data.table.validate':('检查数据表内容','TEXT'),'spreadsheet.report.create':('制作并检查Excel报表','XLSX'),'web.accessibility.check':('检查静态页面无障碍','HTML')}
SCALAR={'type':['string','number','boolean','null']}
NAME={'type':'string','pattern':'^[A-Za-z][A-Za-z0-9_]{0,39}$'}
def obj(properties,required):return {'type':'object','additionalProperties':False,'properties':properties,'required':required}
def array(items,maximum,minimum=1):return {'type':'array','minItems':minimum,'maxItems':maximum,'items':items}
CONSTRAINTS=obj({'required':{'type':'boolean'},'unique':{'type':'boolean'},'minimum':{'type':'number'},'maximum':{'type':'number'},'minLength':{'type':'integer','minimum':0,'maximum':500},'maxLength':{'type':'integer','minimum':0,'maximum':500},'enum':array(SCALAR,30)},[])
TABLE_SCHEMA=obj({'fields':array(obj({'name':NAME,'title':{'type':'string','minLength':1,'maxLength':60},'type':{'type':'string','enum':['string','integer','number','date','boolean']},'constraints':CONSTRAINTS},['name','type']),12),'primaryKey':array(NAME,3)},['fields'])
ROWS=array({'type':'object','minProperties':1,'maxProperties':12,'additionalProperties':{'anyOf':[{'type':'string','maxLength':500},{'type':'number','minimum':-1000000000,'maximum':1000000000},{'type':'boolean'},{'type':'null'}]}},200)
TABLE_INPUT=obj({'title':{'type':'string','minLength':1,'maxLength':100},'schema':TABLE_SCHEMA,'rows':ROWS},['title','schema','rows'])
def schema(ident):
 if ident=='web.accessibility.check':return obj({'title':{'type':'string','minLength':1,'maxLength':100},'html':{'type':'string','minLength':1,'maxLength':60000},'css':{'type':'string','maxLength':20000}},['title','html'])
 if ident=='spreadsheet.report.create':return obj({**TABLE_INPUT['properties'],'aggregateFields':array(NAME,12,0)},TABLE_INPUT['required'])
 return TABLE_INPUT
def validate(ident,value):
 if ident=='web.accessibility.check':return
 from .store import MVPError
 fields=value['schema']['fields'];names=[f['name'] for f in fields]
 if len(set(names))!=len(names):raise MVPError('TOOL_INPUT_INVALID','数据列编号不能重复',422)
 if set(value['schema'].get('primaryKey',[]))-set(names):raise MVPError('TOOL_INPUT_INVALID','主键必须引用本次数据列',422)
 numeric={f['name'] for f in fields if f['type'] in {'integer','number'}}
 if set(value.get('aggregateFields',[]))-numeric:raise MVPError('TOOL_INPUT_INVALID','合计列只能选择本次明确声明的数值列',422)
 for row in value['rows']:
  if set(row)-set(names):raise MVPError('TOOL_INPUT_INVALID','数据行包含未声明的列',422)
