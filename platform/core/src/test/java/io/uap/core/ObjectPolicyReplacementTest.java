package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

/** Security regression definitions; execution is deferred until the source-complete gate. */
class ObjectPolicyReplacementTest {
 final Identity operator=new Identity("tenant","operator",Set.of("OPERATOR"));
 final Map<String,Object> type=Map.of("fields",List.of(
     Map.of("name","title","type","string"),
     Map.of("name","privateNote","type","string","readRoles",List.of("ADMIN"),"writeRoles",List.of("ADMIN")),
     Map.of("name","reference","type","string","writeRoles",List.of("ADMIN"))));

 @Test void omittedProtectedFieldsSurviveWhileOrdinaryReplacementFieldsCanBeRemoved(){
  var before=Map.<String,Object>of("title","old","privateNote","restricted-value","reference","read-only-value","optional","remove-me");
  var submitted=Map.<String,Object>of("title","new");
  var result=ObjectPolicies.replacement(operator,type,before,submitted);
  ObjectPolicies.check(operator,type,"update",before,result);
  assertEquals("restricted-value",result.get("privateNote"));assertEquals("read-only-value",result.get("reference"));
  assertEquals("new",result.get("title"));assertFalse(result.containsKey("optional"));assertEquals(Map.of("title","new"),submitted);
 }
 @Test void explicitProtectedOverwriteAndClearAreDenied(){
  var before=Map.<String,Object>of("privateNote","restricted-value","reference","read-only-value");
  for(String field:List.of("privateNote","reference"))for(boolean clear:List.of(false,true)){
   var submitted=new LinkedHashMap<String,Object>();submitted.put(field,clear?null:"changed");
   var values=ObjectPolicies.replacement(operator,type,before,submitted);
   assertEquals(403,assertThrows(ApiException.class,()->ObjectPolicies.check(operator,type,"update",before,values)).status);
  }
 }
 @Test void hiddenButWritableFieldsCanBeChangedExplicitlyWithoutLosingOmittedValues(){
  Map<String,Object> writeOnly=Map.of("fields",List.of(Map.of("name","note","readRoles",List.of("ADMIN"),"writeRoles",List.of("OPERATOR"))));
  var before=Map.<String,Object>of("note","old");assertEquals(before,ObjectPolicies.replacement(operator,writeOnly,before,Map.of()));
  var values=ObjectPolicies.replacement(operator,writeOnly,before,Map.of("note","new"));ObjectPolicies.check(operator,writeOnly,"update",before,values);assertEquals("new",values.get("note"));
 }
 @Test void explicitRoleRulesAlsoApplyToAdministratorsAndProjectionNeverReturnsHiddenValues(){
  var admin=new Identity("tenant","admin",Set.of("ADMIN"));
  Map<String,Object> locked=Map.of("fields",List.of(Map.of("name","note","readRoles",List.of("REVIEWER"),"writeRoles",List.of("REVIEWER"))));
  var object=Map.<String,Object>of("id","one","values",Map.of("note","hidden-marker"));
  var visible=ObjectPolicies.visible(admin,locked,object);
  assertFalse(Json.map(visible.get("values")).containsKey("note"));assertEquals(List.of("note"),visible.get("redactedFields"));assertEquals(List.of("note"),visible.get("readOnlyFields"));
  assertThrows(ApiException.class,()->ObjectPolicies.check(admin,locked,"update",Map.of("note","hidden-marker"),Map.of("note","new")));
 }
}
