"""Independent SQLite store; immutable revisions, runs and report originals."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import uuid

from .common import dumps, digest, now

class Conflict(ValueError): pass

class Store:
    def __init__(self, domain, runtime=None):
        self.domain=domain
        self.root=Path(runtime or domain.instance['runtime']).resolve()
        for p in (self.root,*self.root.parents):
            if p.exists() and (p.is_symlink() or p.is_junction()): raise ValueError('运行目录不能经由链接跳到其他位置')
        self.root.mkdir(parents=True,exist_ok=True)
        self.path=self.root/'business.sqlite3'
        if self.path.is_symlink() or self.path.is_junction(): raise ValueError('数据库不能为链接')
        with self.db() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY,family TEXT NOT NULL,scenario TEXT NOT NULL,title TEXT NOT NULL,split TEXT NOT NULL,data TEXT NOT NULL,gold TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS case_versions(application_id TEXT NOT NULL,revision INTEGER NOT NULL,data TEXT NOT NULL,digest TEXT NOT NULL,created_at TEXT NOT NULL,PRIMARY KEY(application_id,revision));
            CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY,application_id TEXT NOT NULL REFERENCES cases(id),revision INTEGER NOT NULL,digest TEXT NOT NULL,payload TEXT NOT NULL,created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY,application_id TEXT NOT NULL REFERENCES cases(id),snapshot_id TEXT NOT NULL REFERENCES snapshots(id),state TEXT NOT NULL,remote_id TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,error TEXT,binding TEXT NOT NULL,result TEXT,report_content BLOB,report_type TEXT,report_digest TEXT,report_structured TEXT,evaluation_id TEXT,primary_artifact TEXT);
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,job_id TEXT NOT NULL REFERENCES jobs(id),kind TEXT NOT NULL,payload TEXT NOT NULL,created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS job_artifacts(id TEXT PRIMARY KEY,job_id TEXT NOT NULL REFERENCES jobs(id),file_name TEXT NOT NULL,media_type TEXT NOT NULL,digest TEXT NOT NULL,content BLOB NOT NULL,kind TEXT,contract TEXT,created_at TEXT NOT NULL,UNIQUE(job_id,file_name));
            CREATE TABLE IF NOT EXISTS evaluations(id TEXT PRIMARY KEY,state TEXT NOT NULL,binding TEXT NOT NULL,items TEXT NOT NULL,created_at TEXT NOT NULL,completed_at TEXT,summary TEXT);
            CREATE TABLE IF NOT EXISTS feedback(id TEXT PRIMARY KEY,application_id TEXT NOT NULL REFERENCES cases(id),job_id TEXT,category TEXT NOT NULL,title TEXT NOT NULL,description TEXT NOT NULL,status TEXT NOT NULL,review TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT,kind TEXT NOT NULL,payload TEXT NOT NULL,created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS reviews(id TEXT PRIMARY KEY,job_id TEXT NOT NULL REFERENCES jobs(id),snapshot_id TEXT NOT NULL,report_digest TEXT NOT NULL,reviewer TEXT NOT NULL,decision TEXT NOT NULL,opinion TEXT NOT NULL,created_at TEXT NOT NULL);
            CREATE TRIGGER IF NOT EXISTS immutable_snapshot BEFORE UPDATE ON snapshots BEGIN SELECT RAISE(ABORT,'immutable snapshot'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_snapshot_delete BEFORE DELETE ON snapshots BEGIN SELECT RAISE(ABORT,'immutable snapshot'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_revision BEFORE UPDATE ON case_versions BEGIN SELECT RAISE(ABORT,'immutable revision'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_revision_delete BEFORE DELETE ON case_versions BEGIN SELECT RAISE(ABORT,'immutable revision'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_artifact BEFORE UPDATE ON job_artifacts BEGIN SELECT RAISE(ABORT,'immutable artifact'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_artifact_delete BEFORE DELETE ON job_artifacts BEGIN SELECT RAISE(ABORT,'immutable artifact'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_event BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'immutable event'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_event_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'immutable event'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_review BEFORE UPDATE ON reviews BEGIN SELECT RAISE(ABORT,'immutable review'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_review_delete BEFORE DELETE ON reviews BEGIN SELECT RAISE(ABORT,'immutable review'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_job_binding BEFORE UPDATE OF application_id,snapshot_id,binding ON jobs BEGIN SELECT RAISE(ABORT,'immutable run binding'); END;
            CREATE TRIGGER IF NOT EXISTS immutable_report BEFORE UPDATE OF report_content,report_type,report_digest,report_structured ON jobs WHEN OLD.report_digest IS NOT NULL BEGIN SELECT RAISE(ABORT,'immutable report'); END;
            ''')
            identity=dumps({'instance':domain.instance['id'],'domain':domain.instance['domain'],'version':domain.version})
            saved=db.execute("SELECT value FROM meta WHERE key='identity'").fetchone()
            if saved and saved['value']!=identity: raise Conflict('运行库与实例或业务定义不符；请使用新版本运行目录，不能覆盖历史数据')
            if not saved:
                for item in domain.seeds:
                    data=domain.validate(item['data']); stamp=now()
                    db.execute('INSERT INTO cases VALUES(?,?,?,?,?,?,?,1,?,?)',(data['applicationId'],item['family'],item.get('scenario','sample'),item['title'],item.get('split','regression'),dumps(data),dumps(item.get('gold',{})),stamp,stamp))
                    db.execute('INSERT INTO case_versions VALUES(?,?,?,?,?)',(data['applicationId'],1,dumps(data),digest(data),stamp))
                db.execute('INSERT INTO meta VALUES(?,?)',('identity',identity))
            db.execute("UPDATE jobs SET state='UNKNOWN',error='服务重启中断任务，请先核实原任务，未自动重发',updated_at=? WHERE state IN ('QUEUED','SUBMITTING','RUNNING')",(now(),))
            db.execute("UPDATE evaluations SET state='INTERRUPTED' WHERE state='RUNNING'")

    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=15)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON'); db.execute('PRAGMA journal_mode=WAL')
        try: yield db; db.commit()
        except Exception: db.rollback(); raise
        finally: db.close()

    def all(self,sql,args=()):
        with self.db() as db: return [dict(r) for r in db.execute(sql,args)]
    def one(self,sql,args=()):
        rows=self.all(sql,args); return rows[0] if rows else None
    def case(self,ident):
        row=self.one('SELECT * FROM cases WHERE id=?',(ident,))
        if row: row['data']=json.loads(row['data']); row['gold']=json.loads(row['gold'])
        return row
    def audit(self,kind,payload,db=None):
        if db is not None: db.execute('INSERT INTO audit(kind,payload,created_at) VALUES(?,?,?)',(kind,dumps(payload),now()))
        else:
            with self.db() as conn: self.audit(kind,payload,conn)
    def event(self,ident,kind,payload):
        with self.db() as db: db.execute('INSERT INTO events(job_id,kind,payload,created_at) VALUES(?,?,?,?)',(ident,kind,dumps(payload),now()))
    def save_case(self,data,revision=None):
        data=self.domain.validate(data); ident=data['applicationId']; stamp=now()
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            previous=db.execute('SELECT * FROM cases WHERE id=?',(ident,)).fetchone()
            if previous:
                if type(revision) is not int or revision!=previous['revision']: raise Conflict('业务资料版本已变化，请刷新后保存')
                current=revision+1
                gold=json.loads(previous['gold']); gold['status']='PENDING_REVIEW'
                db.execute('UPDATE cases SET data=?,revision=?,gold=?,updated_at=? WHERE id=?',(dumps(data),current,dumps(gold),stamp,ident))
                if previous['split']=='holdout':
                    db.execute("UPDATE cases SET split='regression' WHERE family=?",(previous['family'],))
            else:
                if revision is not None: raise Conflict('新增业务不应指定已有修订号')
                current=1
                db.execute('INSERT INTO cases VALUES(?,?,?,?,?,?,?,?,?,?)',(ident,ident,'manual','手工录入业务','regression',dumps(data),dumps({'status':'PENDING_REVIEW'}),current,stamp,stamp))
            db.execute('INSERT INTO case_versions VALUES(?,?,?,?,?)',(ident,current,dumps(data),digest(data),stamp))
            self.audit('APPLICATION_SAVED',{'applicationId':ident,'revision':current},db)
        return self.case(ident)

    def create_job(self,ident,config,*,evaluation=None,confirm_unknown=False):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            case=db.execute('SELECT * FROM cases WHERE id=?',(ident,)).fetchone()
            if not case: raise KeyError(ident)
            active=db.execute("SELECT * FROM jobs WHERE application_id=? AND state IN ('QUEUED','SUBMITTING','RUNNING') ORDER BY rowid DESC LIMIT 1",(ident,)).fetchone()
            if active: return dict(active),False
            latest=db.execute('SELECT * FROM jobs WHERE application_id=? ORDER BY rowid DESC LIMIT 1',(ident,)).fetchone()
            if latest and latest['state']=='UNKNOWN' and not confirm_unknown: raise Conflict('上次执行结果待确认；明确确认可能重复执行后才能重新提交')
            data=json.loads(case['data']); snapshot=str(uuid.uuid4()); job=str(uuid.uuid4()); stamp=now()
            db.execute('INSERT INTO snapshots VALUES(?,?,?,?,?,?)',(snapshot,ident,case['revision'],digest(data),dumps(data),stamp))
            db.execute('INSERT INTO jobs(id,application_id,snapshot_id,state,created_at,updated_at,binding,evaluation_id) VALUES(?,?,?,?,?,?,?,?)',(job,ident,snapshot,'QUEUED',stamp,stamp,dumps(config),evaluation))
        return self.one('SELECT * FROM jobs WHERE id=?',(job,)),True

    def update_job(self,ident,state,**values):
        allowed={'remote_id','error','result','report_content','report_type','report_digest','report_structured'}
        if set(values)-allowed: raise ValueError('无效任务更新字段')
        values.update(state=state,updated_at=now())
        with self.db() as db: db.execute('UPDATE jobs SET '+','.join(k+'=?' for k in values)+' WHERE id=?',(*values.values(),ident))
