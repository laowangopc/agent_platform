package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

/** Deferred publication-boundary cases; no service execution. */
class PageDefinitionValidatorTest {
 Map<String,Object> pkg(Map<String,Object> page){return Map.of("objectTypes",List.of(
   Map.of("id","Case","fields",List.of(Map.of("name","amount","type","number"),Map.of("name","status","type","string"))),
   Map.of("id","Document","fields",List.of(Map.of("name","size","type","integer"),Map.of("name","kind","type","string")))),
   "actions",List.of(Map.of("id","update-case","objectType","Case")),"workflows",List.of(),"pages",List.of(page));}
 Map<String,Object> page(List<Map<String,Object>> layout){return Map.of("id","home","name","Business page","kind","list","objectType","Case","layout",layout);}
 @Test void validCrossObjectTableAndStatisticBindingsUseTheDeclaredType(){
  var layout=List.<Map<String,Object>>of(
   Map.of("id","docs","component","table","binding",Map.of("objectType","Document","columns",List.of("kind"),"filter",Map.of("kind","invoice"))),
   Map.of("id","size","component","statistic","field","size","binding",Map.of("objectType","Document","aggregate","sum","scope","all","precision",2)));
  assertDoesNotThrow(()->PageDefinitionValidator.validate(pkg(page(layout))));
 }
 @Test void unresolvedFieldsAndWrongFilterScalarTypesCannotPublish(){
  for(var binding:List.of(Map.of("filter",Map.of("unknown","value")),Map.of("filter",Map.of("amount","not-a-number")),Map.of("columns",List.of("unknown")))){
   assertThrows(ApiException.class,()->PageDefinitionValidator.validate(pkg(page(List.of(Map.of("id","rows","component","table","binding",binding))))));
  }
 }
 @Test void unsupportedOrAmbiguousComponentsCannotPublish(){
  var invalid=List.<Map<String,Object>>of(
   Map.of("id","item","component","remote-script"),
   Map.of("id","item","component","heading","span",13),
   Map.of("id","item","component","heading","roles",List.of("UNREGISTERED")),
   Map.of("id","item","component","action","actionId","update-case","workflowId","other"),
   Map.of("id","item","component","action","actionId","missing"),
   Map.of("id","item","component","statistic","field","size","binding",Map.of("objectType","Document","scope","selected")),
   Map.of("id","item","component","field","field","kind","binding",Map.of("objectType","Document")));
  for(var component:invalid)assertThrows(ApiException.class,()->PageDefinitionValidator.validate(pkg(page(List.of(component)))));
 }
 @Test void duplicateComponentIdsAndNonNumericChartValuesCannotPublish(){
  var component=Map.<String,Object>of("id","same","component","heading");
  assertThrows(ApiException.class,()->PageDefinitionValidator.validate(pkg(page(List.of(component,component)))));
  var p=new LinkedHashMap<String,Object>(page(List.of()));p.put("valueField","status");
  assertThrows(ApiException.class,()->PageDefinitionValidator.validate(pkg(p)));
 }
 @Test void countsMayOmitAFieldAndDefaultObjectBindingRemainsStable(){
  var page=new LinkedHashMap<String,Object>(page(List.of(Map.of("id","total","component","statistic","binding",Map.of("aggregate","count")))));page.remove("objectType");
  var pkg=pkg(page);assertEquals("Case",PageDefinitionValidator.rootType(pkg,page));assertDoesNotThrow(()->PageDefinitionValidator.validate(pkg));
 }
}
