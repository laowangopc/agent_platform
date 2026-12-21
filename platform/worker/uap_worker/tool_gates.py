"""Server-owned receipts between independent read tools; no scheduler or model authority."""
from __future__ import annotations
import base64,json,time
from . import state_db
from .common import WorkerError,canonical,digest
from .storage_crypto import StorageCipher

ORDER=('prepare','validate','rank','deliver')

def binding(context,args):
    names=('tenantId','subject','runId','packageId','version','packageDigest','snapshotId','snapshotDigest')
    if not all(context.get(k) for k in names):raise WorkerError('TOOL_GATE_CONTEXT_REQUIRED','工具门禁缺少可信运行绑定',403)
    return digest({k:context[k] for k in names}|{'input':args,'assets':context.get('recommendationAssets')})

# PostgreSQL (uap_worker database) in the Compose delivery, so every Worker process on every host sees one gate per run
# and stage; SQLite file for local development. An existing tool-gates.sqlite3 is imported once (state_import).
_SQLITE=['CREATE TABLE IF NOT EXISTS gates (run_key TEXT,stage TEXT,binding TEXT,state TEXT,payload TEXT,sha TEXT,updated REAL,PRIMARY KEY(run_key,stage))']
_POSTGRES=['CREATE TABLE IF NOT EXISTS gates (run_key TEXT NOT NULL,stage TEXT NOT NULL,binding TEXT NOT NULL,state TEXT NOT NULL,payload TEXT NOT NULL,sha TEXT NOT NULL,updated DOUBLE PRECISION NOT NULL,PRIMARY KEY(run_key,stage))']
STORE=state_db.Store('tool-gates','tool-gates.sqlite3',_SQLITE,_POSTGRES,['gates'])

def _db(lock=None):
    return state_db.transaction(STORE,lock=lock)

def _key(context):return digest([context['tenantId'],context['subject'],context['runId']])

def _encode(value):
    cipher=StorageCipher('controlled-tool-gates/v1');raw=canonical(value).encode()
    return 'aes:'+base64.b64encode(cipher.encrypt(raw)).decode() if cipher.enabled else 'local:'+raw.decode()

def _decode(value):
    cipher=StorageCipher('controlled-tool-gates/v1')
    if value.startswith('aes:'):return json.loads(cipher.decrypt(base64.b64decode(value[4:])))
    cipher.require_plaintext_compatibility();return json.loads(value[6:])

def load(context,args,stage,required=True):
    with _db() as db:row=db.execute('SELECT * FROM gates WHERE run_key=? AND stage=?',(_key(context),stage)).fetchone()
    if row is None:
        if required:raise WorkerError('TOOL_GATE_REQUIRED','前置工具尚未实际完成：'+stage,409)
        return None
    if row['binding']!=binding(context,args):raise WorkerError('TOOL_GATE_BINDING_CHANGED','工具输入、版本或运行绑定变化',409)
    if row['state']!='COMPLETED':raise WorkerError('TOOL_GATE_UNCONFIRMED','原工具结果尚未确认；请查询原运行，不得盲目重做',409)
    value=_decode(row['payload'])
    if digest(value)!=row['sha']:raise WorkerError('TOOL_GATE_INTEGRITY','工具回执完整性校验失败',409)
    return value

async def execute(context,args,stage,operation):
    if stage not in ORDER:raise WorkerError('TOOL_GATE_STAGE_INVALID','工具阶段未登记',403)
    previous=ORDER[ORDER.index(stage)-1] if stage!='prepare' else None
    if previous:load(context,args,previous)
    saved=load(context,args,stage,required=False)
    if saved is not None:return saved
    key=_key(context)
    with _db(lock=key+':'+stage) as db:  # claimed once across every Worker process and host
        if db.execute('SELECT 1 FROM gates WHERE run_key=? AND stage=?',(key,stage)).fetchone() is not None:
            raise WorkerError('TOOL_GATE_UNCONFIRMED','同一工具正在执行或结果待确认，请查询原运行',409)
        db.execute("INSERT INTO gates VALUES (?,?,?,'ACTIVE','','',?)",(key,stage,binding(context,args),time.time()))
    try:
        result=await operation()
        with _db() as db:db.execute("UPDATE gates SET state='COMPLETED',payload=?,sha=?,updated=? WHERE run_key=? AND stage=? AND state='ACTIVE'",(_encode(result),digest(result),time.time(),key,stage))
        return result
    except BaseException:
        with _db() as db:db.execute("UPDATE gates SET state='FAILED',updated=? WHERE run_key=? AND stage=? AND state='ACTIVE'",(time.time(),key,stage))
        raise
