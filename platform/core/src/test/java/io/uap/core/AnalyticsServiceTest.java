package io.uap.core;
import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import java.math.BigDecimal;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** Persistence, current-grant projection and version contracts. Remote engines are never called. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:analytics-tests;DB_CLOSE_DELAY=-1","uap.outbox-enabled=false","uap.async-enabled=false"})
class AnalyticsServiceTest {
 @Autowired AnalyticsService a;@Autowired PlatformService p;@Autowired Json json;@Autowired AuditAccessService audit;
 @MockitoBean RemoteServices remote;
 final Identity admin=new Identity("analytics-tenant","builder",Set.of("ADMIN"));
 final Identity operator=new Identity("analytics-tenant","operator",Set.of("OPERATOR"));
 final Identity peer=new Identity("analytics-tenant","peer",Set.of("BUILDER"));
 final Identity other=new Identity("different-tenant","builder",Set.of("ADMIN"));
 String packageDigest;
 @BeforeEach void setup(){
  for(String table:List.of("analytics_cards","analytics_metrics","data_snapshots","domain_packages","access_policies","audit_events","platform_user_identities","platform_users"))p.db.update("DELETE FROM "+table);
  var pkg=Map.<String,Object>of("id","orders","version","1.0.0","name","Synthetic orders","objectTypes",List.of(
   Map.of("id","Order","name","订单","fields",List.of(Map.of("name","amount","type","number"),Map.of("name","status","type","string"),Map.of("name","customer","type","string","refType","Customer"),Map.of("name","privateNote","type","string","readRoles",List.of("ADMIN")))),
   Map.of("id","Customer","fields",List.of(Map.of("name","name","type","string")))));
  String payload=json.write(pkg);packageDigest=json.hash(payload);p.db.update("INSERT INTO domain_packages(tenant_id,package_id,version,name,status,payload,digest,created_at) VALUES (?,?,?,'Synthetic orders','PUBLISHED',?,?,?)",admin.tenantId(),"orders","1.0.0",payload,packageDigest,PlatformService.now());
  var objects=List.of(
   Map.of("id","o1","type","Order","values",Map.of("amount",new BigDecimal("9007199254740993.1001"),"status","open","customer","c1","privateNote","do-not-leak")),
   Map.of("id","o2","type","Order","values",Map.of("amount",new BigDecimal("0.0002"),"status","closed","customer","c2")),
   Map.of("id","c1","type","Customer","values",Map.of("name","Visible Customer")),
   Map.of("id","c2","type","Customer","values",Map.of("name","Hidden Customer")));
  var snap=new LinkedHashMap<String,Object>();snap.put("id","snapshot-a");snap.put("packageId","orders");snap.put("version","1.0.0");snap.put("packageDigest",packageDigest);snap.put("purpose","BUSINESS");snap.put("numericEncoding","decimal-v1");snap.put("objects",objects);snap.put("createdAt",PlatformService.now());
  String digest=json.hash(json.write(Map.of("packageDigest",packageDigest,"objects",objects,"turtle","","purpose","BUSINESS","numericEncoding","decimal-v1")));snap.put("digest",digest);
  p.db.update("INSERT INTO data_snapshots VALUES (?,?,?,?,'READY',?,'',?,?)","snapshot-a",admin.tenantId(),"orders","1.0.0",json.write(snap),digest,PlatformService.now());
 }
 Map<String,Object> metric(String version){return new LinkedHashMap<>(Map.of("id","order_total","version",version,"name","订单金额","packageId","orders","packageVersion","1.0.0","objectType","Order","aggregation","sum","field","amount","allowedDimensions",List.of("status"),"source","Synthetic amount field, exact decimal sum"));}
 Map<String,Object> publishedMetric(String version){var created=a.createMetric(admin,metric(version));return a.publishMetric(admin,"order_total",version,Map.of("expectedRevision",created.get("revision")));}
 Map<String,Object> query(){return Map.of("snapshotId","snapshot-a","objectType","Order","fields",List.of("$id","amount","customer.name"));}
 Map<String,Object> cardDefinition(String visibility){return Map.of("name","订单查询","visibility",visibility,"query",query(),"parameterDefinitions",List.of());}
 @Test void analyticsProjectsCurrentRowAndFieldScopeWithoutRelaxingFullGraphEndpoint(){
  p.governance.put(admin,operator.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"objectIds",Map.of("Order",List.of("o1"),"Customer",List.of()))));
  assertEquals(403,assertThrows(ApiException.class,()->p.snapshot(operator,"snapshot-a")).status);
  assertEquals(1,a.snapshots(operator).size());assertFalse(a.snapshots(operator).getFirst().containsKey("objectCount"));
  var result=a.query(operator,query());assertEquals(1,result.get("sourceCount"));var row=list(result.get("rows")).getFirst();assertEquals("o1",row.get("$id"));assertNull(row.get("customer.name"));assertFalse(json.write(result).contains("Hidden Customer"));assertFalse(json.write(result).contains("do-not-leak"));
  var catalog=a.catalog(operator,"snapshot-a");var fields=list(list(catalog.get("objectTypes")).getFirst().get("fields"));assertTrue(fields.stream().noneMatch(f->str(f,"name").equals("privateNote")));
 }
 @Test void exactDecimalsRemainExactAcrossPersistenceFilterAndResponse(){
  var request=new LinkedHashMap<String,Object>(query());request.put("filters",List.of(Map.of("field","amount","op","gt","value","9007199254740993.1000")));var result=a.query(admin,request);
  assertEquals("9007199254740993.1001",list(result.get("rows")).getFirst().get("amount"));assertEquals("exact-decimal-string-v1",result.get("numericEncoding"));
  var wire=json.read(json.write(result));assertEquals("9007199254740993.1001",list(wire.get("rows")).getFirst().get("amount"));
  assertEquals("DECIMAL128_34_SIGNIFICANT_DIGITS",str(map(map(wire.get("plan")).get("calculationPolicy")),"averageRounding"));
 }
 @Test void restrictedFieldsCannotBeSelectedFilteredGroupedOrUsedForMetrics(){
  for(String key:List.of("fields","groupBy")){var q=new LinkedHashMap<String,Object>(query());q.put(key,List.of("privateNote"));assertEquals(403,assertThrows(ApiException.class,()->a.query(operator,q)).status);}
  var q=new LinkedHashMap<String,Object>(query());q.put("filters",List.of(Map.of("field","privateNote","op","contains","value","leak")));assertEquals(403,assertThrows(ApiException.class,()->a.query(operator,q)).status);
 }
 @Test void publishedMetricIsImmutableAndQueryKeepsItsExactVersionBinding(){
  var v1=publishedMetric("1.0.0");var v2=metric("1.0.1");v2.put("aggregation","count");v2.remove("field");a.createMetric(admin,v2);a.publishMetric(admin,"order_total","1.0.1",Map.of("expectedRevision",1));
  assertEquals(409,assertThrows(ApiException.class,()->a.updateMetric(admin,"order_total","1.0.0",Map.of("expectedRevision",v1.get("revision"),"definition",metric("1.0.0")))).status);
  var result=a.query(admin,Map.of("snapshotId","snapshot-a","objectType","Order","metricRefs",List.of(Map.of("id","order_total","version","1.0.0"))));
  assertEquals("9007199254740993.1003",list(result.get("rows")).getFirst().get("metric:order_total@1.0.0"));assertEquals("1.0.0",list(map(result.get("bindings")).get("metrics")).getFirst().get("version"));
 }
 @Test void metricDimensionsSourceAndRevisionAreEnforced(){
  var draft=a.createMetric(admin,metric("1.0.0"));var changed=metric("1.0.0");changed.put("name","Updated");a.updateMetric(admin,"order_total","1.0.0",Map.of("expectedRevision",1,"definition",changed));assertEquals(409,assertThrows(ApiException.class,()->a.publishMetric(admin,"order_total","1.0.0",Map.of("expectedRevision",1))).status);a.publishMetric(admin,"order_total","1.0.0",Map.of("expectedRevision",2));
  assertEquals(400,assertThrows(ApiException.class,()->a.query(admin,Map.of("snapshotId","snapshot-a","objectType","Order","groupBy",List.of("customer.name"),"metricRefs",List.of(Map.of("id","order_total","version","1.0.0"))))).status);
  var emptySource=metric("1.0.1");emptySource.put("source","");a.createMetric(admin,emptySource);assertEquals(400,assertThrows(ApiException.class,()->a.publishMetric(admin,"order_total","1.0.1",Map.of("expectedRevision",1))).status);
 }
 @Test void draftsAreNotReadableOrExecutableByOperators(){
  a.createMetric(admin,metric("1.0.0"));assertTrue(a.metrics(operator,"orders","1.0.0").isEmpty());assertEquals(403,assertThrows(ApiException.class,()->a.metric(operator,"order_total","1.0.0")).status);assertThrows(ApiException.class,()->a.query(operator,Map.of("snapshotId","snapshot-a","objectType","Order","metricRefs",List.of(Map.of("id","order_total","version","1.0.0")))));
 }
 @Test void privateCardsHaveNoOtherSubjectOrTenantReadPathAndOwnerCannotBeSpoofed(){
  var card=a.createCard(admin,cardDefinition("PRIVATE"));String id=str(card,"id");assertEquals(404,assertThrows(ApiException.class,()->a.card(peer,id)).status);assertEquals(404,assertThrows(ApiException.class,()->a.card(other,id)).status);assertTrue(a.cards(peer).isEmpty());
  var spoofed=new LinkedHashMap<String,Object>(cardDefinition("PRIVATE"));spoofed.put("owner",peer.subject());assertEquals(400,assertThrows(ApiException.class,()->a.createCard(admin,spoofed)).status);
 }
 @Test void sharedCardExecutesInCallersCurrentScopeAndCannotBeEditedByThem(){
  var card=a.createCard(admin,cardDefinition("TENANT"));String id=str(card,"id");p.governance.put(admin,operator.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"objectIds",Map.of("Order",List.of("o2"),"Customer",List.of("c2")))));
  var result=a.executeCard(operator,id,Map.of());assertEquals(1,result.get("rowCount"));assertEquals("o2",list(result.get("rows")).getFirst().get("$id"));assertEquals(id,map(result.get("bindings")).get("cardId"));assertEquals(false,a.card(operator,id).get("canEdit"));
  assertEquals(404,assertThrows(ApiException.class,()->a.updateCard(peer,id,Map.of("expectedRevision",1,"definition",cardDefinition("TENANT")))).status);
 }
 @Test void cardParametersAreTypedAndExecutionCannotOverrideTheStoredQuery(){
  var definition=new LinkedHashMap<String,Object>(cardDefinition("PRIVATE"));var q=new LinkedHashMap<String,Object>(query());q.put("filters",List.of(Map.of("field","amount","op","gt","parameter","threshold")));definition.put("query",q);definition.put("parameterDefinitions",List.of(Map.of("name","threshold","type","number","required",true,"defaultValue","9007199254740993.1000")));
  var card=a.createCard(admin,definition);String id=str(card,"id");assertEquals(1,a.executeCard(admin,id,Map.of()).get("rowCount"));assertEquals(2,a.executeCard(admin,id,Map.of("parameters",Map.of("threshold","0"))).get("rowCount"));
  assertEquals(400,assertThrows(ApiException.class,()->a.executeCard(admin,id,Map.of("snapshotId","other"))).status);assertEquals(400,assertThrows(ApiException.class,()->a.executeCard(admin,id,Map.of("parameters",Map.of("unexpected","0")))).status);
 }
 @Test void cardUpdateUsesCasAndRevocationIsCheckedOnEveryReuse(){
  var card=a.createCard(admin,cardDefinition("TENANT"));String id=str(card,"id");a.updateCard(admin,id,Map.of("expectedRevision",1,"definition",cardDefinition("TENANT")));assertEquals(409,assertThrows(ApiException.class,()->a.updateCard(admin,id,Map.of("expectedRevision",1,"definition",cardDefinition("TENANT")))).status);
  p.governance.put(admin,operator.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",false)));assertEquals(403,assertThrows(ApiException.class,()->a.executeCard(operator,id,Map.of())).status);assertEquals(403,assertThrows(ApiException.class,()->a.cards(operator)).status);
 }
 @Test void impossibleParameterCardsCannotBeSaved(){
  var definition=new LinkedHashMap<String,Object>(cardDefinition("PRIVATE"));var q=new LinkedHashMap<String,Object>(query());q.put("filters",List.of(Map.of("field","amount","op","in","parameter","threshold")));definition.put("query",q);definition.put("parameterDefinitions",List.of(Map.of("name","threshold","type","number","required",true)));assertEquals(400,assertThrows(ApiException.class,()->a.createCard(admin,definition)).status);
  q.put("filters",List.of(Map.of("field","amount","op","gt","parameter","threshold")));definition.put("parameterDefinitions",List.of(Map.of("name","threshold","type","boolean","required",true)));assertEquals(400,assertThrows(ApiException.class,()->a.createCard(admin,definition)).status);
 }
 @Test void tenantAndSnapshotIntegrityAreCheckedBeforeQueryExecution(){
  assertEquals(404,assertThrows(ApiException.class,()->a.query(other,query())).status);
  var data=p.json.readData(p.text(p.one("SELECT payload FROM data_snapshots WHERE id='snapshot-a'"),"payload"));data.put("objects",List.of());p.db.update("UPDATE data_snapshots SET payload=? WHERE id='snapshot-a'",json.write(data));assertEquals(409,assertThrows(ApiException.class,()->a.query(admin,query())).status);
 }
 @Test void queryAuditContainsVersionBindingsButDoesNotPersistResults(){
  var metric=publishedMetric("1.0.0");a.query(admin,Map.of("snapshotId","snapshot-a","objectType","Order","metricRefs",List.of(Map.of("id","order_total","version","1.0.0"))));var row=p.one("SELECT details FROM audit_events WHERE action_name='ANALYTICS_QUERY_EXECUTED'");var details=json.read(p.text(row,"details"));assertEquals(str(metric,"digest"),str(list(details.get("metrics")).getFirst(),"digest"));assertFalse(details.containsKey("rows"));assertFalse(json.write(details).contains("9007199254740993"));
 }
 @Test void ordinaryBuilderSeesOnlyOwnQueryAuditWithItsCurrentProjectionBinding(){
  var builder=new Identity(admin.tenantId(),"ordinary-builder",Set.of("BUILDER"));var own=a.query(builder,query());
  var row=p.one("SELECT * FROM audit_events WHERE action_name='ANALYTICS_QUERY_EXECUTED'");assertTrue(audit.visible(builder,row));assertFalse(audit.visible(peer,row));assertFalse(audit.visible(admin,row));assertFalse(audit.visible(other,row));
  var details=json.read(p.text(row,"details"));assertEquals(map(own.get("bindings")).get("authorizationDigest"),details.get("authorizationDigest"));assertEquals(packageDigest,details.get("packageDigest"));assertEquals("snapshot-a",details.get("snapshotId"));
  assertTrue(audit.list(builder).stream().anyMatch(event->str(event,"action_name").equals("ANALYTICS_QUERY_EXECUTED")));
 }
 @Test void auditRejectsWiderHistoricalScopeAndPreBindingEventsAfterRevocation(){
  var builder=new Identity(admin.tenantId(),"ordinary-builder",Set.of("BUILDER"));a.query(builder,query());var old=p.one("SELECT * FROM audit_events WHERE action_name='ANALYTICS_QUERY_EXECUTED'");
  p.governance.put(admin,builder.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"objectIds",Map.of("Order",List.of("o1"),"Customer",List.of()))));assertFalse(audit.visible(builder,old));
  a.query(builder,query());var events=audit.list(builder).stream().filter(event->str(event,"action_name").equals("ANALYTICS_QUERY_EXECUTED")).toList();assertEquals(1,events.size());assertEquals(1,json.read(str(events.getFirst(),"details")).get("rowCount"));
  var legacy=new LinkedHashMap<String,Object>(old);legacy.put("DETAILS",json.write(Map.of("rowCount",999)));legacy.put("details",json.write(Map.of("rowCount",999)));assertFalse(audit.visible(builder,legacy));
  p.governance.put(admin,builder.subject(),Map.of("expectedRevision",1,"policy",Map.of("enabled",false)));assertFalse(audit.visible(builder,events.getFirst()));
 }
 @Test void metricAndCardAuditRequireCurrentReadableResourcesRatherThanBuilderRoleAlone(){
  publishedMetric("1.0.0");var metricEvent=p.one("SELECT * FROM audit_events WHERE action_name='ANALYTICS_METRIC_PUBLISHED'");assertTrue(audit.visible(peer,metricEvent));
  var personal=a.createCard(admin,cardDefinition("PRIVATE"));var privateEvent=p.one("SELECT * FROM audit_events WHERE resource_id=? AND action_name='ANALYTICS_CARD_CREATED'",personal.get("id"));assertFalse(audit.visible(peer,privateEvent));assertTrue(audit.visible(admin,privateEvent));
  var shared=a.createCard(admin,cardDefinition("TENANT"));var sharedEvent=p.one("SELECT * FROM audit_events WHERE resource_id=? AND action_name='ANALYTICS_CARD_CREATED'",shared.get("id"));assertTrue(audit.visible(peer,sharedEvent));
  p.governance.put(admin,peer.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"packageIds",List.of("other-package"))));assertFalse(audit.visible(peer,metricEvent));assertFalse(audit.visible(peer,sharedEvent));
 }
}
