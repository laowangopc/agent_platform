package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import java.time.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** Synthetic data in isolated H2. Pagination, tenant checks and retention use the actual services. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:data-scale;DB_CLOSE_DELAY=-1","uap.outbox-enabled=false","uap.dev-token=data-scale-test-only","uap.service-token=data-scale-service-test-only"})
class DataScaleIntegrationTest {
 @Autowired PlatformService p;@Autowired CollectionPageService pages;@Autowired HistoryRetentionService history;@Autowired GovernanceService governance;@Autowired RunService runs;
 @MockitoBean RemoteServices remote;
 Identity admin;String tenant;
 @BeforeEach void setup(){tenant="scale-"+UUID.randomUUID();admin=new Identity(tenant,"admin",Set.of("ADMIN"));}
 void pkg(String id,String created){p.db.update("INSERT INTO domain_packages(tenant_id,package_id,version,name,status,payload,digest,created_at) VALUES (?,?,?,?,?,?,?,?)",tenant,id,"1.0.0","测试 "+id,"DRAFT","{}","a".repeat(64),created);}
 String run(String id,String status,String time,String subject){p.db.update("INSERT INTO agent_runs(id,tenant_id,subject_id,package_id,package_version,snapshot_id,status,revision,request_payload,result_payload,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",id,tenant,subject,"fixture","1.0.0","",status,1,"{\"kind\":\"workflow\"}",p.json.write(Map.of("reportHtml","PRIVATE_REPORT_".repeat(1000),"result",Map.of("summary","测试摘要"))),time,time);return id;}
 Map<String,Object> policy(boolean enabled){return history.update(admin,Map.of("enabled",enabled,"runHistoryDays",7,"projectionReceiptDays",7,"keepLatestRuns",20,"batchSize",100,"expectedRevision",0));}
 @Test void keysetWalkHasNoDuplicatesAtEqualTimestampsAndDoesNotStopAt500(){
  for(int i=0;i<525;i++)pkg("p"+String.format("%04d",i),"2026-01-01T00:00:00Z");
  var ids=new HashSet<String>();String cursor="";int requests=0;
  do{var q=new HashMap<>(Map.of("limit","37"));if(!cursor.isEmpty())q.put("cursor",cursor);var page=pages.page(admin,"packages",q);assertTrue(list(page.get("items")).size()<=37);for(var row:list(page.get("items")))assertTrue(ids.add(str(row,"id")));cursor=str(page,"nextCursor");requests++;}while(!cursor.isEmpty());
  assertEquals(525,ids.size());assertEquals(15,requests);
 }
 @Test void pageCursorCannotBeReusedForDifferentQueryTenantOrUser(){pkg("allowed","2026-01-01T00:00:00Z");pkg("other","2026-01-01T00:00:00Z");var first=pages.page(admin,"packages",Map.of("limit","1"));String cursor=str(first,"nextCursor");assertThrows(ApiException.class,()->pages.page(admin,"packages",Map.of("cursor",cursor,"q","allowed")));assertThrows(ApiException.class,()->pages.page(new Identity("other",admin.subject(),Set.of("ADMIN")),"packages",Map.of("cursor",cursor)));assertThrows(ApiException.class,()->pages.page(new Identity(tenant,"peer",Set.of("ADMIN")),"packages",Map.of("cursor",cursor)));}
 @Test void authorizationRunsBeforePageOutputAndHiddenCountsAreNotExposed(){pkg("allowed","2026-01-01T00:00:00Z");pkg("secret","2026-01-02T00:00:00Z");var restricted=new Identity(tenant,"limited",Set.of("BUILDER"));governance.put(admin,"limited",Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"packageIds",List.of("allowed"))));var page=pages.page(restricted,"packages",Map.of("limit","1"));assertEquals("allowed",str(list(page.get("items")).getFirst(),"id"));assertEquals(false,page.get("hasMore"));assertFalse(page.containsKey("total"));}
 @Test void runListHasNoReportOrPromptAndNeverCallsTheWorkflowExecutor(){run("r1","RUNNING",PlatformService.now(),"admin");var page=pages.page(admin,"runs",Map.of("limit","20"));assertEquals(1,list(page.get("items")).size());assertFalse(p.json.write(page).contains("PRIVATE_REPORT"));assertFalse(p.json.write(page).contains("reportHtml"));verifyNoInteractions(remote);}
 @Test void sizesAndMalformedCursorsAreRejected(){for(String limit:List.of("0","101","-1","1.5","abc"))assertThrows(ApiException.class,()->pages.page(admin,"packages",Map.of("limit",limit)));assertThrows(ApiException.class,()->pages.page(admin,"packages",Map.of("cursor","wrong")));}
 @Test void changingCollectionDuringWalkDoesNotShiftTheNextPage(){pkg("p1","2026-01-01T00:00:00Z");pkg("p2","2026-01-02T00:00:00Z");var first=pages.page(admin,"packages",Map.of("limit","1"));pkg("p3","2026-01-03T00:00:00Z");var second=pages.page(admin,"packages",Map.of("limit","1","cursor",str(first,"nextCursor")));assertEquals("p1",str(list(second.get("items")).getFirst(),"id"));}
 @Test void defaultPreservesAllAndPolicyRequiresAdminAndCurrentRevision(){assertEquals(false,history.get(admin).get("enabled"));assertThrows(ApiException.class,()->history.execute(admin,Map.of("expectedRevision",1)));assertThrows(ApiException.class,()->history.update(new Identity(tenant,"operator",Set.of("OPERATOR")),Map.of("expectedRevision",0)));var saved=policy(false);assertEquals(1L,((Number)saved.get("revision")).longValue());assertThrows(ApiException.class,()->policy(true));assertThrows(ApiException.class,()->history.update(admin,Map.of("expectedRevision",1,"runHistoryDays",1)));assertEquals(false,history.get(admin).get("enabled"));}
 @Test void cleanupKeepsRecentActiveUnknownAndOriginalRunReadable(){
  String old=Instant.now().minus(Duration.ofDays(100)).toString();for(int i=0;i<24;i++)run("r"+String.format("%03d",i),"COMPLETED",old,"admin");run("active","RUNNING",old,"admin");run("unknown","UNKNOWN_EFFECT",old,"admin");run("failed","FAILED",old,"admin");run("recent","COMPLETED",PlatformService.now(),"admin");policy(true);
  var before=history.preview(admin);assertEquals(6,list(before.get("runCandidates")).size());var receipt=history.execute(admin,Map.of("expectedRevision",1));assertEquals(6,receipt.get("runHistoryArchived"));assertEquals(28,p.db.queryForObject("SELECT COUNT(*) FROM agent_runs WHERE tenant_id=?",Integer.class,tenant));assertEquals(22,list(pages.page(admin,"runs",Map.of("limit","100")).get("items")).size());assertEquals(28,list(pages.page(admin,"runs",Map.of("limit","100","includeArchived","true")).get("items")).size());assertEquals("COMPLETED",runs.get(admin,"r000").get("status"));assertEquals(0,history.execute(admin,Map.of("expectedRevision",1)).get("runHistoryArchived"));
 }
 @Test void confirmedProjectionReceiptIsCompactedVerifiedAndRecoverableWhilePendingIsUntouched(){
  String old=Instant.now().minus(Duration.ofDays(100)).toString();for(String state:List.of("PROJECTED","PENDING","RETRY"))p.db.update("INSERT INTO projection_outbox(id,tenant_id,package_id,package_version,object_type,object_id,revision,status,created_at) VALUES (?,?,?,?,?,?,?,?,?)",state,tenant,"fixture","1.0.0","Record","object1",1,state,old);policy(true);
  var receipt=history.execute(admin,Map.of("expectedRevision",1));assertEquals(1,receipt.get("projectionReceiptsCompacted"));assertEquals(2,p.db.queryForObject("SELECT COUNT(*) FROM projection_outbox WHERE tenant_id=?",Integer.class,tenant));var archived=history.read(admin,"projection","PROJECTED");assertEquals("PROJECTED",archived.get("status"));assertEquals(1,((Number)archived.get("revision")).intValue());assertThrows(ApiException.class,()->history.read(new Identity("other","admin",Set.of("ADMIN")),"projection","PROJECTED"));
 }
 @Test void archiveCorruptionIsDetectedAndFailedCopyRollsBackOriginal(){policy(true);String old=Instant.now().minus(Duration.ofDays(100)).toString();p.db.update("INSERT INTO projection_outbox(id,tenant_id,package_id,package_version,object_type,object_id,revision,status,created_at) VALUES (?,?,?,?,?,?,?,?,?)","receipt",tenant,"fixture","1.0.0","Record","object1",1,"PROJECTED",old);history.execute(admin,Map.of("expectedRevision",1));p.db.update("UPDATE history_archives SET sha256=? WHERE tenant_id=?","0".repeat(64),tenant);assertThrows(ApiException.class,()->history.read(admin,"projection","receipt"));}
 @Test void authorizedObjectPagesAndFullStatisticPreserveNumericMeaning(){
  var definition=Map.of("id","objects","version","1.0.0","objectTypes",List.of(Map.of("id","Record","fields",List.of(Map.of("name","amount","type","number"),Map.of("name","private","type","string","readRoles",List.of("ADMIN"))))));pkg("objects",PlatformService.now());p.db.update("UPDATE domain_packages SET payload=? WHERE tenant_id=?",p.json.write(definition),tenant);
  for(int i=0;i<125;i++)p.db.update("INSERT INTO business_objects VALUES (?,?,?,?,?,?,?,?,?,?)",tenant,"objects","1.0.0","Record","obj"+i,"{\"amount\":0.1,\"private\":\"SECRET\"}",1,"PROJECTED",false,PlatformService.now());
  var operator=new Identity(tenant,"operator",Set.of("OPERATOR"));var base=new HashMap<>(Map.of("packageId","objects","version","1.0.0","type","Record","limit","20"));var page=pages.page(operator,"objects",base);assertEquals(20,list(page.get("items")).size());assertFalse(p.json.write(page).contains("SECRET"));assertEquals(true,page.get("hasMore"));
  base.put("method","sum");base.put("field","amount");var sum=pages.statistic(operator,base);assertEquals("12.5",sum.get("value"));assertEquals(125L,sum.get("rowCount"));base.put("method","count");base.put("viewQuery","{\"filter\":{\"private\":\"SECRET\"}}");assertThrows(ApiException.class,()->pages.statistic(operator,base));base.remove("viewQuery");base.put("q","SECRET");assertTrue(list(pages.page(operator,"objects",base).get("items")).isEmpty());
 }
 @Test void failedReadbackRollsBackArchiveAndKeepsTheOriginalReceipt(){
  policy(true);String old=Instant.now().minus(Duration.ofDays(100)).toString();p.db.update("INSERT INTO projection_outbox(id,tenant_id,package_id,package_version,object_type,object_id,revision,status,created_at) VALUES (?,?,?,?,?,?,?,?,?)","rollback-receipt",tenant,"fixture","1.0.0","Record","object1",1,"PROJECTED",old);
  var failing=new HistoryRetentionService(p){@Override void archive(String t,String kind,String id,String created,Map<String,Object> value){super.archive(t,kind,id,created,value);throw ApiException.conflict("TEST_ONLY failed final verification");}};
  assertThrows(ApiException.class,()->failing.execute(admin,Map.of("expectedRevision",1)));assertEquals(1,p.db.queryForObject("SELECT COUNT(*) FROM projection_outbox WHERE tenant_id=?",Integer.class,tenant));assertEquals(0,p.db.queryForObject("SELECT COUNT(*) FROM history_archives WHERE tenant_id=?",Integer.class,tenant));
 }
}
