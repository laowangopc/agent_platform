package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

class RuleGovernanceValidatorTest {
 private Map<String,Object> pkg(Map<String,Object> governance){return Map.of("objectTypes",List.of(Map.of("id","Order","fields",List.of(Map.of("name","amount")))),"inputBindings",List.of(Map.of("name","total")),"rules",List.of(Map.of("id","review","expression","total > limit","inputs",Map.of("limit",1000),"governance",governance)));}
 @Test void acceptsOnlyExplicitlyDeclaredProvenance(){assertDoesNotThrow(()->RuleGovernanceValidator.validate(pkg(Map.of("readFields",List.of("Order.amount"),"resultFields",List.of("Order.amount"),"parameterSources",List.of(Map.of("name","total","source","binding","reference","total"),Map.of("name","limit","source","constant","reference","limit"))))));}
 @Test void rejectsUnknownOrDuplicatedFieldReferences(){for(var refs:List.of(List.of("Order.secret"),List.of("Order.amount","Order.amount")))assertThrows(ApiException.class,()->RuleGovernanceValidator.validate(pkg(Map.of("readFields",refs))));}
 @Test void rejectsInventedBindingsAndConstants(){for(String source:List.of("binding","constant","object","unknown"))assertThrows(ApiException.class,()->RuleGovernanceValidator.validate(pkg(Map.of("parameterSources",List.of(Map.of("name","value","source",source,"reference","missing"))))));}
 @Test void rejectsDuplicateParameterNames(){var source=Map.of("name","value","source","request","reference","amount");assertThrows(ApiException.class,()->RuleGovernanceValidator.validate(pkg(Map.of("parameterSources",List.of(source,source)))));}
 @Test void preservesLegacyRulesWithoutMetadata(){assertDoesNotThrow(()->RuleGovernanceValidator.validate(pkg(Map.of())));}
 @Test void rejectsMalformedMetadataAndUnboundedText(){for(var governance:List.<Map<String,Object>>of(Map.of("owner",13),Map.of("purpose","x".repeat(2001)),Map.of("readFields","Order.amount"),Map.of("parameterSources",List.of("not-an-object")),Map.of("unexpected",true)))assertThrows(ApiException.class,()->RuleGovernanceValidator.validate(pkg(governance)));}
}
