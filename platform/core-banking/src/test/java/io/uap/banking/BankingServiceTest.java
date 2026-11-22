package io.uap.banking;
import io.uap.core.*;
import io.uap.core.spi.ExtensionRuns;
import io.uap.core.spi.ExtensionStore;
import static org.junit.jupiter.api.Assertions.*;
import static io.uap.core.Json.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

@SpringBootTest(classes=CoreApplication.class,properties={"spring.datasource.url=jdbc:h2:mem:banking-session;DB_CLOSE_DELAY=-1","uap.dev-token=banking-test-only","uap.service-token=banking-test-only-internal","uap.outbox-enabled=false"})
class BankingServiceTest {
 @Autowired PlatformService platform;@Autowired ExtensionStore p;@Autowired Json json;@Autowired ExtensionRuns runs;@MockitoBean RemoteServices remote;
 Identity who=new Identity("bank-test","subject-a",Set.of("ADMIN"));BankingService service;
 @BeforeEach void prepare(){p.jdbc().update("DELETE FROM platform_assets WHERE tenant_id='bank-test'");service=new BankingService(p,runs,json){@Override Map<String,Object> config(){return Map.of("tenantId","bank-test","subjectCustomers",Map.of("subject-a","C1","subject-b","C1"),"packageId","test-recommend","packageVersion","1.0.0");}};}
 @Test void createSessionBindsCustomerOnServerAndRepeatsWithoutDuplicating(){var req=Map.<String,Object>of("clientSessionId","s1","mode","wealth");var one=service.create(who,req);var again=service.create(who,req);assertEquals(one.get("id"),again.get("id"));assertEquals("C1",one.get("customerId"));assertEquals("NEED_INPUT",one.get("state"));assertEquals(1,p.jdbc().queryForObject("SELECT count(*) FROM platform_assets WHERE kind='bank-session' AND tenant_id='bank-test'",Integer.class));}
 @Test void callerCannotSupplyOrChangeCustomerAndCannotRebindIdToDifferentMode(){assertThrows(ApiException.class,()->service.create(who,Map.of("clientSessionId","s1","mode","wealth","customerId","C2")));service.create(who,Map.of("clientSessionId","s1","mode","wealth"));assertThrows(ApiException.class,()->service.create(who,Map.of("clientSessionId","s1","mode","loan")));}
 @Test void sameCustomerDoesNotPermitReadingAnotherSubjectsSession(){var s=service.create(who,Map.of("clientSessionId","s1","mode","wealth"));assertThrows(ApiException.class,()->service.session(new Identity("bank-test","subject-b",Set.of("ADMIN")),str(s,"id")));assertThrows(ApiException.class,()->service.capabilities(new Identity("other-tenant","subject-a",Set.of("ADMIN"))));}
 @Test void staleSessionRevisionAndForgedFactsAreRejectedBeforeExecution(){var s=service.create(who,Map.of("clientSessionId","s1","mode","loan"));assertThrows(ApiException.class,()->service.message(who,str(s,"id"),Map.of("clientRequestId","m1","expectedRevision",9,"intent",Map.of())));assertThrows(ApiException.class,()->service.message(who,str(s,"id"),Map.of("clientRequestId","m1","expectedRevision",1,"intent",Map.of("customerId","C2"))));}
 @Test void omittedDirectionCanBeResolvedByManagedIntentParserWithoutClientCustomerOverride(){var result=service.create(who,Map.of("clientSessionId","auto-intent"));assertEquals("auto",result.get("mode"));assertEquals("C1",result.get("customerId"));assertEquals(List.of("wealth","loan","auto"),service.capabilities(who).get("modes"));}
 @Test void missingCustomerIdDoesNotConsumeRevisionOrCreateRunOrBankRequest(){var session=service.create(who,Map.of("clientSessionId","identity-required"));assertEquals(false,session.get("customerConfirmed"));int before=p.jdbc().queryForObject("SELECT count(*) FROM agent_runs WHERE tenant_id='bank-test'",Integer.class);var error=assertThrows(ApiException.class,()->service.message(who,str(session,"id"),Map.of("clientRequestId","m1","expectedRevision",1,"message","我有5万元想买理财","executionMode","model")));assertEquals("CUSTOMER_ID_REQUIRED",error.code);assertEquals(1L,((Number)service.session(who,str(session,"id")).get("revision")).longValue());assertEquals(0,p.jdbc().queryForObject("SELECT count(*) FROM platform_assets WHERE tenant_id='bank-test' AND kind='bank-request'",Integer.class));assertEquals(before,p.jdbc().queryForObject("SELECT count(*) FROM agent_runs WHERE tenant_id='bank-test'",Integer.class));}
 @Test void wrongQuestionIdentityIsRejectedBeforeAnyExecution(){var session=service.create(who,Map.of("clientSessionId","wrong-target"));var error=assertThrows(ApiException.class,()->service.message(who,str(session,"id"),Map.of("clientRequestId","m1","expectedRevision",1,"message","客户ID：C2 给他推荐")));assertEquals("BANK_CUSTOMER_DENIED",error.code);assertEquals(false,service.session(who,str(session,"id")).get("customerConfirmed"));}
}
