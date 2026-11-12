"""Server-owned receipts between independent read tools; no scheduler or model authority."""
from __future__ import annotations
import base64,json,sqlite3,time
from contextlib import closing
from .common import WorkerError,canonical,digest,state_path
from .storage_crypto import StorageCipher

ORDER=('prepare','validate','rank','deliver')

def binding(context,args):
    names=('tenantId','subject','runId','packageId','version','packageDigest','snapshotId','snapshotDigest')
    if not all(context.get(k) for k in names):raise WorkerError('TOOL_GATE_CONTEXT_REQUIRED','工具门禁缺少可信运行绑定',403)
    return digest({k:context[k] for k in names}|{'input':args,'assets':context.get('recommendationAssets')})

def _db():
    db=sqlite3.connect(state_path('tool-gates.sqlite3'),timeout=20);db.row_factory=sqlite3.Row
    db.execute('CREATE TABLE IF NOT EXISTS gates (run_key TEXT,stage TEXT,binding TEXT,state TEXT,payload TEXT,sha TEXT,updated REAL,PRIMARY KEY(run_key,stage))')
    return db

def _key(context):return digest([context['tenantId'],context['subject'],context['runId']])

def _encode(value):
    cipher=StorageCipher('controlled-tool-gates/v1');raw=canonical(value).encode()
    return 'aes:'+base64.b64encode(cipher.encrypt(raw)).decode() if cipher.enabled else 'local:'+raw.decode()

def _decode(value):
    cipher=StorageCipher('controlled-tool-gates/v1')
    if value.startswith('aes:'):return json.loads(cipher.decrypt(base64.b64decode(value[4:])))
    cipher.require_plaintext_compatibility();return json.loads(value[6:])

def load(context,args,stage,required=True):
    with closing(_db()) as db:row=db.execute('SELECT * FROM gates WHERE run_key=? AND stage=?',(_key(context),stage)).fetchone()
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
    with closing(_db()) as db,db:
        try:db.execute('INSERT INTO gates VALUES (?,?,?,\'ACTIVE\',\'\',\'\',?)',(_key(context),stage,binding(context,args),time.time()))
        except sqlite3.IntegrityError:raise WorkerError('TOOL_GATE_UNCONFIRMED','同一工具正在执行或结果待确认，请查询原运行',409) from None
    try:
        result=await operation()
        with closing(_db()) as db,db:db.execute("UPDATE gates SET state='COMPLETED',payload=?,sha=?,updated=? WHERE run_key=? AND stage=? AND state='ACTIVE'",(_encode(result),digest(result),time.time(),_key(context),stage))
        return result
    except BaseException:
        with closing(_db()) as db,db:db.execute("UPDATE gates SET state='FAILED',updated=? WHERE run_key=? AND stage=? AND state='ACTIVE'",(time.time(),_key(context),stage))
        raise
