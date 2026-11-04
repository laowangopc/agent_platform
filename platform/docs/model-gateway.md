# Structured model gateway

Worker and Temporal worker call an administrator-configured OpenAI-style Chat Completions endpoint. The server appends `/chat/completions` to `UAP_MODEL_BASE_URL`; set a base URL rather than the complete completion URL. Model mode requires a real endpoint, model name and server-injected credential. Model selection does not grant access to additional tools or permit business writes.

## Configuration

| Variable | Default | Meaning |
| --- | --- | --- |
| `UAP_MODEL_BASE_URL` | absent | Administrator-approved HTTP(S) gateway base URL. |
| `UAP_MODEL_NAME` | absent | Model ID sent to the gateway. |
| `UAP_MODEL_API_KEY` | absent | Server-side secret, used as a Bearer credential; never include its value in source, browser config, route manifests or evidence. |
| `UAP_MODEL_PROVIDER` | absent | Declared provider for route evidence. |
| `UAP_MODEL_VERSION` | absent | Deployment's declared version; not proof that a provider pins an alias. |
| `UAP_MODEL_ROUTE_ID` | deployment-defined | Identifier for this configured route, distinct from an Agent run or business approval. |
| `UAP_MODEL_MAX_OUTPUT_TOKENS` | `2048` | Requested output ceiling, capped at `8192`; Agent/Harness limits can reject the request earlier. |
| `UAP_MODEL_RESPONSE_FORMAT` | `json_schema` | `json_schema` preserves the native OpenAI strict-schema request. `json_object` requests a JSON object and carries the target schema in the prompt. |
| `UAP_MODEL_THINKING` | `default` | `default` sends no thinking parameter; `disabled` or `enabled` sends `thinking.type` explicitly for a supporting provider. |

Both response formats require successful JSON parsing and local JSON Schema validation before the result can be used. JSON mode alone cannot establish valid business facts, correct calculations, authorized tools or complete citations. Existing citation, numeric, authorization and execution-budget checks continue to apply. The adapter does not automatically downgrade `json_schema` to `json_object`, switch providers, or replace model execution with deterministic or fabricated output after an error. Choose the mode explicitly for each deployment.

The output ceiling is not a promise of a complete answer. With provider thinking enabled, generated reasoning also consumes completion output; reserve enough budget and check actual usage. Truncation, empty content, malformed JSON and schema violations remain failures. Increasing a ceiling does not expand an Agent's total token or time allowance.

## DeepSeek gateway pilot

This example uses only non-secret values. The official model mapping was checked on **2026-10-24**; model aliases may change later. Configure a separate pilot deployment and inject its actual API key through the server's protected secret store or protected environment mechanism. Do not copy a real key into this document or the repository.

```dotenv
UAP_MODEL_BASE_URL=https://api.deepseek.com
UAP_MODEL_NAME=deepseek-flash
UAP_MODEL_PROVIDER=deepseek
UAP_MODEL_VERSION=DeepSeek-V4.1-Flash-1017
UAP_MODEL_ROUTE_ID=deepseek-flash-gateway-pilot
UAP_MODEL_MAX_OUTPUT_TOKENS=2048
UAP_MODEL_RESPONSE_FORMAT=json_object
UAP_MODEL_THINKING=disabled
# UAP_MODEL_API_KEY is injected separately on the server; no value belongs here.
```

DeepSeek's current official Chat Completions reference documents `response_format.type` as `text` or `json_object`. The pilot therefore selects `json_object`; the target schema is included in the prompt, then validated locally. Do not substitute native tool-call strict mode for structured response support: they are different API features. This adapter uses JSON decisions to select registered read capabilities; enabling the example does not qualify native provider tool calling or its thinking-mode history requirements.

The explicit thinking switch avoids depending on DeepSeek's default thinking setting for this bounded JSON pilot. `default` would leave the switch out and use the provider's default. A successful request cannot establish answer quality, stable model identity or a production-ready deployment.

Official sources checked on 2026-10-24:

- [First API call](https://api-docs.deepseek.com/): `https://api.deepseek.com`, `POST /chat/completions`, Bearer authentication and the current public model IDs. This configuration uses that documented base URL; no `/v1` alias is assumed.
- [Models and pricing](https://api-docs.deepseek.com/quick_start/pricing/): `deepseek-flash` mapped to `DeepSeek-V4.1-Flash-1017` and `deepseek-v4-pro` mapped to `DeepSeek-V4-Pro-0813` at review time. The callable ID and the declared version have different purposes.
- [Chat Completions reference](https://api-docs.deepseek.com/api/create-chat-completion/), [JSON Output](https://api-docs.deepseek.com/guides/json_mode/) and [Thinking Mode](https://api-docs.deepseek.com/guides/thinking_mode/): supported response types, explicit JSON instructions, empty/truncated output caveats and the thinking switch.

Only public documentation was fetched for this mapping. No key, paid model call or real gateway behavior was used to validate the example.

## Secrets, egress and embeddings

`deploy/.env.example` supplies non-secret defaults; an actual model key comes from protected server-side injection. Keep actual environment files outside source and delivery archives, restrict their access, and avoid printing resolved Compose configuration or HTTP headers. Neither Studio nor an Agent request can choose a credential.

Base Compose attaches both workers only to the internal backend network. For an external gateway, administrators must explicitly provision an approved routed network, set `UAP_EGRESS_NETWORK` and include `deploy/compose.egress.yaml` alongside the relevant base/environment overlays. That overlay only attaches the network; approved destinations, DNS, routing, TLS trust and firewall/proxy restrictions must exist separately. Supplying a base URL does not open egress or bypass network controls.

Embeddings have independent `UAP_EMBEDDING_BASE_URL`, `UAP_EMBEDDING_API_KEY`, `UAP_EMBEDDING_MODEL` and dimensions. They remain unconfigured in the pilot. Chat API compatibility does not establish an embeddings endpoint; the official pages reviewed did not supply evidence for a DeepSeek embedding model. Knowledge ingestion/search still requires its actual embedding route, pgvector and object storage; there is no synthetic embedding fallback.

## Route evidence and formal release boundary

Route evidence preserves configured `model`, `modelVersion`, `provider` and `routeId`, and separately records `providerResponseModel`, `providerSystemFingerprint`, `finishReason`, `responseFormat`, `thinkingMode` and effective `maxOutputTokens`. `configurationDigest` covers the relevant non-secret route and request settings. A missing response model/fingerprint is not proof of identity.

When a provider returns a valid `usage.total_tokens`, Harness budget accounting uses that provider-reported token total. If usage metadata is absent, the Worker uses a conservative request-character estimate and labels it as an estimate. Before each call, it estimates the fully serialized request (including the JSON-mode Schema) and allocates the remaining budget to a per-call output ceiling. The provider response then settles that reservation against reported usage. This is operational budget accounting, not a billing guarantee.

`modelVersionSource=configuration-declaration` and `modelVersionPinnedByProvider=false` explicitly describe the declared version. The observed response model may itself be an alias; a fingerprint is an observed backend identifier, not a license, signature or guarantee that weights remain immutable. Preserve the dated provider mapping and actual run evidence rather than treating the configuration string as verified provider pinning.

This configuration does not weaken `UAP_RELEASE_MODE=strict` or the release gate. Formal qualification still requires one real offline route and one real gateway route with their artifact/terms manifests, frozen source verification, complete business-case outcomes, independent ground-truth answer review, capacity, recovery, installation/backup/restore and exact distribution-rights evidence. Missing or untested items remain `NOT_RUN` or `BLOCKED`; no pilot flag, declared version, static adapter test or successful HTTP call changes them to passed. See [deployment release requirements](../deploy/README.md).
