"""TEST_ONLY retention/archive definitions for the later centralized test phase."""
import asyncio
import hashlib
import io
import json
from pathlib import Path
import zipfile

import httpx
import pytest
import pytest_asyncio

from integration_mvp.app import create_app
from integration_mvp.retention import DEFAULT_POLICY, MAX_TEXT_BYTES, Retention, get_retention_policy, list_archives
from integration_mvp.store import Store


ADMIN = "TEST_ONLY-retention-admin-" + "a" * 40
SECRET = "TEST_ONLY-retention-secret-never-export-" + "s" * 32


def auth():
    return {"Authorization": "Bearer " + ADMIN}


@pytest_asyncio.fixture
async def harness(tmp_path):
    app = create_app(tmp_path / "r", ADMIN)
    assert hasattr(app.state, "retention"), "The app must install retention routes"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        yield app, client
    app.state.store.close()


def run_with_report(store, *, raw=b"TEST_ONLY report", status="SUCCEEDED", name="TEST_ONLY-report.txt", incomplete=False):
    run = store.create_run({"question": "TEST_ONLY retention"}, {"testOnly": True}, "administrator")
    span = store.start_span(run["runId"], "script", {"input": "TEST_ONLY"})
    path = Path(run["outputDir"]) / name
    path.write_bytes(raw)
    artifact = store.register_artifact(run["runId"], span, path)
    store.finish_span(run["runId"], span, "FAILED" if status == "FAILED" else "SUCCEEDED",
        error={"code": "TEST_ONLY-original-failure", "message": "TEST_ONLY preserved failure"} if status == "FAILED" else None)
    fields = {"status": status}
    if status == "FAILED": fields["error"] = {"code": "TEST_ONLY-original-failure", "message": "TEST_ONLY preserved failure"}
    if incomplete: fields["traceCompleteness"] = "INCOMPLETE"
    store.update_run(run["runId"], **fields)
    return store.get_run(run["runId"]), path, artifact


async def archive(client, run_id):
    return await client.post("/api/admin/runs/" + run_id + "/archive", headers=auth(), json={})


@pytest.mark.asyncio
async def test_default_policy_and_archive_are_admin_only_without_side_effects(harness):
    app, client = harness
    store = app.state.store
    run, _, _ = run_with_report(store)
    assert get_retention_policy(store) == DEFAULT_POLICY
    assert not (store.root / "archives").exists()
    assert (await client.get("/api/admin/policies/retention")).status_code == 401
    assert (await client.post("/api/admin/runs/" + run["runId"] + "/archive", json={})).status_code == 401
    assert (await client.get("/api/admin/archives")).status_code == 401
    assert list_archives(store) == [] and not (store.root / "archives").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", [
    {"mode": "DELETE_OLD"}, {"includeReports": 1}, {"maxTextArtifactBytes": True},
    {"maxTextArtifactBytes": MAX_TEXT_BYTES + 1}, {"maxArchiveBytes": 0},
    {"binaryPolicy": "INCLUDE_ORIGINALS"}, {"outputPath": "C:\\TEST_ONLY-outside"},
])
async def test_unsafe_or_unbounded_policy_is_rejected_without_changing_default(harness, policy):
    app, client = harness
    response = await client.post("/api/admin/policies/retention", headers=auth(), json=policy)
    assert response.status_code == 400
    assert get_retention_policy(app.state.store) == DEFAULT_POLICY


@pytest.mark.asyncio
async def test_redacted_archive_manifest_is_self_consistent_and_original_is_unchanged(harness):
    app, client = harness
    store = app.state.store
    store.put_credential("TEST_ONLY-key", {"purpose": "model", "allowedTarget": "https://TEST-ONLY.invalid"}, SECRET)
    original = ("TEST_ONLY 中文报告 " + SECRET).encode("utf-8")
    run, path, artifact = run_with_report(store, raw=original, name="TEST_ONLY_中文报告.txt")
    binding = json.dumps(run["binding"], sort_keys=True)
    response = await archive(client, run["runId"])
    assert response.status_code == 200
    record = response.json()
    assert record["archiveRef"].startswith("archives/arc_") and ":" not in record["archiveRef"]
    assert record["originalsPreserved"] is True and record["policySnapshot"] == DEFAULT_POLICY
    downloaded = await client.get(record["downloadURL"], headers=auth())
    assert downloaded.status_code == 200
    assert hashlib.sha256(downloaded.content).hexdigest() == record["sha256"]
    assert downloaded.headers["x-content-sha256"] == record["sha256"]
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as package:
        manifest_raw = package.read("manifest.json")
        manifest = json.loads(manifest_raw)
        assert hashlib.sha256(manifest_raw).hexdigest() == record["manifestSha256"]
        assert manifest["policySnapshot"] == DEFAULT_POLICY
        for entry in manifest["files"]:
            raw = package.read(entry["path"])
            assert len(raw) == entry["bytes"] and hashlib.sha256(raw).hexdigest() == entry["sha256"]
        assert SECRET.encode() not in b"".join(package.read(name) for name in package.namelist())
        assert any("中文报告" in name for name in package.namelist())
    assert path.read_bytes() == original
    assert store.get_run(run["runId"])["status"] == "SUCCEEDED"
    assert json.dumps(store.get_run(run["runId"])["binding"], sort_keys=True) == binding
    assert [row["artifactId"] for row in store.artifact_records(run["runId"])] == [artifact["artifactId"]]


@pytest.mark.asyncio
async def test_policy_excludes_reports_but_keeps_registration_and_explicit_gaps(harness):
    app, client = harness
    run, original, artifact = run_with_report(app.state.store)
    saved = await client.post("/api/admin/policies/retention", headers=auth(), json={"includeReports": False})
    assert saved.status_code == 200 and saved.json()["mode"] == "RETAIN_ALL"
    created = (await archive(client, run["runId"])).json()
    assert created["archiveStatus"] == "PARTIAL" and created["scope"]["reportCount"] == 0
    downloaded = await client.get(created["downloadURL"], headers=auth())
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as package:
        assert not any(name.startswith("reports/") for name in package.namelist())
        registrations = json.loads(package.read("artifacts.json"))
        assert registrations[0]["artifactId"] == artifact["artifactId"]
        manifest = json.loads(package.read("manifest.json"))
        assert manifest["gaps"] and manifest["policySnapshot"]["includeReports"] is False
    assert original.read_bytes() == b"TEST_ONLY report"


@pytest.mark.asyncio
async def test_binary_and_text_limits_keep_originals_and_mark_partial_scope(harness):
    app, client = harness
    store = app.state.store
    text, text_path, _ = run_with_report(store, raw=b"TEST_ONLY " * 100)
    binary, binary_path, _ = run_with_report(store, raw=b"\xff\x00TEST", name="TEST_ONLY.pdf")
    assert (await client.post("/api/admin/policies/retention", headers=auth(), json={"maxTextArtifactBytes": 8})).status_code == 200
    for run, path in ((text, text_path), (binary, binary_path)):
        before = path.read_bytes()
        response = await archive(client, run["runId"])
        assert response.status_code == 200 and response.json()["archiveStatus"] == "PARTIAL"
        assert response.json()["scope"]["reportCount"] == 0 and response.json()["gapCount"] > 0
        assert path.read_bytes() == before


@pytest.mark.asyncio
async def test_ascii_pdf_is_still_binary_metadata_only_even_when_utf8_decodable(harness):
    app, client = harness
    original = b"%PDF-1.7\nTEST_ONLY ASCII binary content\n"
    run, path, _ = run_with_report(app.state.store, raw=original, name="TEST_ONLY-ASCII.pdf")
    response = await archive(client, run["runId"])
    assert response.status_code == 200 and response.json()["archiveStatus"] == "PARTIAL"
    assert response.json()["scope"]["reportCount"] == 0
    copied = await client.get(response.json()["downloadURL"], headers=auth())
    with zipfile.ZipFile(io.BytesIO(copied.content)) as package:
        assert not any(name.startswith("reports/") for name in package.namelist())
        assert json.loads(package.read("manifest.json"))["gaps"]
    assert path.read_bytes() == original


@pytest.mark.asyncio
async def test_failed_trace_is_archived_as_partial_and_active_run_is_not_snapshotted(harness):
    app, client = harness
    store = app.state.store
    active, active_path, _ = run_with_report(store, status="RUNNING")
    refused = await archive(client, active["runId"])
    assert refused.status_code == 409 and refused.json()["code"] == "ARCHIVE_RUN_ACTIVE"
    assert not (store.root / "archives").exists() and active_path.exists()
    failed, failed_path, _ = run_with_report(store, status="FAILED", incomplete=True)
    copied = await archive(client, failed["runId"])
    assert copied.status_code == 200 and copied.json()["archiveStatus"] == "PARTIAL"
    assert copied.json()["scope"]["sourceRunStatus"] == "FAILED"
    assert copied.json()["archiveGaps"][0]["code"] == "SOURCE_TRACE_INCOMPLETE"
    current = store.get_run(failed["runId"])
    assert current["status"] == "FAILED" and current["error"]["code"] == "TEST_ONLY-original-failure"
    assert failed_path.exists()


@pytest.mark.asyncio
async def test_concurrent_archives_append_distinct_mappings_and_persist_policy(harness):
    app, client = harness
    store = app.state.store
    run, path, _ = run_with_report(store)
    a, b = await asyncio.gather(archive(client, run["runId"]), archive(client, run["runId"]))
    assert a.status_code == b.status_code == 200
    assert a.json()["archiveId"] != b.json()["archiveId"]
    listed = await client.get("/api/admin/runs/" + run["runId"] + "/archives", headers=auth())
    assert len(listed.json()) == 2 and all(row["verification"] == "REGISTRATION_ONLY" for row in listed.json())
    assert path.read_bytes() == b"TEST_ONLY report"
    await client.post("/api/admin/policies/retention", headers=auth(), json={"includeReports": False})
    root = store.root
    store.close()
    with Store(root) as reopened:
        assert get_retention_policy(reopened)["includeReports"] is False
        assert len(list_archives(reopened, run["runId"])) == 2
        assert all(row["policySnapshot"]["includeReports"] is True for row in list_archives(reopened, run["runId"]))
        assert all((root / row["archiveRef"]).is_file() for row in list_archives(reopened, run["runId"]))


@pytest.mark.asyncio
async def test_archive_tamper_then_restore_requires_same_digest_and_preserves_failure(harness):
    app, client = harness
    run, original, _ = run_with_report(app.state.store)
    record = (await archive(client, run["runId"])).json()
    copy = app.state.store.root / record["archiveRef"]
    intact = copy.read_bytes()
    copy.write_bytes(b"TEST_ONLY tampered archive")
    denied = await client.get(record["downloadURL"], headers=auth())
    assert denied.status_code == 409
    copy.write_bytes(intact)
    restored = await client.get(record["downloadURL"], headers=auth())
    assert restored.status_code == 200 and hashlib.sha256(restored.content).hexdigest() == record["sha256"]
    events = app.state.store.events(run["runId"])
    assert any(event["eventType"] == "ARCHIVE_INTEGRITY_FAILED" for event in events)
    assert any(event["eventType"] == "ARCHIVE_INTEGRITY_VERIFIED" for event in events)
    assert original.read_bytes() == b"TEST_ONLY report" and len(app.state.store.list_runs()) == 1


@pytest.mark.asyncio
async def test_size_cap_records_failed_attempt_and_user_cannot_supply_disk_path(harness):
    app, client = harness
    run, original, _ = run_with_report(app.state.store)
    await client.post("/api/admin/policies/retention", headers=auth(), json={"maxArchiveBytes": 64})
    limited = await archive(client, run["runId"])
    assert limited.status_code == 413
    assert list_archives(app.state.store, run["runId"])[0]["archiveStatus"] == "FAILED"
    assert original.read_bytes() == b"TEST_ONLY report"
    before = len(app.state.store.events(run["runId"]))
    bad_path = await client.post("/api/admin/runs/" + run["runId"] + "/archive", headers=auth(), json={"path": "C:\\TEST_ONLY-outside"})
    assert bad_path.status_code == 400 and len(app.state.store.events(run["runId"])) == before


@pytest.mark.asyncio
async def test_linked_archive_root_is_refused_before_building_export(harness, monkeypatch):
    from integration_mvp import retention, transfers
    app, client = harness
    run, original, _ = run_with_report(app.state.store)
    real_linked = retention._linked
    monkeypatch.setattr(retention, "_linked", lambda path: Path(path).name == "archives" or real_linked(path))

    def forbidden(*args, **kwargs):
        pytest.fail("Unsafe archive root must not prepare or copy evidence")

    monkeypatch.setattr(transfers, "prepare_export", forbidden)
    response = await archive(client, run["runId"])
    assert response.status_code == 409 and response.json()["code"] == "ARCHIVE_PATH_UNSAFE"
    assert original.read_bytes() == b"TEST_ONLY report"
    assert list_archives(app.state.store, run["runId"])[0]["archiveStatus"] == "FAILED"


@pytest.mark.asyncio
async def test_foreign_prepared_path_is_rejected_and_never_cleaned_up(harness, monkeypatch, tmp_path):
    from integration_mvp import transfers
    app, client = harness
    run, original, _ = run_with_report(app.state.store)
    outside = tmp_path / "exports" / "prepared-foreign.zip"
    outside.parent.mkdir()
    outside.write_bytes(b"TEST_ONLY foreign evidence must be preserved")
    monkeypatch.setattr(transfers, "prepare_export", lambda *args, **kwargs: outside)
    response = await archive(client, run["runId"])
    assert response.status_code == 409 and response.json()["code"] == "ARCHIVE_PATH_UNSAFE"
    assert outside.read_bytes() == b"TEST_ONLY foreign evidence must be preserved"
    assert original.read_bytes() == b"TEST_ONLY report"
