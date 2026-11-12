"""Bound, observable multi-turn execution. No environment credential fallbacks."""
from __future__ import annotations

import os

import asyncio
import copy
from datetime import datetime, timezone
import hashlib
from importlib import metadata as distribution_metadata
import inspect
import json
import math
from pathlib import Path
import platform
import re
import sys
import time
from urllib.parse import quote, urlsplit, urlunsplit, parse_qsl, urlencode

import httpx
from jsonschema import Draft202012Validator

from .store import MVPError
from .completion import evaluate_completion, effective_policy
from .resource_limits import RESOURCE_DEFAULTS, BUDGET_CODES, ModelBudget, BudgetExceeded, validate_execution_config
from .network import ACTIVE_ROUTE, freeze_profile, resolve_route, transport_error, check_proxy_response


DEFAULT_LIMITS = {"maxRounds": 8, "maxToolCalls": 24, "totalSeconds": 180,
                  "callTimeout": 45, "maxResponseBytes": 8 * 1024 * 1024,
                  "maxContextBytes": 2 * 1024 * 1024, "maxConcurrentRuns": 4, **RESOURCE_DEFAULTS}
INACTIVE = {"DISABLED", "INACTIVE", "ARCHIVED", "STOPPED"}
RESERVED_ARGUMENTS = {"token", "tokenfile", "credential", "credentialref", "authorization",
                      "apikey", "outputroot", "outroot", "outputdir", "runid", "baseurl", "url"}
SAFE_MODEL_PARAMETERS = {"temperature", "top_p", "max_tokens", "max_completion_tokens", "seed",
                         "stop", "parallel_tool_calls", "reasoning_effort", "frequency_penalty",
                         "presence_penalty", "response_format"}
UNKNOWN_CODES = {"MODEL_TIMEOUT", "HTTP_TIMEOUT", "SKILL_TIMEOUT", "SKILL_CLEANUP_UNCONFIRMED", "TRACE_WRITE_FAILED", "PERSISTENCE_FAILED", "NETWORK_PROXY_TIMEOUT", "HARNESS_RESULT_UNKNOWN"}
TRACE_FAILURE_CODES = {"TRACE_WRITE_FAILED", "PERSISTENCE_FAILED"}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def feedback_summary(output, run_id, producer_span):
    """Keep full executor output in trace, and send a declared evidence-linked projection to the model."""
    from collections import Counter
    ontology = output.get('ontologyEvidence') or {}
    rules, functions = ontology.get('rules', []), ontology.get('functions', [])
    script = output.get('result') or {}
    return {'status': output.get('status'), 'sourceType': 'platform-evidence-projection',
        'projection': {'id': 'skill-evidence-summary-v1', 'fullOutputRetained': True,
            'runId': run_id, 'producerSpanId': producer_span, 'fullOutputDigest': digest(output)},
        'scriptResult': {key: script.get(key) for key in ('conclusion', 'risk', 'fail', 'pass', 'blank', 'total')},
        'ontologySummary': {'complete': ontology.get('complete'), 'ruleStatusCounts': dict(Counter(item.get('status') for item in rules)),
            'functionStatusCounts': dict(Counter(item.get('status') for item in functions)),
            'incompleteRuleIds': [item.get('ruleId') for item in rules if item.get('status') != 'COMPUTED'],
            'incompleteFunctionIds': [item.get('functionId') for item in functions if item.get('status') != 'COMPUTED']},
        'artifacts': [{key: item.get(key) for key in ('artifactId', 'fileName', 'mediaType', 'bytes', 'sha256', 'role')}
                      for item in output.get('artifacts', [])],
        'content': '实际执行和报告已登记。规则/函数缺事实仍为PARTIAL；报告中的脚本判断与本体执行结果分别保留，不代表银行批准。'}


def error_info(exc):
    result = {"code": getattr(exc, "code", type(exc).__name__), "message": str(exc),
              "sourceType": "platform_observation", "rootCauseConfirmed": False}
    if hasattr(exc, "details"):
        result["details"] = exc.details
    return result


def origin(url):
    try:
        parsed = urlsplit(url)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
            raise ValueError()
        return parsed.scheme.lower(), parsed.hostname.lower(), port
    except (ValueError, TypeError):
        raise MVPError("TARGET_INVALID", "服务地址须是没有内嵌凭据的 HTTP(S) 地址。") from None


def path_value(value, path):
    for part in str(path).split("."):
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def parse_business_question(question):
    """Parse only this request, never history. Generic requests need no bank fields."""
    labels = {"clientRequestId": r"(?:本次)?请求编号", "customerId": r"客户\s*ID",
              "applicationId": r"申请\s*ID", "revision": r"业务修订号"}
    found = {}
    for key, label in labels.items():
        matches = re.findall(label + r"\s*[:：]\s*([^；;。\s]+)", question, re.I)
        if len(matches) > 1:
            raise MVPError("BUSINESS_REFERENCE_AMBIGUOUS", "当前请求中有重复的业务标识，请保留一组明确标识。")
        if matches:
            found[key] = matches[0]
    bank_markers = any(key in found for key in ("customerId", "applicationId", "revision"))
    if bank_markers and set(found) != set(labels):
        raise MVPError("BUSINESS_REFERENCE_MISSING", "请在当前请求中提供请求编号、客户 ID、申请 ID 和业务修订号。")
    if "revision" in found and not re.fullmatch(r"[0-9]+", found["revision"]):
        raise MVPError("BUSINESS_REVISION_INVALID", "业务修订号须是明确的非负整数，不能使用最新版本。")
    return found


def checked_schema(schema, value):
    try:
        Draft202012Validator.check_schema(schema)
        errors = sorted(Draft202012Validator(schema).iter_errors(value), key=lambda x: str(x.path))
    except Exception as exc:
        raise MVPError("SCHEMA_INVALID", "配置的参数约束无效，请修正后重新保存。") from exc
    if errors:
        details = [{"path": ".".join(map(str, e.path)), "message": e.message} for e in errors]
        exc = MVPError("TOOL_ARGUMENT_INVALID", "调用参数不符合当前工具约束。")
        exc.details = details
        raise exc


async def maybe_await(value):
    return await value if inspect.isawaitable(value) else value


class Engine:
    def __init__(self, store):
        self.store = store
        self._active = set()
        self._replay_http_used = set()
        self._budgets = {}
        self._semaphore = asyncio.Semaphore(DEFAULT_LIMITS["maxConcurrentRuns"])

    def _asset(self, kind, ref):
        if isinstance(ref, str):
            ref = {"id": ref}
        if not isinstance(ref, dict) or not ref.get("id"):
            raise MVPError("BINDING_INVALID", "资产引用需要明确标识。")
        asset = self.store.get_asset(kind, ref["id"], ref.get("version"))
        if str(asset.get("status", "DRAFT")).upper() in INACTIVE:
            raise MVPError("DEPENDENCY_DISABLED", "所绑定的资产已停用，请选择可用版本。")
        return copy.deepcopy(asset)

    def _build(self):
        root=Path(__file__).parent
        files = {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in sorted(root.rglob("*"))
                 if p.is_file() and p.suffix.lower() in {".py",".html",".js",".css"}
                 and not any(part in {"tests","__pycache__",".pytest_cache",".git"} for part in p.relative_to(root).parts)}
        dependencies={}
        for name in ("httpx","jsonschema","fastapi","uvicorn","pycryptodome","PyYAML","packaging"):
            try:
                dependencies[name]=distribution_metadata.version(name)
            except distribution_metadata.PackageNotFoundError:
                dependencies[name]="not_installed"
        return {"variant": "unified-platform", "module": "integration-runtime", "sha256": digest(files), "files": files,
                "releaseSourceSha256": os.getenv("UAP_RELEASE_SOURCE_SHA256", "not-deployed"),
                "environment":{"python":sys.version,"platform":platform.platform(),"dependencies":dependencies},
                "baselineSourceDigest": "17df725085d85483ab3a4b7a784b189b5932aa9de1166838549587b1c0087c60"}

    def _freeze(self, agent, *, debug=False):
        from .assets import validate_binding
        binding = {"agent": agent, "model": None, "skills": {}, "tools": {},
                   "ontologies": {}, "connections": {}, "credentials": {},
                   "platformBuild": self._build(), "compatibility": []}
        config = agent["config"]
        self._supported("agent", config)
        if config.get("model"):
            binding["model"] = self._asset("model", config["model"])
            binding["model"]["configuredConfig"] = copy.deepcopy(binding["model"]["config"])
            model_config = binding["model"]["config"]
            self._supported("model", model_config)
            credential = self._credential(binding, model_config.get("credentialRef"), "model")
            if credential:
                model_config["originalConfiguredCredentialRef"] = model_config.get("credentialRef")
                model_config["credentialRef"] = {"id": credential["id"], "version": str(credential["version"])}
                binding["model"]["resolvedConfigDigest"] = digest(model_config)
        for kind in ("skill", "tool"):
            for ref in config.get(kind + "s", []):
                if isinstance(ref, dict) and ref.get("enabled") is False:
                    continue
                asset = self._asset(kind, ref)
                previous = binding[kind + "s"].get(asset["id"])
                if previous and previous["version"] != asset["version"]:
                    raise MVPError("BINDING_VERSION_CONFLICT", "同一资产标识不能在一次运行中静默替换为另一个版本。")
                binding[kind + "s"][asset["id"]] = asset
                ac = asset["config"]
                # Draft Skill diagnostics can explain trust/setup gaps. A full
                # Agent cannot expose an unsupported or write-capable tool.
                if kind == "tool" or not debug:
                    self._supported(kind, ac)
                conn_refs = list(ac.get("connections", []))
                if ac.get("connection"):
                    conn_refs.append(ac["connection"])
                for conn_ref in conn_refs:
                    conn = self._asset("connection", conn_ref)
                    previous = binding["connections"].get(conn["id"])
                    if previous and previous["version"] != conn["version"]:
                        raise MVPError("BINDING_VERSION_CONFLICT", "同一连接的多版本依赖冲突，请使用独立连接标识。")
                    conn["configuredConfig"] = copy.deepcopy(conn["config"])
                    binding["connections"][conn["id"]] = conn
                    credential = self._credential(binding, conn["config"].get("credentialRef"), "business")
                    if credential:
                        conn["config"]["originalConfiguredCredentialRef"] = conn["config"].get("credentialRef")
                        conn["config"]["credentialRef"] = {"id": credential["id"], "version": str(credential["version"])}
                        conn["resolvedConfigDigest"] = digest(conn["config"])
                        for field in ("businessSystemId", "environment"):
                            expected = conn["config"].get(field)
                            if expected and credential.get(field) != expected:
                                raise MVPError("CREDENTIAL_SCOPE_MISMATCH", "连接与凭据的业务系统或环境不一致。")
                if kind == "skill":
                    mode = ac.get("ontologyMode", "none")
                    if mode not in {"none", "pinned"}:
                        raise MVPError("ONTOLOGY_MODE_INVALID", "Skill 本体模式须为不关联或固定关联。")
                    if mode == "pinned":
                        ontology_ref = ac.get("ontologyBinding", {})
                        if not ontology_ref.get("version"):
                            raise MVPError("ONTOLOGY_VERSION_REQUIRED", "关联本体须指定固定版本。")
                        ontology = self._asset("ontology", ontology_ref)
                        previous = binding["ontologies"].get(ontology["id"])
                        if previous and previous["version"] != ontology["version"]:
                            raise MVPError("BINDING_VERSION_CONFLICT", "同一本体标识的多版本依赖冲突；不会替换其他 Skill 的固定本体。")
                        if ontology_ref.get("digest") and ontology_ref["digest"] != ontology["digest"]:
                            raise MVPError("ONTOLOGY_DIGEST_MISMATCH", "固定本体摘要不一致。")
                        binding["ontologies"][ontology["id"]] = ontology
                    compatibility = validate_binding(self.store, ac)
                    binding["compatibility"].append({"skillId": asset["id"], **compatibility})
        if not debug and not (binding["skills"] or binding["tools"]):
            raise MVPError("AGENT_CAPABILITY_REQUIRED", "请至少绑定一项有效 Skill 或工具。")
        if not debug and not binding["model"]:
            raise MVPError("MODEL_REQUIRED", "智能体尚未绑定模型，请先完成模型配置。")
        if not debug:
            required = [binding["agent"], binding["model"]]
            for key in ("skills", "tools", "ontologies", "connections"):
                required.extend(binding[key].values())
            if any(str(asset.get("status", "DRAFT")).upper() != "AVAILABLE" for asset in required):
                raise MVPError("DEPENDENCY_NOT_AVAILABLE", "完整运行所需资产尚未设为可用；草稿可进入独立诊断。")
        if not debug:
            from .reusable_assets import AssetRegistry,is_design
            refs=copy.deepcopy(config.get('assetRefs',[]))
            refs.extend({'kind':'skill','id':a['id'],'version':a['version'],'sha256':a['digest']}
                for a in binding['skills'].values() if is_design('skill',a['config']))
            if refs:
                body={'references':refs,'consumerRef':'agent:'+agent['id']+'@'+str(agent['version'])}
                if config.get('artifactFormat'):body['artifactFormat']=config['artifactFormat']
                binding['reusableAssets']=AssetRegistry(self.store).bind_references(body)
        binding["executionQualification"] = "independent_diagnostic" if debug else "available_assets"
        if not debug:
            try:
                binding["effectiveCompletionPolicy"], binding["completionPolicySource"] = effective_policy(binding)
            except ValueError as exc:
                raise MVPError("COMPLETION_POLICY_REQUIRED", str(exc)) from exc
        for network_asset in [binding.get('model'), *binding.get('connections', {}).values()]:
            if network_asset:
                freeze_profile(self.store, binding, network_asset['config'])
        self._tools(binding)  # Detect name collisions before any run.
        if config.get('outputContract') is not None:
            from .product_output import contract
            contract(binding)
        if config.get('agentRuntime')=='deepseek-harness':
            from .harness_runtime import runtime_binding
            binding['agentRuntime']=runtime_binding()
        return binding

    @staticmethod
    def _supported(kind, config):
        validation = validate_execution_config(kind, config)
        if not validation["supported"]:
            exc = MVPError("EXECUTION_CONFIG_UNSUPPORTED", "配置尚不能由当前执行器安全执行，请查看配置诊断。")
            exc.details = validation
            raise exc

    def _credential(self, binding, ref, purpose):
        if not ref:
            return None
        if isinstance(ref, str):
            ref = {"id": ref}
        credential = self.store.get_credential(ref)
        if credential.get("purpose") != purpose:
            raise MVPError("CREDENTIAL_PURPOSE_MISMATCH", "该凭据用途与连接方向不一致。")
        if str(credential.get("status", "")).upper() in INACTIVE | {"EXPIRED", "REJECTED", "REMOTE_REJECTED"}:
            raise MVPError("CREDENTIAL_UNAVAILABLE", "所选凭据已失效，请更新配置后新建运行。")
        binding["credentials"][credential["id"] + ":" + str(credential["version"])] = copy.deepcopy(credential)
        return credential

    def resolve_binding(self, agent_id, version=None):
        return self._freeze(self._asset("agent", {"id": agent_id, "version": version}))

    def _ref(self, binding, configured):
        if not configured:
            return None
        if isinstance(configured, str):
            configured = {"id": configured}
        matches = [c for c in binding.get("credentials", {}).values()
                   if c["id"] == configured["id"] and
                   (not configured.get("version") or str(c["version"]) == str(configured["version"]))]
        if len(matches) != 1:
            raise MVPError("FROZEN_CREDENTIAL_MISSING", "本次运行没有唯一的固定凭据版本。")
        return {"id": matches[0]["id"], "version": str(matches[0]["version"])}

    def _tools(self, binding):
        definitions, index = [], {}
        for kind in ("skill", "tool"):
            for aid, asset in binding.get(kind + "s", {}).items():
                config = asset["config"]
                if kind=='skill' and config.get('adapter')=='controlled-resource-v1':
                    if binding.get('agent',{}).get('id')!='uap-controlled-resource-executor':raise MVPError('CONTROLLED_ENTRY_REQUIRED','此Skill须通过受控资源入口执行，不能当作任意脚本工具。',409)
                    continue
                if kind == 'skill' and config.get('adapter') in {'instructions-only-v1','product-studio-output-v1'}:
                    continue  # Guidance and platform finalization are not model-selectable tools.
                name = config.get("name") or (kind + "_" + aid)
                if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
                    raise MVPError("TOOL_NAME_INVALID", "工具调用名称须为 1 至 64 位字母、数字、下划线或连字符。")
                if name in index:
                    raise MVPError("TOOL_NAME_CONFLICT", "智能体绑定的工具调用名称重复，请修改名称。")
                schema = config.get("inputSchema", {"type": "object", "properties": {}, "additionalProperties": False})
                try:
                    Draft202012Validator.check_schema(schema)
                except Exception as exc:
                    raise MVPError("SCHEMA_INVALID", "工具输入约束无效。") from exc
                definitions.append({"type": "function", "function": {"name": name,
                    "description": config.get("description", ""), "parameters": schema}})
                index[name] = (kind, asset)
        return definitions, index

    def _limits(self, run):
        requested = run.get("binding", {}).get("agent", {}).get("config", {}).get("limits", {})
        result = dict(DEFAULT_LIMITS)
        for key in result:
            if key in requested:
                v = requested[key]
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v <= 0:
                    raise MVPError("LIMIT_INVALID", "运行资源限制须是有限正数。")
                result[key] = min(v, DEFAULT_LIMITS[key] * 10)
        for key in ("maxRounds", "maxToolCalls", "maxResponseBytes", "maxContextBytes", "maxConcurrentRuns"):
            result[key] = int(result[key])
        for key in RESOURCE_DEFAULTS:
            if int(result[key]) != result[key]:
                raise MVPError("LIMIT_INVALID", "数量、字节和 Token 限额须为整数。")
            result[key] = int(result[key])
        if "maxEstimatedCost" in requested:
            value = requested["maxEstimatedCost"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise MVPError("LIMIT_INVALID", "费用限额须为非负有限数。")
            result["maxEstimatedCost"] = value
        return result

    async def execute(self, run_id):
        if run_id in self._active:
            raise MVPError("RUN_ALREADY_ACTIVE", "该运行正在执行，请查看当前进度。", 409)
        initial = self.store.get_run(run_id)
        limits = self._limits(initial)
        if len(self._active) >= limits["maxConcurrentRuns"]:
            raise MVPError("RUN_CONCURRENCY_BUDGET", "已达到并发运行上限，请稍后新建运行。", 429)
        self._active.add(run_id)
        try:
            observer = getattr(self, 'on_run_created', None)
            if callable(observer):
                observer(run_id, asyncio.current_task())
            async with self._semaphore:
                run = self.store.get_run(run_id)
                if run.get("status") != "CREATED":
                    raise MVPError("RUN_NOT_NEW", "仅新建运行可以执行；重跑须创建新的运行。", 409)
                limits = self._limits(run)
                self._budgets[run_id] = ModelBudget(limits)
                started = time.monotonic()
                self.store.update_run(run_id, status="RUNNING", technicalResult="RUNNING", startedAt=now())
                root_span = self.store.start_span(run_id, "run", {"request": run["request"],
                    "binding": run["binding"], "limits": limits, "mode": run.get("mode", "live")})
                try:
                    async with asyncio.timeout(limits["totalSeconds"]):
                        result = await self._agent_loop(run, root_span, limits)
                    partial = result.pop("_partial", False)
                    unknown = result.pop("_unknown", False)
                    policy, policy_source = effective_policy(run["binding"], run["request"])
                    completion_compatibility = [item for item in run['binding'].get('compatibility', [])
                        if run['binding'].get('skills', {}).get(item['skillId'], {}).get('config', {}).get('adapter') != 'product-studio-output-v1']
                    completion = evaluate_completion(policy,
                        result.get("executedCapabilities", []), self.store.events(run_id), self.store.artifacts(run_id),
                        has_capabilities=bool(run["binding"].get("skills") or run["binding"].get("tools")),
                        compatibility=completion_compatibility)
                    completion.update(policy=policy, policySource=policy_source)
                    resource_usage = self._budgets[run_id].summary()
                    explicit_limits = run["binding"]["agent"]["config"].get("limits", {})
                    unverifiable_budget = resource_usage["newModelCalls"] and (
                        ("maxTotalTokens" in explicit_limits and resource_usage["actualBudgetVerification"] != "VERIFIED") or
                        ("maxEstimatedCost" in explicit_limits and resource_usage["actualCostFromConfiguredRates"] is None))
                    if unverifiable_budget:
                        completion["missing"].append({"kind":"resource-verification",
                            "reason":"服务商未完整返回实际用量；预算已按预留控制，但实际总量或费用尚不能确认。"})
                        completion["complete"] = False
                        completion["businessConclusion"]["completionConfirmed"] = False
                    result["completion"] = completion
                    partial = partial or not completion["complete"]
                    self.store.event(run_id, "completion", "COMPLETION_EVALUATED", completion, parent_span_id=root_span)
                    status = "UNKNOWN" if unknown else ("PARTIAL" if partial else "SUCCEEDED")
                    self.store.finish_span(run_id, root_span, "INCOMPLETE" if unknown else status, output=result)
                    self.store.update_run(run_id, status=status, technicalResult=status, result=result,
                        completion=completion, businessConclusion=completion["businessConclusion"],
                        resourceUsage=resource_usage,
                        deliveryStatus="GENERATED" if self.store.artifacts(run_id) else "NOT_GENERATED",
                        endedAt=now(),durationMs=round((time.monotonic()-started)*1000,3))
                except asyncio.CancelledError as exc:
                    self.store.finish_span(run_id, root_span, "INCOMPLETE", error=error_info(exc))
                    self.store.update_run(run_id, traceCompleteness="INCOMPLETE", resourceUsage=self._budgets[run_id].summary())
                    raise  # The application distinguishes explicit cancellation from shutdown.
                except TimeoutError as exc:
                    self.store.finish_span(run_id, root_span, "TIMED_OUT", error=error_info(exc))
                    self.store.update_run(run_id, status="UNKNOWN", technicalResult="UNKNOWN",
                        error={"code": "RUN_BUDGET_OR_INTERRUPTION", "message": "运行超时或中断，结果未确认；不会自动重新生成。"},
                        traceCompleteness="INCOMPLETE",resourceUsage=self._budgets[run_id].summary(),
                        endedAt=now(),durationMs=round((time.monotonic()-started)*1000,3))
                except Exception as exc:
                    # If trace persistence itself fails, do not replace the failure with a successful result.
                    unknown = getattr(exc,"code",None) in UNKNOWN_CODES
                    status = "UNKNOWN" if unknown else "FAILED"
                    self.store.finish_span(run_id, root_span, "INCOMPLETE" if unknown else status, error=error_info(exc))
                    fields = {"status":status,"technicalResult":status,"error":error_info(exc),
                        "resourceUsage":self._budgets[run_id].summary(),
                        "deliveryStatus":"GENERATED" if self.store.artifacts(run_id) else "NOT_GENERATED",
                        "endedAt":now(),"durationMs":round((time.monotonic()-started)*1000,3)}
                    if unknown:
                        fields["traceCompleteness"]="INCOMPLETE"
                    if getattr(exc,"code",None) in {"EVENT_BUDGET_EXCEEDED", "RESOURCE_EVENT_LIMIT"}:
                        fields["traceCompleteness"]="INCOMPLETE"
                    self.store.update_run(run_id, **fields)
                return self.store.get_run(run_id)
        finally:
            self._active.discard(run_id)
            self._budgets.pop(run_id, None)
            self._replay_http_used = {item for item in self._replay_http_used if item[0] != run_id}

    async def _agent_loop(self, run, root_span, limits):
        if run['binding'].get('agentRuntime') and run['binding']['agent']['config'].get('agentRuntime')=='deepseek-harness':
            from .product_harness import execute_product
            return await execute_product(self,run,root_span,limits)
        binding = run["binding"]
        model = binding.get("model")
        if not model:
            raise MVPError("MODEL_REQUIRED", "本次运行没有固定模型配置。")
        definitions, index = self._tools(binding)
        request = run["request"]
        question = request.get("question", "")
        if not isinstance(question, str) or not question.strip():
            raise MVPError("QUESTION_REQUIRED", "请提供本次需要执行的请求。")
        output_contract = binding['agent']['config'].get('outputContract')
        external = {} if output_contract else parse_business_question(question)
        self.store.update_run(run["runId"], externalCorrelation=external)
        instructions = binding["agent"]["config"].get("systemPrompt", "你是联调助手。仅使用明确提供的工具；没有执行证据时说明未知，不宣称已执行。")
        messages = [{"role": "system", "content": instructions}]
        try:
            policy, policy_source = effective_policy(binding, request)
        except ValueError as exc:
            raise MVPError("COMPLETION_POLICY_REQUIRED", str(exc)) from exc
        if policy is not None:
            capability_names = [{"kind": kind, "assetId": asset["id"], "version": str(asset["version"]),
                                 "functionName": name} for name, (kind, asset) in index.items()]
            messages.append({"role": "system", "content": "本次完成条件（来源 " + policy_source + "）：" + canonical(policy) +
                "。仅有文字说明不能满足执行或报告条件；必需检查未完成须明确说明。"
                "requiredTools 和 requiredSkills 引用平台资产编号；调用时使用下列对应函数名。"
                "资产编号与函数名指同一项能力，不是另外缺少的工具；完成与否仍依据实际返回。"
                "\n可调用能力映射：" + canonical(capability_names)})
        for skill in binding.get("skills", {}).values():
            content = skill["config"].get("instructions", "")
            if content:
                messages.append({"role": "system", "content": "Skill " + skill["id"] + "@" + str(skill["version"]) + ":\n" + content})
                self.store.event(run["runId"], "context", "SKILL_INSTRUCTIONS_INJECTED",
                    {"skill": {"id": skill["id"], "version": skill["version"], "digest": skill["digest"]},
                     "content": content, "executionEvidence": False}, parent_span_id=root_span)
        for asset in binding.get('reusableAssets',{}).get('assets',[]):
            if asset['kind']=='skill':continue  # Loaded through the existing Skill path above.
            if asset['kind']=='knowledge':
                self.store.event(run['runId'],'context','KNOWLEDGE_REFERENCE_BOUND',{'id':asset['id'],'version':asset['version'],'sha256':asset['digest'],'retrieved':False,'toolExecuted':False},parent_span_id=root_span)
                continue  # Reference binding is not retrieval; never inject every record as prompt text.
            messages.append({'role':'system','content':'固定版本任务资产（不能扩大工具权限）：\n'+canonical({
                'kind':asset['kind'],'id':asset['id'],'version':asset['version'],'sha256':asset['digest'],'content':asset['config']})})
            self.store.event(run['runId'],'context','REUSABLE_ASSET_CONTEXT_LOADED',{
                'kind':asset['kind'],'id':asset['id'],'version':asset['version'],'sha256':asset['digest'],
                'source':asset['config'].get('source'),'guidanceLoaded':True,'toolExecuted':False,'resultChecked':False},parent_span_id=root_span)
        history = request.get("history", [])
        if not isinstance(history, list) or any(not isinstance(m, dict) or m.get("role") not in {"user", "assistant"}
                                              or not isinstance(m.get("content"), str) or set(m) != {"role", "content"} for m in history):
            raise MVPError("HISTORY_INVALID", "历史消息只允许明确提供的用户或助手正文。")
        messages.extend(copy.deepcopy(history))
        input_text = question
        if request.get("inputs"):
            input_text += "\n本次明确输入：\n" + canonical(request["inputs"])
        messages.append({"role": "user", "content": input_text})
        messages = self.store.safe(messages)
        self.store.event(run["runId"], "context", "CONTEXT_ASSEMBLED", {"messages": messages,
            "tools": definitions, "historySource": "explicit_current_request", "historyCount": len(history),
            "trimming": {"applied": False, "policy": "reject-over-budget-no-silent-trimming"},
            "inputSource": "request.question+request.inputs", "credentialsIncluded": False}, parent_span_id=root_span)
        calls, seen_call_ids, unknown_effect = 0, set(), False
        partial = False  # Completion policy evaluates the required/actually used capabilities.
        executed = []
        format_repair_used = False
        for round_no in range(1, limits["maxRounds"] + 1):
            reply, model_span = await self._model(run, model, messages, definitions, round_no, root_span, limits)
            message = reply["message"]
            tool_calls = message.get("tool_calls") or []
            if not tool_calls:
                if run.get("mode")=="isolated":
                    partial=True
                if not executed and definitions:
                    partial = True
                    self.store.event(run["runId"], "run", "EXECUTION_EVIDENCE_GAP",
                        {"reason": "模型未提出工具调用；最终文本仅为模型自述。", "sourceType": "platform_observation"}, parent_span_id=root_span)
                answer = message.get('content') or ''
                if not isinstance(answer, str) or not answer.strip():
                    raise MVPError('MODEL_OUTPUT_EMPTY', '模型没有返回有效回答；本次运行未完成。', 502)
                if output_contract:
                    from .product_output import contract, seal_output, validate_answer
                    if output_contract.get('mode') == 'materials':
                        _, _, output_schema = contract(binding)
                        material_schema = output_schema['config']['schemas']['materials']
                        try:
                            validate_answer('materials', answer, material_schema)
                        except MVPError as error:
                            repairable = error.code in {'OUTPUT_JSON_INVALID', 'OUTPUT_SCHEMA_INVALID'}
                            if not repairable or format_repair_used or round_no >= limits['maxRounds']:
                                raise
                            format_repair_used = True
                            self.store.event(run['runId'], 'output', 'OUTPUT_FORMAT_REPAIR_REQUESTED', {
                                'mode': 'materials', 'attempt': 1, 'maximumAttempts': 1,
                                'error': {'code': error.code, 'message': error.message},
                                'originalAnswerSha256': digest(answer), 'originalModelSpanId': model_span,
                                'originalAnswerRetainedInProviderResponse': True,
                                'sourceType': 'platform-fixed-orchestration',
                            }, parent_span_id=root_span)
                            messages.append({'role': 'assistant', 'content': answer})
                            messages.append({'role': 'user', 'content':
                                '这是同一次材料任务中唯一一次结构格式纠正。上一条回答未通过JSON或Schema校验：' + error.message +
                                '\n请保留原业务内容、格式类型及未确认项，只纠正JSON结构；完整返回一个JSON对象。'
                                'sections中每项的paragraphs必须是完整闭合的字符串数组；每个对象与数组都须闭合。'
                                '不得返回围栏、额外解释或声称文件已生成。不要调用外部工具或重复执行文件生成。'
                                '顶层只允许format、title、summary、sections或slides；type、answer、reportFiles等其他字段全部禁止。'
                                '如果错误为additionalProperties，请删除报错的额外属性，不是把该属性改名或再次保留。'
                                '\n固定Schema：' + canonical(material_schema)})
                            continue
                    observed = seal_output(self.store, run, answer, root_span)
                    if observed:
                        executed.append(observed)
                return {"answer": answer, "rounds": round_no, "toolCalls": calls,
                        "executedCapabilities": executed, "reportFiles": self.store.artifacts(run["runId"]),
                        "modelOutputSource": "captured_evidence" if run.get("mode")=="isolated" else "provider_return",
                        "finalModelTextRecomputed":run.get("mode")!="isolated",
                        "_partial": partial,"_unknown":unknown_effect}
            messages.append(message)
            for call in tool_calls:
                if not isinstance(call, dict) or not isinstance(call.get("id"), str) or not call["id"]:
                    self.store.event(run["runId"],"tool","REJECTED",{
                        "status":"REJECTED","rawCall":call,
                        "rawCallId":call.get("id") if isinstance(call,dict) else None,
                        "error":{"code":"TOOL_ARGUMENT_INVALID","message":"模型工具调用编号必须是非空字符串；未执行该调用。"},
                        "sourceType":"captured_evidence" if run.get("mode")=="isolated" else "provider_return"},
                        parent_span_id=model_span,caller_type="model")
                    raise MVPError("TOOL_ARGUMENT_INVALID", "模型返回的工具调用缺少有效调用编号。")
                call_id = call["id"]
                function = call.get("function") if isinstance(call.get("function"), dict) else {}
                raw_arguments = function.get("arguments")
                name = function.get("name")
                kind, asset = None, None
                span = self.store.start_span(run["runId"], "tool", {"name": name, "rawArguments": raw_arguments,
                    "round": round_no, "sourceType": "captured_evidence" if run.get("mode")=="isolated" else "provider_return"}, parent_span_id=model_span,
                    call_id=call_id, caller_type="model")
                try:
                    if call_id in seen_call_ids:
                        raise MVPError("DUPLICATE_CALL_ID", "模型重复使用了调用编号，本次重复调用已拒绝。")
                    seen_call_ids.add(call_id)
                    calls += 1
                    if calls > limits["maxToolCalls"]:
                        raise MVPError("TOOL_CALL_BUDGET", "已达到本次工具调用次数上限。")
                    if call.get("type", "function") != "function":
                        raise MVPError("TOOL_ARGUMENT_INVALID", "模型返回了不支持的工具调用类型。")
                    if not isinstance(name,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",name):
                        raise MVPError("TOOL_ARGUMENT_INVALID", "模型工具名称格式无效，该调用未执行。")
                    if name not in index:
                        raise MVPError("TOOL_NOT_BOUND", "该工具未绑定到本次智能体，调用已拒绝。")
                    if not isinstance(raw_arguments, str):
                        raise MVPError("TOOL_ARGUMENT_INVALID", "工具参数必须是 JSON 文本。")
                    try:
                        arguments = json.loads(raw_arguments, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
                    except (ValueError, TypeError):
                        raise MVPError("TOOL_ARGUMENT_INVALID", "模型工具参数无法解析为有效 JSON。") from None
                    kind, asset = index[name]
                    checked_schema(asset["config"].get("inputSchema", {"type": "object"}), arguments)
                    self._check_arguments(arguments, external)
                    self.store.event(run["runId"], "tool", "ARGUMENTS_VALIDATED", {"arguments": arguments,
                        "asset": {"kind": kind, "id": asset["id"], "version": asset["version"], "digest": asset["digest"]}}, span_id=span, call_id=call_id, caller_type="model")
                    async with asyncio.timeout(limits["callTimeout"]):
                        if kind == "skill":
                            from .skill_runtime import execute_skill
                            skill_run=run
                            if run.get("mode")=="isolated":
                                skill_run=copy.deepcopy(run)
                                captured=skill_run["binding"].get("replayCapture",{}).get("httpResponses",[])
                                skill_run["binding"]["replayCapture"]["httpResponses"]=[item for item in captured if item.get("originalCallId")==call_id]
                            output = await maybe_await(execute_skill(self.store, skill_run, asset, arguments, parent_span_id=span, call_id=call_id))
                        else:
                            output = await self._http_tool(run, asset, arguments, span, limits)
                    failed = str(output.get("status", "SUCCEEDED")).upper() in {"FAILED", "REJECTED", "PARTIAL", "UNSUPPORTED", "INSUFFICIENT", "ERROR", "UNKNOWN", "TIMED_OUT", "INCOMPLETE", "DESIGNED"}
                    unknown_effect = unknown_effect or str(output.get("status", "")).upper() in {"UNKNOWN","TIMED_OUT","INCOMPLETE"}
                    partial = partial or failed
                    self.store.finish_span(run["runId"], span, "PARTIAL" if failed else "SUCCEEDED", output=output)
                    executed.append({"kind": kind, "id": asset["id"], "version": asset["version"], "spanId": span, "callId": call_id, "status": output.get("status", "SUCCEEDED")})
                except TimeoutError as exc:
                    partial = True
                    unknown_effect = True
                    output = {"status": "TIMED_OUT", "error": {"code": "TOOL_TIMEOUT", "message": "工具调用超时，未自动重试。"}}
                    self.store.finish_span(run["runId"], span, "TIMED_OUT", error=output["error"])
                except Exception as exc:
                    partial = True
                    unknown_call = getattr(exc,"code",None) in UNKNOWN_CODES
                    unknown_effect = unknown_effect or unknown_call
                    rejected = isinstance(exc, MVPError) and getattr(exc, "code", "") in {
                        "TOOL_NOT_BOUND", "TOOL_ARGUMENT_INVALID", "DUPLICATE_CALL_ID", "TOOL_CALL_BUDGET", "CONTROLLED_ARGUMENT", "BUSINESS_REFERENCE_MISMATCH"}
                    output = {"status": "UNKNOWN" if unknown_call else ("REJECTED" if rejected else "FAILED"),
                              "error": error_info(exc)}
                    if hasattr(exc, "details"):
                        output["error"]["details"] = exc.details
                    self.store.finish_span(run["runId"], span, "INCOMPLETE" if unknown_call else output["status"], error=output["error"])
                    if getattr(exc,"code",None) in TRACE_FAILURE_CODES:
                        self.store.update_run(run["runId"],traceCompleteness="INCOMPLETE")
                        raise
                    if getattr(exc,"code",None) in BUDGET_CODES:
                        raise  # No further model/HTTP effects after a resource refusal.
                safe_output = self.store.safe(output)
                if kind == 'skill' and asset['config'].get('feedbackMode') == 'evidence-summary-v1' and isinstance(output, dict) and output.get('ontologyEvidence'):
                    safe_output = self.store.safe(feedback_summary(output, run['runId'], span))
                    self.store.event(run['runId'], 'context', 'TOOL_FEEDBACK_PROJECTED', {
                        'policy': 'skill-evidence-summary-v1', 'producerSpanId': span, 'fullOutputDigest': digest(output),
                        'actualModelFeedback': safe_output, 'fullOutputRetained': True, 'sourceType': 'platform_observation'},
                        span_id=model_span, call_id=call_id)
                feedback = {"role": "tool", "tool_call_id": call_id, "content": canonical(safe_output)}
                self.store.event(run["runId"], "model", "TOOL_RESULT_FEEDBACK", {"message": feedback,
                    "producerSpanId": span, "nextRound": round_no + 1}, span_id=model_span, call_id=call_id, caller_type="platform")
                messages.append(feedback)
            if calls >= limits["maxToolCalls"]:
                raise MVPError("TOOL_CALL_BUDGET", "已达到本次工具调用次数上限，已保留完成的执行记录。")
        raise MVPError("MODEL_ROUND_BUDGET", "已达到本次模型轮数上限，已保留完成的执行记录。")

    def _check_arguments(self, arguments, external):
        if not isinstance(arguments, dict):
            raise MVPError("TOOL_ARGUMENT_INVALID", "工具参数须为对象。")
        def visit(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    normalized = re.sub(r"[^a-z0-9]", "", key.casefold())
                    if normalized in RESERVED_ARGUMENTS:
                        raise MVPError("CONTROLLED_ARGUMENT", "模型不能指定凭据、目标地址或平台运行目录。")
                    visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)
        visit(arguments)
        for key in ("customerId", "applicationId", "revision"):
            if key in arguments and key in external and str(arguments[key]) != str(external[key]):
                raise MVPError("BUSINESS_REFERENCE_MISMATCH", "调用参数与当前请求的业务归属或修订号不一致。")

    async def _model(self, run, model, messages, definitions, round_no, parent_span, limits):
        config = model["config"]
        if config.get("protocol", "chat-completions") != "chat-completions":
            raise MVPError("MODEL_PROTOCOL_UNSUPPORTED", "当前版本只支持配置明确的 Chat Completions 协议。")
        if config.get("stream") is True or config.get("parameters", {}).get("stream") is True:
            raise MVPError("MODEL_STREAM_UNSUPPORTED", "当前适配器未启用流式采集，请使用非流式模式。")
        base = config.get("baseUrl", "").rstrip("/")
        origin(base)
        parsed = urlsplit(base)
        if parsed.query or parsed.fragment:
            raise MVPError("MODEL_TARGET_INVALID", "模型服务地址不能包含查询参数或片段。")
        url = base if base.endswith("/chat/completions") else base + "/chat/completions"
        configured_parameters = config.get("parameters", {})
        unknown = set(configured_parameters) - SAFE_MODEL_PARAMETERS
        if unknown:
            raise MVPError("MODEL_PARAMETERS_UNSUPPORTED", "模型参数包含当前适配器未支持的字段。")
        payload = {"model": config.get("model"), "messages": copy.deepcopy(messages), **configured_parameters,
                   "stream": False}
        if definitions:
            payload.update(tools=definitions, tool_choice="auto")
        payload = self.store.safe(payload)
        if len(canonical(payload).encode("utf-8")) > limits["maxContextBytes"]:
            raise MVPError("MODEL_CONTEXT_BUDGET", "模型上下文超过限制；未静默裁剪或发起调用。")
        isolated=run.get("mode")=="isolated"
        budget = self._budgets.setdefault(run["runId"], ModelBudget(limits))
        try:
            reservation = budget.reserve(payload, config.get("pricing"), isolated=isolated)
        except BudgetExceeded as exc:
            refused = self.store.start_span(run["runId"], "model", {"round": round_no,
                "actualRequest": payload, "newModelCall": False, "budgetRejected": True}, parent_span_id=parent_span)
            self.store.finish_span(run["runId"], refused, "REJECTED", error=error_info(exc))
            raise
        try:
            span = self.store.start_span(run["runId"], "model", {"round": round_no, "actualRequest": None if isolated else payload,
                "replayAssembledRequest":payload if isolated else None,"newModelCall":False,"modelCallPlanned":not isolated,
                "url": url, "config": {"id": model["id"], "version": model["version"], "digest": model["digest"]},
                "parameterSource": "frozen_model_config", "sourceType": "platform_observation"}, parent_span_id=parent_span)
        except BaseException:
            budget.release_unattempted(reservation)
            raise
        started = time.monotonic()
        try:
            self.store.event(run["runId"], "resource", "MODEL_BUDGET_RESERVED", reservation["reservation"], span_id=span)
            ref = self._ref(run["binding"], config.get("credentialRef"))
            if not ref:
                raise MVPError("MODEL_CREDENTIAL_REQUIRED", "模型服务尚未配置受管密钥。")
            capture=None
            if isolated:
                capture=next((item for item in run["binding"].get("replayCapture",{}).get("modelResponses",[]) if item.get("round")==round_no),None)
                if not capture or capture.get("captureIncomplete") or capture.get("captureRedacted"):
                    raise MVPError("MODEL_REPLAY_CAPTURE_MISSING","该轮模型原始返回缺失或被删减，不能严格隔离重放。")
                body=canonical(capture["raw"]).encode("utf-8")
                response=httpx.Response(capture.get("httpStatus",200),content=body,request=httpx.Request("POST",url))
                self.store.event(run["runId"],"replay","CAPTURED_MODEL_RESPONSE_REUSED",{
                    "round":round_no,"originalSpanId":capture.get("originalSpanId"),"originalEventId":capture.get("originalEventId"),
                    "originalRequestDigest":digest(capture.get("actualRequest")),"replayAssembledRequestDigest":digest(payload),
                    "sameContext":capture.get("actualRequest")==payload,"sourceType":"captured_evidence","newModelCall":False,
                    "scope":"captured model actions are reused; final model text is not recomputed for changed tool results"},span_id=span)
            else:
                secret = self.store.resolve_credential(ref, url, "model")
                route = resolve_route(self.store, run['binding'], config, url)
                self.store.event(run['runId'], 'network', 'ROUTE_SELECTED', route.public, span_id=span)
                self.store.event(run["runId"], "model", "MODEL_REQUEST_DISPATCHED", {
                    "newModelCall": True, "phase": "http-client-dispatch", "remoteDeliveryConfirmed": False}, span_id=span)
                reservation['requestAttempted'] = True
                route_token = ACTIVE_ROUTE.set(route)
                try:
                    response, body = await self._request("POST", url, {"Authorization": "Bearer " + secret},
                        payload=payload, timeout=min(config.get("timeout", limits["callTimeout"]), limits["callTimeout"]), limit=limits["maxResponseBytes"])
                    check_proxy_response(response, route)
                finally:
                    ACTIVE_ROUTE.reset(route_token)
            raw_text = body.decode("utf-8", errors="replace")
            try:
                raw = json.loads(raw_text)
            except ValueError:
                raw = {"rawText": raw_text, "parseError": True}
            self.store.event(run["runId"], "model", "PROVIDER_RESPONSE", {"httpStatus": response.status_code,
                "response": raw, "providerRequestId": response.headers.get("x-request-id") or response.headers.get("request-id"),
                "durationMs": round((time.monotonic() - started) * 1000), "sourceType": "captured_evidence" if isolated else "provider_return",
                "newModelCall":not isolated,"originalEventId":capture.get("originalEventId") if capture else None,
                "captureOrigin":capture.get("captureOrigin") if capture else None,
                "captureLineage":capture.get("captureLineage",[]) if capture else []}, span_id=span)
            accounting = budget.observe(reservation, raw.get("usage") if isinstance(raw, dict) else None)
            self.store.event(run["runId"], "resource", "MODEL_USAGE_OBSERVED", {
                "usageStatus": reservation["usageStatus"], "providerUsage": reservation["providerUsage"],
                "observedTotalTokens": reservation["observedTotalTokens"], "observedCost": reservation["observedCost"],
                "chargedTokens": accounting["chargedTokens"], "actualBudgetVerification": accounting["actualBudgetVerification"],
                "newModelCall": not isolated, "costSource": accounting["costSource"]}, span_id=span)
            if not 200 <= response.status_code < 300:
                if response.status_code in {401,403} and not isolated:
                    self.store.set_credential_status(ref,"REMOTE_REJECTED")
                code = {401: "MODEL_UNAUTHORIZED", 403: "MODEL_FORBIDDEN", 429: "MODEL_RATE_LIMIT"}.get(response.status_code, "MODEL_HTTP_FAILED")
                raise MVPError(code, "模型服务返回错误；请检查该节点的响应和模型配置。", 502)
            if not isinstance(raw, dict) or not isinstance(raw.get("choices"), list) or not raw["choices"]:
                raise MVPError("MODEL_RESPONSE_INVALID", "模型返回缺少有效结果。", 502)
            choice = raw["choices"][0]
            message = choice.get("message")
            finish_reason = choice.get("finish_reason")
            if not isinstance(message, dict) or message.get("role", "assistant") != "assistant":
                raise MVPError("MODEL_RESPONSE_INVALID", "模型返回的助手消息格式无效。", 502)
            if finish_reason not in {"stop", "tool_calls"}:
                raise MVPError("MODEL_OUTPUT_INCOMPLETE", "模型输出未完整结束，部分响应已保留。", 502)
            if message.get("tool_calls") is not None and not isinstance(message["tool_calls"], list):
                raise MVPError("MODEL_RESPONSE_INVALID", "模型工具调用列表格式无效。", 502)
            visible_fields = []
            for key in ("reasoning_content", "reasoning", "reasoning_summary"):
                if message.get(key) is not None:
                    visible_fields.append({"field": "choices[0].message." + key, "content": message[key],
                        "sourceType": "captured_evidence" if isolated else "provider_return", "visibilityType": "provider_visible_content" if key != "reasoning_summary" else "provider_summary"})
            observed = {"round": round_no, "message": message, "finishReason": finish_reason,
                "actualModel": raw.get("model"), "modelIdentitySource": ("captured_provider_return" if isolated else "provider_return") if raw.get("model") else "not_provided",
                "providerResponseId": raw.get("id"), "usage": raw.get("usage"),
                "usageStatus": "provided" if raw.get("usage") is not None else "not_provided",
                "visibleReasoning": visible_fields, "reasoningStatus": "provider_visible" if visible_fields else "provider_not_provided",
                "internalReasoning": "not_available", "credentialRef": ref, "sourceType": "captured_evidence" if isolated else "provider_return",
                "newModelCall":not isolated}
            self.store.finish_span(run["runId"], span, "SUCCEEDED", output=observed)
            # Only protocol-relevant assistant fields are sent in the next request. Full provider return stays in evidence.
            protocol_message = {"role": "assistant", "content": message.get("content")}
            if message.get("tool_calls"):
                protocol_message["tool_calls"] = message["tool_calls"]
            if "reasoning_content" in message:
                protocol_message["reasoning_content"] = message["reasoning_content"]
            return {"message": protocol_message, "observed": observed}, span
        except httpx.TimeoutException as exc:
            self.store.finish_span(run["runId"], span, "TIMED_OUT", error={"code": "MODEL_TIMEOUT", "message": "模型调用超时，未自动重试。"})
            raise MVPError("MODEL_TIMEOUT", "模型调用超时，未自动重试。", 504) from exc
        except asyncio.CancelledError:
            self.store.finish_span(run["runId"], span, "INCOMPLETE", error={"code": "MODEL_INTERRUPTED", "message": "模型请求中断，响应未确认。"})
            raise
        except Exception as exc:
            self.store.finish_span(run["runId"], span, "INCOMPLETE" if getattr(exc,"code",None) in TRACE_FAILURE_CODES else "FAILED", error=error_info(exc))
            raise
        finally:
            budget.release_unattempted(reservation)

    async def _request(self, method, url, headers, *, payload=None, params=None, timeout=45, limit=8*1024*1024):
        route = ACTIVE_ROUTE.get()
        options = route.client_options() if route else {'follow_redirects': False, 'trust_env': False}
        try:
            async with httpx.AsyncClient(timeout=timeout, **options) as client:
                async with client.stream(method, url, headers=headers, json=payload, params=params) as response:
                    chunks, size = [], 0
                    async for chunk in response.aiter_bytes():
                        size += len(chunk)
                        if size > limit:
                            prefix = (b"".join(chunks) + chunk)[:limit]
                            exc = MVPError("RESPONSE_SIZE_LIMIT", "服务响应超过本次保留上限，调用已终止；不会当作完整结果。", 502)
                            exc.details = {"capturedPrefix": prefix.decode("utf-8", errors="replace"),
                                "capturedBytes": len(prefix), "receivedAtLeastBytes": size,
                                "truncated": True, "responseComplete": False, "httpStatus": response.status_code}
                            raise exc
                        chunks.append(chunk)
                    return response, b"".join(chunks)
        except (httpx.ProxyError, httpx.ConnectError, httpx.TimeoutException) as exc:
            if route and route.public.get('networkProfileRef'):
                if isinstance(exc, httpx.TimeoutException) and not route.proxy_url:
                    raise
                raise transport_error(exc, route) from None
            raise

    async def _http_tool(self, run, tool, arguments, parent_span, limits):
        config = tool["config"]
        conn_ref = config.get("connection")
        conn_id = conn_ref if isinstance(conn_ref, str) else (conn_ref or {}).get("id")
        connection = run["binding"].get("connections", {}).get(conn_id)
        if not connection:
            raise MVPError("CONNECTION_NOT_BOUND", "工具没有固定的业务连接。")
        cc = connection["config"]
        base = cc.get("baseUrl", "").rstrip("/")
        origin(base)
        if urlsplit(base).query or urlsplit(base).fragment:
            raise MVPError("TARGET_INVALID", "业务服务地址不能包含查询参数或片段。")
        method = config.get("method", "GET").upper()
        if config.get("readOnly") is not True or method not in {"GET", "HEAD", "POST"}:
            raise MVPError("WRITE_TOOL_NOT_AUTHORIZED", "首版只执行明确声明的只读工具；业务写入须另行授权实现。")
        path = config.get("path", "")
        expected=parse_business_question(run.get("request",{}).get("question",""))
        if config.get("businessInput") is True:
            if not all(key in expected for key in ("customerId", "applicationId", "revision")):
                raise MVPError("BUSINESS_REFERENCE_MISSING", "本次问题中须明确客户 ID、申请 ID 和业务修订号；不能沿用会话历史或模型补全值。")
            if not all(key in arguments for key in ("customerId","applicationId","revision")):
                raise MVPError("BUSINESS_REFERENCE_MISSING","业务取数须在执行前明确客户、申请和修订号。")
            if not re.fullmatch(r"[0-9]+",str(arguments["revision"])):
                raise MVPError("BUSINESS_REVISION_INVALID","业务取数不允许使用最新或不明确的修订号。")
            self._check_arguments(arguments,expected)
            placeholders=set(re.findall(r"\{([A-Za-z_][A-Za-z0-9_]*)\}",path))
            if "applicationId" not in placeholders or not placeholders <= {"customerId","applicationId","revision"}:
                raise MVPError("BUSINESS_REQUEST_MAPPING_REQUIRED","业务取数路径须显式使用当前申请标识，不允许未核验的别名或固定申请路径。")
        if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or any(x in path for x in ("?", "#", "\\")):
            raise MVPError("TOOL_PATH_INVALID", "工具路径须是固定的站内路径。")
        used = set()
        def substitute(match):
            key = match.group(1)
            if key not in arguments or isinstance(arguments[key], (dict, list)):
                raise MVPError("TOOL_PATH_PARAMETER_MISSING", "工具路径所需参数缺失。")
            text = str(arguments[key])
            if text in {".", ".."} or any(c in text for c in ("/", "\\", "\x00")):
                raise MVPError("TOOL_PATH_PARAMETER_INVALID", "工具路径参数不合法。")
            used.add(key)
            return quote(text, safe="")
        path = re.sub(r"\{([A-Za-z_][A-Za-z0-9_]*)\}", substitute, path)
        if "{" in path or "}" in path or any(p in {".", ".."} for p in path.split("/")):
            raise MVPError("TOOL_PATH_INVALID", "工具路径不合法。")
        url = base + path
        if origin(url) != origin(base):
            raise MVPError("TOOL_TARGET_MISMATCH", "调用目标与获准服务不一致。")
        allowed_paths = cc.get("allowedPaths", [])
        if allowed_paths and not any(path == p or path.startswith(p.rstrip("/") + "/") for p in allowed_paths):
            raise MVPError("TOOL_SCOPE_MISMATCH", "调用路径超出业务连接允许范围。")
        remaining = {key: value for key, value in arguments.items() if key not in used}
        query = remaining if method in {"GET", "HEAD"} else None
        body = remaining if method == "POST" else None
        ref = self._ref(run["binding"], cc.get("credentialRef"))
        if not ref and cc.get("allowAnonymous") is not True:
            raise MVPError("BUSINESS_CREDENTIAL_REQUIRED", "业务连接没有受管凭据，不会回退到匿名或包内凭据。")
        span = self.store.start_span(run["runId"], "http", {"method": method, "url": url,
            "query": query, "body": body, "arguments": arguments, "credentialRef": ref,
            "tool": {"id": tool["id"], "version": tool["version"], "digest": tool["digest"]},
            "connection": {"id": connection["id"], "version": connection["version"]},
            "sourceType": "platform_observation"}, parent_span_id=parent_span, caller_type="tool")
        try:
            headers = {}
            isolated=run.get("mode")=="isolated"
            if ref and not isolated:
                headers["Authorization"] = "Bearer " + self.store.resolve_credential(ref, url, "business")
            replay_entry=None
            if isolated:
                replay_entry=self._isolated_http(run,method,url,query,body,parent_span)
                raw_bytes=canonical(replay_entry["response"]).encode("utf-8")
                response=httpx.Response(replay_entry["status"],content=raw_bytes,request=httpx.Request(method,url))
            else:
                route = resolve_route(self.store, run['binding'], cc, url)
                self.store.event(run['runId'], 'network', 'ROUTE_SELECTED', route.public, span_id=span)
                route_token = ACTIVE_ROUTE.set(route)
                try:
                    response, raw_bytes = await self._request(method, url, headers, payload=body, params=query,
                        timeout=min(config.get("timeout", limits["callTimeout"]), limits["callTimeout"]), limit=limits["maxResponseBytes"])
                    check_proxy_response(response, route)
                finally:
                    ACTIVE_ROUTE.reset(route_token)
            text = raw_bytes.decode("utf-8", errors="replace")
            try:
                raw = json.loads(text)
            except ValueError:
                raw = {"rawText": text}
            evidence = {"httpStatus": response.status_code, "response": raw,
                "responseDigest": {"algorithm": "sha256", "object": "actual_http_response_bytes", "value": hashlib.sha256(raw_bytes).hexdigest()},
                "sourceType": "captured_evidence" if isolated else "platform_observation", "credentialRef": ref, "redirectFollowed": False,
                "newHttpCall":not isolated,"replayedFrom":replay_entry,
                "responseDigestObject":"reconstructed-captured-json" if isolated else "actual-http-response-bytes"}
            self.store.event(run["runId"], "http", "HTTP_RESPONSE", evidence, span_id=span, caller_type="tool")
            if response.is_redirect:
                raise MVPError("HTTP_REDIRECT_REJECTED", "服务返回重定向，本次调用已停止且未转发凭据。", 502)
            if not 200 <= response.status_code < 300:
                if response.status_code in {401,403} and ref and not isolated:
                    self.store.set_credential_status(ref,"REMOTE_REJECTED")
                raise MVPError({401:"BUSINESS_UNAUTHORIZED",403:"BUSINESS_FORBIDDEN",409:"BUSINESS_REVISION_CONFLICT"}.get(response.status_code,"BUSINESS_HTTP_FAILED"), "业务服务返回错误；实际响应已保留，未改取其他记录。", 502)
            output_schema = config.get("outputSchema")
            if output_schema:
                checked_schema(output_schema, raw)
            identity_mapping = config.get("identityMapping", {})
            verified = {}
            if expected and config.get("businessInput") is True and not all(k in identity_mapping for k in ("customerId", "applicationId", "revision")):
                raise MVPError("IDENTITY_MAPPING_REQUIRED", "业务取数尚未配置客户、申请和修订号的响应核验映射。")
            for key, field in identity_mapping.items():
                if key in expected:
                    actual = path_value(raw, field)
                    if actual is None or str(actual) != str(expected[key]):
                        raise MVPError("BUSINESS_IDENTITY_MISMATCH", "实际取数的业务归属或修订号与当前请求不一致。")
                    verified[key] = {"expected": expected[key], "actual": actual, "sourcePath": field}
            mapping = config.get("responseMapping")
            result = {key: path_value(raw, path) for key, path in mapping.items()} if isinstance(mapping, dict) and mapping else raw
            output = {"status": "SUCCEEDED", "content": self.store.safe(result), "identityValidation": verified,
                      "responseDigest": evidence["responseDigest"], "httpStatus": response.status_code,
                      "credentialRef": ref, "inputSnapshotStatus": "captured", "sourceType": "captured_evidence" if isolated else "platform_observation",
                      "newHttpCall":not isolated}
            self.store.finish_span(run["runId"], span, "SUCCEEDED", output=output)
            return output
        except httpx.TimeoutException as exc:
            self.store.finish_span(run["runId"], span, "TIMED_OUT", error={"code":"HTTP_TIMEOUT","message":"业务取数超时，未自动重试。"})
            raise MVPError("HTTP_TIMEOUT", "业务取数超时，未自动重试。",504) from exc
        except asyncio.CancelledError:
            self.store.finish_span(run["runId"], span, "INCOMPLETE", error={"code":"HTTP_INTERRUPTED","message":"业务请求中断，响应未确认。"})
            raise
        except Exception as exc:
            self.store.finish_span(run["runId"], span, "INCOMPLETE" if getattr(exc,"code",None) in TRACE_FAILURE_CODES else "FAILED", error=error_info(exc))
            raise

    def _isolated_http(self,run,method,url,query,body,parent_span):
        current_call=None
        for event in self.store.events(run["runId"]):
            if event.get("spanId")==parent_span and event.get("eventType")=="STARTED":
                current_call=event.get("callId")
                break
        def normalized(address,params=None):
            parsed=urlsplit(address)
            pairs=parse_qsl(parsed.query,keep_blank_values=True)
            for key,value in (params or {}).items():
                for item in value if isinstance(value,list) else [value]:
                    pairs.append((str(key),str(item)))
            return (origin(address),parsed.path,tuple(sorted(pairs)))
        target=normalized(url,query)
        captures=run["binding"].get("replayCapture",{}).get("httpResponses",[])
        for index,item in enumerate(captures):
            if item.get("captureKind") != "direct-api-http" or item.get("sourceRunId") != run.get("replayOf"):
                continue
            if (run["runId"],index) in self._replay_http_used:
                continue
            if item.get("method","GET").upper()!=method or normalized(item.get("url",""),item.get("query"))!=target:
                continue
            if current_call and item.get("originalCallId")!=current_call:
                continue
            if item.get("body")!=body:
                continue
            if item.get("captureRedacted") or item.get("captureCompleteness","COMPLETE")!="COMPLETE":
                raise MVPError("HTTP_REPLAY_CAPTURE_INCOMPLETE","原业务响应被删减或记录不完整，不能严格隔离重放。")
            self._replay_http_used.add((run["runId"],index))
            return item
        raise MVPError("HTTP_REPLAY_INPUT_MISMATCH","隔离重放没有与当前请求完全匹配的原响应；不会访问外部服务兜底。")

    async def debug(self, kind, asset_id, version, inputs, owner):
        if kind == "agent":
            binding = self.resolve_binding(asset_id, version)
            request = {"agent": asset_id, "question": inputs.get("question", "请执行已绑定能力。"), "inputs": inputs.get("inputs", {})}
            run = self.store.create_run(request, binding, owner)
            return await self.execute(run["runId"])
        if kind not in {"model", "tool", "skill", "ontology"}:
            raise MVPError("DEBUG_KIND_INVALID", "请选择模型、工具、Skill、本体或智能体调试。")
        target = self._asset(kind, {"id": asset_id, "version": version})
        virtual = {"id": "debug", "version":"1", "digest":digest({"kind":kind,"id":asset_id,"version":target["version"]}),
                   "config": {"model": {"id":asset_id,"version":target["version"]}} if kind == "model" else {kind+"s":[{"id":asset_id,"version":target["version"]}]} }
        binding = self._freeze(virtual, debug=True)
        if kind == "ontology":
            binding["ontologies"][asset_id] = target
        request = {"debugKind":kind,"debugAsset":{"id":asset_id,"version":target["version"]},"inputs":inputs,
                   "question":inputs.get("question", "")}
        run = self.store.create_run(request,binding,owner,mode="debug")
        return await self._debug_execute(run,kind,target,inputs)

    async def _debug_execute(self,run,kind,target,inputs):
        rid=run["runId"]
        if rid in self._active:
            raise MVPError("RUN_ALREADY_ACTIVE","该调试运行正在执行。",409)
        limits=self._limits(run)
        if len(self._active)>=limits["maxConcurrentRuns"]:
            raise MVPError("RUN_CONCURRENCY_BUDGET","已达到并发运行上限，请稍后新建调试运行。",429)
        self._active.add(rid)
        self._budgets[rid] = ModelBudget(limits)
        try:
            observer = getattr(self, 'on_run_created', None)
            if callable(observer):
                observer(rid, asyncio.current_task())
            async with self._semaphore:
                return await self._debug_body(run,kind,target,inputs)
        finally:
            self._active.discard(rid)
            self._budgets.pop(rid, None)
            self._replay_http_used = {item for item in self._replay_http_used if item[0] != rid}

    async def _debug_body(self,run,kind,target,inputs):
        request=run["request"]
        rid = run["runId"]
        started=time.monotonic()
        self.store.update_run(rid,status="RUNNING",startedAt=now())
        span = self.store.start_span(rid,"debug",request,caller_type="human_debug")
        try:
            limits = self._limits(run)
            async with asyncio.timeout(limits["totalSeconds"]):
                if kind == "model":
                    probe = inputs.get("probe","generation")
                    if probe not in {"connection","generation","tool_call","reasoning"}:
                        raise MVPError("MODEL_PROBE_INVALID","请选择连接、生成、工具调用或可见推理检测。")
                    definitions = [{"type":"function","function":{"name":"capability_probe","description":"Only propose a TEST_ONLY tool call; no business action.","parameters":{"type":"object","properties":{"value":{"type":"string"}},"required":["value"],"additionalProperties":False}}}] if probe == "tool_call" else []
                    prompt = inputs.get("question") or ("请调用 capability_probe，参数value为TEST_ONLY。" if definitions else "请回复 TEST_ONLY 连接检测。")
                    result, _ = await self._model(run,target,[{"role":"user","content":prompt}],definitions,1,span,limits)
                    result.update(probe=probe,checkedAtSource="event_timestamp",toolExecuted=False)
                    if probe == "tool_call":
                        result["capabilitySupported"] = bool(result["message"].get("tool_calls"))
                    elif probe == "reasoning":
                        result["capabilitySupported"] = bool(result["observed"]["visibleReasoning"])
                    if run.get("mode")=="isolated":
                        result.update(status="PARTIAL",executionScope="captured-model-response-only",newModelCall=False)
                elif kind == "tool":
                    arguments = inputs.get("arguments", inputs)
                    self._check_arguments(arguments,parse_business_question(request["question"]))
                    checked_schema(target["config"].get("inputSchema",{"type":"object"}),arguments)
                    result = await self._http_tool(run,target,arguments,span,limits)
                elif kind == "skill":
                    from .skill_runtime import execute_skill
                    arguments = inputs.get("arguments", inputs)
                    self._check_arguments(arguments,parse_business_question(request["question"]))
                    checked_schema(target["config"].get("inputSchema",{"type":"object"}),arguments)
                    result = await maybe_await(execute_skill(self.store,run,target,arguments,parent_span_id=span))
                else:
                    from .assets import execute_ontology
                    result = await maybe_await(execute_ontology(self.store,run,target,inputs,parent_span_id=span))
            status = "SUCCEEDED" if result.get("status","SUCCEEDED") in {"SUCCEEDED","COMPUTED"} else "PARTIAL"
            self.store.finish_span(rid,span,status,output=result)
            self.store.update_run(rid,status=status,technicalResult=status,result=result,
                resourceUsage=self._budgets[rid].summary(),
                deliveryStatus="GENERATED" if self.store.artifacts(rid) else "NOT_GENERATED",
                endedAt=now(),durationMs=round((time.monotonic()-started)*1000,3))
        except asyncio.CancelledError as exc:
            self.store.finish_span(rid,span,"INCOMPLETE",error=error_info(exc))
            self.store.update_run(rid,traceCompleteness="INCOMPLETE",resourceUsage=self._budgets[rid].summary())
            raise
        except TimeoutError as exc:
            self.store.finish_span(rid,span,"INCOMPLETE",error=error_info(exc))
            self.store.update_run(rid,status="UNKNOWN",traceCompleteness="INCOMPLETE",error=error_info(exc),endedAt=now(),durationMs=round((time.monotonic()-started)*1000,3))
        except Exception as exc:
            unknown = getattr(exc,"code",None) in UNKNOWN_CODES
            self.store.finish_span(rid,span,"INCOMPLETE" if unknown else "FAILED",error=error_info(exc))
            fields = {"status":"UNKNOWN" if unknown else "FAILED","error":error_info(exc),"resourceUsage":self._budgets[rid].summary(),
                      "endedAt":now(),"durationMs":round((time.monotonic()-started)*1000,3)}
            if unknown or getattr(exc,"code",None) in {"EVENT_BUDGET_EXCEEDED", "RESOURCE_EVENT_LIMIT"}:
                fields["traceCompleteness"]="INCOMPLETE"
            self.store.update_run(rid,**fields)
        return self.store.get_run(rid)

    def _dependency_ids(self,binding,group,skip=None):
        ids=set()
        for kind in ("skill","tool"):
            for asset in binding.get(kind+"s",{}).values():
                if skip == (kind,asset["id"]):
                    continue
                config=asset["config"]
                if group == "connections":
                    refs=list(config.get("connections",[]))
                    if config.get("connection"):
                        refs.append(config["connection"])
                    ids.update(ref if isinstance(ref,str) else ref.get("id") for ref in refs)
                elif kind == "skill" and config.get("ontologyMode") == "pinned":
                    ids.add(config.get("ontologyBinding",{}).get("id"))
        return ids

    def _replace_capability(self,binding,kind,replacement):
        """Resolve only the chosen new capability; preserve every unchanged frozen dependency."""
        virtual={"id":"debug","version":"1","digest":replacement["digest"],
                 "config":{kind+"s":[{"id":replacement["id"],"version":replacement["version"]}]}}
        resolved=self._freeze(virtual,debug=True)
        consequences=[]
        for group in ("connections","ontologies"):
            used_elsewhere=self._dependency_ids(binding,group,skip=(kind,replacement["id"]))
            for aid,asset in resolved[group].items():
                old=binding[group].get(aid)
                if old and old["version"] == asset["version"] and old["digest"] == asset["digest"]:
                    # A latest credential update is not an implicit dependency override.
                    continue
                if old and old["version"] != asset["version"] and aid in used_elsewhere:
                    raise MVPError("REPLAY_SHARED_DEPENDENCY_CONFLICT","所选版本改变了其他能力共同依赖的固定版本；请创建显式的新智能体配置。")
                if old != asset:
                    consequences.append({"group":group,"id":aid,"oldVersion":old.get("version") if old else None,
                        "newVersion":asset["version"],"configurationChanged":bool(old and old.get("config")!=asset.get("config"))})
                binding[group][aid]=asset
        binding[kind+"s"][replacement["id"]]=resolved[kind+"s"][replacement["id"]]
        for group in ("connections","ontologies"):
            needed=self._dependency_ids(binding,group)
            # An independent ontology debug target is not owned by a Skill.
            if group == "ontologies" and not binding.get("skills") and not binding.get("tools"):
                continue
            binding[group]={aid:asset for aid,asset in binding[group].items() if aid in needed}
        binding["credentials"].update(resolved["credentials"])
        needed_credentials=set()
        configs=[asset["config"] for asset in binding["connections"].values()]
        if binding.get("model"):
            configs.append(binding["model"]["config"])
        for config in configs:
            ref=config.get("credentialRef")
            if isinstance(ref,dict) and ref.get("version"):
                needed_credentials.add(ref["id"]+":"+str(ref["version"]))
        binding["credentials"]={key:value for key,value in binding["credentials"].items() if key in needed_credentials}
        if kind == "skill":
            binding["compatibility"]=[item for item in binding.get("compatibility",[]) if item.get("skillId")!=replacement["id"]]+resolved["compatibility"]
        self._tools(binding)
        return consequences

    def _validate_live_binding(self,binding,diagnostic=False):
        required=[]
        if not diagnostic:
            required.append(("agent",binding["agent"]))
        if binding.get("model"):
            required.append(("model",binding["model"]))
        for group,kind in (("skills","skill"),("tools","tool"),("ontologies","ontology"),("connections","connection")):
            required.extend((kind,asset) for asset in binding.get(group,{}).values())
        for kind,asset in required:
            current=self._asset(kind,{"id":asset["id"],"version":asset["version"]})
            if not diagnostic and current.get("status")!="AVAILABLE":
                raise MVPError("DEPENDENCY_NOT_AVAILABLE","原固定资产已不再可用；实时重跑不能绕过当前停用状态。")
            if current.get("digest")!=asset.get("digest"):
                raise MVPError("REPLAY_ASSET_CHANGED","原固定资产摘要发生变化，不能声称严格复现。")
        for ref in binding.get("credentials",{}).values():
            current=self.store.get_credential({"id":ref["id"],"version":str(ref["version"])})
            if str(current.get("status","")).upper() in INACTIVE|{"EXPIRED","REJECTED","REMOTE_REJECTED"}:
                raise MVPError("CREDENTIAL_UNAVAILABLE","原固定凭据已停用或失效；不会自动换用新版本。")

    def _capture_replay(self,original):
        from .skill_runtime import capture_http_events
        events=self.store.events(original["runId"])
        starts={event["spanId"]:event for event in events if event.get("eventType")=="STARTED" and event.get("spanId")}
        models=[]
        http=capture_http_events(events)
        def call_id(start):
            current=start
            visited=set()
            while current and current.get("spanId") not in visited:
                visited.add(current.get("spanId"))
                if current.get("callId"):
                    return current["callId"]
                current=starts.get(current.get("parentSpanId"))
            return None
        for event in events:
            data=event.get("data",{})
            start=starts.get(event.get("spanId"),{})
            actual=start.get("data",{}).get("input",{})
            producer={"runId":original["runId"],"spanId":event.get("spanId"),"eventId":event.get("eventId"),
                "sourceType":data.get("sourceType","platform_observation"),
                "externalRequestExecuted":data.get("newModelCall",data.get("newHttpCall",True))}
            if event.get("stage")=="model" and event.get("eventType")=="PROVIDER_RESPONSE":
                source_model=original.get("binding",{}).get("model") or {}
                observed_model=actual.get("config",{})
                if any(str(observed_model.get(key)) != str(source_model.get(key)) for key in ("id","version","digest")):
                    raise MVPError("REPLAY_CAPTURE_BINDING_MISMATCH","模型捕获记录与原运行固定版本不一致。")
                lineage=copy.deepcopy(data.get("captureLineage",[]))+[producer]
                models.append({"round":actual.get("round"),"raw":data.get("response"),"httpStatus":data.get("httpStatus",200),
                    "actualRequest":actual.get("actualRequest") or actual.get("replayAssembledRequest"),
                    "originalSpanId":event.get("spanId"),"originalEventId":event.get("eventId"),
                    "sourceRunId":original["runId"],"model":observed_model,"captureLineage":lineage,
                    "captureOrigin":copy.deepcopy(data.get("captureOrigin") or lineage[0]),
                    "captureRedacted":"[REDACTED]" in canonical(data.get("response")),
                    "captureIncomplete":not isinstance(data.get("response"),dict)})
            elif event.get("stage")=="http" and event.get("eventType")=="HTTP_RESPONSE":
                tool=actual.get("tool",{})
                frozen_tool=original.get("binding",{}).get("tools",{}).get(tool.get("id"),{})
                if any(str(tool.get(key)) != str(frozen_tool.get(key)) for key in ("id","version","digest")):
                    raise MVPError("REPLAY_CAPTURE_BINDING_MISMATCH","HTTP 捕获记录与原工具固定版本不一致。")
                previous=data.get("replayedFrom") or {}
                lineage=copy.deepcopy(previous.get("captureLineage",[]))+[producer]
                http.append({"method":actual.get("method","GET"),"url":actual.get("url"),"query":actual.get("query"),
                    "body":actual.get("body"),"status":data.get("httpStatus"),"response":data.get("response"),
                    "originalSpanId":event.get("spanId"),"originalEventId":event.get("eventId"),
                    "originalCallId":call_id(start),"captureKind":"direct-api-http",
                    "sourceRunId":original["runId"],"tool":tool,"captureLineage":lineage,
                    "captureOrigin":copy.deepcopy(previous.get("captureOrigin") or lineage[0]),
                    "rawResponseSha256":data.get("responseDigest",{}).get("value"),
                    "captureCompleteness":"COMPLETE","captureRedacted":"[REDACTED]" in canonical(data.get("response"))})
        return {"sourceRunId":original["runId"],"modelResponses":models,"httpResponses":http,
                "representation":"captured semantic JSON; original HTTP byte layout not guaranteed"}

    async def replay(self, original_run_id, owner, mode="isolated", changes=None):
        if mode not in {"isolated","live"}:
            raise MVPError("REPLAY_MODE_INVALID","请选择隔离重放或实时重跑。")
        original = self.store.get_run(original_run_id)
        if original.get("owner") != owner and owner != "administrator":
            raise MVPError("RUN_FORBIDDEN","没有原运行的重放权限。",403)
        changes = changes or {}
        allowed = {"model","skill","tool","ontology","agent"}
        if len(changes) > 1 or any(k not in allowed for k in changes):
            raise MVPError("REPLAY_SINGLE_FACTOR_REQUIRED","单因素对照每次只允许显式改变一项资产版本。")
        binding = copy.deepcopy(original["binding"])
        consequences=[]
        if mode == "isolated" and any(kind in changes for kind in ("model","agent")):
            raise MVPError("ISOLATED_MODEL_CHANGE_UNSUPPORTED","变更模型或整智能体须选择实时重跑；隔离重放只复用原模型返回。")
        if changes:
            kind, ref = next(iter(changes.items()))
            if not isinstance(ref,dict) or not ref.get("id") or not ref.get("version"):
                raise MVPError("REPLAY_VERSION_REQUIRED","变更须明确指定资产标识及版本。")
            replacement = self._asset(kind,ref)
            if mode == "live" and not original["request"].get("debugKind") and replacement.get("status") != "AVAILABLE":
                raise MVPError("DEPENDENCY_NOT_AVAILABLE","完整实时重跑只能使用已设为可用的资产版本。")
            if kind in {"agent","model"}:
                if kind == "agent":
                    binding = self._freeze(replacement)
                else:
                    binding["model"] = replacement
                    replacement["configuredConfig"] = copy.deepcopy(replacement["config"])
                    credential = self._credential(binding,replacement["config"].get("credentialRef"),"model")
                    if credential:
                        replacement["config"]["originalConfiguredCredentialRef"] = replacement["config"].get("credentialRef")
                        replacement["config"]["credentialRef"] = {"id":credential["id"],"version":str(credential["version"])}
                        replacement["resolvedConfigDigest"] = digest(replacement["config"])
            else:
                group="ontologies" if kind == "ontology" else kind+"s"
                if ref["id"] not in binding[group]:
                    raise MVPError("REPLAY_ASSET_NOT_BOUND","原运行未绑定该资产，无法作为单版本变更。")
                if kind in {"skill","tool"}:
                    consequences=self._replace_capability(binding,kind,replacement)
                else:
                    if original["request"].get("debugKind")!="ontology" and any(
                        s["config"].get("ontologyBinding",{}).get("id")==ref["id"] for s in binding["skills"].values()):
                        raise MVPError("REPLAY_SKILL_BINDING_VERSION_REQUIRED","Skill 的固定本体关系属于版本配置；请新建明确关联该本体的 Skill 版本再比较。")
                    binding[group][ref["id"]]=replacement
            binding["executionOverrides"]=copy.deepcopy(changes)
        if mode == "live":
            self._validate_live_binding(binding,diagnostic=bool(original["request"].get("debugKind")))
            original_build=binding.get("platformBuild")
            binding["platformBuild"]=self._build()
            if original_build != binding["platformBuild"]:
                binding["originalPlatformBuild"]=original_build
                consequences.append({"group":"platformBuild","original":original_build,"actual":binding["platformBuild"]})
        else:
            binding["replayCapture"]=self._capture_replay(original)
            original_build=binding.get("platformBuild")
            binding["platformBuild"]=self._build()
            if original_build != binding["platformBuild"]:
                binding["originalPlatformBuild"]=original_build
                consequences.append({"group":"platformBuild","original":original_build,"actual":binding["platformBuild"]})
        run = self.store.create_run(copy.deepcopy(original["request"]),binding,owner,
            task_id=original["taskId"],replay_of=original_run_id,mode=mode)
        rid = run["runId"]
        self.store.update_run(rid,replayOf=original_run_id,changedFactors={"requested":changes,"resolvedDependencyChanges":consequences},
            replayScope="isolated-fixed-input-execution" if mode == "isolated" else "new-live-execution",
            comparisonGaps=(["外部服务状态、模型随机性和凭据签发方撤销状态无法固定。"]+
                            (["所选资产同时产生依赖或平台版本变化，不属于严格单因素对照。"] if consequences else [])) if mode == "live" else
                ["模型返回和HTTP响应复用原语义快照；脚本、本体规则及本地新产物实际重执行，最终模型文字未重新计算。"])
        debug_kind=original["request"].get("debugKind")
        if debug_kind:
            original_ref=original["request"]["debugAsset"]
            group="ontologies" if debug_kind == "ontology" else debug_kind+"s"
            target=binding.get("model") if debug_kind == "model" else binding[group].get(original_ref["id"])
            if not target:
                raise MVPError("REPLAY_ASSET_MISSING","原独立调试的固定资产不可取得。")
            return await self._debug_execute(self.store.get_run(rid),debug_kind,target,copy.deepcopy(original["request"]["inputs"]))
        return await self.execute(rid)


def compare_runs(store,left_id,right_id):
    left,right = store.get_run(left_id),store.get_run(right_id)
    factors = []
    def compare(path,a,b):
        if a == b:
            return
        if isinstance(a,dict) and isinstance(b,dict):
            for key in sorted(set(a)|set(b)):
                compare(path+[key],a.get(key),b.get(key))
        else:
            factors.append({"path":".".join(path),"left":a,"right":b})
    compare(["binding"],left.get("binding"),right.get("binding"))
    compare(["request"],left.get("request"),right.get("request"))
    def trace(run_id):
        return [{"seq":e.get("seq"),"stage":e.get("stage"),"eventType":e.get("eventType"),
                 "status":e.get("status"),"callId":e.get("callId"),"data":e.get("data")} for e in store.events(run_id)]
    return store.safe({"leftRunId":left_id,"rightRunId":right_id,"changedFactors":factors,
        "inputDigests":{"left":digest(left.get("request")),"right":digest(right.get("request"))},
        "status":{"left":left.get("status"),"right":right.get("status")},
        "results":{"left":left.get("result"),"right":right.get("result")},
        "errors":{"left":left.get("error"),"right":right.get("error")},
        "trace":{"left":trace(left_id),"right":trace(right_id)},
        "artifacts":{"left":store.artifacts(left_id),"right":store.artifacts(right_id)},
        "comparisonGaps":["模型文字不保证一致；外部服务、依赖环境和签发方凭据状态可能变化。"]+
                         left.get("comparisonGaps",[])+right.get("comparisonGaps",[]),
        "rootCauseConfirmed":False,"scope":"evidence_comparison"})
