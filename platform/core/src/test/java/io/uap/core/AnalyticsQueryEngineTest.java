package io.uap.core;
import static io.uap.core.Json.*;
import static io.uap.core.AnalyticsQueryEngine.*;
import static org.junit.jupiter.api.Assertions.*;
import java.math.BigDecimal;
import java.util.*;
import org.junit.jupiter.api.Test;

class AnalyticsQueryEngineTest {
 Map<String,Object> schema(){return Map.of("objectTypes",List.of(
  Map.of("id","Order","fields",List.of(Map.of("name","amount","type","number"),Map.of("name","status","type","string"),Map.of("name","customer","type","string","refType","Customer"))),
  Map.of("id","Customer","fields",List.of(Map.of("name","name","type","string"),Map.of("name","parent","type","string","refType","Customer")))));}
 Map<String,Object> row(String type,String id,Map<String,Object> values){return Map.of("type",type,"id",id,"values",values);}
 Model model(){return new Model(schema(),List.of(
  row("Order","o1",Map.of("amount",new BigDecimal("9007199254740993.1001"),"status","new","customer","c1")),
  row("Order","o2",Map.of("amount",new BigDecimal("0.0002"),"status","new","customer","hidden")),
  row("Order","o3",Map.of("status","empty")),row("Customer","c1",Map.of("name","Visible","parent","c2")),row("Customer","c2",Map.of("name","Parent","parent","c3")),row("Customer","c3",Map.of("name","Grandparent"))),type->{},field->true);}
 Map<String,Object> query(Map<String,Object> request){var model=model();return execute(model,compile(model,request,false));}
 @Test void decimalSumDoesNotLoseDigitsOrTurnMissingValuesIntoZero(){
  var result=query(Map.of("objectType","Order","aggregates",List.of(Map.of("alias","total","operation","sum","field","amount"))));
  assertEquals(new BigDecimal("9007199254740993.1003"),list(result.get("rows")).getFirst().get("total"));
  result=query(Map.of("objectType","Order","filters",List.of(Map.of("field","status","op","eq","value","empty")),"aggregates",List.of(Map.of("alias","total","operation","sum","field","amount"))));
  assertNull(list(result.get("rows")).getFirst().get("total"));
 }
 @Test void countFieldAndCountRowsHaveDifferentMissingValueSemantics(){
  var result=query(Map.of("objectType","Order","aggregates",List.of(Map.of("alias","rows","operation","count"),Map.of("alias","known","operation","count","field","amount"))));
  assertEquals(3L,list(result.get("rows")).getFirst().get("rows"));assertEquals(2L,list(result.get("rows")).getFirst().get("known"));
 }
 @Test void emptyScalarAggregatesStillReturnCountZeroAndUnknownSum(){
  var result=query(Map.of("objectType","Order","filters",List.of(Map.of("field","status","op","eq","value","absent")),"aggregates",List.of(Map.of("alias","count","operation","count"),Map.of("alias","sum","operation","sum","field","amount"))));
  assertEquals(1,result.get("totalRows"));var row=list(result.get("rows")).getFirst();assertEquals(0L,row.get("count"));assertNull(row.get("sum"));
 }
 @Test void relationTraversalNeverConsultsObjectsOutsideTheProvidedScope(){
  var result=query(Map.of("objectType","Order","fields",List.of("$id","customer.name","customer.parent.parent.name")));
  var rows=list(result.get("rows"));assertEquals("Visible",rows.getFirst().get("customer.name"));assertEquals("Grandparent",rows.getFirst().get("customer.parent.parent.name"));assertNull(rows.get(1).get("customer.name"));assertNull(rows.get(2).get("customer.name"));
 }
 @Test void fourthRelationshipAndUnknownPathsAreRejectedBeforeReadingRows(){
  var model=model();assertThrows(ApiException.class,()->compile(model,Map.of("objectType","Order","fields",List.of("customer.parent.parent.parent.name")),false));assertThrows(ApiException.class,()->compile(model,Map.of("objectType","Order","fields",List.of("customer.nonexistent")),false));
 }
 @Test void escapedDotsAddressExistingLegalFieldNamesWithoutInventingRelationships(){
  var schema=Map.<String,Object>of("objectTypes",List.of(Map.of("id","Order","fields",List.of(Map.of("name","amount.local","type","number")))));var model=new Model(schema,List.of(row("Order","o1",Map.of("amount.local",new BigDecimal("1.25")))),t->{},f->true);
  var result=execute(model,compile(model,Map.of("objectType","Order","fields",List.of("amount\\.local")),false));assertEquals(new BigDecimal("1.25"),list(result.get("rows")).getFirst().get("amount\\.local"));assertThrows(ApiException.class,()->compile(model,Map.of("objectType","Order","fields",List.of("amount.local")),false));
 }
 @Test void unauthorizedRelationshipTypeOrFieldFailsClosed(){
  var model=new Model(schema(),List.of(),type->{if(type.equals("Customer"))throw new ApiException(403,"DENIED","denied");},field->!str(field,"name").equals("amount"));
  assertEquals(403,assertThrows(ApiException.class,()->compile(model,Map.of("objectType","Order","fields",List.of("customer.name")),false)).status);
  assertEquals(403,assertThrows(ApiException.class,()->compile(model,Map.of("objectType","Order","fields",List.of("amount")),false)).status);
  assertEquals(403,assertThrows(ApiException.class,()->compile(model,Map.of("objectType","Order","fields",List.of("customer")),false)).status);
 }
 @Test void terminalRelationshipIdsAreRedactedInSelectionFiltersGroupsAndCounts(){
  var result=query(Map.of("objectType","Order","fields",List.of("$id","customer")));assertEquals("c1",list(result.get("rows")).getFirst().get("customer"));assertNull(list(result.get("rows")).get(1).get("customer"));
  result=query(Map.of("objectType","Order","fields",List.of("$id"),"filters",List.of(Map.of("field","customer","op","eq","value","hidden"))));assertEquals(0,result.get("rowCount"));
  result=query(Map.of("objectType","Order","groupBy",List.of("customer"),"aggregates",List.of(Map.of("alias","n","operation","count","field","customer"))));assertEquals(2,result.get("totalRows"));var unknown=list(result.get("rows")).stream().filter(r->r.get("customer")==null).findFirst().orElseThrow();assertEquals(0L,unknown.get("n"));
 }
 @Test void decimalTextFilterRetainsPrecisionAndParameterHasToBeBound(){
  var query=Map.<String,Object>of("objectType","Order","fields",List.of("$id"),"filters",List.of(Map.of("field","amount","op","gt","parameter","threshold")),"parameters",Map.of("threshold","9007199254740993.1000"));
  var result=query(query);assertEquals(1,result.get("rowCount"));assertEquals("o1",list(result.get("rows")).getFirst().get("$id"));
  var unbound=new LinkedHashMap<>(query);unbound.remove("parameters");assertThrows(ApiException.class,()->compile(model(),unbound,false));assertDoesNotThrow(()->compile(model(),unbound,true));
 }
 @Test void filtersUseAndAndDoNotTreatUnknownAsANegativeMatch(){
  var result=query(Map.of("objectType","Order","fields",List.of("$id"),"filters",List.of(Map.of("field","amount","op","ne","value","0.0002"),Map.of("field","status","op","eq","value","new"))));
  assertEquals(1,result.get("rowCount"));
 }
 @Test void groupedResultsSortAndPageAfterCompleteAggregation(){
  var result=query(Map.of("objectType","Order","groupBy",List.of("status"),"aggregates",List.of(Map.of("alias","n","operation","count")),"orderBy",List.of(Map.of("field","n","direction","desc")),"limit",1,"offset",1));
  assertEquals(2,result.get("totalRows"));assertEquals(1,result.get("rowCount"));assertEquals("empty",list(result.get("rows")).getFirst().get("status"));assertEquals(3,result.get("sourceCount"));
 }
 @Test void invalidOperatorsSqlAndAmbiguousGroupedProjectionAreRejected(){
  var model=model();assertThrows(ApiException.class,()->compile(model,Map.of("objectType","Order","fields",List.of("amount"),"sql","SELECT *"),false));assertThrows(ApiException.class,()->compile(model,Map.of("objectType","Order","fields",List.of("amount"),"filters",List.of(Map.of("field","amount","op","eval","value","x"))),false));assertThrows(ApiException.class,()->compile(model,Map.of("objectType","Order","fields",List.of("amount"),"groupBy",List.of("status")),false));
 }
 @Test void limitsRejectRatherThanReturnPartialAggregate(){
  var objects=new ArrayList<Map<String,Object>>();for(int i=0;i<=MAX_SOURCE_ROWS;i++)objects.add(row("Order","o"+i,Map.of()));var model=new Model(schema(),objects,t->{},f->true);var plan=compile(model,Map.of("objectType","Order","aggregates",List.of(Map.of("alias","n","operation","count"))),false);
  assertEquals("ANALYTICS_LIMIT_EXCEEDED",assertThrows(ApiException.class,()->execute(model,plan)).code);
 }
 @Test void numericInFilterAndNullGroupingAreDeterministic(){
  var result=query(Map.of("objectType","Order","fields",List.of("$id"),"filters",List.of(Map.of("field","amount","op","in","value",List.of("0.0002","0.3")))));assertEquals(1,result.get("rowCount"));assertEquals("o2",list(result.get("rows")).getFirst().get("$id"));
  result=query(Map.of("objectType","Order","groupBy",List.of("customer.name"),"aggregates",List.of(Map.of("alias","n","operation","count"))));assertEquals(2,result.get("totalRows"));assertEquals(2L,list(result.get("rows")).get(1).get("n"));
 }
}
