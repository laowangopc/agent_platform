package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

/** Raw HTTP literals -> exact business storage. Remote schema engines remain stubs. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:object-http-precision;DB_CLOSE_DELAY=-1",
 "uap.dev-token=object-precision-test-token","uap.dev-tenant=precision-boundary",
 "uap.dev-subject=http-author","uap.dev-roles=ADMIN","uap.local-oidc-enabled=false",
 "uap.service-token=object-precision-service-token","uap.outbox-enabled=false"})
@AutoConfigureMockMvc
class ObjectHttpPrecisionTest {
 @Autowired MockMvc http;@Autowired PlatformService p;@Autowired Json json;
 @MockitoBean RemoteServices remote;
 final Identity owner=new Identity("precision-boundary","http-author",Set.of("ADMIN"));
 String packageId,path;
 @BeforeEach void fixture(){
  packageId="http-decimal-"+UUID.randomUUID();path="/api/objects/Record?packageId="+packageId+"&version=1.0.0";
  when(remote.worker(eq("/packages/validate-definitions"),anyMap())).thenReturn(Map.of("valid",true,"capabilities",List.of()));
  when(remote.semantic(eq("/validate"),anyMap())).thenReturn(Map.of("valid",true,"consistent",true,"engine","STUB_HTTP_PRECISION"));
  var pkg=new LinkedHashMap<String,Object>();pkg.put("id",packageId);pkg.put("version","1.0.0");pkg.put("name","Synthetic exact decimal HTTP fixture");
  pkg.put("ontology",Map.of("turtle","@prefix ex: <urn:uap:"+packageId+":> . ex:Record a <http://www.w3.org/2002/07/owl#Class> .","shapes",""));
  pkg.put("objectTypes",List.of(Map.of("id","Record","fields",List.of(
    Map.of("name","amount","type","number","required",true),Map.of("name","quantity","type","integer"),
    Map.of("name","enabled","type","boolean"),Map.of("name","note","type","string")))));
  p.importPackage(owner,pkg);p.publish(owner,packageId,"1.0.0");
 }
 String postJson(String body) throws Exception {return http.perform(post(path).header("Authorization","Bearer object-precision-test-token").contentType(MediaType.APPLICATION_JSON).characterEncoding("UTF-8").content(body)).andExpect(status().isOk()).andReturn().getResponse().getContentAsString(StandardCharsets.UTF_8);}
 Map<String,Object> stored(String id){var row=p.one("SELECT payload,revision FROM business_objects WHERE tenant_id=? AND package_id=? AND object_type='Record' AND object_id=?",owner.tenantId(),packageId,id);var out=json.readData(p.text(row,"payload"));out.put("_storedRevision",PlatformService.col(row,"revision"));return out;}
 @Test void postKeepsOriginalHighPrecisionLiteralAndOrdinaryBusinessScalars() throws Exception {
  String response=postJson("{\"id\":\"exact\",\"values\":{\"amount\":9007199254740993.123456789,\"quantity\":2147483647,\"enabled\":true,\"note\":\"中文合成资料\"}}");
  var value=stored("exact");assertEquals(new BigDecimal("9007199254740993.123456789"),value.get("amount"));
  assertEquals(2147483647,value.get("quantity"));assertEquals(true,value.get("enabled"));assertEquals("中文合成资料",value.get("note"));
  assertTrue(response.contains("9007199254740993.123456789"));assertEquals(new BigDecimal("9007199254740993.123456789"),map(json.readData(response).get("values")).get("amount"));
 }
 @Test void putKeepsExactDecimalAndNormalCasRevision() throws Exception {
  postJson("{\"id\":\"editable\",\"values\":{\"amount\":1.000000001,\"quantity\":7,\"enabled\":true,\"note\":\"原中文\"}}");
  String update="{\"expectedVersion\":1,\"values\":{\"amount\":9007199254740993.123456790,\"quantity\":8,\"enabled\":false,\"note\":\"中文已修订\"}}";
  http.perform(put("/api/objects/Record/editable?packageId="+packageId+"&version=1.0.0").header("Authorization","Bearer object-precision-test-token").contentType(MediaType.APPLICATION_JSON).characterEncoding("UTF-8").content(update)).andExpect(status().isOk());
  var value=stored("editable");assertEquals(new BigDecimal("9007199254740993.123456790"),value.get("amount"));assertEquals(8,value.get("quantity"));assertEquals(false,value.get("enabled"));assertEquals("中文已修订",value.get("note"));assertEquals(2L,((Number)value.get("_storedRevision")).longValue());
  http.perform(put("/api/objects/Record/editable?packageId="+packageId+"&version=1.0.0").header("Authorization","Bearer object-precision-test-token").contentType(MediaType.APPLICATION_JSON).content(update)).andExpect(status().isConflict());
 }
 @Test void malformedPostIsSafeClientErrorAndNeverPersistsItsSourceText() throws Exception {
  String malformed="{\"id\":\"bad\",\"values\":{\"note\":\"CONFIDENTIAL_INPUT_MARKER\",\"amount\":";
  String response=http.perform(post(path).header("Authorization","Bearer object-precision-test-token").contentType(MediaType.APPLICATION_JSON).content(malformed)).andExpect(status().isBadRequest()).andReturn().getResponse().getContentAsString(StandardCharsets.UTF_8);
  assertFalse(response.contains("CONFIDENTIAL_INPUT_MARKER"));assertFalse(response.contains("JsonParseException"));assertFalse(response.contains("Invalid business data JSON"));assertEquals("INVALID_REQUEST",json.read(response).get("code"));
  assertEquals(0L,p.db.queryForObject("SELECT COUNT(*) FROM business_objects WHERE tenant_id=? AND package_id=?",Long.class,owner.tenantId(),packageId));
 }
 @Test void malformedPutDoesNotChangeExistingRecordOrLeakInput() throws Exception {
  postJson("{\"id\":\"retained\",\"values\":{\"amount\":0.1000000000000000001,\"quantity\":9,\"enabled\":true,\"note\":\"保持原值\"}}");
  String malformed="{\"expectedVersion\":1,\"values\":{\"amount\":1,\"note\":\"PRIVATE_PUT_MARKER\"}";
  String response=http.perform(put("/api/objects/Record/retained?packageId="+packageId+"&version=1.0.0").header("Authorization","Bearer object-precision-test-token").contentType(MediaType.APPLICATION_JSON).content(malformed)).andExpect(status().isBadRequest()).andReturn().getResponse().getContentAsString(StandardCharsets.UTF_8);
  assertFalse(response.contains("PRIVATE_PUT_MARKER"));assertEquals(new BigDecimal("0.1000000000000000001"),stored("retained").get("amount"));assertEquals(1L,((Number)stored("retained").get("_storedRevision")).longValue());
 }
 @Test void duplicateKeysTrailingDocumentsAndNonObjectRootsAreRejectedOverHttp() throws Exception {
  for(String body:List.of("{\"id\":\"bad\",\"values\":{\"amount\":1,\"amount\":2}}","{} {}","[]","null"))
   http.perform(post(path).header("Authorization","Bearer object-precision-test-token").contentType(MediaType.APPLICATION_JSON).content(body)).andExpect(status().isBadRequest());
 }
}
