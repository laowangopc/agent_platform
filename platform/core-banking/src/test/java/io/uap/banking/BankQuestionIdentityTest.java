package io.uap.banking;
import io.uap.core.*;
import io.uap.core.spi.ExtensionRuns;
import io.uap.core.spi.ExtensionStore;
import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

class BankQuestionIdentityTest {
 @Test void absentIdentityCannotFallBackToTheGrantedTestCustomer(){var e=assertThrows(ApiException.class,()->BankQuestionIdentity.resolve("我有5万元，90天以内","P3401000002",""));assertEquals("CUSTOMER_ID_REQUIRED",e.code);}
 @Test void exactCustomerInQuestionIsCheckedAgainstExistingGrant(){var value=BankQuestionIdentity.resolve("P3401000002，5万元首次理财","P3401000002","");assertEquals("P3401000002",value.get("customerId"));assertEquals("QUESTION_EXPLICIT_ID",value.get("source"));assertEquals(true,value.get("explicitInThisQuestion"));}
 @Test void labelledOpaqueIdsAndPunctuationAreSupported(){assertEquals("C1",BankQuestionIdentity.resolve("客户ID：C1，我想咨询贷款","C1","").get("customerId"));assertEquals("customer-uuid-12",BankQuestionIdentity.resolve("customer_id=customer-uuid-12 查询","customer-uuid-12","").get("customerId"));}
 @Test void anotherCustomerCannotBeSelectedByQuestionEvenAfterConfirmation(){for(String confirmed:List.of("","P3401000002")){var error=assertThrows(ApiException.class,()->BankQuestionIdentity.resolve("P3401000004 10万元理财","P3401000002",confirmed));assertEquals("BANK_CUSTOMER_DENIED",error.code);}}
 @Test void twoDifferentIdsRequireDisambiguation(){assertEquals("CUSTOMER_ID_AMBIGUOUS",assertThrows(ApiException.class,()->BankQuestionIdentity.resolve("P3401000002 或 P3401000004","P3401000002","")).code);}
 @Test void confirmedFollowupsCanOmitIdButUnconfirmedHistoryCannot(){assertEquals("PRIOR_CONFIRMED_QUESTION",BankQuestionIdentity.resolve("首次购买，接受本金波动","P3401000002","P3401000002").get("source"));assertEquals("CUSTOMER_ID_REQUIRED",assertThrows(ApiException.class,()->BankQuestionIdentity.resolve("继续原先的推荐","P3401000002","")).code);}
 @Test void productIdsAmountsAndEmbeddedLongerIdsAreNotCustomerIdentity(){for(String message:List.of("PNHY240370_C 收益如何","金额3401000002元","XXP3401000002 不明","P34010000020 多一位"))assertEquals("CUSTOMER_ID_REQUIRED",assertThrows(ApiException.class,()->BankQuestionIdentity.resolve(message,"P3401000002","")).code);}
 @Test void changedServerGrantCannotReuseAConfirmedCustomersContext(){assertEquals("CUSTOMER_CONTEXT_CHANGED",assertThrows(ApiException.class,()->BankQuestionIdentity.resolve("继续","P3401000004","P3401000002")).code);}
}
