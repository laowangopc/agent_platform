"""Explicit retention policy and immutable, administrator-only redacted copies.

RETAIN_ALL never schedules deletion, moves originals, or rewrites run bindings.
Archive mappings are appended as run events, not a concurrently edited list.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import re
import stat
import uuid
import zipfile

from fastapi import Depends, Request
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from .store import MVPError


POLICY_NAME = "retention"
MAX_TEXT_BYTES = 32 * 1024 * 1024
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
MAX_MANIFEST_BYTES = 4 * 1024 * 1024
CHUNK = 1024 * 1024
ARCHIVE_ID = re.compile(r"arc_[0-9a-f]{32}\Z")
DEFAULT_POLICY = {"mode": "RETAIN_ALL", "includeReports": True,
                  "maxTextArtifactBytes": 8 * 1024 * 1024,
                  "binaryPolicy": "METADATA_ONLY", "maxArchiveBytes": MAX_ARCHIVE_BYTES}


def validate_retention_policy(value):
    """POST is a complete replacement; omitted settings use safe defaults."""
    if not isinstance(value, dict) or set(value) - set(DEFAULT_POLICY):
        raise MVPError("RETENTION_POLICY_INVALID", "保留策略包含不支持的字段。", 400)
    policy = {**DEFAULT_POLICY, **value}
    if policy["mode"] != "RETAIN_ALL":
        raise MVPError("RETENTION_MODE_UNSUPPORTED", "当前只支持保留全部证据，不会自动删除或移动原件。", 400)
    if type(policy["includeReports"]) is not bool:
        raise MVPError("RETENTION_POLICY_INVALID", "includeReports 必须为布尔值。", 400)
    for field, low, high in (("maxTextArtifactBytes", 0, MAX_TEXT_BYTES), ("maxArchiveBytes", 1, MAX_ARCHIVE_BYTES)):
        if type(policy[field]) is not int or not low <= policy[field] <= high:
            raise MVPError("RETENTION_POLICY_INVALID", f"{field} 必须为 {low} 至 {high} 之间的整数。", 400)
    if policy["binaryPolicy"] != "METADATA_ONLY":
        raise MVPError("BINARY_EXPORT_UNSUPPORTED", "二进制原件只保留登记与摘要，请通过授权下载接口获取。", 400)
    return policy


def get_retention_policy(store):
    saved = store.get_workspace_policy(POLICY_NAME)
    return validate_retention_policy(saved if saved is not None else {})


def _linked(path):
    info = path.lstat()
    return path.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _base(store):
    base = Path(store.root)
    for ancestor in reversed((base, *base.parents)):
        if _linked(ancestor):
            raise MVPError("ARCHIVE_PATH_UNSAFE", "归档存储位置不安全，已停止操作。", 409)
    if base.resolve(strict=True) != base:
        raise MVPError("ARCHIVE_PATH_UNSAFE", "归档存储位置不安全，已停止操作。", 409)
    return base


def _exports(store):
    base = _base(store)
    root = base / "exports"
    if _linked(root) or not root.is_dir() or root.resolve(strict=True).parent != base:
        raise MVPError("ARCHIVE_PATH_UNSAFE", "导出准备目录不安全，已停止操作。", 409)
    return root


def _root(store, create=False):
    base = _base(store)
    root = base / "archives"
    try:
        root.lstat()
    except FileNotFoundError:
        if not create:
            raise MVPError("ARCHIVE_NOT_FOUND", "归档不存在。", 404) from None
        try:
            root.mkdir(mode=0o700)
        except FileExistsError:
            pass  # Another archive request created the one fixed parent; verify it below.
    if _linked(root) or not root.is_dir() or root.resolve(strict=True).parent != base:
        raise MVPError("ARCHIVE_PATH_UNSAFE", "归档存储位置不安全，已停止操作。", 409)
    return root


def _folder(store, archive_id, create=False):
    if not isinstance(archive_id, str) or not ARCHIVE_ID.fullmatch(archive_id):
        raise MVPError("ARCHIVE_NOT_FOUND", "归档不存在。", 404)
    root = _root(store, create=create)
    folder = root / archive_id
    if create: folder.mkdir(mode=0o700, exist_ok=False)
    try:
        folder.lstat()
    except FileNotFoundError:
        raise MVPError("ARCHIVE_NOT_FOUND", "归档不存在。", 404) from None
    if _linked(folder) or not folder.is_dir() or folder.resolve(strict=True).parent != root:
        raise MVPError("ARCHIVE_PATH_UNSAFE", "归档存储位置不安全，已停止操作。", 409)
    return folder


def _copy(source, target, maximum, *, expected_size=None, expected_sha=None):
    """Copy through already opened files, checking stability, bounds and actual written bytes."""
    size, digest = 0, hashlib.sha256()
    with Path(source).open("rb") as original, Path(target).open("xb") as output:
        before = os.fstat(original.fileno())
        limit = min(maximum, expected_size) if expected_size is not None else maximum
        while chunk := original.read(min(CHUNK, limit - size + 1)):
            size += len(chunk)
            if expected_size is not None and size > expected_size:
                raise MVPError("ARCHIVE_INTEGRITY_FAILED", "归档内容已变化，请联系管理员核对。", 409)
            if size > maximum:
                raise MVPError("ARCHIVE_SIZE_LIMIT", "归档超出策略大小限制，未完成复制。", 413)
            digest.update(chunk)
            output.write(chunk)
        after = os.fstat(original.fileno())
        output.flush()
        os.fsync(output.fileno())
    stable = (before.st_size, before.st_mtime_ns, before.st_ino) == (after.st_size, after.st_mtime_ns, after.st_ino)
    actual = digest.hexdigest()
    if not stable or expected_size is not None and size != expected_size or expected_sha is not None and actual != expected_sha:
        raise MVPError("ARCHIVE_INTEGRITY_FAILED", "归档内容已变化，请联系管理员核对。", 409)
    return size, actual


def _inspect(path, maximum):
    """Validate the generated ZIP and every manifest member without extracting files."""
    if Path(path).stat().st_size > maximum:
        raise MVPError("ARCHIVE_SIZE_LIMIT", "归档超出策略大小限制。", 413)
    try:
        with zipfile.ZipFile(path) as package:
            infos = package.infolist()
            if len(infos) > 20000 or sum(info.file_size for info in infos) > maximum:
                raise MVPError("ARCHIVE_SIZE_LIMIT", "归档展开后的证据超出策略大小限制。", 413)
            names = [info.filename for info in infos]
            if len(set(names)) != len(names) or any(name.startswith("/") or "\\" in name or
                    PureWindowsPath(name).drive or ".." in PurePosixPath(name).parts for name in names):
                raise MVPError("ARCHIVE_MANIFEST_INVALID", "归档清单包含不安全或重复路径。", 409)
            info = package.getinfo("manifest.json")
            if info.file_size > MAX_MANIFEST_BYTES:
                raise MVPError("ARCHIVE_SIZE_LIMIT", "归档清单超出处理限制。", 413)
            raw = package.read(info)
            manifest = json.loads(raw.decode("utf-8"))
            if not isinstance(manifest, dict):
                raise MVPError("ARCHIVE_MANIFEST_INVALID", "归档清单必须为对象。", 409)
            entries, gaps = manifest.get("files"), manifest.get("gaps")
            if not isinstance(entries, list) or not isinstance(gaps, list) or any(
                    not isinstance(item, dict) or not isinstance(item.get("path"), str) for item in entries):
                raise MVPError("ARCHIVE_MANIFEST_INVALID", "归档缺少完整文件清单或缺项说明。", 409)
            if len(entries) != len(names) - 1 or {item.get("path") for item in entries} != set(names) - {"manifest.json"}:
                raise MVPError("ARCHIVE_MANIFEST_INVALID", "归档内容与清单不一致。", 409)
            for entry in entries:
                size, digest = 0, hashlib.sha256()
                with package.open(entry["path"]) as member:
                    while chunk := member.read(CHUNK):
                        size += len(chunk)
                        if size > maximum:
                            raise MVPError("ARCHIVE_SIZE_LIMIT", "归档成员超出大小限制。", 413)
                        digest.update(chunk)
                if size != entry.get("bytes") or digest.hexdigest() != entry.get("sha256"):
                    raise MVPError("ARCHIVE_MANIFEST_INVALID", "归档文件摘要与清单不一致。", 409)
            return manifest, hashlib.sha256(raw).hexdigest()
    except MVPError:
        raise
    except (OSError, ValueError, TypeError, KeyError, zipfile.BadZipFile, RuntimeError):
        raise MVPError("ARCHIVE_MANIFEST_INVALID", "无法核验归档文件及清单。", 409) from None


def list_archives(store, run_id=None):
    runs = [store.get_run(run_id)] if run_id is not None else store.list_runs()
    result = []
    for run in runs:
        records = {}
        for event in store.events(run["runId"]):
            data = event.get("data") or {}
            aid = data.get("archiveId") if isinstance(data, dict) else None
            if event.get("stage") != "archive" or not isinstance(aid, str) or not ARCHIVE_ID.fullmatch(aid):
                continue
            kind = event.get("eventType")
            if kind in {"ARCHIVE_STARTED", "ARCHIVED", "ARCHIVE_FAILED"}:
                records.setdefault(aid, {}).update(data)
                records[aid].update(runId=run["runId"], archiveId=aid, lastEventId=event["eventId"], lastSequence=event["seq"])
            elif aid in records and kind in {"ARCHIVE_INTEGRITY_FAILED", "ARCHIVE_INTEGRITY_VERIFIED"}:
                records[aid]["availability"] = "INTEGRITY_FAILED" if kind.endswith("FAILED") else "AVAILABLE"
                records[aid]["integrityEventId"] = event["eventId"]
        result.extend({**record, "verification": "REGISTRATION_ONLY"} for record in records.values())
    return sorted(result, key=lambda row: (row.get("createdAt", ""), row["archiveId"]), reverse=True)


class Retention:
    def __init__(self, store):
        self.store = store

    def create(self, run_id):
        from .transfers import prepare_export, remove_prepared
        run = self.store.get_run(run_id)
        if run.get("status") in {"CREATED", "RUNNING"}:
            raise MVPError("ARCHIVE_RUN_ACTIVE", "运行尚未结束，请结束或取消后再归档。", 409)
        policy = get_retention_policy(self.store)
        archive_id = "arc_" + uuid.uuid4().hex
        reference = "archives/" + archive_id + "/evidence.zip"
        created = datetime.now(timezone.utc).isoformat()
        start = self.store.event(run_id, "archive", "ARCHIVE_STARTED", {
            "archiveId": archive_id, "archiveRef": reference, "archiveStatus": "STARTED", "status": "STARTED",
            "createdAt": created, "policySnapshot": policy, "sourceType": "platform-observed", "originalsPreserved": True})
        prepared, prepared_owned, destination = None, False, None
        try:
            _root(self.store, create=True)
            exports = _exports(self.store)
            prepared = prepare_export(self.store, run_id, policy=policy)
            source = Path(prepared)
            if _linked(source) or source.resolve(strict=True).parent != exports or not source.name.startswith("prepared-"):
                raise MVPError("ARCHIVE_PATH_UNSAFE", "待归档文件不在受控导出目录内。", 409)
            prepared_owned = True
            manifest, manifest_sha = _inspect(source, policy["maxArchiveBytes"])
            if manifest.get("runId") != run_id:
                raise MVPError("ARCHIVE_RUN_MISMATCH", "归档清单不属于本次运行。", 409)
            if manifest.get("policySnapshot") != policy:
                raise MVPError("ARCHIVE_POLICY_MISMATCH", "导出未按本次固定策略生成，未登记为归档。", 409)
            folder = _folder(self.store, archive_id, create=True)
            destination = folder / "evidence.zip"
            size, sha = _copy(source, destination, policy["maxArchiveBytes"])
            copied_manifest, copied_manifest_sha = _inspect(destination, policy["maxArchiveBytes"])
            if copied_manifest_sha != manifest_sha:
                raise MVPError("ARCHIVE_INTEGRITY_FAILED", "归档复制后的清单发生变化。", 409)
            gaps = list(copied_manifest["gaps"])
            archive_gaps = []
            if copied_manifest.get("traceCompleteness") != "COMPLETE":
                archive_gaps.append({"code": "SOURCE_TRACE_INCOMPLETE", "reason": "原运行轨迹不完整，归档不会补造缺失记录。"})
            reports = [entry for entry in copied_manifest["files"] if entry["path"].startswith("reports/")]
            record = {"archiveId": archive_id, "runId": run_id, "archiveRef": reference,
                "createdAt": created, "archiveStatus": "PARTIAL" if gaps or archive_gaps else "COMPLETE",
                "status": "PARTIAL" if gaps or archive_gaps else "SUCCEEDED", "availability": "AVAILABLE",
                "sha256": sha, "bytes": size, "manifestSha256": manifest_sha,
                "manifestRef": reference + "#manifest.json", "policySnapshot": policy,
                "scope": {"sourceRunStatus": run["status"], "startEventId": start["eventId"],
                    "metadataFiles": [entry["path"] for entry in copied_manifest["files"] if not entry["path"].startswith("reports/")],
                    "fileCount": len(copied_manifest["files"]), "reportCount": len(reports),
                    "fullFileRange": "manifest.json#files", "sourceType": "redacted-diagnostic-export-copy"},
                "gaps": self.store.safe(gaps[:100]), "gapCount": len(gaps), "gapsComplete": len(gaps) <= 100,
                "fullExportGaps": "manifest.json#gaps", "archiveGaps": archive_gaps,
                "originalsPreserved": True, "sourceType": "platform-observed"}
            self.store.event(run_id, "archive", "ARCHIVED", record)
            return {**record, "downloadURL": "/api/admin/archives/" + archive_id + "/download"}
        except Exception as exc:
            presence = "NOT_CREATED"
            if destination is not None:
                try:
                    presence = "PRESENT" if stat.S_ISREG(destination.lstat().st_mode) else "UNCONFIRMED"
                except FileNotFoundError:
                    pass
                except OSError:
                    presence = "UNKNOWN"
            self.store.event(run_id, "archive", "ARCHIVE_FAILED", {
                "archiveId": archive_id, "archiveRef": reference, "archiveStatus": "FAILED", "status": "FAILED",
                "createdAt": created, "error": {"code": getattr(exc, "code", "ARCHIVE_FAILED"), "message": "归档未完成，原件与已有证据保留。"},
                "copyPresence": presence, "originalsPreserved": True, "sourceType": "platform-observed"})
            if isinstance(exc, MVPError): raise
            raise MVPError("ARCHIVE_FAILED", "归档未完成，原件与已有证据保留。", 500) from exc
        finally:
            if prepared is not None and prepared_owned: remove_prepared(prepared)

    def record(self, archive_id):
        if not isinstance(archive_id, str) or not ARCHIVE_ID.fullmatch(archive_id):
            raise MVPError("ARCHIVE_NOT_FOUND", "归档不存在。", 404)
        found = next((row for row in list_archives(self.store) if row["archiveId"] == archive_id), None)
        if found is None:
            raise MVPError("ARCHIVE_NOT_FOUND", "归档不存在。", 404)
        return found

    def download(self, archive_id):
        from .transfers import temporary_file, remove_prepared
        record = self.record(archive_id)
        if record.get("archiveStatus") not in {"COMPLETE", "PARTIAL"}:
            raise MVPError("ARCHIVE_NOT_AVAILABLE", "归档尚未完整登记，不能下载。", 409)
        self.store.event(record["runId"], "archive", "ARCHIVE_DOWNLOAD_STARTED", {
            "archiveId": archive_id, "status": "STARTED", "sourceType": "platform-observed"})
        prepared = None
        try:
            expected = "archives/" + archive_id + "/evidence.zip"
            if (record.get("archiveRef") != expected or type(record.get("bytes")) is not int
                    or not 0 <= record["bytes"] <= MAX_ARCHIVE_BYTES or not isinstance(record.get("sha256"), str)
                    or not re.fullmatch(r"[0-9a-f]{64}", record["sha256"])):
                raise MVPError("ARCHIVE_INTEGRITY_FAILED", "归档登记信息不一致。", 409)
            source = _folder(self.store, archive_id) / "evidence.zip"
            if _linked(source) or not source.is_file() or source.resolve(strict=True).parent != source.parent:
                raise MVPError("ARCHIVE_INTEGRITY_FAILED", "归档原件缺失或存储位置不安全。", 409)
            exports = _exports(self.store)
            candidate = temporary_file(self.store, ".archive")
            if _linked(candidate) or candidate.resolve(strict=True).parent != exports or not candidate.name.startswith("prepared-"):
                raise MVPError("ARCHIVE_PATH_UNSAFE", "下载准备文件不在受控导出目录内。", 409)
            prepared = candidate
            # _copy uses exclusive creation; the helper-created placeholder is the only file removed here.
            prepared.unlink()
            size, sha = _copy(source, prepared, MAX_ARCHIVE_BYTES, expected_size=record["bytes"], expected_sha=record.get("sha256"))
            self.store.event(record["runId"], "archive", "ARCHIVE_INTEGRITY_VERIFIED", {
                "archiveId": archive_id, "sha256": sha, "bytes": size, "status": "SUCCEEDED", "delivery": "SERVER_RESPONSE_PREPARED",
                "sourceType": "platform-observed"})
            return prepared, record
        except Exception as exc:
            if prepared is not None: remove_prepared(prepared)
            self.store.event(record["runId"], "archive", "ARCHIVE_INTEGRITY_FAILED", {
                "archiveId": archive_id, "status": "FAILED", "error": {"code": getattr(exc, "code", "ARCHIVE_INTEGRITY_FAILED"),
                    "message": "归档未通过读取核验，原运行证据保留。"}, "sourceType": "platform-observed"})
            if isinstance(exc, MVPError): raise
            raise MVPError("ARCHIVE_INTEGRITY_FAILED", "归档未通过读取核验。", 409) from exc


async def _small_json(request, *, empty=False):
    body, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > 4096:
            raise MVPError("RETENTION_REQUEST_INVALID", "请求内容过大。", 413)
        body.append(chunk)
    raw = b"".join(body)
    if empty and not raw: return {}
    try:
        value = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeError):
        raise MVPError("RETENTION_REQUEST_INVALID", "请提交有效的 JSON 对象。", 400) from None
    if not isinstance(value, dict) or empty and value:
        raise MVPError("RETENTION_REQUEST_INVALID", "归档仅使用工作区固定策略，不接受文件路径或其他参数。", 400)
    return value


def install_retention_routes(app, store, admin):
    manager = Retention(store)
    app.state.retention = manager

    @app.get("/api/admin/policies/retention", dependencies=[Depends(admin)])
    def policy_get():
        return get_retention_policy(store)

    @app.post("/api/admin/policies/retention", dependencies=[Depends(admin)])
    async def policy_put(request: Request):
        policy = validate_retention_policy(await _small_json(request))
        return store.put_workspace_policy(POLICY_NAME, policy)

    @app.post("/api/admin/runs/{run_id}/archive", dependencies=[Depends(admin)])
    async def archive(run_id: str, request: Request):
        await _small_json(request, empty=True)
        return await run_in_threadpool(manager.create, run_id)

    @app.get("/api/admin/runs/{run_id}/archives", dependencies=[Depends(admin)])
    def run_archives(run_id: str):
        return list_archives(store, run_id)

    @app.get("/api/admin/archives", dependencies=[Depends(admin)])
    def archives():
        return list_archives(store)

    @app.get("/api/admin/archives/{archive_id}", dependencies=[Depends(admin)])
    def archive_record(archive_id: str):
        return manager.record(archive_id)

    @app.get("/api/admin/archives/{archive_id}/download", dependencies=[Depends(admin)])
    def archive_download(archive_id: str):
        from .transfers import remove_prepared
        prepared, record = manager.download(archive_id)
        return FileResponse(prepared, media_type="application/zip", filename="evidence-" + archive_id + ".zip",
            headers={"X-Content-SHA256": record["sha256"], "Cache-Control": "no-store"},
            background=BackgroundTask(remove_prepared, prepared))

    return manager
