"""Real-service acceptance for the business facade and Harness runtime.

This module is deliberately write-only in normal development: importing it and
running ``--help`` perform no credential reads, filesystem writes, or HTTP.  A
real run creates one uniquely named synthetic package and evidence directory;
it never mutates a customer package and never sends a model or external write.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
import traceback
import uuid


def _redact(value, secrets=()):
    if isinstance(value, dict):
        return {k: "[REDACTED]" if re.search(r"password|secret|authorization|token|credential", str(k), re.I) else _redact(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v, secrets) for v in value]
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "[REDACTED]")
    return value


class HarnessAcceptance:
    def __init__(self, args):
        import httpx
        self.args = args
        self.source = Path(args.source_root).resolve(strict=True)
        state_path = Path(args.state_file).expanduser() if args.state_file else self.source.parent / "data" / "local-launch.json"
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        token = os.getenv("UAP_VERIFY_BEARER_TOKEN") or state.get("devToken")
        if not token:
            raise ValueError("Use UAP_VERIFY_BEARER_TOKEN or an authorized local-launch state file")
        self.secrets = [value for value in (token, state.get("serviceToken", ""), state.get("secretKey", "")) if value]
        self.client = httpx.Client(base_url=args.api_base.rstrip("/"), headers={"Authorization": "Bearer " + token}, timeout=args.timeout, trust_env=False)
        self.second = None
        second = os.getenv("UAP_VERIFY_SECOND_BEARER_TOKEN")
        if second:
            self.second = httpx.Client(base_url=args.api_base.rstrip("/"), headers={"Authorization": "Bearer " + second}, timeout=args.timeout, trust_env=False)
            self.secrets.append(second)
        self.output = Path(args.output).expanduser().absolute() if args.output else self.source.parent / "evidence" / ("harness-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:8])
        if self.output.resolve().is_relative_to(self.source):
            raise ValueError("Evidence must be outside the product source directory")
        if self.output.exists():
            raise ValueError("Evidence output must be new; refusing to overwrite prior evidence")
        self.output.mkdir(parents=True, mode=0o700)
        self.checks, self.started = [], datetime.now(timezone.utc).isoformat()
        self.suite = uuid.uuid4().hex[:12]

    def close(self):
        self.client.close()
        if self.second:
            self.second.close()

    def save(self, name, data):
        (self.output / name).write_text(json.dumps(_redact(data, self.secrets), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def result(self):
        counts = {s: sum(x["status"] == s for x in self.checks) for s in ("PASS", "FAIL", "SKIP")}
        classification = "LOCAL_SCOPE_PASSED_WITH_EXPLICIT_SKIPS" if not counts["FAIL"] and counts["SKIP"] else "SYNTHETIC_LIVE_REAL_HTTP_INTEGRATION"
        self.save("results.json", {"classification": classification, "suiteId": self.suite, "startedAt": self.started, "updatedAt": datetime.now(timezone.utc).isoformat(), "checks": self.checks, "counts": counts, "scope": "real Core/Semantic/Worker HTTP; isolated synthetic package; no model call; no customer write; not production qualification"})
        return counts

    def check(self, name, condition, detail=None):
        item = {"name": name, "status": "PASS" if condition else "FAIL", "passed": bool(condition), "detail": _redact(detail, self.secrets)}
        self.checks.append(item); self.result()
        if not condition:
            raise AssertionError(name + ": " + str(item["detail"]))

    def skip(self, name, reason):
        self.checks.append({"name": name, "status": "SKIP", "passed": None, "reason": reason}); self.result()

    def req(self, method, path, body=None, expected=200, client=None, **kwargs):
        response = (client or self.client).request(method, path, json=body, **kwargs)
        raw = response.text[:4000]
        try: data = response.json()
        except ValueError: data = raw
        self.save("http-" + str(len(list(self.output.glob("http-*.json")))).zfill(3) + ".json", {"method": method, "path": path, "status": response.status_code, "response": data})
        if response.status_code != expected:
            raise AssertionError(path + " HTTP " + str(response.status_code) + ": " + str(_redact(raw, self.secrets)))
        return data

    def isolated_package(self):
        package_id = "verify-harness-" + self.suite
        ns = "urn:uap:" + package_id + ":"
        self.query = "SELECT ?item ?amount WHERE { ?item <" + ns + "amount> ?amount } ORDER BY ?item"
        self.inputs = {"query": self.query, "mode": "asserted"}
        schema = {"type": "object", "required": ["query"], "properties": {"query": {"type": "string"}, "mode": {"type": "string", "enum": ["asserted", "materialized"]}}, "additionalProperties": False}
        return {
            "id": package_id, "version": "1.0.0", "name": "Harness 独立合成验收", "classification": "SYNTHETIC_ACCEPTANCE",
            "ontology": {"turtle": "@prefix ex: <" + ns + "> .\n@prefix owl: <http://www.w3.org/2002/07/owl#> .\nex:Item a owl:Class .\nex:amount a owl:DatatypeProperty .\n", "shapes": ""},
            "objectTypes": [{"id": "Item", "name": "Synthetic item", "fields": [{"name": "amount", "type": "number", "required": True}]}],
            "seedObjects": [{"id": "item-1", "type": "Item", "values": {"amount": 10}}],
            "rules": [{"id": "synthetic-rule", "name": "Synthetic deterministic rule", "expression": "1 = 1"}],
            "skills": [{"id": "inspect-items", "name": "Inspect pinned synthetic items", "version": "1.0.0", "inputSchema": schema, "outputSchema": {"type": "object"}, "toolIds": ["semantic.query"], "dependencies": []}],
            "agents": [{"id": "item-analyst", "name": "Synthetic analyst", "instructions": "Read only the pinned snapshot. User notes are not verified facts.", "skillIds": ["inspect-items"]}],
            "actions": [], "workflows": [], "pages": [{"id": "items", "name": "Items", "kind": "list", "objectType": "Item"}],
            "tests": [{"id": "synthetic-rule-true", "inputs": {}, "expectedDecisions": {"synthetic-rule": "pass"}}],
            "businessApp": {"enabled": True, "agentId": "item-analyst", "mode": "deterministic", "inputSchema": schema},
            "report": {"title": "Harness 合成验收报告", "template": "<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>{{ title }}</title><body><h1>{{ title }}</h1><p>{{ result.summary }}</p><p>合成验收，不代表生产业务结论。</p></body></html>"},
        }

    def wait_run(self, task):
        """Wait for the submitted task without creating a replacement turn."""
        run = task.get('run', task)
        run_id = run['id']
        deadline = time.monotonic() + self.args.timeout
        # A fast task may already be terminal in the business facade, whose
        # response deliberately omits snapshot and raw evidence fields. Read
        # the authorized run detail before asserting its immutable binding.
        if run.get('status') not in {'CREATED', 'RUNNING', 'RECOVERING', 'APPROVED'}:
            return self.req('GET', '/runs/' + run_id)
        while run.get('status') in {'CREATED', 'RUNNING', 'RECOVERING', 'APPROVED'}:
            if time.monotonic() >= deadline:
                self.save(run_id + '-poll-timeout.json', run)
                raise TimeoutError('Original Harness task has not finished: ' + run_id)
            time.sleep(.25)
            run = self.req('GET', '/runs/' + run_id)
        return run

    def publish_snapshot(self, package):
        self.req("POST", "/packages", package)
        published = self.req("POST", f"/packages/{package['id']}/versions/{package['version']}/publish", {})
        self.check("package published", published.get("status") == "PUBLISHED", published)
        seeded = self.req("POST", f"/packages/{package['id']}/versions/{package['version']}/seed", {})
        self.check("synthetic objects seeded", int(seeded.get("created", 0)) > 0, seeded)
        snapshot = self.req("POST", "/snapshots", {"packageId": package["id"], "version": package["version"]})
        self.check("snapshot ready", snapshot.get("status") == "READY", snapshot)
        return snapshot

    def run(self):
        who = self.req("GET", "/me")
        self.check("real authenticated builder identity", bool(who.get("subject") and who.get("tenantId")) and "BUILDER" in who.get("roles", []), who)
        self.check("builder facade is available", isinstance(self.req("GET", "/agent-assets"), list))
        package = self.isolated_package(); snapshot = self.publish_snapshot(package)
        self.save("fixture-resources.json", {"classification": "SYNTHETIC_ACCEPTANCE", "packageId": package["id"], "version": package["version"], "snapshotId": snapshot["id"], "lifecycle": "retained as acceptance evidence; no customer data modified", "identityBoundary": "One existing real identity proves facade/runtime behavior, not organizational separation"})
        manifest = self.req("GET", "/business/apps/" + package["id"])
        self.check("business facade binds published version", manifest.get("packageId") == package["id"] and manifest.get("version") == package["version"] and manifest.get("readiness", {}).get("ready") is True, manifest)
        self.check("business facade does not expose execution internals", not any(k in manifest for k in ("request", "context", "credentials", "_harness")), manifest)
        bad = {"prompt": "probe", "packageId": "forged", "version": "9.9.9", "mode": "model", "subject": "forged"}
        self.req("POST", f"/business/apps/{package['id']}/tasks", bad, expected=400)
        self.check("business facade rejects client binding fields", True)

        business_root = f"/business/apps/{package['id']}"
        runtime = self.req("GET", business_root + "/runtime")
        self.check("business runtime exposes presentation without engine configuration", bool(runtime.get("pages")) and not any(k in runtime for k in ("ontology", "rules", "capabilityBindings", "skills")), runtime)
        visible = self.req("GET", business_root + "/objects/Item?appVersion=1.0.0")
        self.check("business object list uses released app binding", len(visible) == 1 and visible[0].get("values", {}).get("amount") == 10, visible)
        self.req("POST", business_root + "/objects/Item?appVersion=1.0.0", {"id":"temporary-business-item", "values":{"amount":2}})
        self.req("DELETE", business_root + "/objects/Item/temporary-business-item?appVersion=1.0.0&expectedVersion=1")
        self.req("POST", business_root + "/objects/Item?appVersion=1.0.0", {"id":"forged-item","values":{"amount":2},"subject":"forged"}, expected=400)
        self.check("business object create delete and override rejection", len(self.req("GET", business_root + "/objects/Item?appVersion=1.0.0")) == 1)

        session = self.req("POST", "/harness/sessions", {"packageId": package["id"], "version": package["version"], "agentId": package["agents"][0]["id"], "contextPolicy": {"memoryEnabled": False, "recentTurns": 6, "maxCharacters": 24000}})
        sid, revision = session["id"], int(session["revision"])
        self.check("Harness session is pinned", session.get("snapshotId") == snapshot.get("id") and session.get("status") == "OPEN", session)
        memory = self.req("POST", f"/harness/sessions/{sid}/memories", {"content": "Acceptance note: user supplied, not a business fact"})
        mid = memory["id"]
        self.req("PUT", f"/harness/sessions/{sid}/memories/{mid}", {"content": "Updated acceptance note", "expectedRevision": 1})
        self.req("PUT", f"/harness/sessions/{sid}/memories/{mid}", {"content": "stale", "expectedRevision": 1}, expected=409)
        self.check("memory CRUD has revision CAS", True)

        first = self.req("POST", f"/business/apps/{package['id']}/tasks", {"prompt": "分析当前业务包", "inputs": self.inputs, "sessionId": sid, "clientTurnId": "turn-1-" + self.suite, "expectedRevision": revision})
        first = self.wait_run(first)
        run1 = first.get("id") or first.get("run", {}).get("id")
        self.check("business turn completes", first.get("status") == "COMPLETED" and run1, first)
        session_after = self.req("GET", f"/harness/sessions/{sid}")
        self.check("conversation stores user and assistant messages", len(session_after.get("messages", [])) >= 2 and int(session_after["revision"]) > revision, session_after)
        revision2 = int(session_after["revision"])
        duplicate = self.req("POST", f"/harness/sessions/{sid}/turns", {"prompt": "分析当前业务包", "inputs": self.inputs, "clientTurnId": "turn-1-" + self.suite, "expectedRevision": 1})
        self.check("same clientTurnId is idempotent", duplicate.get("reused") is True and duplicate.get("run", {}).get("id") == run1, duplicate)
        self.check("idempotent turn creates no new messages or revision", duplicate.get("session", {}).get("revision") == revision2 and duplicate.get("session", {}).get("messages") == session_after.get("messages"), duplicate.get("session"))
        self.req("POST", f"/harness/sessions/{sid}/turns", {"prompt": "different", "inputs": {}, "clientTurnId": "turn-1-" + self.suite, "expectedRevision": revision2}, expected=409)
        self.check("same clientTurnId rejects different input", True)

        runtime = self.req("GET", f"/harness/sessions/{sid}/runtime")
        self.check("runtime is real LangGraph checkpoint", runtime.get("engine") == "langgraph" and runtime.get("durability") == "sync" and runtime.get("hasCheckpoint") is True and runtime.get("readOnly") is True, runtime)
        events = self.req("GET", f"/harness/sessions/{sid}/events")
        rows = events.get("events", [])
        self.check("runtime events are ordered and bound", bool(rows) and [x.get("seq") for x in rows] == sorted(set(x.get("seq") for x in rows)) and all(x.get("runId") == run1 for x in rows) and {"tool-started", "tool-completed", "skill-completed", "completed"}.issubset({x.get("type") for x in rows}), events)
        cursor = events.get("nextCursor", 0)
        self.check("event cursor is repeatable", not self.req("GET", f"/harness/sessions/{sid}/events?after={cursor}").get("events"), cursor)

        self.req("PUT", f"/business/apps/{package['id']}/objects/Item/item-1?appVersion={package['version']}", {"expectedVersion": 1, "values": {"amount": 20}})
        new_snapshot = self.req("POST", "/snapshots", {"packageId": package["id"], "version": package["version"]})
        self.check("new snapshot captures changed source", new_snapshot.get("status") == "READY" and new_snapshot.get("id") != snapshot["id"] and new_snapshot.get("digest") != snapshot.get("digest"), new_snapshot)
        second_turn = self.req("POST", f"/business/apps/{package['id']}/tasks", {"prompt": "请再次复核并保持快照边界", "inputs": self.inputs, "sessionId": sid, "clientTurnId": "turn-2-" + self.suite, "expectedRevision": revision2})
        second_turn = self.wait_run(second_turn)
        run2 = second_turn.get("id") or second_turn.get("run", {}).get("id")
        self.check("second conversation turn completes", second_turn.get("status") == "COMPLETED" and run2 and run2 != run1, second_turn)
        two_turn_session = self.req("GET", f"/harness/sessions/{sid}")
        self.check("two real turns remain in one conversation", sum(m.get("role") == "user" for m in two_turn_session.get("messages", [])) == 2 and sum(m.get("role") == "assistant" for m in two_turn_session.get("messages", [])) == 2, two_turn_session)

        optin = self.req("POST", "/harness/sessions", {"packageId": package["id"], "version": package["version"], "agentId": package["agents"][0]["id"], "contextPolicy": {"memoryEnabled": True, "recentTurns": 2, "maxCharacters": 12000}})
        optin_memories = self.req("GET", f"/harness/sessions/{optin['id']}/memories")
        self.check("memory opt-in is explicit and package scoped", optin.get("contextPolicy", {}).get("memoryEnabled") is True and any(m.get("id") == mid for m in optin_memories), {"policy": optin.get("contextPolicy"), "memories": optin_memories})

        raw = self.req("GET", "/runs/" + run1)
        evidence = self.req("GET", "/artifacts/" + raw["artifactId"] + "/evidence") if raw.get("artifactId") else {}
        second_raw = self.req("GET", "/runs/" + run2)
        original_facts = [f for f in second_raw.get("result", {}).get("facts", []) if f.get("id") == "item-1" and f.get("type") == "Item"]
        self.check("run and evidence retain immutable binding", raw.get("snapshotId") == snapshot["id"] and second_raw.get("snapshotId") == snapshot["id"] and evidence.get("snapshotId") == snapshot["id"] and evidence.get("snapshotDigest") == snapshot.get("digest") and evidence.get("packageDigest") == snapshot.get("packageDigest") and bool(original_facts) and original_facts[0].get("values", {}).get("amount") == 10, {"firstRun": raw, "secondRun": second_raw, "evidence": evidence})
        self.skip("model context inclusion/exclusion", "This suite deliberately runs deterministic mode with no model call. Memory CRUD and opt-in configuration do not prove inclusion or exclusion in an actual model prompt")

        released_next = json.loads(json.dumps(package))
        released_next["version"] = "1.0.1"
        released_next["seedObjects"][0]["values"]["amount"] = 30
        next_version_snapshot = self.publish_snapshot(released_next)
        latest = self.req("GET", "/business/apps/" + package["id"])
        historical = self.req("GET", f"/harness/sessions/{sid}")
        self.req("GET", business_root + "/objects/Item?appVersion=1.0.0", expected=409)
        self.check("old business page cannot silently use new application version", True)
        self.check("new publication preserves historical session version", latest.get("version") == "1.0.1" and historical.get("version") == "1.0.0" and historical.get("snapshotId") == snapshot["id"], {"latest": latest, "historical": historical})
        retained = self.req("POST", f"/business/apps/{package['id']}/tasks", {"prompt": "继续原版本会话，不使用新发布的数据", "inputs": self.inputs, "sessionId": sid, "clientTurnId": "turn-retained-" + self.suite, "expectedRevision": historical["revision"]})
        retained = self.wait_run(retained)
        retained_facts = [f for f in retained.get('result', {}).get('facts', []) if f.get('id') == 'item-1' and f.get('type') == 'Item']
        self.check("old session continues with original release and snapshot after publication", retained.get('status') == 'COMPLETED' and retained.get('version') == '1.0.0' and retained.get('snapshotId') == snapshot['id'] and bool(retained_facts) and retained_facts[0].get('values', {}).get('amount') == 10, retained)

        self.req("DELETE", f"/harness/sessions/{sid}/memories/{mid}?expectedRevision=2", expected=200)
        self.check("deleted memory is absent from future CRUD", not any(m.get("id") == mid for m in self.req("GET", f"/harness/sessions/{sid}/memories")), mid)
        evidence_after_delete = self.req("GET", "/artifacts/" + raw["artifactId"] + "/evidence")
        self.check("memory deletion does not rewrite historical evidence", evidence_after_delete == evidence)
        self.req("POST", f"/harness/sessions/{optin['id']}/close", {"expectedRevision": int(self.req("GET", f"/harness/sessions/{optin['id']}")["revision"])})
        closed = self.req("POST", f"/harness/sessions/{sid}/close", {"expectedRevision": int(self.req("GET", f"/harness/sessions/{sid}")["revision"])})
        self.check("session closes", closed.get("status") == "CLOSED", closed)
        self.req("POST", f"/harness/sessions/{sid}/turns", {"prompt": "after close", "inputs": {}, "clientTurnId": "turn-closed-" + self.suite, "expectedRevision": int(closed["revision"])}, expected=409)
        self.check("closed session rejects new turns", True)
        if self.second:
            second_who = self.req("GET", "/me", client=self.second)
            self.check("second token has a genuinely different identity", (who.get("tenantId"), who.get("subject")) != (second_who.get("tenantId"), second_who.get("subject")), second_who)
            self.req("GET", f"/harness/sessions/{sid}", expected=404, client=self.second)
            self.req("GET", f"/harness/sessions/{sid}/memories", expected=404, client=self.second)
            other_sessions = self.req("GET", "/harness/sessions", client=self.second)
            self.check("second identity session list omits this session", all(s.get("id") != sid for s in other_sessions))
            self.check("second genuine identity cannot read session", True)
        else:
            self.skip("cross-user isolation live check", "No genuine second bearer token configured; identity is never forged with request headers")
        self.save("fixture-resources.json", {"classification": "SYNTHETIC_ACCEPTANCE", "packageId": package["id"], "versions": ["1.0.0", "1.0.1"], "snapshots": [snapshot["id"], new_snapshot["id"], next_version_snapshot["id"]], "sessions": [sid, optin["id"]], "runs": [run1, run2], "memoryId": mid, "lifecycle": "sessions closed; note deleted; immutable synthetic releases/snapshots/results retained as evidence", "identityBoundary": "One real identity proves facade/runtime behavior; cross-user check requires a genuine second bearer token"})
        return self.result()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run real-service Harness acceptance against isolated synthetic data")
    parser.add_argument("--source-root", default=str(Path(__file__).resolve().parents[1]))
    parser.add_argument("--state-file")
    parser.add_argument("--api-base", default="http://127.0.0.1:8088/api")
    parser.add_argument("--output")
    parser.add_argument("--timeout", type=float, default=120)
    args = parser.parse_args(argv)
    suite = HarnessAcceptance(args)
    try:
        counts = suite.run()
        print(json.dumps(counts, ensure_ascii=False))
        return 1 if counts["FAIL"] else 0
    except Exception as exc:
        suite.save("fatal.json", {"error": str(exc), "traceback": traceback.format_exc()})
        suite.checks.append({"name": "suite completion", "status": "FAIL", "passed": False, "error": _redact(str(exc), suite.secrets)})
        suite.result()
        print("FAIL " + _redact(str(exc), suite.secrets))
        return 1
    finally:
        suite.close()


if __name__ == "__main__":
    raise SystemExit(main())
