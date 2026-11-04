"""Bounded-memory copies for downloads and diagnostic archives."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zipfile

from .store import MVPError

CHUNK = 1024 * 1024
MAX_EXPORTED_TEXT = 8 * 1024 * 1024


class LimitedArchiveFile:
    def __init__(self, handle, maximum):
        self.handle, self.maximum = handle, maximum

    def write(self, data):
        if self.handle.tell() + len(data) > self.maximum:
            raise MVPError('EXPORT_BUDGET_EXCEEDED', '归档包达到大小上限，请调整导出范围后重试', 413)
        return self.handle.write(data)

    def __getattr__(self, name):
        return getattr(self.handle, name)


def temporary_file(store, suffix):
    root = (store.root/'exports').resolve(strict=True)
    handle = tempfile.NamedTemporaryFile(prefix='prepared-', suffix=suffix, dir=root, delete=False)
    path = Path(handle.name)
    handle.close()
    return path


def remove_prepared(path):
    """Only delete this single helper-created file; never follow a link or recurse."""
    path = Path(path)
    if path.name.startswith('prepared-') and path.parent.name == 'exports' and not path.is_symlink():
        path.unlink(missing_ok=True)


def prepare_download(store, artifact_id):
    item = store.artifact(artifact_id)
    source = Path(item['storageRef'])
    prepared = temporary_file(store, '.download')
    try:
        digest = hashlib.sha256()
        size = 0
        with source.open('rb') as original, prepared.open('wb') as output:
            before = os.fstat(original.fileno())
            while chunk := original.read(CHUNK):
                size += len(chunk)
                if size > item['bytes']:
                    raise MVPError('ARTIFACT_CHANGED', '文件已变化，请联系管理员核对', 409)
                digest.update(chunk)
                output.write(chunk)
            after = os.fstat(original.fileno())
            output.flush()
        if (before.st_size, before.st_mtime_ns, before.st_ino) != (after.st_size, after.st_mtime_ns, after.st_ino) or (
                size != item['bytes'] or digest.hexdigest() != item['sha256']):
            raise MVPError('ARTIFACT_CHANGED', '文件已变化，请联系管理员核对', 409)
        return prepared, item
    except BaseException:
        remove_prepared(prepared)
        raise


def prepare_export(store, run_id, policy=None):
    from .retention import get_retention_policy
    policy = dict(policy if policy is not None else get_retention_policy(store))
    max_text = int(policy['maxTextArtifactBytes'])
    store.get_run(run_id)
    target = temporary_file(store, '.zip')
    entries, gaps = [], []
    try:
        with target.open('w+b') as output_file, zipfile.ZipFile(
                LimitedArchiveFile(output_file,int(policy['maxArchiveBytes'])), 'w', zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
            def write_json(name, value, source='platform-observed'):
                digest, count = hashlib.sha256(), 0
                encoder = json.JSONEncoder(ensure_ascii=False, indent=2)
                with archive.open(name, 'w') as output:
                    for piece in encoder.iterencode(store.safe(value)):
                        raw = piece.encode('utf-8')
                        output.write(raw)
                        digest.update(raw)
                        count += len(raw)
                entries.append({'path':name,'bytes':count,'sha256':digest.hexdigest(),'sourceType':source})

            for record in store.artifact_records(run_id):
                try:
                    if not policy['includeReports']:
                        gaps.append({'artifactId':record['artifactId'],'reason':'按导出策略仅保留登记摘要，未打包或重新核验原件'})
                        continue
                    media = str(record.get('mediaType','')).split(';',1)[0].lower()
                    if not (media.startswith('text/') or media in {'application/json','application/xml'} or media.endswith('+json')):
                        gaps.append({'artifactId':record['artifactId'],'reason':'按二进制策略仅保留登记摘要，原件须单独授权下载',
                                     'mediaType':media,'originalReverifiedForExport':False})
                        continue
                    verified = store.artifact(record['artifactId'])
                    if verified['bytes'] > max_text:
                        gaps.append({'artifactId':record['artifactId'],'reason':'原件超过证据包内文本处理限额，请单独授权下载原件',
                                     'originalBytes':verified['bytes'],'exportLimitBytes':max_text})
                        continue
                    # Strictly bounded and fully redacted; binary originals use the separate authorized endpoint.
                    path = Path(verified['storageRef'])
                    raw = path.read_bytes()
                    if len(raw) != verified['bytes'] or hashlib.sha256(raw).hexdigest() != verified['sha256']:
                        raise MVPError('ARTIFACT_CHANGED','导出时文件发生变化',409)
                    cleaned = store.safe(raw.decode('utf-8')).encode('utf-8')
                    name = 'reports/'+verified['artifactId']+'/'+store.safe(path.name)
                    archive.writestr(name, cleaned)
                    entries.append({'path':name,'bytes':len(cleaned),'sha256':hashlib.sha256(cleaned).hexdigest(),
                                    'sourceType':'executor-output-redacted'})
                    if cleaned != raw:
                        gaps.append({'artifactId':record['artifactId'],'reason':'此项为脱敏副本，原件摘要见产物清单'})
                except UnicodeDecodeError:
                    gaps.append({'artifactId':record['artifactId'],'reason':'二进制原件须单独授权下载，证据包仅保留摘要'})
                except Exception as exc:
                    gaps.append({'artifactId':record['artifactId'],'code':getattr(exc,'code','ARTIFACT_UNAVAILABLE'),
                                 'reason':store.safe(str(exc))})
            run = store.get_run(run_id)
            events = store.events(run_id)
            payloads = {'request.json':run.get('request',{}),'bindings.json':run.get('binding',{}),
                'run.json':run,'events.json':events,'artifacts.json':store.artifact_records(run_id),
                'errors.json':[event for event in events if event.get('status') in
                    {'FAILED','REJECTED','TIMED_OUT','INCOMPLETE'} or (event.get('data') or {}).get('error')]}
            for name, value in payloads.items():
                write_json(name, value)
            manifest = {'runId':run_id,'createdAt':datetime.now(timezone.utc).isoformat(),
                'scope':'authorized diagnostic evidence; credentials excluded','traceCompleteness':run.get('traceCompleteness'),
                'files':entries,'gaps':gaps,'policySnapshot':policy,'limits':{'maxInlineTextFileBytes':max_text,
                    'maxArchiveBytes':policy['maxArchiveBytes']},
                'verificationLayers':{'realModel':'inspect actual model events','externalPlatform':'NOT_EXECUTED','bankAcceptance':'NOT_EXECUTED'}}
            archive.writestr('manifest.json', json.dumps(store.safe(manifest),ensure_ascii=False,indent=2).encode('utf-8'))
        return target
    except BaseException:
        remove_prepared(target)
        raise
