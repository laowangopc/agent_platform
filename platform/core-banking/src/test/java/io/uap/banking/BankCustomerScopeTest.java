package io.uap.banking;
import io.uap.core.*;
import io.uap.core.spi.ExtensionRuns;
import io.uap.core.spi.ExtensionStore;
import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

class BankCustomerScopeTest {
 Identity who=new Identity("t","operator",Set.of("ADMIN"));
 Map<String,Object> config(Map<String,Object> app){return Map.of("tenantId","t","subjectCustomers",Map.of("operator","P3401000002"),"externalApplications",Map.of("operator",app));}
 Map<String,Object> app(){return new LinkedHashMap<>(Map.of("purpose","PLATFORM_BANK_CUSTOMER_QUERY","enabled",true,"expiresAt","2099-01-01T00:00:00Z","userCustomers",Map.of("P3401000001","P3401000001","P3401000002","P3401000002","P3401000004","P3401000004","cust_abc123","cust_abc123")));}
 @Test void queryScopeIncludesEveryCurrentConfiguredBankCustomerInsteadOfTheLegacyDefault(){assertEquals(Set.of("P3401000001","P3401000002","P3401000004","cust_abc123"),BankCustomerScope.allowed(config(app()),who));assertTrue(BankCustomerScope.trustedExecution(config(app()),who,"P3401000004"));}
 @Test void anotherApplicationDoesNotAutomaticallyGrantOperatorQueryAcrossAllItsMobileUsers(){var app=app();app.put("purpose","MOBILE_BANK_BFF");assertEquals(Set.of("P3401000002"),BankCustomerScope.allowed(config(app),who));assertFalse(BankCustomerScope.trustedExecution(config(app),who,"P3401000002"));}
 @Test void disabledExpiredOrInconsistentOperatorScopeDoesNotSilentlyFallBackToAnOldCustomer(){for(var key:List.of("enabled","expiresAt","userCustomers")){var app=app();app.put(key,key.equals("enabled")?false:key.equals("expiresAt")?"2020-01-01T00:00:00Z":Map.of("user1","P3401000004"));assertThrows(ApiException.class,()->BankCustomerScope.allowed(config(app),who));}}
 @Test void tenancyAndOperatorIdentityAreStillEnforced(){assertThrows(ApiException.class,()->BankCustomerScope.allowed(config(app()),new Identity("other","operator",Set.of("ADMIN"))));assertThrows(ApiException.class,()->BankCustomerScope.allowed(config(app()),new Identity("t","another",Set.of("ADMIN"))));}
 @Test void targetMayBeAnyAuthorizedCustomerButCannotChangeWithinAConfirmedConversation(){var scope=BankCustomerScope.allowed(config(app()),who);assertEquals("P3401000004",BankQuestionIdentity.resolve("P3401000004，推荐理财",scope,"").get("customerId"));assertEquals("cust_abc123",BankQuestionIdentity.resolve("客户ID：cust_abc123",scope,"").get("customerId"));assertEquals("P3401000004",BankQuestionIdentity.resolve("金额改为6万元",scope,"P3401000004").get("customerId"));assertEquals("CUSTOMER_CONTEXT_CHANGED",assertThrows(ApiException.class,()->BankQuestionIdentity.resolve("P3401000001，继续",scope,"P3401000004")).code);}
 @Test void noIdOrUnknownIdNeverSelectsTheFirstCustomerInTheScope(){var scope=BankCustomerScope.allowed(config(app()),who);assertEquals("CUSTOMER_ID_REQUIRED",assertThrows(ApiException.class,()->BankQuestionIdentity.resolve("帮我查询客户",scope,"")).code);assertEquals("BANK_CUSTOMER_DENIED",assertThrows(ApiException.class,()->BankQuestionIdentity.resolve("P3401000099，查询",scope,"")).code);}
 @Test void operatorGrantDoesNotClaimBankSourceHasAlreadyExpanded(){var app=app();app.put("sourceConfirmedCustomerIds",List.of("P3401000002"));assertDoesNotThrow(()->BankCustomerScope.assertSourceReady(config(app),who,"P3401000002"));assertEquals("BANK_SOURCE_AUTHORIZATION_PENDING",assertThrows(ApiException.class,()->BankCustomerScope.assertSourceReady(config(app),who,"P3401000004")).code);app.put("sourceConfirmedCustomerIds",List.of("P3401000001","P3401000002","P3401000004","cust_abc123"));assertDoesNotThrow(()->BankCustomerScope.assertSourceReady(config(app),who,"P3401000004"));}
}
