"""Selected acceptance boundaries. Local services and generated business data are TEST_ONLY.

The desktop-package case reads the actual designated originals, imports copies,
and verifies unchanged source hashes. It never executes that bank Skill.
"""
import contextlib
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import threading
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from integration_mvp.app import create_app
from integration_mvp.assets import import_package, validate_binding
from integration_mvp.skill_runtime import execute_skill
from integration_mvp.store import Store


REPORT_FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "report_skill"
ADMIN = "TEST_ONLY-acceptance-admin-" + "a" * 40
CALLER_TOKEN = "TEST_ONLY-acceptance-caller-" + "b" * 40
INTRUDER_TOKEN = "TEST_ONLY-acceptance-intruder-" + "c" * 40
QUESTION = ("请执行合成审查。本次请求编号：TEST_ONLY-REVISION-1；"
            "客户ID：TEST_ONLY-CUSTOMER；申请ID：TEST_ONLY-APP；业务修订号：1。")


def _fixture_skill(store, source=REPORT_FIXTURE, asset_id="TEST_ONLY-report", **extra):
    return import_package(store, "skill", asset_id, source, {
        "entry": "scripts/report.py", "trusted": True, "status": "AVAILABLE",
        "ontologyMode": "none",
        "inputSchema": {"type": "object", "properties": {
            "message": {"type": "string"}, "facts": {"type": "object"},
            "applicationId": {"type": "string"}, "customerId": {"type": "string"},
            "revision": {"type": "integer"}}, "additionalProperties": False},
        **extra,
    })


def _new_run(store, skill, **extra_binding):
    return store.create_run({"question": QUESTION, "testOnly": True},
                            {"skills": {skill["id"]: skill}, **extra_binding},
                            "TEST_ONLY-owner", mode="TEST_ONLY")


@pytest.mark.asyncio
@pytest.mark.parametrize("expiry", ["2026-11-02T09:30:00+08:00", "长期"])
async def test_s003_real_defective_date_script_and_fixed_new_version_preserve_failure(tmp_path, expiry):
    store = Store(tmp_path / "TEST_ONLY-runtime")
    try:
        defective_source = tmp_path / "TEST_ONLY-date-defective"
        fixed_source = tmp_path / "TEST_ONLY-date-fixed"
        shutil.copytree(REPORT_FIXTURE, defective_source)
        shutil.copytree(REPORT_FIXTURE, fixed_source)
        original = (REPORT_FIXTURE / "scripts" / "report.py").read_text(encoding="utf-8")
        bad_parser = (
            "    raw_expiry = data.get('facts', {}).get('expiry')\n"
            "    if raw_expiry is not None:\n"
            "        datetime.strptime(raw_expiry, '%Y-%m-%d')\n"
            "    response = None"
        )
        fixed_parser = (
            "    raw_expiry = data.get('facts', {}).get('expiry')\n"
            "    if raw_expiry is not None and raw_expiry != '长期':\n"
            "        datetime.fromisoformat(raw_expiry.replace('Z', '+00:00'))\n"
            "    response = None"
        )
        (defective_source / "scripts" / "report.py").write_text(
            "from datetime import datetime\n" + original.replace("    response = None", bad_parser),
            encoding="utf-8")
        (fixed_source / "scripts" / "report.py").write_text(
            "from datetime import datetime\n" + original.replace("    response = None", fixed_parser),
            encoding="utf-8")
        first = _fixture_skill(store, defective_source, "TEST_ONLY-date")
        failed_run = _new_run(store, first)
        inputs = {"facts": {"expiry": expiry}, "message": "TEST_ONLY 日期边界"}
        failed = await execute_skill(store, failed_run, first, inputs)
        assert failed["status"] == "FAILED"
        store.update_run(failed_run["runId"], status="FAILED", result=failed)
        preserved = store.events(failed_run["runId"])
        serialized = json.dumps(preserved, ensure_ascii=False)
        assert all(value in serialized for value in (expiry, "ValueError", "strptime", "report.py"))
        assert not store.artifacts(failed_run["runId"])
        second = _fixture_skill(store, fixed_source, "TEST_ONLY-date")
        assert second["version"] != first["version"] and second["digest"] != first["digest"]
        fixed_run = _new_run(store, second)
        fixed = await execute_skill(store, fixed_run, second, inputs)
        assert fixed["status"] == "SUCCEEDED"
        store.update_run(fixed_run["runId"], status="SUCCEEDED", result=fixed)
        assert fixed_run["runId"] != failed_run["runId"]
        assert fixed_run["outputDir"] != failed_run["outputDir"]
        assert store.events(failed_run["runId"]) == preserved
        assert store.get_run(failed_run["runId"])["status"] == "FAILED"
        assert store.get_asset("skill", first["id"], first["version"])["digest"] == first["digest"]
        # The repair changes parsing, never the captured original business value.
        assert fixed_run["binding"]["skills"][second["id"]]["version"] == second["version"]
        report = json.loads(Path(fixed["result"]["data"]).read_text(encoding="utf-8"))
        assert report["facts"]["expiry"] == expiry
    finally:
        store.close()


@contextlib.contextmanager
def _revision_service():
    state = {"latestRevision": 1, "revisionOneAvailable": True, "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            query = parse_qs(urlsplit(self.path).query)
            revision = query.get("revision", [""])[0]
            state["requests"].append(revision)
            if revision != "1" or not state["revisionOneAvailable"]:
                status, body = 409, {"code": "TEST_ONLY_ORIGINAL_REVISION_UNAVAILABLE"}
            else:
                status, body = 200, {"customerId": "TEST_ONLY-CUSTOMER",
                    "applicationId": "TEST_ONLY-APP", "revision": 1, "amount": 100,
                    "latestRevisionAtRead": state["latestRevision"], "testOnly": True}
            raw = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/api/business/v1", state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


@pytest.mark.asyncio
async def test_s008_source_changed_after_submission_uses_original_revision_or_fails(tmp_path):
    store = Store(tmp_path / "TEST_ONLY-runtime")
    try:
        with _revision_service() as (address, state):
            credential = store.put_credential("TEST_ONLY-bank", {
                "purpose": "business", "allowedTarget": address,
                "businessSystemId": "TEST_ONLY-bank", "environment": "TEST_ONLY",
            }, "TEST_ONLY-revision-service-secret")
            connection = store.put_asset("connection", "TEST_ONLY-bank", {
                "baseUrl": address, "credentialRef": {"id": credential["id"], "version": credential["version"]},
                "businessSystemId": "TEST_ONLY-bank", "environment": "TEST_ONLY", "status": "AVAILABLE",
            })
            skill = _fixture_skill(store, connection={"id": connection["id"], "version": connection["version"]})
            binding = {"connections": {connection["id"]: connection},
                       "credentials": {credential["id"] + ":" + credential["version"]: credential}}
            submitted = _new_run(store, skill, **binding)
            state["latestRevision"] = 2  # The source changes after this request was captured.
            arguments = {"customerId": "TEST_ONLY-CUSTOMER", "applicationId": "TEST_ONLY-APP", "revision": 1}
            result = await execute_skill(store, submitted, skill, arguments)
            assert result["status"] == "SUCCEEDED"
            data = json.loads(Path(result["result"]["data"]).read_text(encoding="utf-8"))["businessInput"]
            assert data["revision"] == 1 and data["amount"] == 100 and data["latestRevisionAtRead"] == 2
            assert state["requests"] == ["1"]
            state["revisionOneAvailable"] = False
            unavailable = _new_run(store, skill, **binding)
            failure = await execute_skill(store, unavailable, skill, arguments)
            assert failure["status"] == "FAILED"
            assert state["requests"] == ["1", "1"]  # No implicit request for revision 2/latest.
            assert not store.artifacts(unavailable["runId"])
            events = store.events(unavailable["runId"])
            assert any(e["stage"] == "http" and "409" in json.dumps(e) for e in events)
            assert "TEST_ONLY-revision-service-secret" not in json.dumps(events)
    finally:
        store.close()


def _caller(store, caller_id, token):
    credential = store.put_credential(caller_id + "-key", {
        "purpose": "platform", "allowedTarget": "http://testserver",
        "businessSystemId": caller_id, "environment": "TEST_ONLY",
    }, token)
    store.put_asset("caller", caller_id, {
        "status": "AVAILABLE", "credentialRef": {"id": credential["id"], "version": credential["version"]},
        "agents": ["TEST_ONLY-agent"], "capabilities": ["report:download"],
    })


@pytest.mark.asyncio
async def test_s009_download_failure_then_restore_only_reacquires_original_and_checks_owner_first(tmp_path, monkeypatch):
    app = create_app(tmp_path / "TEST_ONLY-download", ADMIN)
    store = app.state.store
    try:
        _caller(store, "TEST_ONLY-owner", CALLER_TOKEN)
        _caller(store, "TEST_ONLY-intruder", INTRUDER_TOKEN)
        run = store.create_run({"question": "TEST_ONLY 原件续取"}, {}, "TEST_ONLY-owner")
        producer = store.start_span(run["runId"], "report", {"testOnly": True})
        path = Path(run["outputDir"]) / "TEST_ONLY-original.html"
        original = "<p>TEST_ONLY 中文原件</p>".encode("utf-8")
        path.write_bytes(original)
        artifact = store.register_artifact(run["runId"], producer, path,
                                           expected_sha256=hashlib.sha256(original).hexdigest(),
                                           expected_bytes=len(original))
        store.finish_span(run["runId"], producer, "SUCCEEDED")
        store.update_run(run["runId"], status="SUCCEEDED")
        executed = []

        async def forbidden_execution(*args, **kwargs):
            executed.append(True)
            raise AssertionError("TEST_ONLY download must not execute generation")

        monkeypatch.setattr(app.state.engine, "execute", forbidden_execution)
        original_lookup = store.artifact
        accessed = []

        def observed_lookup(artifact_id):
            accessed.append(artifact_id)
            return original_lookup(artifact_id)

        monkeypatch.setattr(store, "artifact", observed_lookup)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
            unauthorized = await client.get("/api/open/v1/report/download",
                params={"file": artifact["artifactId"]}, headers={"Authorization": "Bearer " + INTRUDER_TOKEN})
            assert unauthorized.status_code == 404
            assert not accessed  # Ownership must precede any original-file verification/read.
            path.unlink()
            failed = await client.get("/api/open/v1/report/download",
                params={"file": artifact["artifactId"]}, headers={"Authorization": "Bearer " + CALLER_TOKEN})
            assert failed.status_code == 404
            path.write_bytes(original)
            restored = await client.get("/api/open/v1/report/download",
                params={"file": artifact["artifactId"]}, headers={"Authorization": "Bearer " + CALLER_TOKEN})
            again = await client.get("/api/reports/download",
                params={"runId": run["runId"], "file": artifact["artifactId"]},
                headers={"Authorization": "Bearer " + CALLER_TOKEN})
            assert restored.status_code == again.status_code == 200
            assert restored.content == again.content == original
            assert hashlib.sha256(restored.content).hexdigest() == artifact["sha256"]
        assert not executed and len(store.list_runs()) == 1
        events = store.events(run["runId"])
        assert any(e["stage"] == "download" and e.get("status") == "FAILED" for e in events)
        assert sum(e["stage"] == "download" and e.get("status") == "SUCCEEDED" for e in events) == 2
        assert not any(e["stage"] in {"model", "skill", "script"} for e in events)
        assert store.get_run(run["runId"])["status"] == "SUCCEEDED"
    finally:
        store.close()


def _hash_tree(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_s019_designated_desktop_packages_read_only_import_exact_manifest_rules_and_versions(tmp_path):
    source_base = Path(os.environ.get('YITONG_DESIGNATED_ASSET_ROOT',
        'E:/WeChat_Data/xwechat_files/wxid_rgyksxv1g1yn12_703a/msg/file/2026-11/skills'))
    skill_source = source_base / 'bank-acceptance-review-v1-1'
    ontology_source = source_base / 'bank_acceptance-v1.1.0'
    if not skill_source.is_dir() or not ontology_source.is_dir():
        pytest.skip("当前明确指定的原件根目录不可用；实物校验未执行")
    before_skill, before_ontology = _hash_tree(skill_source), _hash_tree(ontology_source)
    store = Store(tmp_path / "TEST_ONLY-original-import")
    try:
        ontology = import_package(store, "ontology", "bank_acceptance", ontology_source,
                                   {"status": "AVAILABLE"})
        skill = import_package(store, "skill", "TEST_ONLY-designated-bank", skill_source, {
            "ontologyBinding": {"id": "bank_acceptance", "version": ontology["version"],
                                "executionMode": "script"}, "status": "DRAFT", "trusted": False,
        })
        package = ontology["config"]["package"]
        assert package["internalVersion"].lstrip("v") == "1.1.0"
        assert package["integrity"]["status"] == "VERIFIED"
        assert package["integrity"]["verifiedFiles"] == 23
        assert len(ontology["config"]["rules"]) == 85
        assert len(ontology["config"]["functions"]) == 14
        assert all(str(function.get("status")).lower() == "designed"
                   for function in ontology["config"]["functions"])
        assert skill["config"]["package"]["internalVersion"].lstrip("v") == "1.5.3"
        validation = validate_binding(store, skill["config"])
        gap = next(g for g in validation["gaps"] if g["code"] == "RULE_SET_MISMATCH")
        assert gap["skillRuleCount"] == 88 and gap["ontologyRuleCount"] == 85
        assert gap["missingInOntology"] == ["R40", "R41", "R42"]
        assert not validation["compatible"] and not validation["fullOntologyExecutable"]
        assert skill["config"]["package"]["credentialIssues"]
        assert skill["config"]["ontologyBinding"]["executionMode"] == "script"
        assert not store.list_runs()  # Imports never execute the actual bank Skill.
    finally:
        store.close()
        assert _hash_tree(skill_source) == before_skill
        assert _hash_tree(ontology_source) == before_ontology
