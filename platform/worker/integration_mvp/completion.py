"""Completion requirements evaluated exclusively against actual execution evidence."""
from __future__ import annotations

from collections import Counter
import copy
from pathlib import Path
import re


def effective_policy(binding, request=None):
    config = binding.get('agent', {}).get('config', {})
    if config.get('completionPolicy') is not None:
        return copy.deepcopy(config['completionPolicy']), 'agent-config'
    skills = binding.get('skills', {})
    bank = [aid for aid, asset in skills.items() if asset.get('config', {}).get('adapter') in {
        'bank-acceptance-v1.5.3', 'bank-acceptance-family-v1'}]
    question = (request or {}).get('question', '')
    explicit_scenario = config.get('scenario') == 'bank-acceptance'
    dedicated = bool(bank) and len(bank) == len(skills)
    requested = isinstance(question, str) and re.search(r'银承|银行承兑|承兑汇票', question) and re.search(r'审查|审核|报告', question)
    if explicit_scenario or dedicated or (bank and requested):
        if len(bank) != 1:
            raise ValueError('银承场景须绑定一项明确的银承 Skill，或显式配置完成条件选择所需能力。')
        return {'requiredSkills': bank, 'reports': {'minimum': 2, 'types': {'html': 1, 'json': 1}}}, (
            'scenario-default' if explicit_scenario or dedicated else 'request-scenario-default')
    return None, 'generic-execution-default'


def normalize_policy(value):
    if value is None:
        return {"requiredSkills": [], "requiredTools": [], "requiredRules": [], "requiredFunctions": [],
                "reports": {"minimum": 0, "types": {}}, "configured": False}
    allowed = {"requiredSkills", "requiredTools", "requiredRules", "requiredFunctions", "reports"}
    if not isinstance(value, dict) or set(value) - allowed:
        raise ValueError("完成条件须使用 requiredSkills、requiredTools、requiredRules、requiredFunctions 和 reports。")
    result = {"configured": True}
    for key in ("requiredSkills", "requiredTools"):
        refs = value.get(key, [])
        if not isinstance(refs, list) or any(not isinstance(ref, str) or not ref.strip() for ref in refs) or len(refs) != len(set(refs)):
            raise ValueError(key + " 须为不重复的资产编号数组。")
        result[key] = list(refs)
    for key, id_key in (("requiredRules", "ruleId"), ("requiredFunctions", "functionId")):
        refs = value.get(key, [])
        if not isinstance(refs, list) or any(not isinstance(ref, dict) or set(ref) != {"ontologyId", id_key} or any(
                not isinstance(ref[field], str) or not ref[field].strip() for field in ("ontologyId", id_key)) for ref in refs):
            raise ValueError(key + " 须明确本体编号及规则或函数编号。")
        keys = [(ref["ontologyId"], ref[id_key]) for ref in refs]
        if len(keys) != len(set(keys)):
            raise ValueError(key + " 不能重复。")
        result[key] = [dict(ref) for ref in refs]
    reports = value.get("reports", {})
    if not isinstance(reports, dict) or set(reports) - {"minimum", "types"}:
        raise ValueError("reports 只支持 minimum 和 types。")
    minimum, kinds = reports.get("minimum", 0), reports.get("types", {})
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 0 or not isinstance(kinds, dict):
        raise ValueError("报告总数须为非负整数，类型要求须为对象。")
    if any(not isinstance(kind, str) or not kind or not kind.isascii() or not kind.isalnum() or
           isinstance(count, bool) or not isinstance(count, int) or count < 1 for kind, count in kinds.items()):
        raise ValueError("报告类型须为无点号的扩展名，对应数量须为正整数。")
    if len({kind.lower() for kind in kinds}) != len(kinds):
        raise ValueError("报告类型不能仅大小写不同而重复。")
    result["reports"] = {"minimum": minimum, "types": {kind.lower(): count for kind, count in kinds.items()}}
    return result


def evaluate_completion(policy, executed, events, artifacts, *, has_capabilities=True, compatibility=None):
    policy = normalize_policy(policy)
    missing, evidence = [], {"capabilities": [], "rules": [], "functions": [], "reports": []}
    successful = [item for item in executed if item.get("status") == "SUCCEEDED"]
    for item in executed:
        if item.get("status") != "SUCCEEDED":
            missing.append({"kind": "execution-error", "id": item.get("id"), "actual": item.get("status"),
                "reason": "本次已调用的能力未完整成功。"})
    if has_capabilities and not successful:
        missing.append({"kind": "execution", "required": 1, "actual": 0, "reason": "没有能力实际成功执行；模型文字不能代替执行证据。"})
    for key, kind in (("requiredSkills", "skill"), ("requiredTools", "tool")):
        for ref in policy[key]:
            found = [item for item in successful if item.get("kind") == kind and item.get("id") == ref]
            if found:
                evidence["capabilities"].extend(found)
            else:
                missing.append({"kind": kind, "id": ref, "required": 1, "actual": 0,
                    "reason": "要求的能力尚未实际成功执行。"})
    starts = {event["spanId"]: event for event in events if event.get("eventType") == "STARTED" and event.get("spanId")}
    computed = {"rules": {}, "functions": {}}
    for event in events:
        if event.get("stage") != "ontology" or event.get("eventType") == "STARTED":
            continue
        output = event.get("data", {}).get("output", {})
        original = starts.get(event.get("spanId"), {}).get("data", {}).get("input", {})
        asset = output.get("ontology") or original.get("asset", {})
        oid = asset.get("id")
        if not oid:
            continue
        for group, field in (("rules", "ruleId"), ("functions", "functionId")):
            for item in output.get(group, []):
                if isinstance(item, dict) and item.get("status") == "COMPUTED" and item.get(field):
                    computed[group][(oid, item[field])] = {**item, "ontologyId": oid,
                        "ontologyVersion": asset.get("version"), "ontologyDigest": asset.get("digest"),
                        "executionSpanId": event.get("spanId"), "eventId": event.get("eventId")}
    for key, group, field in (("requiredRules", "rules", "ruleId"), ("requiredFunctions", "functions", "functionId")):
        for ref in policy[key]:
            actual = computed[group].get((ref["ontologyId"], ref[field]))
            if actual:
                evidence[group].append(actual)
            else:
                missing.append({"kind": "rule" if group == "rules" else "function", **ref,
                    "required": "COMPUTED", "actual": "NOT_COMPUTED", "reason": "必需检查缺少本次实际计算证据。"})
    # A manifest is delivery evidence, not an additional user report.
    reports = [item for item in artifacts if item.get("role") != "MANIFEST" and item.get("artifactState", "AVAILABLE") == "AVAILABLE"]
    types = Counter(Path(item.get("logicalPath", item.get("name", ""))).suffix.lower().lstrip(".") for item in reports)
    evidence["reports"] = [{"artifactId": item.get("artifactId"), "sha256": item.get("sha256"), "bytes": item.get("bytes")} for item in reports]
    if len(reports) < policy["reports"]["minimum"]:
        missing.append({"kind": "report", "required": policy["reports"]["minimum"], "actual": len(reports), "reason": "报告数量不足。"})
    for kind, count in policy["reports"]["types"].items():
        if types[kind] < count:
            missing.append({"kind": "report-type", "type": kind, "required": count, "actual": types[kind], "reason": "指定类型的报告尚未齐备。"})
    relevant_skills = set(policy["requiredSkills"]) | {item.get("id") for item in executed if item.get("kind") == "skill"}
    for item in compatibility or []:
        if item.get("skillId") not in relevant_skills:
            continue
        executable = item.get('scopeExecutable', item.get('fullOntologyExecutable'))
        if item.get("compatible") is False or (item.get("mode") == "pinned" and executable is False):
            missing.append({"kind": "compatibility", "id": item.get("skillId"), "reason": "绑定兼容性或全量执行支持仍有缺口。", "gaps": item.get("gaps", [])})
    complete = not missing
    rule_results = evidence["rules"]
    outcomes = [item.get("disposition", "UNDETERMINED") for item in rule_results]
    confirmed = bool(complete and rule_results and all(value in {"PASS", "REJECT", "REVIEW", "TRIGGERED", "NOT_TRIGGERED"} for value in outcomes))
    outcome = ("REJECT" if "REJECT" in outcomes else "PASS" if all(value == "PASS" for value in outcomes) else "REVIEW") if confirmed else "UNDETERMINED"
    return {"configured": policy["configured"], "complete": complete, "missing": missing, "evidence": evidence,
        "businessConclusion": {"sourceType": "executed-rule-evidence" if confirmed else "execution-evidence-only",
            "confirmed": confirmed, "completionConfirmed": complete, "outcome": outcome,
            "note": "结论来自本次已计算的必需规则。" if confirmed else "执行完成条件与业务判断分别记录，模型文字不作为已核验业务结论。"}}
