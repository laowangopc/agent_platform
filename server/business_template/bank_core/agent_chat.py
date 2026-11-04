"""Synchronous employee chat and same-origin report retrieval; no business rules."""
import asyncio
import base64
from contextlib import suppress
import hashlib
import json
import os
from pathlib import PurePosixPath
import re
import uuid

import httpx

from .adapter import http_request, normalize_report, redact, verified_tls_context
from .common import digest, dumps, now
from .network import options as network_options, evidence as network_evidence
# Business instructions and payloads are supplied by the domain.

MAX_ARTIFACT_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 24 * 1024 * 1024
MEDIA = {".pdf": "application/pdf", ".html": "text/html", ".htm": "text/html",
         ".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv",
         ".json": "application/json", ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
         ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}
REPORT_MEDIA = {"application/pdf", "text/html", "text/plain", "text/markdown"}
LEGACY_DOWNLOAD_PATH = "/api/open/v1/report/download"
RUN_DOWNLOAD_PATH = "/api/reports/download"
MISSING_REPORT_MESSAGE = "平台未返回reportFiles报告文件清单，不能以回答文字认定报告已生成"


class ReportResponseError(ValueError):
    def __init__(self, failure):
        super().__init__(failure['message'])
        self.failure = failure


def response_failure(raw):
    """Explain observable upstream failures, without guessing rules or report paths.

    A nonempty file manifest remains authoritative; diagnostic text alone does
    not reject returned artifacts. Older failures can use this pure function
    for presentation without rewriting their saved response or state.
    """
    entries = raw.get('reportFiles')
    if isinstance(entries, list) and entries:
        return None
    answer = raw.get('answer')
    answer = answer[-200000:] if isinstance(answer, str) else ''
    exceptions = re.findall(r'\b([A-Za-z_][A-Za-z_0-9]*(?:Error|Exception)):\s*([^\r\n`]*)', answer)
    failed_execution = ('Traceback (most recent call last)' in answer or
                        re.search(r'未生成报告|未能生成报告|报告未生成|生成失败|未产出报告|脚本[^\r\n]{0,60}(?:中止|终止|失败)|退出码\s*[1-9]', answer))
    observed_exception = exceptions[-1] if exceptions and failed_execution else None
    if not observed_exception and failed_execution and '.py' in answer:
        prose = re.search(r'[^。\r\n]*\b([A-Za-z_][A-Za-z_0-9]*(?:Error|Exception))\b[^。\r\n]*', answer)
        if prose:
            observed_exception = (prose[1], prose[0].replace('`', '').strip())
    status = raw.get('status', raw.get('state'))
    explicit_failure = (isinstance(status, str) and status.upper() in ('FAILED', 'ERROR', 'CANCELLED')
                        or raw.get('success') is False)
    if observed_exception or explicit_failure:
        kind = observed_exception[0] if observed_exception else None
        error = raw.get('error')
        detail = (f'{kind}: {observed_exception[1]}' if observed_exception else
                  error.get('message') if isinstance(error, dict) else error)
        if not isinstance(detail, str) or not detail.strip():
            detail = raw.get('message') or answer or '平台明确返回执行失败状态'
        evidence = re.sub(r'[\x00-\x1f\x7f]+', ' ', str(detail)).strip()[:260]
        category = ('日期字段解析异常' if observed_exception and
                    re.search(r'\bparse_date\b|日期[^。\r\n]{0,20}解析|解析[^。\r\n]{0,20}日期', answer)
                    else '报告生成异常')
        return {'code':'UPSTREAM_EXECUTION_FAILED', 'stage':'PLATFORM_EXECUTION',
                'message':f'平台执行失败（{category}）：{evidence}；尚未取得报告原件。',
                'exceptionType':kind, 'evidence':evidence, 'source':'PLATFORM_RESPONSE'}
    return {'code':'REPORT_FILES_MISSING', 'stage':'REPORT_MANIFEST',
            'message':MISSING_REPORT_MESSAGE, 'exceptionType':None, 'evidence':None,
            'source':'PLATFORM_RESPONSE'}


def review_context(business, request_id, snapshot_digest, *, domain, revision=None, snapshot_id=None):
    """Local correlation metadata; never serialized into the platform question."""
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise ValueError("审查取数必须提供本次固定快照的正整数业务修订号")
    if digest(business) != snapshot_digest:
        raise ValueError("本次业务快照摘要不一致，未提交审查请求")
    data = domain.platform_input(business)
    context = {"schemaVersion": "bank-business-review-request/v1", "clientRequestId": request_id,
        "customerId": data["reportScope"]["customerId"], "applicationId": business["applicationId"],
        "revision": revision, "asOf": data["reportScope"]["asOf"],
        "snapshotDigest": snapshot_digest, "inputDigest": digest(data)}
    if snapshot_id is not None:
        context["localSnapshotId"] = snapshot_id
    return context


def chat_payload(config, business, request_id, snapshot_digest, *, domain, revision=None, snapshot_id=None):
    context = review_context(business, request_id, snapshot_digest, domain=domain, revision=revision, snapshot_id=snapshot_id)
    question = (f"{domain.definition['reviewInstruction']}本次请求编号：{context['clientRequestId']}；"
                f"客户ID：{context['customerId']}；申请ID：{context['applicationId']}；"
                f"业务修订号：{context['revision']}。")
    payload = {"agent": config["agentKey"], "question": question}
    if len(dumps(payload).encode("utf-8")) > 2 * 1024 * 1024:
        raise ValueError("审查请求超过2MiB，未提交也未截断")
    return payload


def artifact_list(store, job_id):
    return [{"id": a["id"], "fileName": a["file_name"], "mediaType": a["media_type"],
             "sha256": a["digest"], "bytes": a["bytes"], "kind": json.loads(a["kind"]),
             "contract": json.loads(a["contract"]), "createdAt": a["created_at"]}
            for a in store.all("SELECT id,file_name,media_type,digest,kind,contract,created_at,length(content) bytes FROM job_artifacts WHERE job_id=? ORDER BY rowid", (job_id,))]


def returned_run_id(raw, entry):
    """Use explicit platform run identifiers, never a local request or session ID."""
    values = [value for value in (raw.get("runId"), entry.get("runId")) if value is not None]
    for value in values:
        if not isinstance(value, str) or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value) is None:
            raise ValueError("平台报告runId无效；未猜测会话编号或其他报告目录")
    if len(set(values)) > 1:
        raise ValueError("平台响应与报告文件的runId不一致，未跨运行读取文件")
    return values[0] if values else None


def report_entries(raw):
    entries = raw.get("reportFiles")
    if not isinstance(entries, list) or not entries:
        raise ReportResponseError(response_failure(raw))
    if len(entries) > 12:
        raise ValueError("平台返回超过12份报告文件，未截断清单；请核对报告范围")
    names = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("reportFiles元素须为包含file的对象")
        filename = entry.get("file")
        if (not isinstance(filename, str) or not filename.strip() or len(filename) > 255
                or filename in (".", "..") or any(x in filename for x in ("/", "\\", ":"))
                or any(ord(x) < 32 for x in filename)):
            raise ValueError("平台报告文件名无效；只接受reportFiles返回的目录内文件名")
        if filename in names:
            raise ValueError("平台报告文件清单存在重复文件名，无法确定原件对应关系")
        returned_run_id(raw, entry)
        names.add(filename)
    return entries


async def retrieve(config, filename, *, run_id=None, on_fallback=None):
    returned_run_id({"runId": run_id}, {})
    path = config["downloadPath"]
    params = {"file": filename}
    if path == RUN_DOWNLOAD_PATH:
        if run_id is None:
            raise ValueError("按运行下载报告需要平台返回的runId，未使用本地请求编号代替")
        params["runId"] = run_id
    attempts = [(path, params)]
    # Verified platform-page route, same origin and same credential. Only the
    # legacy endpoint's HTTP 500 may use it; never retry authorization failures.
    if path == LEGACY_DOWNLOAD_PATH and run_id is not None:
        attempts.append((RUN_DOWNLOAD_PATH, {"file": filename, "runId": run_id}))
    headers = {"Accept": "*/*"}
    token = os.environ.get(config["authEnv"], "")
    if token:
        headers[config["authHeader"]] = config["authPrefix"] + token
    async with httpx.AsyncClient(timeout=config["timeoutSeconds"], verify=verified_tls_context(), **network_options(config['baseUrl'])) as client:
        for index, (path, params) in enumerate(attempts):
            url = config["baseUrl"].rstrip("/") + path
            async with client.stream("GET", url, params=params, headers=headers) as response:
                if response.status_code == 500 and index + 1 < len(attempts):
                    if on_fallback is not None:
                        on_fallback({"fromPath": path, "toPath": RUN_DOWNLOAD_PATH,
                            "httpStatus": 500, "runId": run_id, "fileName": filename,
                            "message": "原下载接口异常，使用同平台已有的按运行下载接口；未重新生成报告"})
                    continue
                if response.status_code != 200:
                    reason = ("报告读取鉴权未通过" if response.status_code in (401, 403)
                              else "报告获取失败，尚未取得报告原件；请核对下载服务及本次文件目录")
                    raise ValueError(f"平台报告下载HTTP {response.status_code}；{reason}")
                header_media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_ARTIFACT_BYTES:
                        raise ValueError("平台报告文件超过8MiB，未保存不完整原件")
                break
    if not body:
        raise ValueError("平台报告下载返回空文件")
    media = MEDIA.get(PurePosixPath(filename).suffix.lower(), "application/octet-stream")
    if header_media and header_media not in (media, "application/octet-stream"):
        # A JSON error page or login document must not be treated as a PDF.
        raise ValueError("平台报告响应类型与文件扩展名不一致，未将错误响应作为报告")
    if media == "application/pdf" and not body.startswith(b"%PDF-"):
        raise ValueError("平台返回的PDF文件头无效")
    if token and token.encode() in body:
        raise ValueError("平台报告包含鉴权凭据，已阻止展示与落盘")
    return bytes(body), media


async def local_progress(store, job_id):
    # One explicit context marker; estimated UI stages never become actual
    # platform events or assertions that a bank rule ran successfully.
    store.event(job_id, "LOCAL_SIMULATED", {"source": "LOCAL_SIMULATED", "stage": "参考分析范围",
        "message": "界面参考核对范围来自本次业务快照；实际完成以报告原件保存为准"})


def select_primary_artifact(artifacts, entries, business_no, config):
    """Use explicit business association before resolving the primary report."""
    metadata = {e["file"]: e for e in entries}
    candidates = [a for a in artifacts if a["mediaType"] in REPORT_MEDIA]

    def scope(artifact):
        entry = metadata[artifact["fileName"]]
        values = [entry[key] for key in ("contract", "businessNo") if entry.get(key) not in (None, "")]
        if any(not isinstance(value, str) for value in values) or len(set(values)) > 1:
            raise ValueError("报告业务编号元数据无效或存在冲突，未选择主报告")
        return values[0] if values else None

    scopes = {a["id"]: scope(a) for a in candidates}
    if any(scopes.values()):
        candidates = [a for a in candidates if scopes[a["id"]] == business_no]
        if not candidates:
            raise ValueError("返回报告未关联当前业务编号，不能使用其他业务的报告")
    primaries = [a for a in candidates if metadata[a["fileName"]].get("role") == "PRIMARY"]
    if primaries:
        candidates = primaries
    else:
        candidates = [a for a in candidates if metadata[a["fileName"]].get("role") != "ATTACHMENT"]
    if config.get("primaryReportKind"):
        candidates = [a for a in candidates if a["kind"] == config["primaryReportKind"]]
    if len(candidates) != 1:
        raise ValueError("当前业务没有唯一可识别的主报告；已保留返回文件，请核对本业务的报告关联及主报告标识")
    return candidates[0]


async def execute_chat(store, job_id, config, update_job, domain, resume=False):
    job = store.one("SELECT * FROM jobs WHERE id=?", (job_id,))
    snap = store.one("SELECT * FROM snapshots WHERE id=?", (job["snapshot_id"],))
    progress = asyncio.create_task(local_progress(store, job_id))
    try:
        if resume:
            raw = json.loads(job["result"] or "{}")
            report_entries(raw)
            store.event(job_id, "DOWNLOAD_RESUMED", {"message": "复用已返回文件清单；仅重新读取报告，没有再次提交生成"})
        else:
            update_job(job_id, "SUBMITTING")
            payload = chat_payload(config, json.loads(snap["payload"]), job_id, snap["digest"],
                                   domain=domain, revision=snap["revision"], snapshot_id=snap["id"])
            store.event(job_id, "REQUEST", redact({"method": "POST", "path": config["submitPath"], "body": payload, "inputDigest": snap["digest"]}, config))
            raw = await http_request(config, "POST", config["submitPath"], payload)
            store.event(job_id, "RESPONSE", redact(raw, config))
            context = review_context(json.loads(snap["payload"]), job_id, snap["digest"],
                                     domain=domain, revision=snap["revision"], snapshot_id=snap["id"])
            raw = {**raw, "_adapterInputDigest": context["inputDigest"], "_adapterSnapshotDigest": snap["digest"],
                   "_adapterAgentKey": config["agentKey"], "_adapterInputMode": "REFERENCE",
                   "_adapterBusinessReference": {k: context[k] for k in ("customerId", "applicationId", "revision")},
                   "_adapterLocalSnapshotId": snap["id"]}
            update_job(job_id, "RUNNING", remote_id=raw.get("conversationId"), result=dumps(redact(raw, config)))
        entries = report_entries(raw)
        total = 0
        for entry in entries:
            existing = store.one("SELECT id,length(content) bytes FROM job_artifacts WHERE job_id=? AND file_name=?", (job_id, entry["file"]))
            if existing:
                total += existing["bytes"]
                continue
            run_id = returned_run_id(raw, entry)
            body, media = await retrieve(config, entry["file"], run_id=run_id,
                on_fallback=lambda detail: store.event(job_id, "REPORT_DOWNLOAD_FALLBACK", detail))
            total += len(body)
            if total > MAX_TOTAL_BYTES:
                raise ValueError("本次报告文件合计超过24MiB，已保留取得的原件；请核对报告范围")
            artifact_id, checksum = str(uuid.uuid4()), hashlib.sha256(body).hexdigest()
            with store.db() as db:
                db.execute("INSERT INTO job_artifacts VALUES(?,?,?,?,?,?,?,?,?)", (artifact_id, job_id, entry["file"], media,
                    checksum, body, dumps(entry.get("kind")), dumps(entry.get("contract")), now()))
            store.event(job_id, "REPORT_DOWNLOADED", {"artifactId": artifact_id, "fileName": entry["file"],
                "bytes": len(body), "mediaType": media, "sha256": checksum})
        artifacts = artifact_list(store, job_id)
        selected = select_primary_artifact(artifacts, entries, job["application_id"], config)
        primary = store.one("SELECT * FROM job_artifacts WHERE id=?", (selected["id"],))
        store.event(job_id, "REPORT_SELECTED", {"artifactId": primary["id"], "fileName": primary["file_name"],
            "businessNo": job["application_id"], "message": "按当前业务关联识别主报告，未根据文件顺序或文件名猜测"})
        media, original = primary["media_type"], primary["content"]
        report = {"mediaType": media}
        if media == "application/pdf":
            report["contentBase64"] = base64.b64encode(original).decode("ascii")
        else:
            try:
                report["content"] = original.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise ValueError("平台文本报告不是UTF-8编码；原件已保留，未替换中文或猜测编码")
        _, _, _, structured = normalize_report(report, config, domain=domain)
        structured['_platformExecution'] = {'status': raw.get('status'), 'completion': raw.get('completion'),
            'businessConclusion': raw.get('businessConclusion'), 'traceCompleteness': raw.get('traceCompleteness'),
            'reportDelivery': 'ORIGINAL_DOWNLOADED', 'note': '业务任务完成仅表示原件已取得，平台PARTIAL或缺事实不能显示为完整审查通过。'}
        executed = raw.get("executedBinding", {})
        keys = ("platformVersion", "ontologyVersion", "skillVersion", "templateVersion")
        verified = isinstance(executed, dict) and all(config.get(k) and executed.get(k) == config[k] for k in keys)
        raw.update(_adapterVersionsVerified=verified, _adapterPrimaryArtifact=primary["id"])
        update_job(job_id, "COMPLETED", error=None, report_content=original, report_type=media, report_digest=primary["digest"],
            report_structured=dumps(structured), result=dumps(redact(raw, config)))
        store.event(job_id, "REPORT_STORED", {"digest": primary["digest"], "bytes": len(original), "mediaType": media,
            "fileName": primary["file_name"], "artifactCount": len(artifacts), "extractionMethod": structured["extractionMethod"]})
    finally:
        progress.cancel()
        with suppress(asyncio.CancelledError):
            await progress
