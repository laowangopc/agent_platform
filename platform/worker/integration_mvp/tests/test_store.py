"""TEST_ONLY contract/fault tests; no real model or business service is contacted."""
import hashlib
from contextlib import closing
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from integration_mvp.store import MVPError, Store


class StoreContractTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="TEST_ONLY-store-")
        self.root = Path(self.temporary.name)
        self.store = Store(self.root)

    def tearDown(self):
        self.store.close()
        self.temporary.cleanup()

    def metadata(self, **updates):
        return {"purpose": "business", "businessSystemId": "TEST_ONLY-bank",
                "environment": "TEST_ONLY", "allowedTarget": "https://example.invalid",
                "scope": ["input:read"], "expiryKnown": False, **updates}

    def new_run(self):
        return self.store.create_run({"question": "TEST_ONLY"}, {"agent": {"id": "test"}},
                                     "TEST_ONLY-owner")

    def assert_code(self, code, function, *args, **kwargs):
        with self.assertRaises(MVPError) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_asset_versions_and_status_history_do_not_mutate_configuration(self):
        first = self.store.put_asset("skill", "TEST_ONLY-skill", {"entry": "one.py"})
        second = self.store.put_asset("skill", "TEST_ONLY-skill", {"entry": "two.py"})
        self.assertEqual((first["version"], second["version"]), ("1", "2"))
        self.store.set_asset_status("skill", first["id"], "1", "DISABLED")
        unchanged = self.store.get_asset("skill", first["id"], "1")
        self.assertEqual(unchanged["config"], {"entry": "one.py"})
        self.assertEqual(unchanged["digest"], first["digest"])
        self.assertEqual(unchanged["status"], "DISABLED")
        self.assertEqual(self.store.get_asset("skill", first["id"])["version"], "2")
        self.assert_code("INLINE_SECRET_FORBIDDEN", self.store.put_asset, "model", "bad",
                         {"api_key": "TEST_ONLY-should-be-managed"})

    def test_credential_ciphertext_metadata_and_redaction(self):
        secret = "TEST_ONLY-not-a-real-business-token"
        credential = self.store.put_credential("test-token", self.metadata(), secret)
        self.assertNotIn(secret, json.dumps(credential))
        self.assertEqual(self.store.resolve_credential(
            credential, "https://example.invalid:443/api/input?revision=1", "business"), secret)
        clean = self.store.safe({"authorization": "anything", "text": f"response {secret}",
                                 "usage": {"max_tokens": 100}, "cookie": "session=TEST_ONLY",
                                 "code": 'BUILTIN_TOKEN = "TEST_ONLY-package-value"'})
        self.assertEqual(clean["usage"]["max_tokens"], 100)
        self.assertNotIn(secret, json.dumps(clean))
        self.assertNotIn("TEST_ONLY-package-value", json.dumps(clean))
        # sqlite3's own context manager commits/rolls back but does not close.
        with closing(sqlite3.connect(self.root / "state.sqlite3")) as db:
            row = db.execute("SELECT metadata,ciphertext FROM credentials").fetchone()
        self.assertNotIn(secret, row[0])
        self.assertNotIn(secret.encode(), row[1])

    def test_credential_origin_purpose_version_and_expiry_are_enforced(self):
        credential = self.store.put_credential("test", self.metadata(), "TEST_ONLY-token-one")
        self.assert_code("CREDENTIAL_TARGET_MISMATCH", self.store.resolve_credential,
                         credential, "https://example.invalid.attacker.invalid/path", "business")
        self.assert_code("CREDENTIAL_TARGET_MISMATCH", self.store.resolve_credential,
                         credential, "http://example.invalid/path", "business")
        self.assert_code("CREDENTIAL_TARGET_MISMATCH", self.store.resolve_credential,
                         credential, "https://example.invalid:444/path", "business")
        self.assert_code("INVALID_TARGET", self.store.resolve_credential, credential,
                         "https://user:password@example.invalid/path", "business")
        self.assert_code("CREDENTIAL_PURPOSE_MISMATCH", self.store.resolve_credential,
                         credential, "https://example.invalid", "model")
        self.assert_code("CREDENTIAL_VERSION_REQUIRED", self.store.resolve_credential,
                         {"id": "test"}, "https://example.invalid", "business")
        old = self.store.put_credential("expired", self.metadata(
            expiresAt="2020-01-01T00:00:00+00:00", expiryKnown=True), "TEST_ONLY-expired")
        self.assert_code("CREDENTIAL_EXPIRED", self.store.resolve_credential, old,
                         "https://example.invalid", "business")

    def test_rotation_pins_old_version_and_never_falls_back(self):
        first = self.store.put_credential("test", self.metadata(), "TEST_ONLY-v1")
        second = self.store.put_credential("test", self.metadata(), "TEST_ONLY-v2")
        self.assertEqual(self.store.get_credential({"id": "test"})["version"], "2")
        self.assertEqual(self.store.resolve_credential(
            first, "https://example.invalid", "business"), "TEST_ONLY-v1")
        self.store.set_credential_status(first, "DISABLED")
        self.assert_code("CREDENTIAL_DISABLED", self.store.resolve_credential,
                         first, "https://example.invalid", "business")
        self.assertEqual(self.store.resolve_credential(
            second, "https://example.invalid", "business"), "TEST_ONLY-v2")
        self.assert_code("CREDENTIAL_NOT_FOUND", self.store.resolve_credential,
                         {"id": "missing", "version": "1"}, "https://example.invalid", "business")

    def test_run_bindings_and_request_are_frozen_copies(self):
        request = {"question": "TEST_ONLY", "revision": 1}
        binding = {"skills": [{"version": "1"}]}
        run = self.store.create_run(request, binding, "owner")
        request["revision"] = 2
        binding["skills"][0]["version"] = "2"
        captured = self.store.get_run(run["runId"])
        self.assertEqual(captured["request"]["revision"], 1)
        self.assertEqual(captured["binding"]["skills"][0]["version"], "1")
        self.assert_code("IMMUTABLE_RUN_FIELD", self.store.update_run,
                         run["runId"], binding={"skills": []})
        self.store.update_run(run["runId"], businessSystemId="TEST_ONLY", environment="TEST_ONLY")
        self.store.update_run(run["runId"], status="RUNNING")
        self.assert_code("IMMUTABLE_RUN_FIELD", self.store.update_run,
                         run["runId"], businessSystemId="another")

    def test_parent_child_events_are_ordered_and_capture_redactions(self):
        run = self.new_run()
        parent = self.store.start_span(run["runId"], "skill", {"question": "TEST_ONLY"})
        child = self.store.start_span(run["runId"], "http", {"Authorization": "TEST_ONLY"},
                                      parent_span_id=parent, call_id="call-1", caller_type="skill")
        self.store.finish_span(run["runId"], child, "FAILED",
                               error={"code": "HTTP_401", "message": "TEST_ONLY rejection"})
        self.store.finish_span(run["runId"], parent, "FAILED", error={"causeRef": child})
        events = self.store.events(run["runId"])
        self.assertEqual([event["seq"] for event in events], list(range(1, len(events)+1)))
        child_start = next(event for event in events
                           if event["spanId"] == child and event["eventType"] == "STARTED")
        self.assertEqual(child_start["parentSpanId"], parent)
        self.assertEqual(child_start["callId"], "call-1")
        self.assertEqual(child_start["data"]["input"]["Authorization"], "[REDACTED]")
        self.assertTrue(child_start["data"]["redaction"]["hasRedactions"])
        self.assertEqual(self.store.events(run["runId"], after=events[-2]["seq"]), events[-1:])

    def test_cross_run_span_is_rejected(self):
        first, second = self.new_run(), self.new_run()
        parent = self.store.start_span(first["runId"], "skill", {})
        self.assert_code("SPAN_PARENT_MISMATCH", self.store.start_span, second["runId"],
                         "http", {}, parent_span_id=parent)
        self.assert_code("SPAN_RUN_MISMATCH", self.store.event, second["runId"],
                         "http", "TEST_ONLY", {}, span_id=parent)

    def test_concurrent_event_writes_have_unique_contiguous_sequences(self):
        run = self.new_run()
        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(lambda index: self.store.event(
                run["runId"], "TEST_ONLY", "OBSERVED", {"index": index}), range(40)))
        events = self.store.events(run["runId"])
        self.assertEqual([event["seq"] for event in events], list(range(1, 42)))
        self.assertEqual(len({event["eventId"] for event in events}), 41)

    def test_recovery_preserves_started_evidence_and_marks_unknown(self):
        run = self.new_run()
        self.store.update_run(run["runId"], status="RUNNING")
        span = self.store.start_span(run["runId"], "model", {"messages": ["TEST_ONLY"]})
        original_events = self.store.events(run["runId"])
        self.store.close()
        self.store = Store(self.root)
        recovered = self.store.get_run(run["runId"])
        self.assertEqual(recovered["status"], "UNKNOWN")
        self.assertEqual(recovered["traceCompleteness"], "INCOMPLETE")
        events = self.store.events(run["runId"])
        self.assertEqual(events[:len(original_events)], original_events)
        self.assertTrue(any(event["eventType"] == "INCOMPLETE" and event["spanId"] == span
                            for event in events))
        self.assert_code("RUN_ALREADY_FINISHED", self.store.start_span, run["runId"], "model", {})
        self.assert_code("TRACE_GAP_IMMUTABLE", self.store.update_run, run["runId"],
                         traceCompleteness="COMPLETE")

    def test_artifacts_require_existing_owned_files_and_expected_evidence(self):
        run = self.new_run()
        span = self.store.start_span(run["runId"], "report", {})
        output = Path(run["outputDir"]) / "report.html"
        content = b"TEST_ONLY report"
        output.write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        self.assert_code("ARTIFACT_DIGEST_MISMATCH", self.store.register_artifact,
                         run["runId"], span, output, expected_sha256="0"*64)
        self.assertEqual(self.store.artifacts(run["runId"]), [])
        item = self.store.register_artifact(run["runId"], span, output,
                                            expected_sha256=digest, expected_bytes=len(content))
        self.assertEqual(item["sha256"], digest)
        self.assertEqual(item["downloadMapping"]["file"], item["artifactId"])
        self.assert_code("ARTIFACT_ALREADY_REGISTERED", self.store.register_artifact,
                         run["runId"], span, output)
        output.write_bytes(b"changed original")
        self.assert_code("ARTIFACT_ORIGINAL_CHANGED", self.store.artifact, item["artifactId"])
        self.assertEqual(self.store.artifact_records(run["runId"])[0]["sha256"], digest)
        self.assertTrue(any(event["eventType"] == "INTEGRITY_FAILED"
                            for event in self.store.events(run["runId"])))

    def test_output_namespaces_prevent_cross_run_registration(self):
        first, second = self.new_run(), self.new_run()
        span = self.store.start_span(first["runId"], "report", {})
        alien = Path(second["outputDir"]) / "report.html"
        alien.write_text("TEST_ONLY another run", encoding="utf-8")
        self.assert_code("ARTIFACT_PATH_REJECTED", self.store.register_artifact,
                         first["runId"], span, alien)
        self.assert_code("ARTIFACT_MISSING", self.store.register_artifact,
                         first["runId"], span, Path(first["outputDir"]) / "missing.html")

    def test_linked_artifacts_are_rejected_even_if_the_link_target_is_readable(self):
        run = self.new_run()
        span = self.store.start_span(run["runId"], "report", {})
        target = self.root / "outside-report.html"
        target.write_text("TEST_ONLY outside", encoding="utf-8")
        link = Path(run["outputDir"]) / "link.html"
        try:
            link.symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("Current OS identity cannot create symbolic links")
        self.assert_code("ARTIFACT_PATH_REJECTED", self.store.register_artifact,
                         run["runId"], span, link)

    def test_download_audit_can_follow_completed_execution_without_reexecution(self):
        run = self.new_run()
        span = self.store.start_span(run["runId"], "report", {})
        self.store.finish_span(run["runId"], span, "SUCCEEDED")
        self.store.update_run(run["runId"], status="SUCCEEDED")
        download = self.store.start_span(run["runId"], "download", {"file": "TEST_ONLY"},
                                         caller_type="business")
        self.store.finish_span(run["runId"], download, "SUCCEEDED", {"bytes": 1})
        self.assertEqual(self.store.get_run(run["runId"])["status"], "SUCCEEDED")
        self.assert_code("RUN_ALREADY_FINISHED", self.store.start_span,
                         run["runId"], "skill", {})

    def test_failed_trace_write_raises_without_pretending_execution_started(self):
        run = self.new_run()
        with self.store._lock:
            self.store._db.execute("PRAGMA query_only=ON")
        self.assert_code("PERSISTENCE_FAILED", self.store.start_span,
                         run["runId"], "model", {"question": "TEST_ONLY"})
        with self.store._lock:
            self.store._db.execute("PRAGMA query_only=OFF")
        self.assertFalse(any(event["stage"] == "model" for event in self.store.events(run["runId"])))


if __name__ == "__main__":
    unittest.main()
