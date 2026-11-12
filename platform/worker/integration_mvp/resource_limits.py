"""Pure validation and resource accounting shared with persistence hooks.

Estimates reserve capacity; provider usage remains a separate observation.
No pricing catalog, credential lookup, external call, or Store dependency lives here.
"""
from __future__ import annotations

import copy
import json
import math
from importlib import metadata as distribution_metadata
import sys


RESOURCE_DEFAULTS = {"maxTotalTokens": 100_000, "maxEventCount": 2000,
    "maxEventBytes": 64 * 1024 * 1024, "maxArtifactCount": 100,
    "maxArtifactBytes": 128 * 1024 * 1024}
SAFE_PARAMETERS = {"temperature", "top_p", "max_tokens", "max_completion_tokens", "seed", "stop",
    "parallel_tool_calls", "reasoning_effort", "frequency_penalty", "presence_penalty", "response_format"}
BUDGET_CODES = {"TOKEN_BUDGET_EXCEEDED", "COST_BUDGET_EXCEEDED", "COST_RATE_REQUIRED",
    "EVENT_BUDGET_EXCEEDED", "ARTIFACT_BUDGET_EXCEEDED", "RESOURCE_EVENT_LIMIT", "RESOURCE_ARTIFACT_LIMIT"}


def finite_number(value, *, minimum=0):
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value) and value >= minimum


def record_budget(limits: dict, category: str, current_count: int, current_bytes: int, added_bytes: int) -> dict:
    """Store hook: invoke before INSERT using actual serialized/file bytes.

    Store owns transactional counters and the small, explicitly marked resource
    control receipts needed to close spans after a budget refusal.
    """
    if category not in {"event", "artifact"}:
        raise ValueError("Unknown resource category")
    if any(isinstance(n, bool) or not isinstance(n, int) or n < 0 for n in (current_count, current_bytes, added_bytes)):
        raise ValueError("Resource counters must be nonnegative integers")
    prefix = "Event" if category == "event" else "Artifact"
    count_limit = limits.get("max" + prefix + "Count", RESOURCE_DEFAULTS["max" + prefix + "Count"])
    byte_limit = limits.get("max" + prefix + "Bytes", RESOURCE_DEFAULTS["max" + prefix + "Bytes"])
    if any(not finite_number(n, minimum=1) or int(n) != n for n in (count_limit, byte_limit)):
        raise ValueError("Resource limits must be positive integers")
    count_limit = min(count_limit, RESOURCE_DEFAULTS["max" + prefix + "Count"] * 10)
    byte_limit = min(byte_limit, RESOURCE_DEFAULTS["max" + prefix + "Bytes"] * 10)
    count, size = current_count + 1, current_bytes + added_bytes
    return {"allowed": count <= count_limit and size <= byte_limit,
        "code": "EVENT_BUDGET_EXCEEDED" if category == "event" else "ARTIFACT_BUDGET_EXCEEDED",
        "category": category, "limitCount": int(count_limit), "limitBytes": int(byte_limit),
        "countAfter": count, "bytesAfter": size}


def pricing_valid(pricing):
    return isinstance(pricing, dict) and isinstance(pricing.get("currency"), str) and bool(pricing["currency"].strip()) and all(
        finite_number(pricing.get(key)) for key in ("inputPerMillion", "outputPerMillion"))


def dependency_environment(declarations, *, declared=False):
    """Read metadata without importing any of the Skill's declared packages."""
    inventory = sorted([{"name": str(item.metadata.get("Name") or "unknown"), "version": str(item.version or "unknown")}
                        for item in distribution_metadata.distributions()], key=lambda item: (item["name"].casefold(), item["version"]))
    checks = []
    for item in declarations:
        source = item.get('source', 'config.requires')
        raw = item.get('requirement')
        try:
            from packaging.requirements import Requirement
            requirement = Requirement(raw)
            safe_requirement = requirement.name + str(requirement.specifier)
            if requirement.url or requirement.extras:
                checks.append({'requirement': safe_requirement, 'source': source, 'status': 'UNSUPPORTED_DECLARATION',
                    'reason': 'Direct URL and extras need an explicit dependency adapter; no installation was attempted'})
                continue
            if requirement.marker and not requirement.marker.evaluate():
                checks.append({'requirement': safe_requirement, 'source': source, 'status': 'NOT_APPLICABLE'})
                continue
            try:
                version = distribution_metadata.version(requirement.name)
            except distribution_metadata.PackageNotFoundError:
                checks.append({'requirement': safe_requirement, 'source': source, 'status': 'MISSING', 'actualVersion': None})
                continue
            supported = not requirement.specifier or requirement.specifier.contains(version, prereleases=True)
            checks.append({'requirement': safe_requirement, 'source': source,
                'status': 'SATISFIED' if supported else 'VERSION_MISMATCH', 'actualVersion': version})
        except ImportError:
            checks.append({'source': source, 'status': 'CHECKER_UNAVAILABLE', 'requirement': '[not validated]'})
        except (ValueError, TypeError):
            checks.append({'source': source, 'status': 'INVALID_DECLARATION', 'requirement': '[invalid declaration; original retained only in restricted package]'})
    return {'interpreter': sys.executable, 'pythonVersion': sys.version, 'installedDistributions': inventory,
        'inventoryScope': 'installed distribution metadata; does not claim these packages were imported by the Skill',
        'declarationStatus': 'DECLARED' if declared else 'NOT_DECLARED', 'dependencyChecks': checks,
        'dependencyCoverage': 'declared-requirements-only' if declared else 'no-declaration-to-check',
        'dependenciesSatisfied': all(item['status'] in {'SATISFIED', 'NOT_APPLICABLE'} for item in checks),
        'installationAttempted': False}


def validate_execution_config(kind, config):
    """Return support diagnostics before saving/enabling AVAILABLE assets."""
    errors, warnings = [], []
    def error(code, field, message):
        errors.append({"code": code, "field": field, "message": message})
    if not isinstance(config, dict):
        error("CONFIG_INVALID", "config", "配置须为对象。")
        return {"supported": False, "errors": errors, "warnings": warnings}
    if kind == "tool":
        if not isinstance(config.get("method", "GET"), str) or config.get("method", "GET").upper() not in {"GET", "HEAD", "POST"}:
            error("TOOL_METHOD_UNSUPPORTED", "method", "当前仅支持明确声明为只读的 GET、HEAD 或 POST。")
        if config.get("readOnly") is not True:
            error("WRITE_TOOL_NOT_AUTHORIZED", "readOnly", "当前版本未开放业务写入，工具须明确设为只读。")
        path = config.get("path")
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or any(c in path for c in ("?", "#", "\\")) or any(p in {".", ".."} for p in path.split("/")):
            error("TOOL_PATH_INVALID", "path", "请配置受控的站内路径。")
    elif kind == "model":
        if config.get("protocol", "chat-completions") not in {'chat-completions','siliconflow-images','siliconflow-audio'}:
            error("MODEL_PROTOCOL_UNSUPPORTED", "protocol", "模型协议尚未安装执行器。")
        parameters = config.get("parameters", {})
        if not isinstance(parameters, dict):
            error("MODEL_PARAMETERS_INVALID", "parameters", "模型参数须为对象。")
        else:
            if set(parameters) - SAFE_PARAMETERS:
                error("MODEL_PARAMETERS_UNSUPPORTED", "parameters", "包含当前执行器未支持的参数。")
            if config.get("stream") is True or parameters.get("stream") is True:
                error("MODEL_STREAM_UNSUPPORTED", "stream", "此执行器尚未启用模型流式协议。")
            for key in ("max_tokens", "max_completion_tokens"):
                if key in parameters and (not finite_number(parameters[key], minimum=1) or int(parameters[key]) != parameters[key]):
                    error("MODEL_PARAMETERS_INVALID", "parameters." + key, "输出 Token 上限须为正整数。")
            if "max_tokens" in parameters and "max_completion_tokens" in parameters:
                error("MODEL_PARAMETERS_INVALID", "parameters", "请只配置一种输出 Token 上限。")
            if 'response_format' in parameters and parameters['response_format'] != {'type':'json_object'}:
                error('MODEL_PARAMETERS_INVALID','parameters.response_format','当前只支持明确的 JSON object 输出模式。')
        if "pricing" in config and not pricing_valid(config["pricing"]):
            error("MODEL_PRICING_INVALID", "pricing", "费率须含币种及非负的每百万输入、输出 Token 价格。")
    elif kind == "skill":
        adapter = config.get('adapter', 'trusted-python-v1')
        controlled=adapter=='controlled-resource-v1' and config.get('assetSchema')=='uap-generic-asset/v1'
        if controlled:
            from .generic_assets import validate_generic
            try:validate_generic('skill',config)
            except Exception:error('CONTROLLED_RESOURCE_INVALID','execution','受控Skill须符合平台固定工具与Schema契约。')
        if adapter not in {"trusted-python-v1", "bank-acceptance-v1.5.3", "bank-acceptance-family-v1", 'instructions-only-v1', 'product-studio-output-v1'} and not controlled:
            error("SKILL_ADAPTER_UNSUPPORTED", "adapter", "尚未安装此 Skill 的执行适配器。")
        if adapter == 'instructions-only-v1' and (not isinstance(config.get('instructions'), str) or not config['instructions'].strip()):
            error('SKILL_GUIDE_REQUIRED', 'instructions', '指引类 Skill 须保存实际指引正文。')
        if adapter in {'instructions-only-v1', 'product-studio-output-v1','controlled-resource-v1'} and config.get('package'):
            error('SKILL_ADAPTER_CONFLICT', 'package', '指引或平台固定运行器不能伪装为可调用脚本包。')
        if config.get("trusted") is not True:
            error("SKILL_TRUST_REQUIRED", "trusted", "执行前须明确确认可信代码来源。")
        if config.get("ontologyMode", "none") not in {"none", "pinned"}:
            error("ONTOLOGY_MODE_INVALID", "ontologyMode", "请选择不关联或固定关联本体。")
        mapping = config.get("ontologyFactMapping", {})
        if not isinstance(mapping, dict) or any(not isinstance(k, str) or not k or not isinstance(v, str) or not v for k, v in mapping.items()):
            error("ONTOLOGY_FACT_MAPPING_INVALID", "ontologyFactMapping", "请使用明确的本体事实路径与响应字段路径映射。")
        elif config.get("requiresBusinessFactMapping") is True and not mapping and config.get('ontologyResponseAdapter') != 'bank-acceptance-customer-v1':
            error("ONTOLOGY_FACT_MAPPING_REQUIRED", "ontologyFactMapping", "此业务 Skill 尚缺真实取数到本体事实的字段映射。")
        if config.get('ontologyResponseAdapter') not in {None, 'bank-acceptance-customer-v1'}:
            error('ONTOLOGY_RESPONSE_ADAPTER_UNSUPPORTED', 'ontologyResponseAdapter', '当前执行器未实现此业务事实适配器。')
        scope = config.get('ontologyExecutionScope')
        if scope is not None:
            invalid_scope = not isinstance(scope, dict) or not scope or bool(set(scope) - {'ruleIds', 'functionIds'})
            if not invalid_scope:
                invalid_scope = not any(scope.values()) or any(not isinstance(refs, list) or any(
                    not isinstance(ref, str) or not ref.strip() for ref in refs) or len(refs) != len(set(refs)) for refs in scope.values())
            if invalid_scope:
                error('ONTOLOGY_SCOPE_INVALID', 'ontologyExecutionScope', '请选择明确、不重复且非空的规则或函数执行范围。')
    elif kind == "agent":
        if config.get('agentRuntime') is not None:
            if config['agentRuntime']!='deepseek-harness' or not config.get('outputContract'):
                error('AGENT_RUNTIME_UNSUPPORTED','agentRuntime','仅已安装的产研契约适配支持该原生运行时；禁止隐式回退。')
        if config.get('outputContract') is not None:
            contract = config['outputContract']
            if (not isinstance(contract, dict) or set(contract) != {'protocol', 'mode', 'runtimeSkill'} or
                    contract.get('protocol') != 'product-studio-v1' or contract.get('mode') not in {'chat','requirements','demo','materials'} or
                    not isinstance(contract.get('runtimeSkill'), str) or not contract.get('runtimeSkill')):
                error('OUTPUT_CONTRACT_INVALID', 'outputContract', '产研输出契约须明确版本、路由与运行器资产编号。')
        from .completion import normalize_policy
        try:
            normalize_policy(config.get("completionPolicy"))
        except ValueError as exc:
            error("COMPLETION_POLICY_INVALID", "completionPolicy", str(exc))
        limits = config.get("limits", {})
        if not isinstance(limits, dict):
            error("LIMIT_INVALID", "limits", "运行限制须为对象。")
        else:
            for key, value in limits.items():
                minimum = 0 if key in {"maxEstimatedCost", "callTimeout", "totalSeconds"} else 1
                if not finite_number(value, minimum=minimum) or (key != "maxEstimatedCost" and value == 0):
                    error("LIMIT_INVALID", "limits." + key, "运行限制须为有限正数，费用上限可为零。")
                elif key in RESOURCE_DEFAULTS and int(value) != value:
                    error("LIMIT_INVALID", "limits." + key, "数量、字节和 Token 上限须为整数。")
    return {"supported": not errors, "errors": errors, "warnings": warnings}


class BudgetExceeded(Exception):
    def __init__(self, code, message, details):
        super().__init__(message)
        self.code, self.details, self.status = code, details, 409


class ModelBudget:
    """Per-run reservations plus independently observed provider accounting."""
    def __init__(self, limits):
        self.limits = limits
        self.charged_tokens = 0
        self.observed_tokens = 0
        self.charged_cost = 0.0
        self.observed_cost = 0.0
        self.calls = []

    def reserve(self, payload, pricing, *, isolated=False):
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        # Bytes are deliberately conservative; this is not a tokenizer result.
        input_estimate = len(encoded) + 128 + 16 * len(payload.get("messages", []))
        remaining = int(self.limits["maxTotalTokens"]) - self.charged_tokens
        output_key = "max_tokens" if "max_tokens" in payload else "max_completion_tokens"
        requested = payload.get(output_key, min(2048, max(1, remaining - input_estimate)))
        if not finite_number(requested, minimum=1) or int(requested) != requested:
            raise BudgetExceeded("TOKEN_BUDGET_EXCEEDED", "模型输出 Token 上限无效。", {"requested": requested})
        total_estimate = input_estimate + int(requested)
        details = {"inputTokensEstimate": input_estimate, "outputTokensLimit": int(requested),
            "estimateMethod": "utf8-byte-upper-reservation-plus-message-overhead", "remainingChargedTokens": remaining,
            "providerUsage": None, "estimated": True, "newModelCall": not isolated}
        if not isolated and total_estimate > remaining:
            raise BudgetExceeded("TOKEN_BUDGET_EXCEEDED", "本次模型调用的预留量将超过运行 Token 预算，尚未发起调用。", details)
        rate = copy.deepcopy(pricing) if pricing_valid(pricing) else None
        estimate_cost = (input_estimate * rate["inputPerMillion"] + int(requested) * rate["outputPerMillion"]) / 1_000_000 if rate else None
        details.update(estimatedCost=estimate_cost, currency=rate["currency"] if rate else None,
                       rateStatus="configured" if rate else "not_provided")
        maximum = self.limits.get("maxEstimatedCost")
        if not isolated and maximum is not None:
            if rate is None:
                raise BudgetExceeded("COST_RATE_REQUIRED", "费用预算已启用，但缺少当前模型的明确费率，尚未发起调用。", details)
            if self.charged_cost + estimate_cost > maximum:
                raise BudgetExceeded("COST_BUDGET_EXCEEDED", "本次模型调用的预留费用将超过预算，尚未发起调用。", details)
        payload[output_key] = int(requested)
        entry = {"reservation": details, "pricing": rate, "usageStatus": "pending", "providerUsage": None,
                 "observedTotalTokens": None, "observedCost": None, "isolated": isolated,
                 "requestAttempted": False, "reservationActive": not isolated}
        self.calls.append(entry)
        if not isolated:
            self.charged_tokens += total_estimate
            if estimate_cost is not None:
                self.charged_cost += estimate_cost
        return entry

    def release_unattempted(self, entry):
        if entry['reservationActive'] and not entry['requestAttempted']:
            reservation = entry['reservation']
            self.charged_tokens -= reservation['inputTokensEstimate'] + reservation['outputTokensLimit']
            self.charged_cost -= reservation['estimatedCost'] or 0
            entry.update(reservationActive=False, usageStatus='not_sent')

    def observe(self, entry, usage):
        if not entry['isolated']:
            entry['requestAttempted'] = True
        entry["providerUsage"] = copy.deepcopy(usage)
        def amount(key):
            value = usage.get(key) if isinstance(usage, dict) else None
            return int(value) if finite_number(value) and int(value) == value else None
        input_count, output_count, total = amount("prompt_tokens"), amount("completion_tokens"), amount("total_tokens")
        if total is None and input_count is not None and output_count is not None:
            total = input_count + output_count
        if total is not None and input_count is not None and output_count is not None and total < input_count + output_count:
            total = None
        entry.update(usageStatus="provided" if total is not None else "not_provided_or_invalid", observedTotalTokens=total)
        rate = entry["pricing"]
        cost = ((input_count * rate["inputPerMillion"] + output_count * rate["outputPerMillion"]) / 1_000_000
                if rate and input_count is not None and output_count is not None else None)
        entry["observedCost"] = cost
        if entry["isolated"]:
            return self.summary()  # Captured usage is not a newly incurred bill.
        reserved = entry["reservation"]
        if total is not None:
            self.observed_tokens += total
            self.charged_tokens += total - reserved["inputTokensEstimate"] - reserved["outputTokensLimit"]
        if cost is not None:
            self.observed_cost += cost
            self.charged_cost += cost - (reserved["estimatedCost"] or 0)
        if self.charged_tokens > self.limits["maxTotalTokens"]:
            raise BudgetExceeded("TOKEN_BUDGET_EXCEEDED", "服务商实际用量超过本次运行的 Token 预算，已停止后续调用。", self.summary())
        if self.limits.get("maxEstimatedCost") is not None and self.charged_cost > self.limits["maxEstimatedCost"]:
            raise BudgetExceeded("COST_BUDGET_EXCEEDED", "实际返回用量按配置费率计算已超过费用预算，已停止后续调用。", self.summary())
        return self.summary()

    def summary(self):
        live = [entry for entry in self.calls if not entry["isolated"] and entry['requestAttempted']]
        token_known = bool(live) and all(entry["observedTotalTokens"] is not None for entry in live)
        cost_known = bool(live) and all(entry["observedCost"] is not None for entry in live)
        return {"maxTotalTokens": self.limits["maxTotalTokens"], "maxEstimatedCost": self.limits.get("maxEstimatedCost"),
            "chargedTokens": self.charged_tokens, "actualTotalTokens": self.observed_tokens if token_known else None,
            "chargedCost": self.charged_cost if live and all(entry["pricing"] for entry in live) else None,
            "actualCostFromConfiguredRates": self.observed_cost if cost_known else None,
            "costSource": "provider-usage-times-configured-rates" if cost_known else "not_fully_provided",
            "actualBudgetVerification": "VERIFIED" if token_known else "NOT_VERIFIED",
            "newModelCalls": len(live), "capturedModelResponses": sum(entry['isolated'] for entry in self.calls),
            "unattemptedReservations": sum(not entry['isolated'] and not entry['requestAttempted'] for entry in self.calls),
            "calls": copy.deepcopy(self.calls)}
