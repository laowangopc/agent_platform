package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.function.Executable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** BUSINESS_USER-only accounts read 自助查询, an application's 业务页面 and the 项目协作 projects an ADMIN added them to.
 * Every write keeps its existing role and manage checks: metric and card writes, object writes, project and task writes.
 * Remote engines are mocked (TEST_ONLY); the external OPA policy is covered by deploy/opa/policy_test.rego and the HTTP
 * guard by BusinessUserSurfaceTest. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:business-user-readonly;DB_CLOSE_DELAY=-1",
 "uap.dev-token=business-readonly-fixture-not-production","uap.service-token=business-readonly-service-not-production",
 "uap.outbox-enabled=false","uap.async-enabled=false"})
class BusinessUserReadOnlyTest {
 @Autowired PlatformService p;@Autowired AnalyticsService analytics;@Autowired BusinessApplicationService business;
 @Autowired CollaborationService collaboration;@Autowired Json json;
 @MockitoBean RemoteServices remote;
 Identity admin,customer,otherCustomer;String tenant;
 static final String APP="business-readonly-sample",VERSION="1.0.0",AGENT="assistant",ORDERS="readonly-orders";

 @BeforeEach void fixtures(){
  tenant="readonly-"+UUID.randomUUID().toString().substring(0,8);
  admin=new Identity(tenant,"admin",Set.of("ADMIN"));customer=new Identity(tenant,"customer",Set.of("BUSINESS_USER"));
  otherCustomer=new Identity(tenant,"customer-2",Set.of("BUSINESS_USER"));
  String now=PlatformService.now();
  for(var who:List.of(admin,customer,otherCustomer))
   p.db.update("INSERT INTO platform_users VALUES (?,?,?,?,?,?,?,?,?,?,?)",tenant,who.subject(),who.subject(),who.subject(),"",p.json.write(List.copyOf(who.roles())),true,"TEST_ONLY",1,now,now);
  reset(remote);
  when(remote.worker(eq("/contracts/validate-business-input"),anyMap())).thenReturn(Map.of("valid",true));
  when(remote.semantic(eq("/validate"),anyMap())).thenReturn(Map.of("valid",true,"consistent",true,"engine","MOCK_BUSINESS_READONLY"));
  when(remote.semantic(eq("/decide"),anyMap())).thenReturn(Map.of("decisions",List.of(),"engine",Map.of("name","MOCK_BUSINESS_READONLY")));
  when(remote.semantic(eq("/snapshot"),anyMap())).thenAnswer(inv->{Map<String,Object> input=inv.getArgument(1);return Map.of("id",input.get("id"),"status","READY","consistent",true,"validation",Map.of("valid",true));});
  when(remote.worker(eq("/packages/validate-definitions"),anyMap())).thenReturn(Map.of("valid",true,"capabilities",List.of()));
  analyticsFixture();
 }

 /** The same stored package and snapshot shape as AnalyticsServiceTest, under this test's tenant. */
 void analyticsFixture(){
  var pkg=Map.<String,Object>of("id",ORDERS,"version",VERSION,"name","Synthetic orders","objectTypes",List.of(
   Map.of("id","Order","name","订单","fields",List.of(Map.of("name","amount","type","number"),Map.of("name","status","type","string"),Map.of("name","privateNote","type","string","readRoles",List.of("ADMIN"))))));
  String payload=json.write(pkg),packageDigest=json.hash(payload);
  p.db.update("INSERT INTO domain_packages(tenant_id,package_id,version,name,status,payload,digest,created_at) VALUES (?,?,?,'Synthetic orders','PUBLISHED',?,?,?)",tenant,ORDERS,VERSION,payload,packageDigest,PlatformService.now());
  var objects=List.of(Map.of("id","o1","type","Order","values",Map.of("amount",new java.math.BigDecimal("12.5"),"status","open","privateNote","do-not-leak")),
   Map.of("id","o2","type","Order","values",Map.of("amount",new java.math.BigDecimal("7.5"),"status","closed")));
  var snap=new LinkedHashMap<String,Object>();snap.put("id",snapshotId());snap.put("packageId",ORDERS);snap.put("version",VERSION);snap.put("packageDigest",packageDigest);snap.put("purpose","BUSINESS");snap.put("numericEncoding","decimal-v1");snap.put("objects",objects);snap.put("createdAt",PlatformService.now());
  String digest=json.hash(json.write(Map.of("packageDigest",packageDigest,"objects",objects,"turtle","","purpose","BUSINESS","numericEncoding","decimal-v1")));snap.put("digest",digest);
  p.db.update("INSERT INTO data_snapshots VALUES (?,?,?,?,'READY',?,'',?,?)",snapshotId(),tenant,ORDERS,VERSION,json.write(snap),digest,PlatformService.now());
 }
 String snapshotId(){return "snapshot-"+tenant;}
 Map<String,Object> query(){return Map.of("snapshotId",snapshotId(),"objectType","Order","fields",List.of("$id","amount","status"));}
 Map<String,Object> metric(String version){return new LinkedHashMap<>(Map.of("id","order_total","version",version,"name","订单金额","packageId",ORDERS,"packageVersion",VERSION,"objectType","Order","aggregation","sum","field","amount","allowedDimensions",List.of("status"),"source","Synthetic amount field"));}
 static int status(Executable call){return assertThrows(ApiException.class,call).status;}
 static void denied(Executable call){int code=status(call);assertTrue(code==403||code==404,"expected 403 or 404, got "+code);}

 @Test void businessUserRunsSelfServiceQueriesAndSharedCardsButWritesNothing(){
  var published=analytics.createMetric(admin,metric("1.0.0"));analytics.publishMetric(admin,"order_total","1.0.0",Map.of("expectedRevision",published.get("revision")));
  analytics.createMetric(admin,metric("2.0.0"));
  var shared=analytics.createCard(admin,Map.of("name","共享订单查询","visibility","TENANT","query",query(),"parameterDefinitions",List.of()));
  var hidden=analytics.createCard(admin,Map.of("name","私人查询","visibility","PRIVATE","query",query(),"parameterDefinitions",List.of()));

  assertEquals(List.of(snapshotId()),analytics.snapshots(customer).stream().map(s->str(s,"id")).toList());
  var catalog=analytics.catalog(customer,snapshotId());
  assertTrue(list(list(catalog.get("objectTypes")).getFirst().get("fields")).stream().noneMatch(f->str(f,"name").equals("privateNote")));
  var result=analytics.query(customer,query());
  assertEquals(2,((Number)result.get("rowCount")).intValue());assertFalse(json.write(result).contains("do-not-leak"));
  var grouped=analytics.query(customer,Map.of("snapshotId",snapshotId(),"objectType","Order","groupBy",List.of("status"),"metricRefs",List.of(Map.of("id","order_total","version","1.0.0"))));
  assertEquals(2,((Number)grouped.get("rowCount")).intValue());
  // Only published metrics; drafts stay with builders.
  assertEquals(List.of("1.0.0"),analytics.metrics(customer,ORDERS,VERSION).stream().map(m->str(m,"version")).toList());
  assertEquals(403,status(()->analytics.metric(customer,"order_total","2.0.0")));
  // Shared cards are visible and runnable; other people's private cards are not.
  assertEquals(List.of(str(shared,"id")),analytics.cards(customer).stream().map(c->str(c,"id")).toList());
  assertEquals(false,analytics.card(customer,str(shared,"id")).get("canEdit"));
  assertEquals(2,((Number)analytics.executeCard(customer,str(shared,"id"),Map.of()).get("rowCount")).intValue());
  assertEquals(404,status(()->analytics.card(customer,str(hidden,"id"))));
  assertEquals(404,status(()->analytics.executeCard(customer,str(hidden,"id"),Map.of())));

  long cards=p.db.queryForObject("SELECT count(*) FROM analytics_cards WHERE tenant_id=?",Long.class,tenant);
  long metrics=p.db.queryForObject("SELECT count(*) FROM analytics_metrics WHERE tenant_id=?",Long.class,tenant);
  assertEquals(403,status(()->analytics.createCard(customer,Map.of("name","我的查询","visibility","PRIVATE","query",query(),"parameterDefinitions",List.of()))));
  assertEquals(403,status(()->analytics.updateCard(customer,str(shared,"id"),Map.of("expectedRevision",shared.get("revision"),"definition",Map.of("name","改名","visibility","TENANT","query",query(),"parameterDefinitions",List.of())))));
  assertEquals(403,status(()->analytics.createMetric(customer,metric("3.0.0"))));
  assertEquals(403,status(()->analytics.publishMetric(customer,"order_total","2.0.0",Map.of("expectedRevision",1))));
  assertEquals(cards,p.db.queryForObject("SELECT count(*) FROM analytics_cards WHERE tenant_id=?",Long.class,tenant));
  assertEquals(metrics,p.db.queryForObject("SELECT count(*) FROM analytics_metrics WHERE tenant_id=?",Long.class,tenant));
 }

 @Test void businessUserReadsApplicationPagesButCannotChangeObjects(){
  var pkg=new LinkedHashMap<String,Object>();pkg.put("id",APP);pkg.put("version",VERSION);pkg.put("name","Synthetic business application");
  pkg.put("ontology",Map.of("turtle","","shapes",""));pkg.put("rules",List.of());pkg.put("tests",List.of());pkg.put("skills",List.of());
  pkg.put("objectTypes",List.of(Map.of("id","Ticket","name","事项","fields",List.of(Map.of("name","title","type","string")))));
  pkg.put("agents",List.of(Map.of("id",AGENT,"name","Assistant","instructions","Read authorized snapshot evidence","skillIds",List.of())));
  pkg.put("businessApp",Map.of("agentId",AGENT,"mode","deterministic","inputSchema",Map.of("type","object","properties",Map.of())));
  pkg.put("report",Map.of("template","<html><body>{{ summary }}</body></html>"));
  p.importPackage(admin,pkg);p.publish(admin,APP,VERSION);p.createSnapshot(admin,APP,VERSION);

  var runtime=business.runtime(customer,APP);
  assertEquals(List.of("Ticket"),list(runtime.get("objectTypes")).stream().map(t->str(t,"id")).toList());
  assertNotNull(business.objects(customer,APP,VERSION,"Ticket"));
  assertEquals(403,status(()->business.createObject(customer,APP,VERSION,"Ticket",Map.of("id","t1","values",Map.of("title","新事项")))));
  assertEquals(403,status(()->business.updateObject(customer,APP,VERSION,"Ticket","t1",Map.of("values",Map.of("title","改"),"expectedVersion",1),false)));
  assertEquals(403,status(()->business.updateObject(customer,APP,VERSION,"Ticket","t1",Map.of("expectedVersion",1),true)));
 }

 @Test void businessUserSeesOnlyProjectsAnAdminAddedThemTo(){
  collaboration.project(admin,Map.of("id","project-a","name","Project A"));
  collaboration.project(admin,Map.of("id","project-b","name","Project B"));
  var task=collaboration.create(admin,"project-a",Map.of("clientTaskId","t1","type","web","title","任务一","prompt","Build a static task board","dependencies",List.of()));

  assertTrue(collaboration.projects(customer).isEmpty());
  denied(()->collaboration.tasks(customer,"project-a"));
  denied(()->collaboration.get(customer,str(task,"id")));

  collaboration.member(admin,"project-a",Map.of("subject",customer.subject(),"role","VIEWER"));
  assertEquals(List.of("project-a"),collaboration.projects(customer).stream().map(r->str(r,"id")).toList());
  assertEquals(List.of(str(task,"id")),collaboration.tasks(customer,"project-a").stream().map(t->str(t,"id")).toList());
  assertEquals(str(task,"id"),str(collaboration.get(customer,str(task,"id")),"id"));
  assertNotNull(collaboration.events(customer,str(task,"id")));
  assertTrue(collaboration.decisions(customer,"project-a").isEmpty());
  denied(()->collaboration.tasks(customer,"project-b"));
  assertTrue(collaboration.projects(otherCustomer).isEmpty());

  // Viewing never grants writing.
  denied(()->collaboration.project(customer,Map.of("id","project-c","name","Project C")));
  denied(()->collaboration.create(customer,"project-a",Map.of("clientTaskId","t2","type","web","title","任务二","prompt","Another","dependencies",List.of())));
  denied(()->collaboration.action(customer,str(task,"id"),Map.of("action","cancel","expectedRevision",task.get("revision"))));
  denied(()->collaboration.answer(customer,"project-a",Map.of("answers",List.of(Map.of("id","x","answer","y")))));
  denied(()->collaboration.member(customer,"project-a",Map.of("subject",customer.subject(),"role","EDITOR")));
  assertEquals(1L,p.db.queryForObject("SELECT count(*) FROM collaboration_tasks WHERE tenant_id=?",Long.class,tenant));
 }
}
