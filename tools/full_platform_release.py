"""Isolated full-platform release operations; never manages unrelated services."""
from __future__ import annotations
import argparse, hashlib, io, json, os, pathlib, shlex, sys, tarfile
from shared_host_deploy import connect, run, audit, write, RUNTIME, PROJECT, stamp

WORK = RUNTIME / 'full-platform-20261104'
REMOTE = '/opt/yitong-uap/full'

def command(script, timeout=60):
    ssh=connect()
    try:
        result=run(ssh,script,sudo=True,timeout=timeout)
        write(WORK/('command-'+stamp()+'.json'),result)
        return result
    finally:ssh.close()

def stage():
    WORK.mkdir(parents=True,exist_ok=True)
    release=stamp()+'-full'
    output=WORK/(release+'.tar.gz')
    rows=[]
    with tarfile.open(output,'w:gz') as archive:
        for root in ('platform','server','tools'):
            for folder,dirs,files in os.walk(PROJECT/('legacy' if root=='server' else root),followlinks=False):
                dirs[:]=sorted(d for d in dirs if d not in {'.git','node_modules','target','dist','__pycache__','.pytest_cache','.venv'})
                for name in sorted(files):
                    p=pathlib.Path(folder)/name
                    if p.suffix in {'.pyc','.log'}:continue
                    if p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400:raise RuntimeError('Linked source input')
                    rel=p.relative_to(PROJECT).as_posix();rel='server/'+rel[7:] if rel.startswith('legacy/') else rel;raw=p.read_bytes()
                    info=tarfile.TarInfo(rel);info.size=len(raw);info.mode=0o644;info.mtime=int(p.stat().st_mtime);archive.addfile(info,io.BytesIO(raw))
                    rows.append(dict(path=rel,sha256=hashlib.sha256(raw).hexdigest(),bytes=len(raw)))
    manifest=dict(release=release,sha256=hashlib.sha256(output.read_bytes()).hexdigest(),files=rows,scope='Complete Core/Studio/Worker/Semantic plus controlled collaboration runtime')
    write(WORK/(release+'-manifest.json'),manifest)
    ssh=connect()
    try:
        before=audit(ssh);write(WORK/(release+'-protected-before.json'),before)
        r=run(ssh,'set -e\ninstall -d -m 0755 /opt/yitong-uap/full\ninstall -d -m 0700 -o ubuntu -g ubuntu /opt/yitong-uap/full/incoming\n',sudo=True)
        if r['exitCode']:raise RuntimeError('UAP staging failed')
        remote=REMOTE+'/incoming/'+output.name
        with ssh.open_sftp() as sftp:sftp.put(str(output),remote)
        r=run(ssh,'set -e\nprintf '+shlex.quote(manifest['sha256']+'  '+remote+'\n')+' | sha256sum -c -\ninstall -d -m 0755 '+REMOTE+'/releases/'+release+'\ntar -xzf '+shlex.quote(remote)+' -C '+REMOTE+'/releases/'+release+'\n',sudo=True)
        if r['exitCode']:raise RuntimeError('Source unpack failed')
        write(WORK/'staged.json',dict(release=release,remote=REMOTE+'/releases/'+release,sourceSha256=manifest['sha256']))
        print(json.dumps(dict(release=release,files=len(rows),bytes=output.stat().st_size,remote=REMOTE+'/releases/'+release)))
    finally:ssh.close()

def sync():
    """Update the unpublished build workspace; publishing freezes a separate manifest."""
    record=json.loads((WORK/'staged.json').read_text())
    if (WORK/'published.json').exists():raise RuntimeError('Published workspace is immutable')
    old=json.loads((WORK/(record['release']+'-manifest.json')).read_text())
    hashes={r['path']:r['sha256'] for r in old['files']};rows=[];archive=WORK/'development-delta.tar.gz'
    with tarfile.open(archive,'w:gz') as out:
        for root in ('platform','server','tools'):
            for folder,dirs,files in os.walk(PROJECT/('legacy' if root=='server' else root),followlinks=False):
                dirs[:]=sorted(d for d in dirs if d not in {'.git','node_modules','target','dist','__pycache__','.pytest_cache','.venv'})
                for name in files:
                    p=pathlib.Path(folder)/name;rel=p.relative_to(PROJECT).as_posix();rel='server/'+rel[7:] if rel.startswith('legacy/') else rel
                    if p.suffix in {'.pyc','.log'}:continue
                    raw=p.read_bytes();digest=hashlib.sha256(raw).hexdigest()
                    if hashes.get(rel)==digest:continue
                    if p.is_symlink() or getattr(p.lstat(),'st_file_attributes',0)&0x400:raise RuntimeError('Linked input')
                    info=tarfile.TarInfo(rel);info.size=len(raw);info.mode=0o644;info.mtime=int(p.stat().st_mtime);out.addfile(info,io.BytesIO(raw));rows.append(rel)
    ssh=connect()
    try:
        remote=REMOTE+'/incoming/development-delta.tar.gz'
        with ssh.open_sftp() as sftp:sftp.put(str(archive),remote)
        result=run(ssh,'set -e\ntar -xzf '+shlex.quote(remote)+' -C '+shlex.quote(record['remote'])+'\n',sudo=True)
        if result['exitCode']:raise RuntimeError('Development sync failed')
        print(json.dumps({'synced':len(rows),'paths':rows},ensure_ascii=False))
    finally:ssh.close()

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('action',choices=['stage','sync','run','audit']);ap.add_argument('--script');ap.add_argument('--timeout',type=int,default=60);a=ap.parse_args()
    if a.action=='stage':stage()
    elif a.action=='sync':sync()
    elif a.action=='run':
        result=command(pathlib.Path(a.script).read_text(encoding='utf-8'),a.timeout)
        print(json.dumps(result,ensure_ascii=False));sys.exit(result['exitCode'])
    else:
        ssh=connect()
        try:
            value=audit(ssh);path=WORK/('protected-'+stamp()+'.json');write(path,value)
            print(json.dumps(dict(evidence=str(path),containers=len(value['containers']))))
        finally:ssh.close()
