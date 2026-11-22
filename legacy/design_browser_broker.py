"""Loopback job broker. Only bounded UAP-owned static bundles enter an unnetworked container."""
from __future__ import annotations
import concurrent.futures,hmac,json,os,pathlib,re,subprocess,threading
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

ROOT=pathlib.Path(os.environ['UAP_BROWSER_JOBS']).resolve();ROOT.mkdir(parents=True,exist_ok=True)
IMAGE=os.environ['UAP_BROWSER_IMAGE'];CHECKER=pathlib.Path(os.environ['UAP_BROWSER_CHECKER']).resolve();DEPS=pathlib.Path(os.environ['UAP_BROWSER_DEPS']).resolve();TOKEN=os.environ['UAP_BROWSER_TOKEN'];UID=os.environ['UAP_BROWSER_UID']
POOL=concurrent.futures.ThreadPoolExecutor(max_workers=1);LOCK=threading.Lock();JOBS={}

def root_for(ident):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',ident):raise ValueError('Invalid job id')
    directory=ROOT/ident
    if not directory.is_dir() or directory.is_symlink() or directory.resolve().parent!=ROOT:raise ValueError('Invalid job root')
    for p in directory.rglob('*'):
        if p.is_symlink():raise ValueError('Linked job input')
    return directory

def execute(ident):
    directory=root_for(ident);name='yitong-uap-design-check-'+ident[-35:].lower()
    args=['docker','run','--rm','--name',name,'--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges:true','--cpus','.75','--memory','768m','--pids-limit','128','--shm-size','256m','--tmpfs','/tmp:rw,nosuid,size=256m,mode=1777','--user',UID,'-e','HOME=/tmp','-e','PLAYWRIGHT_BROWSERS_PATH=/ms-playwright','-e','UAP_PLAYWRIGHT_PACKAGE=/deps/package.json','-v',str(directory)+':/job:rw','-v',str(CHECKER)+':/app/check.mjs:ro','-v',str(DEPS)+':/deps:ro',IMAGE,'node','/app/check.mjs','/job']
    try:
        result=subprocess.run(args,capture_output=True,text=True,timeout=75)
        value={'status':'COMPLETED' if result.returncode==0 and (directory/'evidence/quality.json').is_file() else 'FAILED','exitCode':result.returncode,'stdout':result.stdout[-1000:],'stderr':result.stderr[-1500:]}
    except subprocess.TimeoutExpired:
        subprocess.run(['docker','stop','-t','3',name],capture_output=True,timeout=10)
        value={'status':'UNKNOWN','reason':'Renderer deadline; query this original job, never regenerate automatically'}
    (directory/'broker-result.json').write_text(json.dumps(value));os.chown(directory/'broker-result.json',int(UID.split(':')[0]),int(UID.split(':')[-1]));return value

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def result(self,status,body):
        raw=json.dumps(body).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def allowed(self):return hmac.compare_digest(self.headers.get('X-UAP-Browser-Token','').encode(),TOKEN.encode())
    def do_GET(self):
        if not self.allowed():return self.result(401,{'status':'UNAUTHORIZED'})
        if self.path=='/health':return self.result(200,{'status':'UP','checker':'uap-browser-checker/1.2.0','network':'none','maxConcurrent':1})
        ident=self.path.removeprefix('/jobs/')
        try:
            directory=root_for(ident);p=directory/'broker-result.json'
            self.result(200,json.loads(p.read_text()) if p.exists() else {'status':'RUNNING' if ident in JOBS else 'UNKNOWN'})
        except ValueError:self.result(404,{'status':'NOT_FOUND'})
    def do_POST(self):
        if not self.allowed():return self.result(401,{'status':'UNAUTHORIZED'})
        if self.path!='/jobs':return self.result(404,{'status':'NOT_FOUND'})
        try:
            size=int(self.headers.get('Content-Length','0'))
            if size<1 or size>512:raise ValueError()
            body=json.loads(self.rfile.read(size))
            if set(body)!={'jobId'}:raise ValueError()
            ident=body['jobId'];directory=root_for(ident)
            if not (directory/'job.json').is_file() or (directory/'job.json').stat().st_size>30000:raise ValueError()
            with LOCK:
                if ident not in JOBS and not (directory/'broker-result.json').exists():JOBS[ident]=POOL.submit(execute,ident)
            self.result(202,{'jobId':ident,'status':'ACCEPTED','poll':'/jobs/'+ident})
        except (ValueError,TypeError,KeyError):self.result(422,{'status':'INVALID_JOB'})

if __name__=='__main__':ThreadingHTTPServer(('127.0.0.1',19449),Handler).serve_forever()
