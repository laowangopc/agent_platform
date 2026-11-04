package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import java.util.*;
import java.util.concurrent.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** Synthetic fixtures: real persistence/CAS/authorization with deterministic remote-engine receipts. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:domain-assembly;DB_CLOSE_DELAY=-1","uap.dev-token=assembly-test-not-production","uap.service-token=assembly-service-not-production","uap.outbox-enabled=false"})
class DomainAssemblyLifecycleTest {
 @Autowired PlatformService p;@Autowired DomainAssetService domains;@Autowired PackageAssemblyService assemblies;
 @Autowired AssetService assets;@Autowired ConnectionHistoryService history;@Autowired RunService runs;
 @Autowired ExecutionAuthorizationService authorization;@Autowired EnvironmentBindingService environments;
 @Autowired AgentAssetService agentAssets;@MockitoBean RemoteServices remote;
 @Autowired BusinessApplicationService business;
 Identity author,reviewer,user;Map<String,Object> profile;
 @BeforeEach void fixtures(){String tenant="assembly-"+UUID.randomUUID();author=new Identity(tenant,"builder",Set.of("ADMIN"));reviewer=new Identity(tenant,"reviewer",Set.of("REVIEWER"));user=new Identity(tenant,"operator",Set.of("OPERATOR"));reset(remote);
  // Control-plane stub only; full form semantics are defined in Worker tests.
  when(remote.worker(eq("/contracts/validate-business-input"),anyMap())).thenReturn(Map.of("valid",true));
  when(remote.worker(eq("/contracts/validate-domain-profile"),anyMap())).thenReturn(Map.of("valid",true,"issues",List.of()));when(remote.semantic(eq("/rules/validate"),anyMap())).thenReturn(Map.of("valid",true,"issues",List.of()));when(remote.semantic(eq("/validate"),anyMap())).thenReturn(Map.of("valid",true,"consistent",true));
  when(remote.semantic(eq("/decide"),anyMap())).thenReturn(Map.of("decisions",List.of(Map.of("id","eligible","status","pass","value",true))));
  when(remote.semantic(eq("/snapshot"),anyMap())).thenReturn(Map.of("consistent",true,"status","READY","validation",Map.of("valid",true)));
  when(remote.worker(eq("/packages/validate-definitions"),anyMap())).thenReturn(Map.of("valid",true,"capabilities",List.of(Map.of("id","decision.results","effect","read","configDigest","a".repeat(64)))));
  when(remote.worker(eq("/execute"),anyMap())).thenAnswer(inv->{Map<String,Object> body=inv.getArgument(1);return Map.of("status","COMPLETED","reportHtml","<html><body>fixture</body></html>","result",Map.of("summary","fixture","decisions",body.get("decisions"),"skills",List.of(Map.of("skillId","read-results","status","COMPLETED","output",Map.of("fixture",true)))),"evidence",Map.of("assemblyManifest",Map.of("forged",true),"skillExecution",List.of(Map.of("skillId","read-results","status","COMPLETED"))));});
  profile=release("profile","industry-profile",profileDefinition());
 }
 Map<String,Object> profileDefinition(){return Map.of("standards",List.of(),"serviceDomains",List.of(Map.of("id","analysis","name","通用分析","ownerTeam","数据团队")),"operations",List.of(Map.of("id","decision-read","serviceDomainId","analysis","capabilityId","decision.results","effect","read","inputSchema",Map.of("type","object"),"outputSchema",Map.of("type","object"),"evidenceRequirements",List.of())));}
 Map<String,Object> release(String kind,String id,Map<String,Object> definition){domains.create(author,kind,Map.of("id",id,"name",id,"version","1.0.0","definition",definition));var v=domains.validate(author,kind,id,"1.0.0",Map.of("expectedRevision",1));v=domains.transition(author,kind,id,"1.0.0","submit-review",Map.of("expectedRevision",v.get("revision")));return domains.transition(reviewer,kind,id,"1.0.0","review",Map.of("expectedRevision",v.get("revision"),"decision","approve"));}
 Map<String,Object> pkg(String id,String kind){var pkg=new LinkedHashMap<String,Object>();pkg.put("id",id);pkg.put("name",id);pkg.put("version","1.0.0");pkg.put("protocolVersion","2.0");pkg.put("packageKind",kind);pkg.put("domainProfileReferences",List.of(Map.of("profileId",profile.get("id"),"version","1.0.0","digest",profile.get("digest"))));pkg.put("ontology",Map.of("turtle","","shapes",""));pkg.put("objectTypes",List.of());pkg.put("rules",List.of(Map.of("id","eligible","expression","true")));pkg.put("tests",List.of(Map.of("id","golden","inputs",Map.of(),"expectedDecisions",Map.of("eligible","pass"))));pkg.put("skills",kind.equals("application")?List.of(Map.of("id","read-results","name","读取结论","toolIds",List.of("decision.results"))):List.of());pkg.put("agents",kind.equals("application")?List.of(Map.of("id","analyst","name","分析员","skillIds",List.of("read-results"))):List.of());if(kind.equals("application"))pkg.put("executionTests",List.of(Map.of("id","actual-snapshot","agentId","analyst","inputs",Map.of(),"expectedDecisions",Map.of("eligible","pass"),"assertions",List.of(Map.of("path","result.skills.0.output.fixture","operator","equals","expected",true),Map.of("path","evidence.skillExecution.0.skillId","operator","equals","expected","read-results")))));pkg.put("report",Map.of("title","报告","template","<html>{{ summary }}</html>"));pkg.put("businessApp",Map.of("enabled",true,"agentId","analyst"));return pkg;}
 Map<String,Object> sealed(){p.importPackage(author,pkg("industry","industry"));var industry=p.publish(author,"industry","1.0.0");var app=p.importPackage(author,pkg("application","application"));var a=assemblies.create(author,Map.of("id","assembly","application",Map.of("packageId","application","version","1.0.0","digest",app.get("digest")),"industryReferences",List.of(Map.of("packageId","industry","version","1.0.0","digest",industry.get("digest"))),"implementation",Map.of()));return assemblies.seal(author,"assembly",Map.of("expectedRevision",a.get("revision")));}
 @Test void lockedJsonLdContextsAreInheritedDeduplicatedAndConflictsFail(){
  when(remote.semantic(eq("/exchange/jsonld/contexts"),anyMap())).thenReturn(Map.of("valid",true));
  var context=Map.of("id","@id","type","@type","name","urn:local:name");var locked=Map.of("id","local-context","version","1.0.0","digest",p.json.hash(p.json.write(context)),"context",context);
  var industry=pkg("industry-context","industry");industry.put("jsonLdContexts",List.of(locked));p.importPackage(author,industry);var released=p.publish(author,"industry-context","1.0.0");
  var app=pkg("context-app","application");app.put("jsonLdContexts",List.of(locked));var imported=p.importPackage(author,app);var def=Map.of("application",Map.of("packageId","context-app","version","1.0.0","digest",imported.get("digest")),"industryReferences",List.of(Map.of("packageId","industry-context","version","1.0.0","digest",released.get("digest"))),"implementation",Map.of());
  var candidate=map(assemblies.assemble(author,def,"context-assembly").get("candidate"));assertEquals(1,list(candidate.get("jsonLdContexts")).size());assertEquals(locked,list(candidate.get("jsonLdContexts")).getFirst());
  var changedContext=Map.of("name","urn:changed:name");app.put("id","conflict-app");app.put("jsonLdContexts",List.of(Map.of("id","local-context","version","1.0.0","digest",p.json.hash(p.json.write(changedContext)),"context",changedContext)));var conflicting=p.importPackage(author,app);var bad=new LinkedHashMap<>(def);bad.put("application",Map.of("packageId","conflict-app","version","1.0.0","digest",conflicting.get("digest")));assertThrows(ApiException.class,()->assemblies.assemble(author,bad,"conflicting-assembly"));
 }
 @Test void packageDirectoryExposesAssemblyKindsWithoutReturningDefinitions(){
  p.importPackage(author,pkg("application","application"));p.importPackage(author,pkg("industry","industry"));
  var legacy=pkg("legacy","industry");legacy.remove("protocolVersion");legacy.remove("packageKind");p.importPackage(author,legacy);
  var directory=p.packages(author);assertEquals(3,directory.size());
  for(var row:directory){assertFalse(row.containsKey("payload"));assertFalse(row.containsKey("ontology"));assertFalse(row.containsKey("skills"));
   if(!str(row,"id").equals("legacy")){assertEquals("2.0",row.get("protocolVersion"));assertEquals(row.get("id"),row.get("packageKind"));}
   else{assertFalse(row.containsKey("protocolVersion"));assertFalse(row.containsKey("packageKind"));}
  }
  assertTrue(p.packages(new Identity("other-tenant","reader",Set.of("ADMIN"))).isEmpty());
 }
 @Test void applicationCannotBypassAssemblyOrSupplyTrustedManifest(){p.importPackage(author,pkg("application","application"));assertThrows(ApiException.class,()->p.publish(author,"application","1.0.0"));var fake=pkg("forged","application");fake.put("assemblyManifest",Map.of());assertThrows(ApiException.class,()->p.importPackage(author,fake));}
 @Test void candidateIsUnavailableToOrdinaryRunsAndCannotSelfCertify(){var a=sealed();assertThrows(ApiException.class,()->p.requirePublished(author,"application","1.0.0"));assertThrows(ApiException.class,()->assemblies.publish(author,"assembly",Map.of("expectedRevision",a.get("revision"),"passed",true)));assertFalse(p.candidateRequest(user,Map.of("_assemblyEvaluation","assembly"),"application","1.0.0"));}
 @Test void realCandidateCasesProduceBoundEvidenceThenPublish(){var a=sealed();a=assemblies.evaluate(author,"assembly",Map.of("expectedRevision",a.get("revision")));assertEquals(true,map(a.get("evaluation")).get("valid"));var results=list(map(a.get("evaluation")).get("caseResults"));assertEquals(1,results.size());var row=p.one("SELECT result_payload FROM agent_runs WHERE id=? AND tenant_id=?",results.getFirst().get("runId"),author.tenantId());var evidence=map(p.json.read(p.text(row,"result_payload")).get("evidence"));assertFalse(map(evidence.get("assemblyManifest")).containsKey("forged"));assertEquals("assembly",map(evidence.get("assemblyManifest")).get("assemblyId"));assertEquals("PUBLISHED",assemblies.publish(author,"assembly",Map.of("expectedRevision",a.get("revision"))).get("status"));}
 @Test void domainGrantIsRecheckedAfterRunCreation(){var a=sealed();a=assemblies.evaluate(author,"assembly",Map.of("expectedRevision",a.get("revision")));assemblies.publish(author,"assembly",Map.of("expectedRevision",a.get("revision")));var pkg=p.rawPackage(author,"application","1.0.0");assertEquals("decision-read",domains.operation(user,pkg,"decision.results","read").get("id"));p.governance.put(author,user.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"roles",List.of("OPERATOR"),"deniedServiceDomainIds",List.of("analysis"))));assertThrows(ApiException.class,()->domains.operation(user,pkg,"decision.results","read"));}
 @Test void reviewDoesNotPromotePendingMappings(){var mapping=release("mapping","mapping-set",Map.of("mappings",List.of(Map.of("id","m","sourceIri","urn:local:Customer","targetIri","urn:standard:Party","relation","related","reviewStatus","pending"))));assertEquals("pending",list(map(mapping.get("definition")).get("mappings")).getFirst().get("reviewStatus"));}
 @Test void connectionRevisionPreservesConfigButNotRevokedAccess(){var body=new LinkedHashMap<String,Object>(Map.of("id","source","name","Source","adapter","http","scope","shared","config",Map.of("url","http://127.0.0.1/old","effect","read")));assets.saveConnection(author,null,body,true);body.put("expectedRevision",1);body.put("config",Map.of("url","http://127.0.0.1/new","effect","read"));assets.saveConnection(author,"source",body,false);assertEquals("http://127.0.0.1/old",map(p.json.read(p.text(history.resolve(user,"source",1),"payload")).get("config")).get("url"));assertEquals(2,history.list(author,"source").size());history.revoke(author,"source",1);assertThrows(ApiException.class,()->history.resolve(user,"source",1));history.revoke(author,"source",2);assertThrows(ApiException.class,()->history.resolve(user,"source",2));}
 @Test void dependencyDigestCoversBusinessRulesAndTemplateForV2(){var pkg=pkg("sample","application");var sk=list(pkg.get("skills")).getFirst();String before=agentAssets.dependencyDigest(pkg,"skill",sk);pkg.put("rules",List.of(Map.of("id","eligible","expression","false")));assertNotEquals(before,agentAssets.dependencyDigest(pkg,"skill",sk));}
 @Test void partialApplicationReferencesAreResolvedOnlyDuringAssembly(){var app=pkg("partial","application");app.put("skills",List.of());app.put("agents",List.of(Map.of("id","analyst","name","Analyst","skillIds",List.of("provided-by-industry"))));assertEquals("DRAFT",p.importPackage(author,app).get("status"));assertThrows(ApiException.class,()->p.validatePackage(author,"partial","1.0.0"));}
 @Test void installationMergesDeclaredIndustrySlotsAndRejectsConflict(){var slot=Map.<String,Object>of("id","source","capabilityIds",List.of("decision.results"),"effect","read","required",true);var industry=Map.<String,Object>of("installation",Map.of("connectionSlots",List.of(slot),"parametersSchema",Map.of("properties",Map.of("threshold",Map.of("type","number")))));var app=Map.<String,Object>of("installation",Map.of("connectionSlots",List.of(slot)));assertEquals(1,list(assemblies.installation(List.of(industry,app)).get("connectionSlots")).size());var changed=new LinkedHashMap<>(slot);changed.put("effect","write");assertThrows(ApiException.class,()->assemblies.installation(List.of(industry,Map.of("installation",Map.of("connectionSlots",List.of(changed))))));}
 @Test void candidateCannotQualifyWithoutIndependentExecutionCases(){var a=sealed();var row=p.packageRow(author,"application","1.0.0");var pkg=p.rawPackage(author,"application","1.0.0");pkg.remove("executionTests");String payload=p.json.write(pkg),digest=p.json.hash(payload);p.db.update("UPDATE domain_packages SET payload=?,digest=? WHERE tenant_id=? AND package_id='application'",payload,digest,author.tenantId());p.db.update("UPDATE package_assemblies SET candidate_digest=? WHERE tenant_id=? AND id='assembly'",digest,author.tenantId());a=assemblies.evaluate(author,"assembly",Map.of("expectedRevision",a.get("revision")));assertEquals(false,map(a.get("evaluation")).get("valid"));assertThrows(ApiException.class,()->assemblies.publish(author,"assembly",Map.of("expectedRevision",assemblies.get(author,"assembly").get("revision"))));}
 @Test void sealedSourceRetainsOriginalBytesForRebuild(){var a=sealed();var original=assemblies.sourceApplication(author,"assembly");assertEquals(p.json.hash(p.json.write(original.get("package"))),original.get("digest"));assertNotEquals(a.get("digest"),original.get("digest"));assertFalse(map(original.get("package")).containsKey("assemblyManifest"));var resolved=assemblies.source(author,Map.of("packageId","application","version","1.0.0","digest",original.get("digest")),false);assertEquals(original.get("package"),resolved);}
 @Test void candidateTasksAndSnapshotsCannotBecomeBusinessDefaults(){var a=sealed();a=assemblies.evaluate(author,"assembly",Map.of("expectedRevision",a.get("revision")));var evaluation=map(a.get("evaluation"));String snapshot=str(evaluation,"snapshotId"),run=str(list(evaluation.get("caseResults")).getFirst(),"runId");assertEquals("CANDIDATE_EVALUATION",p.snapshot(author,snapshot).get("purpose"));assertThrows(ApiException.class,()->business.getTask(author,run));assemblies.publish(author,"assembly",Map.of("expectedRevision",a.get("revision")));assertTrue(business.latestSnapshot(author,"application","1.0.0").isEmpty());assertThrows(ApiException.class,()->runs.create(author,Map.of("packageId","application","version","1.0.0","snapshotId",snapshot,"agentId","analyst","mode","deterministic")));assertThrows(ApiException.class,()->business.app(user,"industry"));assertThrows(ApiException.class,()->business.runtime(user,"industry"));assertTrue(business.apps(user).stream().noneMatch(app->str(app,"id").equals("industry")));assertDoesNotThrow(()->p.requirePublished(author,"industry","1.0.0"));assertEquals("PUBLISHED",p.packageData(author,"industry","1.0.0").get("status"));}

 @Test void schemaCompilationFailureBlocksReviewAndApprovalRecompiles(){
  domains.create(author,"profile",Map.of("id","schema-failure","name","Invalid schema","version","1.0.0","definition",profileDefinition()));
  when(remote.worker(eq("/contracts/validate-domain-profile"),anyMap())).thenReturn(Map.of("valid",false,"issues",List.of(Map.of("code","INVALID_JSON_SCHEMA"))));
  var invalid=domains.validate(author,"profile","schema-failure","1.0.0",Map.of("expectedRevision",1));
  assertEquals(false,map(invalid.get("validation")).get("valid"));
  assertThrows(ApiException.class,()->domains.transition(author,"profile","schema-failure","1.0.0","submit-review",Map.of("expectedRevision",invalid.get("revision"))));
  when(remote.worker(eq("/contracts/validate-domain-profile"),anyMap())).thenReturn(Map.of("valid",true));
  var valid=domains.validate(author,"profile","schema-failure","1.0.0",Map.of("expectedRevision",invalid.get("revision")));
  var pending=domains.transition(author,"profile","schema-failure","1.0.0","submit-review",Map.of("expectedRevision",valid.get("revision")));
  when(remote.worker(eq("/contracts/validate-domain-profile"),anyMap())).thenReturn(Map.of("valid",false));
  assertThrows(ApiException.class,()->domains.transition(reviewer,"profile","schema-failure","1.0.0","review",Map.of("expectedRevision",pending.get("revision"),"decision","approve")));
  assertEquals("REVIEW",domains.getVersion(author,"profile","schema-failure","1.0.0").get("status"));
 }
 @Test void feelCompilationFailureCannotBeReleased(){
  var definition=new LinkedHashMap<>(profileDefinition());var operation=new LinkedHashMap<>(list(definition.get("operations")).getFirst());
  operation.put("preconditions",List.of("arguments.amount >"));definition.put("operations",List.of(operation));
  domains.create(author,"profile",Map.of("id","feel-failure","name","Invalid precondition","version","1.0.0","definition",definition));
  when(remote.semantic(eq("/rules/validate"),anyMap())).thenReturn(Map.of("valid",false,"issues",List.of(Map.of("code","FEEL_COMPILE_FAILED"))));
  var invalid=domains.validate(author,"profile","feel-failure","1.0.0",Map.of("expectedRevision",1));
  assertEquals(false,map(invalid.get("validation")).get("valid"));
  assertThrows(ApiException.class,()->domains.transition(author,"profile","feel-failure","1.0.0","submit-review",Map.of("expectedRevision",invalid.get("revision"))));
  verify(remote).semantic(eq("/rules/validate"),argThat(body->PlatformService.array(body.get("inputNames")).contains("arguments")));
 }
 @Test void executionQualificationRequiresConcreteOutputAndEvidence(){
  var output=Map.<String,Object>of("result",Map.of("skills",List.of(Map.of("output",Map.of("amount","12.5")))),"evidence",Map.of("skillExecution",List.of(Map.of("skillId","read-results"))));
  var outputAssertion=Map.<String,Object>of("path","result.skills.0.output.amount","operator","equals","expected","99");
  var evidenceAssertion=Map.<String,Object>of("path","evidence.skillExecution.0.skillId","operator","equals","expected","read-results");
  assertThrows(ApiException.class,()->assemblies.assertions(output,Map.of("assertions",List.of(outputAssertion))));
  assertThrows(ApiException.class,()->assemblies.assertions(output,Map.of("assertions",List.of(evidenceAssertion))));
  var checks=assemblies.assertions(output,Map.of("assertions",List.of(outputAssertion,evidenceAssertion)));
  assertEquals(false,checks.getFirst().get("passed"));assertEquals("12.5",checks.getFirst().get("actual"));assertEquals(true,checks.getLast().get("passed"));
 }
 @Test void concurrentInitialPreserveRetainsOneImmutableRevision() throws Exception {
  assets.saveConnection(author,null,Map.of("id","migrated","name","Migrated","adapter","http","scope","shared","config",Map.of("url","http://127.0.0.1/immutable","effect","read")),true);
  p.db.update("DELETE FROM connection_revisions WHERE tenant_id=? AND connection_id='migrated'",author.tenantId());
  var current=p.one("SELECT * FROM data_connections WHERE tenant_id=? AND id='migrated'",author.tenantId());var start=new CountDownLatch(1);
  try(var pool=Executors.newVirtualThreadPerTaskExecutor()){
   var jobs=new ArrayList<Future<?>>();for(int i=0;i<4;i++)jobs.add(pool.submit(()->{start.await();history.preserve(current);return null;}));start.countDown();for(var job:jobs)job.get(10,TimeUnit.SECONDS);
  }
  assertEquals(1,history.list(author,"migrated").size());assertEquals("http://127.0.0.1/immutable",map(json(history.resolve(user,"migrated",1)).get("config")).get("url"));
 }
 Map<String,Object> json(Map<String,Object> row){return p.json.read(p.text(row,"payload"));}
 @Test void domainPreconditionsRequireConcreteTrueResultOnEveryCall(){
  var definition=new LinkedHashMap<>(profileDefinition());var operation=new LinkedHashMap<>(list(definition.get("operations")).getFirst());operation.put("preconditions",List.of("arguments.amount > 0"));definition.put("operations",List.of(operation));profile=release("profile","conditional-profile",definition);
  var a=sealed();assemblies.evaluate(author,"assembly",Map.of("expectedRevision",a.get("revision")));var pkg=p.rawPackage(author,"application","1.0.0");var call=Map.<String,Object>of("arguments",Map.of("amount",12));
  for(String status:List.of("fail","unknown")){when(remote.semantic(eq("/decide"),anyMap())).thenReturn(Map.of("decisions",List.of(Map.of("id","operation-precondition-0","status",status,"value",false))));var denied=assertThrows(ApiException.class,()->authorization.verifyCapability(author,Map.of(),pkg,"decision.results","read","",new LinkedHashMap<>(),call,Map.of("id","precondition-fixture")));assertEquals("OPERATION_PRECONDITION_FAILED",denied.code);}
  when(remote.semantic(eq("/decide"),anyMap())).thenReturn(Map.of("decisions",List.of(Map.of("id","operation-precondition-0","status","pass","value",true))));
  var decision=new LinkedHashMap<String,Object>();authorization.verifyCapability(author,Map.of(),pkg,"decision.results","read","",decision,call,Map.of("id","precondition-fixture"));assertEquals(1,list(decision.get("operationPreconditions")).size());
  assertEquals("OPERATION_INPUT_REQUIRED",assertThrows(ApiException.class,()->authorization.verifyCapability(author,Map.of(),pkg,"decision.results","read","",new LinkedHashMap<>(),Map.of(),Map.of("id","precondition-fixture"))).code);
 }
}
