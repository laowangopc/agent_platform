"""Collect measured acceptance and immutable artifact evidence from the actual release."""
import datetime,hashlib,json,pathlib,sys,urllib.request
from verify_full_platform import api,save,BASE,PRIVATE,WORK,opener

tasks=api('/collaboration/projects/collaboration-live-pilot/tasks')
save('FINAL-TASKS.json',tasks)
rows=[];histories=[]
for task in tasks:
 if task['status']!='SUCCEEDED':raise RuntimeError('Pilot is not complete: '+task['type']+' '+task['status'])
 events=api('/collaboration/tasks/'+task['id']+'/events');save('events-'+task['id']+'.json',events)
 current=[event for event in events if event['runId']==task['runId']]
 model=[event['data'] for event in current if event['type']=='model.completed']
 if not model or any(event.get('status')!='SUCCEEDED' for event in model):raise RuntimeError('Missing actual model completions')
 members=task['result'].get('roster',[]);members=[m for m in members if m['role']!='lead']
 if len(members)<2:raise RuntimeError('Missing actual Team members')
 files=[]
 for f in task['reportFiles']:
  if f['runId']!=task['runId']:raise RuntimeError('Historical file mixed into current delivery')
  token=json.loads((PRIVATE/'browser-session.json').read_text())['access_token']
  request=urllib.request.Request(BASE+f['downloadPath'][4:],headers={'Authorization':'Bearer '+token})
  with opener.open(request,timeout=20) as response:raw=response.read()
  if hashlib.sha256(raw).hexdigest()!=f['sha256'] or len(raw)!=f['bytes']:raise RuntimeError('Actual download digest/size mismatch')
  if f['name'].endswith('.json'):json.loads(raw)
  path=WORK/'artifacts'/task['type']/task['runId']/f['name'];path.parent.mkdir(parents=True,exist_ok=True);path.write_bytes(raw)
  files.append({**f,'localPath':str(path),'downloadVerified':True})
 for h in task['runHistory']:
  old=api('/collaboration/tasks/'+task['id']+'/runs/'+h['runId']);save('history-'+h['runId']+'.json',old)
  if old['status']!=h['status']:raise RuntimeError('Historical status mismatch')
  histories.append({'taskId':task['id'],'runId':old['runId'],'status':old['status'],'files':len(old['reportFiles'])})
 counts={}
 for event in current:
  if event['type']=='dsh.tool/call':
   name=event['data']['event']['data']['name'];counts[name]=counts.get(name,0)+1
 rows.append({'type':task['type'],'taskId':task['id'],'status':task['status'],'runId':task['runId'],'rootSessionId':task['rootSessionId'],'modelCalls':len(model),'usage':{'inputTokens':sum(m['usage'].get('prompt_tokens',0) for m in model),'outputTokens':sum(m['usage'].get('completion_tokens',0) for m in model),'totalTokens':sum(m['usage'].get('total_tokens',0) for m in model)},'actualToolCalls':counts,'members':members,'files':files,'summary':task['result']['summary'],'reviewReceipt':task['result'].get('reviewReceipt'),'browserExecutionByAgent':False})
save('REAL-MODEL-ACCEPTANCE.json',{'recordedAt':datetime.datetime.now(datetime.timezone.utc).isoformat(),'status':'PASS','classification':'REAL_MODEL_TECHNICAL_VALIDATION_WITH_SYNTHETIC_PROJECT_INPUTS','tasks':rows,'historicalRuns':histories,'formalBusinessAcceptance':False})
print(json.dumps({'status':'PASS','tasks':[{'type':r['type'],'runId':r['runId'],'modelCalls':r['modelCalls'],'files':len(r['files'])} for r in rows],'historicalRunsVerified':len(histories)},ensure_ascii=False))
