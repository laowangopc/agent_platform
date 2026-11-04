# Semantic and decision engine service

Java 21 service on loopback port 8091. It executes Apache Jena 5.2.0 RDF/SPARQL/SHACL Core, OWLAPI 5.1.20 + HermiT 1.4.5.519 OWL 2 DL entailment, and KIE DMN/FEEL 8.44.0.Final. It is independent of the core build. All industry examples are supplied as data, never built into engine code.

```powershell
$env:JAVA_HOME = '<JDK 21 directory>'
$env:Path = "$env:JAVA_HOME/bin;$env:Path"
mvn '-Dmaven.repo.local=D:/CodexRuntime/universal-agent-platform/cache/maven' clean verify
$env:UAP_SERVICE_TOKEN = '<at least 16 random characters, same as core>'
java -jar target/semantic-service-0.1.0.jar
```

Configuration: `UAP_SEMANTIC_PORT` (8091), `UAP_SEMANTIC_DATA` (task runtime data/semantic), `UAP_ENGINE_TIMEOUT_MS` (30000). The service fails closed if the token is absent. `/health` is loopback liveness, not a qualification test; all other endpoints require `X-UAP-Service-Token`.

Snapshots persist asserted text and separately computed finite derived triples, with the SHA-256 of exact Turtle + NUL + shapes text. Snapshot ids are immutable; same digest is idempotent, different content is a conflict. Every new snapshot recomputes from its own source; removed source facts cannot leave old derived triples in it. Existing snapshots retain historical evidence. Invalid or inconsistent snapshots are persisted as INVALID, never queried as materialized truth. A digest mismatch fails closed.

New snapshots use formatVersion 2 and an additional snapshotDigest over the complete canonical JSON payload except that digest itself, including derived triples, status, consistency, validation, engine metadata and input digest. Reads verify both digests and the snapshot identity. The response labels this FULL_SNAPSHOT_VERIFIED; checksums establish content integrity, not publisher authenticity. Older unversioned snapshots are explicitly labelled LEGACY_INPUT_ONLY_VERIFIED and are never silently upgraded. Their asserted queries remain available, and entailment recomputes from the checked source without trusting old consistency metadata; materialized queries require a new snapshot id rebuilt through the engine. No legacy snapshot files are rewritten automatically.

Every query, reasoner and decision execution runs in an independent JVM with 768 MB heap, two concurrent workers and a hard process termination deadline. This is resource/time isolation, **not an OS security sandbox**: untrusted executable Java/DMN extensions, remote ontology imports, executable SHACL and remote SPARQL are disabled. Use container/OS security policy in production.

The engine deadline includes subprocess startup and asynchronous JSON input transfer, so a worker that does not read stdin cannot bypass the budget. Configuration accepts 1..300000 milliseconds. SHACL checks reserved vocabulary against the supported Core allowlist before Jena parses shapes; custom SPARQL targets, validators, functions, rules, JavaScript and unknown SHACL extensions are rejected even when they do not use sh:sparql. These hardening changes currently have compilation/static-review evidence only; integration tests remain deferred.

SPARQL supports local SELECT and ASK only. No SERVICE, FROM, host functions or mutations. Maximum 1000 rows; larger queries fail explicitly. Materialization enumerates named class memberships, sameAs and named object-property assertions only. It neither invents existential witnesses nor claims to enumerate every OWL consequence. `/entails` is the separate true OWL reasoner operation; FALSE requires a proven negation, UNKNOWN means neither assertion nor negation is entailed. TIMEOUT, UNSUPPORTED, INCONSISTENT and NOT_FOUND never become business success. Domain package import must declare classes/properties/individuals correctly for OWL 2 DL.

FEEL rules and XML DMN models execute with real KIE. DMN imports, executable extensions and external functions are rejected. Missing input, null or engine errors produce unknown, never pass. Boolean false produces fail. A non-boolean decision marked pass means its value was computed, **not** business approval; consumers must interpret its typed value and policy. No decision automatically invokes an action or an MCP tool.

The integration suite covers qualified minimum cardinality beyond OWL RL, negative and unknown entailment, inconsistency, SHACL failure, deletion/new snapshot, immutable ids, disk restart, SPARQL and import isolation, real FEEL and DMN, and forced subprocess timeout. Test results in target/surefire-reports are execution evidence, not a claim of unlimited reasoning scale or bank acceptance.

See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) for licensing. HermiT's LGPL obligations are retained; a separate process does not remove them.
