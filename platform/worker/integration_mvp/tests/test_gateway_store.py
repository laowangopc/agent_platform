"""TEST_ONLY persistence/ownership checks; no model, business API or web service runs."""
import hashlib
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from integration_mvp.store import MVPError, Store


class GatewayStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="TEST_ONLY-gateway-store-")
        self.root = Path(self.temporary.name)
        self.store = Store(self.root)

    def tearDown(self):
        self.store.close()
        self.temporary.cleanup()

    def reopen(self):
        self.store.close()
        self.store = Store(self.root)

    def assert_code(self, code, function, *args, **kwargs):
        with self.assertRaises(MVPError) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)
        return caught.exception

    def run_record(self, owner="caller-a", agent="agent-a", status="SUCCEEDED", question="TEST_ONLY Q"):
        run = self.store.create_run({"agent": agent, "question": question},
                                    {"agent": {"id": agent, "version": "1", "config": {}}}, owner)
        if status != "CREATED":
            self.store.update_run(run["runId"], status=status)
        return run

    def artifact(self, owner="caller-a", name="审查结果.html", content="TEST_ONLY report"):
        run = self.run_record(owner=owner, status="CREATED")
        span = self.store.start_span(run["runId"], "report", {})
        output = Path(run["outputDir"]) / name
        output.write_text(content, encoding="utf-8")
        payload = content.encode("utf-8")
        artifact = self.store.register_artifact(run["runId"], span, output,
                         expected_sha256=hashlib.sha256(payload).hexdigest(), expected_bytes=len(payload))
        self.store.finish_span(run["runId"], span, "SUCCEEDED")
        self.store.update_run(run["runId"], status="SUCCEEDED")
        return artifact

    def test_conversation_reuse_unknown_and_foreign_ids_never_expose_old_identity(self):
        original = self.store.get_or_create_conversation("caller-a", "agent-a")
        self.assertEqual(self.store.get_or_create_conversation(
            "caller-a", "agent-a", original["conversationId"]), original)
        unknown = self.store.get_or_create_conversation("caller-a", "agent-a", "unknown")
        foreign = self.store.get_or_create_conversation("caller-b", "agent-a", original["conversationId"])
        another_agent = self.store.get_or_create_conversation(
            "caller-a", "agent-b", original["conversationId"])
        self.assertEqual(len({item["conversationId"] for item in (
            original, unknown, foreign, another_agent)}), 4)
        self.assertEqual(foreign["owner"], "caller-b")
        self.assertEqual(another_agent["agent"], "agent-b")
        self.assertEqual(self.store.conversation_history(original["conversationId"], "caller-b", "agent-a"), [])
        self.assertEqual(self.store.conversation_history(original["conversationId"], "caller-a", "agent-b"), [])
        self.assertEqual(self.store.conversation_history("unknown", "caller-a", "agent-a"), [])
        self.reopen()
        self.assertEqual(self.store.get_or_create_conversation(
            "caller-a", "agent-a", original["conversationId"]), original)

    def test_history_has_last_complete_pairs_only_and_survives_restart(self):
        conversation = self.store.get_or_create_conversation("caller-a", "agent-a")["conversationId"]
        for index in range(11):
            question, answer = f"TEST_ONLY Q{index}", f"TEST_ONLY A{index}"
            run = self.run_record(question=question)
            self.store.complete_conversation(conversation, "caller-a", "agent-a", run["runId"], question, answer)
        expected = [message for index in range(3, 11) for message in (
            {"role": "user", "content": f"TEST_ONLY Q{index}"},
            {"role": "assistant", "content": f"TEST_ONLY A{index}"})]
        self.assertEqual(self.store.conversation_history(conversation, "caller-a", "agent-a"), expected)
        self.assertEqual(self.store.conversation_history(conversation, "caller-a", "agent-a", 1), expected[-2:])
        self.assertEqual(self.store.conversation_history(conversation, "caller-a", "agent-a", 0), [])
        self.reopen()
        self.assertEqual(self.store.conversation_history(conversation, "caller-a", "agent-a"), expected)

    def test_unsuccessful_or_empty_turns_are_not_model_history(self):
        conversation = self.store.get_or_create_conversation("caller-a", "agent-a")["conversationId"]
        for status in ("CREATED", "RUNNING", "PARTIAL", "FAILED", "UNKNOWN"):
            run = self.run_record(status=status)
            self.store.complete_conversation(conversation, "caller-a", "agent-a", run["runId"], "Q", "A")
        for question, answer in (("", "A"), ("Q", "  "), ("Q", None), ({"input": "Q"}, "A")):
            run = self.run_record()
            self.store.complete_conversation(conversation, "caller-a", "agent-a", run["runId"], question, answer)
        self.assertEqual(self.store.conversation_history(conversation, "caller-a", "agent-a"), [])

    def test_turn_run_ownership_and_agent_are_checked_before_append(self):
        conversation = self.store.get_or_create_conversation("caller-a", "agent-a")["conversationId"]
        for run in (self.run_record(owner="caller-b"), self.run_record(agent="agent-b")):
            error = self.assert_code("NOT_FOUND", self.store.complete_conversation,
                     conversation, "caller-a", "agent-a", run["runId"], "Q", "A")
            self.assertEqual(error.status, 404)
        run = self.run_record()
        self.assert_code("NOT_FOUND", self.store.complete_conversation,
                         conversation, "caller-b", "agent-a", run["runId"], "Q", "A")
        self.assertEqual(self.store.conversation_history(conversation, "caller-a", "agent-a"), [])

    def test_run_declared_conversation_cannot_be_reassigned_even_with_same_owner_and_agent(self):
        first = self.store.get_or_create_conversation("caller-a", "agent-a")["conversationId"]
        second = self.store.get_or_create_conversation("caller-a", "agent-a")["conversationId"]
        run = self.store.create_run({"agent": "agent-a", "question": "Q", "conversationId": first},
                                   {"agent": {"id": "agent-a"}}, "caller-a")
        self.store.update_run(run["runId"], status="SUCCEEDED")
        self.assert_code("NOT_FOUND", self.store.complete_conversation,
                         second, "caller-a", "agent-a", run["runId"], "Q", "A")
        self.assertEqual(self.store.conversation_history(second, "caller-a", "agent-a"), [])
        self.store.complete_conversation(first, "caller-a", "agent-a", run["runId"], "Q", "A")
        self.assertEqual(len(self.store.conversation_history(first, "caller-a", "agent-a")), 2)

    def test_same_run_is_idempotent_under_concurrency_and_cannot_move_to_other_conversation(self):
        conversation = self.store.get_or_create_conversation("caller-a", "agent-a")["conversationId"]
        run = self.run_record()
        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(lambda _: self.store.complete_conversation(
                conversation, "caller-a", "agent-a", run["runId"], "TEST_ONLY Q", "TEST_ONLY A"), range(32)))
        expected = [{"role": "user", "content": "TEST_ONLY Q"}, {"role": "assistant", "content": "TEST_ONLY A"}]
        self.assertEqual(self.store.conversation_history(conversation, "caller-a", "agent-a"), expected)
        self.reopen()
        self.store.complete_conversation(conversation, "caller-a", "agent-a", run["runId"], "changed", "changed")
        another = self.store.get_or_create_conversation("caller-a", "agent-a")["conversationId"]
        self.store.complete_conversation(another, "caller-a", "agent-a", run["runId"], "Q", "A")
        self.assertEqual(self.store.conversation_history(conversation, "caller-a", "agent-a"), expected)
        self.assertEqual(self.store.conversation_history(another, "caller-a", "agent-a"), [])

    def test_concurrent_turns_are_whole_pairs_and_history_is_returned_as_a_snapshot(self):
        conversation = self.store.get_or_create_conversation("caller-a", "agent-a")["conversationId"]
        runs = [self.run_record(question=f"Q{index}") for index in range(20)]
        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(lambda indexed: self.store.complete_conversation(
                conversation, "caller-a", "agent-a", indexed[1]["runId"],
                f"Q{indexed[0]}", f"A{indexed[0]}"), enumerate(runs)))
        history = self.store.conversation_history(conversation, "caller-a", "agent-a", 30)
        self.assertEqual(len(history), 40)
        self.assertEqual(len({message["content"] for message in history[::2]}), 20)
        for question, answer in zip(history[::2], history[1::2]):
            self.assertEqual(question["role"], "user")
            self.assertEqual(answer["role"], "assistant")
            self.assertEqual(question["content"][1:], answer["content"][1:])
        history[0]["content"] = "mutated external snapshot"
        self.assertNotEqual(self.store.conversation_history(conversation, "caller-a", "agent-a", 30)[0], history[0])

    def test_turn_write_failure_rolls_back_without_partial_history(self):
        conversation = self.store.get_or_create_conversation("caller-a", "agent-a")["conversationId"]
        run = self.run_record()
        with self.store._lock:
            self.store._db.execute("CREATE TRIGGER reject_turn BEFORE INSERT ON open_conversation_turns "
                                   "BEGIN SELECT RAISE(ABORT, 'TEST_ONLY persistence failure'); END")
        self.assert_code("PERSISTENCE_FAILED", self.store.complete_conversation,
                         conversation, "caller-a", "agent-a", run["runId"], "Q", "A")
        self.assertEqual(self.store.conversation_history(conversation, "caller-a", "agent-a"), [])
        with self.store._lock:
            self.store._db.execute("DROP TRIGGER reject_turn")
        self.store.complete_conversation(conversation, "caller-a", "agent-a", run["runId"], "Q", "A")
        self.assertEqual(len(self.store.conversation_history(conversation, "caller-a", "agent-a")), 2)

    def test_audit_and_history_redact_secrets_and_persist_with_server_timestamp(self):
        secret = "TEST_ONLY_gateway_not_a_real_secret"
        self.store.register_secret(secret)
        conversation = self.store.get_or_create_conversation("caller-a", "agent-a")["conversationId"]
        run = self.run_record(question=f"Q {secret}")
        self.store.complete_conversation(conversation, "caller-a", "agent-a", run["runId"], f"Q {secret}", f"A {secret}")
        self.store.put_asset("model", "TEST_ONLY", {"status": "DRAFT"})
        for index in range(3):
            self.store.add_open_audit({"auditId": str(index), "callerId": "caller-a", "httpStatus": 401,
                 "createdAt": "forged", "Authorization": "TEST_ONLY_header",
                 "nested": {"api_key": "TEST_ONLY_nested"}, "error": f"received {secret}",
                 "url": "https://example.invalid/?token=TEST_ONLY_url"})
        audit = self.store.list_open_audit(2)
        self.assertEqual([item["auditId"] for item in audit], ["2", "1"])
        self.assertEqual(len(self.store.list_open_audit()), 3)
        self.assertEqual(self.store.list_open_audit(0), [])
        for item in audit:
            self.assertNotEqual(item["createdAt"], "forged")
            self.assertIsNotNone(datetime.fromisoformat(item["createdAt"]).tzinfo)
            self.assertEqual(item["Authorization"], "[REDACTED]")
            self.assertEqual(item["statusCode"], 401)
        serialized = json.dumps({"audit": audit, "history": self.store.conversation_history(
            conversation, "caller-a", "agent-a")}, ensure_ascii=False)
        for value in (secret, "TEST_ONLY_header", "TEST_ONLY_nested", "TEST_ONLY_url"):
            self.assertNotIn(value, serialized)
        self.reopen()
        self.assertEqual(self.store.list_open_audit(2), audit)
        self.assertNotIn(secret, json.dumps(self.store.conversation_history(conversation, "caller-a", "agent-a")))

    def test_audit_concurrency_and_failure_do_not_silently_drop_records(self):
        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(lambda index: self.store.add_open_audit({"auditId": str(index)}), range(32)))
        self.assertEqual({item["auditId"] for item in self.store.list_open_audit()}, {str(i) for i in range(32)})
        with self.store._lock:
            self.store._db.execute("PRAGMA query_only=ON")
        try:
            self.assert_code("PERSISTENCE_FAILED", self.store.add_open_audit, {"auditId": "failed"})
        finally:
            with self.store._lock:
                self.store._db.execute("PRAGMA query_only=OFF")
        self.assertEqual(len(self.store.list_open_audit()), 32)

    def test_audit_read_view_prefers_final_without_mutating_started_evidence(self):
        self.store.add_open_audit({"auditId": "call-a", "phase": "STARTED", "statusCode": None})
        self.store.add_open_audit({"auditId": "call-b", "phase": "STARTED", "statusCode": None})
        self.store.add_open_audit({"auditId": "call-a", "phase": "FINAL", "statusCode": 200, "durationMs": 12})
        self.store.add_open_audit({"auditId": "call-c", "phase": "STARTED", "statusCode": None})
        self.store.add_open_audit({"auditId": "call-b", "phase": "FINAL", "statusCode": 401, "durationMs": 3})
        # Even an out-of-order STARTED observation cannot hide an already persisted FINAL.
        self.store.add_open_audit({"auditId": "call-a", "phase": "STARTED", "statusCode": None})
        calls = self.store.list_open_audit()
        self.assertEqual([item["auditId"] for item in calls], ["call-a", "call-b", "call-c"])
        self.assertEqual([item["phase"] for item in calls], ["FINAL", "FINAL", "STARTED"])
        self.assertEqual([item["statusCode"] for item in self.store.list_open_audit(2)], [200, 401])
        with self.store._lock:
            self.assertEqual(self.store._db.execute("SELECT COUNT(*) FROM audit WHERE action='open.api'").fetchone()[0], 6)
        self.reopen()
        self.assertEqual(self.store.list_open_audit(), calls)

    def test_audit_entries_without_call_id_remain_independent(self):
        self.store.add_open_audit({"statusCode": 404, "path": "/api/open/unknown"})
        self.store.add_open_audit({"statusCode": 401, "path": "/api/open/v1/agent/chat"})
        self.assertEqual([item["statusCode"] for item in self.store.list_open_audit()], [401, 404])

    def test_public_names_are_unique_readable_owned_and_stable_after_restart(self):
        first = self.artifact(content="TEST_ONLY first report")
        second = self.artifact(content="TEST_ONLY second report")
        foreign = self.artifact(owner="caller-b", content="TEST_ONLY another caller")
        names = [self.store.public_report_file(item["artifactId"]) for item in (first, second, foreign)]
        self.assertEqual(len(set(names)), 3)
        for item, name in zip((first, second, foreign), names):
            self.assertTrue(name.endswith("_审查结果.html"))
            self.assertNotIn("/", name)
            self.assertNotIn("\\", name)
            self.assertEqual(self.store.public_report_file(item["artifactId"]), name)
            self.assertEqual(self.store.find_public_report(name, item["owner"])["artifactId"], item["artifactId"])
            self.assertEqual(self.store.find_public_report(item["artifactId"], item["owner"])["artifactId"], item["artifactId"])
        self.assertEqual(self.store.artifact_record(first["artifactId"])["downloadMapping"]["file"], first["artifactId"])
        self.reopen()
        for item, name in zip((first, second, foreign), names):
            self.assertEqual(self.store.public_report_file(item["artifactId"]), name)
            self.assertEqual(self.store.find_public_report(name, item["owner"])["sha256"], item["sha256"])
        self.assert_code("NOT_FOUND", self.store.find_public_report, names[0], "caller-b")
        self.assert_code("NOT_FOUND", self.store.find_public_report, first["artifactId"], "caller-b")
        self.assert_code("NOT_FOUND", self.store.find_public_report, "审查结果.html", "caller-a")

    def test_invalid_names_and_foreign_owners_are_not_found_before_any_file_access(self):
        item = self.artifact()
        name = self.store.public_report_file(item["artifactId"])
        with patch.object(self.store, "artifact", side_effect=AssertionError("must authorize before file access")):
            for bad in ("", ".", "..", "./"+name, "../"+name, "folder/"+name, "folder\\"+name,
                        "/"+name, "C:\\"+name, "C:"+name, "\\\\server\\share\\"+name, name+"\x00", None):
                error = self.assert_code("NOT_FOUND", self.store.find_public_report, bad, "caller-a")
                self.assertEqual(error.status, 404)
            self.assert_code("NOT_FOUND", self.store.find_public_report, name, "caller-b")
            self.assert_code("NOT_FOUND", self.store.find_public_report, item["artifactId"], "caller-b")

    def test_concurrent_alias_creation_and_download_lookup_keep_original_identity(self):
        item = self.artifact()
        with ThreadPoolExecutor(max_workers=8) as executor:
            aliases = list(executor.map(lambda _: self.store.public_report_file(item["artifactId"]), range(24)))
        self.assertEqual(len(set(aliases)), 1)
        Path(item["storageRef"]).write_text("TEST_ONLY changed original", encoding="utf-8")
        with patch.object(self.store, "artifact", side_effect=AssertionError("lookup must not read original bytes")):
            registration = self.store.find_public_report(aliases[0], "caller-a")
        self.assertEqual(registration["artifactId"], item["artifactId"])
        self.assertEqual(registration["verification"], "REGISTRATION_ONLY")
        self.assertEqual(self.store.artifact_record(item["artifactId"])["artifactState"], "AVAILABLE")
        # The download starts its own span before asking artifact() to verify the original.
        self.assert_code("ARTIFACT_ORIGINAL_CHANGED", self.store.artifact, registration["artifactId"])
        self.assertEqual(self.store.public_report_file(item["artifactId"]), aliases[0])
        self.assertEqual(self.store.artifact_record(item["artifactId"])["artifactState"], "INTEGRITY_FAILED")

    def test_long_unicode_report_name_retains_extension_and_readable_stem(self):
        item = self.artifact(name="审查结果"*20+".html")
        name = self.store.public_report_file(item["artifactId"])
        self.assertTrue(name.endswith(".html"))
        self.assertIn("审查结果", name)
        self.assertLessEqual(len(name.encode("utf-8")), 240)
        self.assertEqual(self.store.find_public_report(name, "caller-a")["artifactId"], item["artifactId"])


if __name__ == "__main__":
    unittest.main()
