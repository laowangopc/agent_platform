package io.uap.banking;
import io.uap.core.*;
import io.uap.core.spi.ExtensionRuns;
import io.uap.core.spi.ExtensionStore;
import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/**
 * 理财与贷款助手 for a business-only account (业务用户): checked by business.submit on the bank package instead of run.manage,
 * executed as a business entry (business snapshot, business-entry run). Staff keep run.manage and the generic run. The bank
 * customer scope (subjectCustomers) applies to both.
 */
@SpringBootTest(classes=CoreApplication.class,properties={"spring.datasource.url=jdbc:h2:mem:business-bank-assistant;DB_CLOSE_DELAY=-1","uap.dev-token=business-bank-test-only","uap.service-token=business-bank-test-only-internal","uap.outbox-enabled=false"})
class BusinessUserBankAssistantTest {
 @Autowired ExtensionStore platform;@Autowired Json json;@MockitoBean RemoteServices remote;
 Identity business=new Identity("bank-biz","biz-1",Set.of("BUSINESS_USER")),operator=new Identity("bank-biz","ops-1",Set.of("OPERATOR")),
  unbound=new Identity("bank-biz","biz-2",Set.of("BUSINESS_USER"));
 ExtensionStore p;ExtensionRuns runs;BankingService service;
 @BeforeEach void prepare(){
  platform.jdbc().update("DELETE FROM platform_assets WHERE tenant_id='bank-biz'");
  p=spy(platform);runs=mock(ExtensionRuns.class);
  doReturn(Map.of()).when(p).check(any(),anyString(),any(),any());
  doReturn(Map.of("id","snap-1","status","READY")).when(p).createSnapshot(any(),anyString(),anyString());
  doReturn(Map.of("id","snap-1","status","READY")).when(p).createBusinessSnapshot(any(),anyString(),anyString());
  doReturn(Map.of("metadata",Map.of("taskContract","product-recommendation/1"))).when(p).packageDefinition(any(),anyString(),anyString());
  for(var who:List.of(business,operator)){
   when(runs.row(eq(who),eq("run-"+who.subject()))).thenReturn(Map.of("package_id","bank-pkg","subject_id",who.subject()));
   when(runs.get(eq(who),eq("run-"+who.subject()))).thenReturn(Map.of("id","run-"+who.subject(),"status","CREATED","result",Map.of()));
  }
  when(runs.createBusinessEntry(eq(business),any())).thenReturn(Map.of("id","run-biz-1"));
  when(runs.create(eq(operator),any())).thenReturn(Map.of("id","run-ops-1"));
  service=new BankingService(p,runs,json){@Override Map<String,Object> config(){return Map.of("tenantId","bank-biz","subjectCustomers",Map.of("biz-1","C1","ops-1","C1"),"packageId","bank-pkg","packageVersion","1.0.0");}};
 }
 Map<String,Object> ask(Identity who){
  var session=service.create(who,Map.of("clientSessionId","s1","mode","wealth"));
  return service.message(who,str(session,"id"),Map.of("clientRequestId","m1","expectedRevision",1,"message","客户ID：C1 有5万元想买理财","executionMode","model"));
 }
 @Test void businessUserRunsTheAssistantThroughBusinessSubmitWithoutRunManage(){
  assertTrue(platform.businessOnly(business));assertFalse(platform.businessOnly(operator));
  var result=ask(business);
  assertEquals("run-biz-1",result.get("runId"));
  verify(p,atLeastOnce()).check(eq(business),eq("business.submit"),eq("bank-pkg"),isNull());
  verify(p,never()).check(eq(business),eq("run.manage"),any(),any());
  verify(p).createBusinessSnapshot(business,"bank-pkg","1.0.0");verify(p,never()).createSnapshot(eq(business),anyString(),anyString());
  verify(runs).createBusinessEntry(eq(business),argThat(r->"wealth-loan-recommender".equals(r.get("agentId"))&&"snap-1".equals(r.get("snapshotId"))));
  verify(runs,never()).create(eq(business),any());verify(runs,never()).createForEndUser(any(),any(),any(),any(),any());
 }
 @Test void staffKeepRunManageAndTheGenericRun(){
  assertEquals("run-ops-1",ask(operator).get("runId"));
  verify(p,atLeastOnce()).check(eq(operator),eq("run.manage"),isNull(),isNull());
  verify(p,never()).check(eq(operator),eq("business.submit"),any(),any());
  verify(p,never()).createBusinessSnapshot(any(),anyString(),anyString());verify(runs,never()).createBusinessEntry(any(),any());
 }
 @Test void businessUserIsDeniedWithoutBusinessSubmitOrACustomerBinding(){
  doThrow(new ApiException(403,"OPA_DENIED","denied")).when(p).check(eq(business),eq("business.submit"),any(),any());
  assertEquals("OPA_DENIED",assertThrows(ApiException.class,()->service.customer(business)).code);
  assertEquals("BANK_CUSTOMER_DENIED",assertThrows(ApiException.class,()->service.customer(unbound)).code);
  assertThrows(ApiException.class,()->service.create(unbound,Map.of("clientSessionId","s1","mode","wealth")));
  verifyNoInteractions(runs);
 }
 @Test void businessUserMayNotNameACustomerOutsideTheirBinding(){
  var session=service.create(business,Map.of("clientSessionId","s2","mode","wealth"));
  var error=assertThrows(ApiException.class,()->service.message(business,str(session,"id"),Map.of("clientRequestId","m1","expectedRevision",1,"message","客户ID：C2 给他推荐")));
  assertEquals("BANK_CUSTOMER_DENIED",error.code);verifyNoInteractions(runs);
 }
}
