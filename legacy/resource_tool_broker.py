"""Loopback-only privileged launcher for named, offline UAP tool jobs; never accepts commands or paths."""
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import hashlib,hmac,json,os,re,subprocess,threading,time

ROOT=Path(os.environ['UAP_RESOURCE_JOBS']).resolve(strict=True)
RUNTIME=Path(os.environ['UAP_CONTROLLED_RUNTIME']).resolve(strict=True)
BASE_RUNTIME=Path(os.getenv('UAP_RESOURCE_BASE_RUNTIME',str(RUNTIME))).resolve(strict=True)
SOURCE=Path(os.environ['UAP_RESOURCE_TOOL_SOURCE']).resolve(strict=True)
TOKEN=os.environ['UAP_RESOURCE_BROKER_TOKEN'];IMAGE=os.environ['UAP_RESOURCE_IMAGE'];UID=os.environ['UAP_RESOURCE_UID']
assert re.fullmatch(r'sha256:[a-f0-9]{64}',IMAGE)
JOBS=re.compile(r'run_[a-f0-9]{32}_[a-f0-9]{8}');lock=threading.Semaphore(1)
TOOLS={'document.pdf.create','presentation.ppt-master.create','presentation.template.fill','diagram.drawio.create','template.qingjian.instantiate','workflow.openspec.validate'}
TOOLS.update({'data.table.validate','spreadsheet.report.create','web.accessibility.check'})

class Handler(BaseHTTPRequestHandler):
 def log_message(self,*args):pass
 def reply(self,status,value):raw=json.dumps(value,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
 def do_GET(self):
  if self.path=='/health':return self.reply(200,{'status':'UP','runtime':'uap-controlled-resources/v1','network':'none','tools':sorted(TOOLS)})
  self.reply(404,{'status':'NOT_FOUND'})
 def do_POST(self):
  if self.path!='/execute':return self.reply(404,{'status':'NOT_FOUND'})
  if not hmac.compare_digest(self.headers.get('Authorization','').encode(),('Bearer '+TOKEN).encode()):return self.reply(403,{'status':'FORBIDDEN'})
  try:
   length=int(self.headers.get('Content-Length','0'));assert 1<=length<=300;body=json.loads(self.rfile.read(length));assert set(body)=={'jobId'} and JOBS.fullmatch(body['jobId']);job_id=body['jobId'];folder=ROOT/job_id
   assert not folder.is_symlink() and folder.resolve(strict=True).parent==ROOT
   job_file=folder/'job.json';assert not job_file.is_symlink() and job_file.stat().st_size<=300000;job=json.loads(job_file.read_text());assert job['tool'] in TOOLS and re.fullmatch(r'run_[a-f0-9]{32}',job['runId'])
   result=folder/'result.json'
   if result.exists():return self.reply(200,json.loads(result.read_text()))
   name='yitong-uap-resource-'+job_id;dispatch=folder/'dispatch.json'
   if dispatch.exists():return self.reply(409,{'status':'UNKNOWN','code':'RESOURCE_RESULT_UNKNOWN','message':'Original dispatch exists; query the original run instead of resubmitting'})
   if not lock.acquire(blocking=False):return self.reply(429,{'status':'BUSY','code':'RESOURCE_CONCURRENCY_LIMIT'})
   try:
    with dispatch.open('x') as f:json.dump({'container':name,'image':IMAGE,'tool':job['tool'],'inputSha256':hashlib.sha256(job_file.read_bytes()).hexdigest()},f)
    manifest=json.loads((RUNTIME/'runtime-manifest.json').read_text());chrome=manifest['chrome']
    args=['docker','run','--rm','--name',name,'--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--pids-limit','256','--memory','1536m','--cpus','1.5','--shm-size','256m','--user',UID,'--tmpfs','/tmp:rw,nosuid,nodev,size=512m,mode=1777','-v',str(folder)+':/job:rw','-v',str(BASE_RUNTIME)+':/runtime:ro','-v',str(RUNTIME)+':/runtime-incremental:ro','-v',str(SOURCE)+':/tool-source:ro','-v','/opt/yitong-uap/full/toolchain/node-v24.11.1-linux-x64:/toolchain:ro','-e','RESOURCE_CHROME='+chrome,'-e','HOME=/tmp','--entrypoint','/opt/curated-python/bin/python',IMAGE,'/tool-source/resource_tool_runner.py']
    with (folder/'container.log').open('xb') as log:
     os.fchown(log.fileno(),*map(int,UID.split(':')))
     try:completed=subprocess.run(args,stdout=log,stderr=subprocess.STDOUT,timeout=220)
     except subprocess.TimeoutExpired:
      subprocess.run(['docker','stop','--time','5',name],capture_output=True,timeout=10);return self.reply(504,{'status':'UNKNOWN','code':'RESOURCE_RESULT_UNKNOWN','message':'Task exceeded execution window; original input and log retained'})
    if not result.is_file():return self.reply(500,{'status':'FAILED','code':'RESOURCE_NO_RECEIPT','message':'Tool process ended without a confirmed result'})
    return self.reply(200,json.loads(result.read_text()))
   finally:lock.release()
  except Exception:return self.reply(400,{'status':'FAILED','code':'RESOURCE_REQUEST_INVALID','message':'Invalid fixed job identity or task directory'})

if __name__=='__main__':ThreadingHTTPServer(('127.0.0.1',19450),Handler).serve_forever()
