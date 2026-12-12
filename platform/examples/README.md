# Synthetic independent domain packages

All supplied entities, values, decisions and rule acceptance cases are synthetic fixtures. They are not real financial, manufacturing or employment records, and no result constitutes a business approval.

`finance.json` covers Enterprise, Loan, Guarantee and Exposure. `manufacturing.json` covers Order, Material, Inventory, Equipment and AdjustmentWorkOrder. `human-resources.json` covers Position, Person, Skill and Qualification. Each package has 20 named business golden cases spanning normal, violation, boundary and missing-evidence inputs, with expected outcomes for every configured rule. Missing evidence expects `unknown`.

Run `python examples/generate_examples.py` from the source root to regenerate the three UTF-8 packages and SHA-256 manifest. The ontology and shapes come from the semantic engine's single object-model generator (`scripts/model_generate.py` runs `EngineWorker` from the built jar; build it first with `mvn -B -ntp -f semantic/pom.xml package -DskipTests`, or point `UAP_SEMANTIC_JAR` at a jar), and every reference field is declared in `relationships[]`. CI regenerates the packages and fails if the bytes differ. Import a package through `POST /api/packages`, validate, publish and seed it, then create a snapshot. `exampleRun` supplies the agent, prompt, inputs and mode; use the newly returned snapshot ID and the package's exact version in `POST /api/runs`.

Object fields with optional `refType` are business object links. Their JSON values are identifiers of the referenced type; the core projection emits OWL object-property links. Other string fields project as string literals. These mappings are package-owned, not hard-coded by industry in an engine.

All three default packages are read-only. The optional manufacturing write action is supplied separately in `optional/manufacturing-write.patch.json`; administrators must bind a registered capability before merging it into a new package version. Its definition alone is not evidence of execution against a customer system. A separate synthetic SQLite acceptance run has verified Core approval, one actual write, persisted receipts, idempotency and stale-target rejection. A separate real Temporal run has verified human-review recovery after an execution Worker restart. Neither result qualifies a customer adapter, production workflow cluster, model or external MCP service.

`negative-cases.json` is the failure-path acceptance inventory. Executable tests live in the services and integration harness; this inventory alone is not test evidence.
