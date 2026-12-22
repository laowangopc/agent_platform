package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.authentication;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

import com.sun.net.httpserver.HttpServer;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.context.annotation.Import;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.oauth2.jwt.*;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.MvcResult;

/** TEST_ONLY real MVC security + loopback Worker stand-in; no model/business calls. */
@WebMvcTest(controllers=WorkbenchController.class,properties={
 "uap.local-oidc-enabled=true","uap.local-oidc-issuer=https://identity.example.invalid/realm",
 "uap.dev-token=TEST_ONLY_DEVELOPER_TOKEN","uap.dev-subject=developer","uap.dev-tenant=local",
 "uap.dev-roles=ADMIN","uap.service-token=TEST_ONLY_SERVICE_TOKEN",
 "uap.allowed-origins=http://127.0.0.1:15173","UAP_WORKBENCH_PUBLIC_ORIGIN=http://127.0.0.1:15173"})
@Import({SecurityConfiguration.class,WorkbenchService.class,WorkerEndpoints.class,Errors.class})
class WorkbenchBridgeTest {
 @Autowired MockMvc http;
 @Autowired org.springframework.security.web.SecurityFilterChain actualSecurity;
 @MockitoBean PlatformUserService users;
 @MockitoBean JwtDecoder decoder;
 static final AtomicReference<Map<String,String>> observed=new AtomicReference<>();
 static HttpServer worker;
 @DynamicPropertySource static void properties(DynamicPropertyRegistry registry)throws Exception{
  worker=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
  worker.createContext("/",exchange->{
   var values=new HashMap<String,String>();values.put("path",exchange.getRequestURI().toString());
   for(String name:List.of("Authorization","X-UAP-Service-Token","X-UAP-Tenant","X-UAP-Subject","X-UAP-Roles","X-UAP-Workbench-Mode"))values.put(name,Objects.toString(exchange.getRequestHeaders().getFirst(name),""));
   observed.set(values);exchange.getRequestBody().readAllBytes();
   byte[] body="{\"ok\":true}".getBytes(StandardCharsets.UTF_8);exchange.getResponseHeaders().set("Content-Type","application/json");exchange.sendResponseHeaders(200,body.length);exchange.getResponseBody().write(body);exchange.close();
  });worker.start();registry.add("uap.worker-url",()->"http://127.0.0.1:"+worker.getAddress().getPort());
 }
 @AfterAll static void stop(){if(worker!=null)worker.stop(0);}
 @BeforeEach void prepare(){observed.set(null);reset(users,decoder);when(users.resolve(any(Identity.class))).thenAnswer(call->call.getArgument(0));}
 static String encoded(String value){return Base64.getUrlEncoder().withoutPadding().encodeToString(value.getBytes(StandardCharsets.UTF_8));}
 UsernamePasswordAuthenticationToken principal(String tenant,String role){var identity=new Identity(tenant,"subject-a",Set.of(role));return new UsernamePasswordAuthenticationToken(identity,null,List.of(new SimpleGrantedAuthority("ROLE_"+role)));}
 void complete(MvcResult first)throws Exception{http.perform(asyncDispatch(first)).andExpect(status().isOk()).andExpect(jsonPath("$.ok").value(true));}
 @Test void managementUsesCoreIdentityAndStripsCallerSuppliedIdentityAndJwt()throws Exception{
  for(String role:List.of("ADMIN","BUILDER","REVIEWER")){
   var result=http.perform(get("/api/workbench/overview").with(authentication(principal("tenant-a",role)))
    .header("X-UAP-Tenant",encoded("foreign")).header("X-UAP-Subject",encoded("attacker")).header("X-UAP-Roles","ADMIN")).andExpect(request().asyncStarted()).andReturn();
   complete(result);var sent=observed.get();assertEquals("/internal/workbench/manage/overview",sent.get("path"));
   assertEquals(encoded("tenant-a"),sent.get("X-UAP-Tenant"));assertEquals(encoded("subject-a"),sent.get("X-UAP-Subject"));assertEquals(role,sent.get("X-UAP-Roles"));assertEquals("",sent.get("Authorization"));
  }
 }
 @Test void actualDeveloperBearerSurvivesAsyncDispatchWithoutSessionOrJwtParsing()throws Exception{
  var first=http.perform(get("/api/workbench/overview").header("Authorization","Bearer TEST_ONLY_DEVELOPER_TOKEN"))
   .andExpect(request().asyncStarted()).andReturn();
  complete(first);assertEquals("ADMIN",observed.get().get("X-UAP-Roles"));assertEquals("",observed.get().get("Authorization"));
  assertNull(first.getRequest().getSession(false));verifyNoInteractions(decoder);
 }
 @Test void missingOrWrongPrincipalAndDatabaseRevocationCannotReachWorker()throws Exception{
  http.perform(get("/api/workbench/overview")).andExpect(status().isUnauthorized()).andExpect(jsonPath("$.code").value("UNAUTHENTICATED"));
  http.perform(get("/api/workbench/overview").with(authentication(new UsernamePasswordAuthenticationToken("invalid",null,List.of())))).andExpect(status().isUnauthorized());
  when(users.resolve(any(Identity.class))).thenReturn(new Identity("tenant-a","subject-a",Set.of()));
  http.perform(get("/api/workbench/overview").with(authentication(principal("tenant-a","ADMIN")))).andExpect(status().isForbidden());assertNull(observed.get());
 }
 @Test void publicOpaqueCallerBypassesJwtOnlyForExactImplementedPaths()throws Exception{
  complete(http.perform(get("/api/open/v1/me").header("Authorization","Bearer TEST_ONLY_OPAQUE_CALLER")).andExpect(request().asyncStarted()).andReturn());
  assertEquals("Bearer TEST_ONLY_OPAQUE_CALLER",observed.get().get("Authorization"));assertEquals("",observed.get().get("X-UAP-Roles"));verifyNoInteractions(decoder);
  when(decoder.decode(anyString())).thenThrow(new BadJwtException("TEST_ONLY invalid JWT"));
  http.perform(get("/api/workbench/overview").header("Authorization","Bearer TEST_ONLY_OPAQUE_CALLER")).andExpect(status().isUnauthorized());
  http.perform(get("/api/open/v1/not-implemented").header("Authorization","Bearer TEST_ONLY_OPAQUE_CALLER")).andExpect(status().isUnauthorized());
  http.perform(get("/api/packages").header("Authorization","Bearer TEST_ONLY_OPAQUE_CALLER")).andExpect(status().isUnauthorized());
 }
 @Test void publicDeveloperTokenRemainsOnlyACallerTokenAndTenantRouteIsPreserved()throws Exception{
  String tenantKey="a".repeat(64);
  complete(http.perform(get("/t/"+tenantKey+"/api/open/v1/me").header("Authorization","Bearer TEST_ONLY_DEVELOPER_TOKEN").header("X-UAP-Roles","ADMIN")).andExpect(request().asyncStarted()).andReturn());
  assertEquals("/internal/workbench/public/"+tenantKey+"/api/open/v1/me",observed.get().get("path"));assertEquals("",observed.get().get("X-UAP-Roles"));assertEquals("Bearer TEST_ONLY_DEVELOPER_TOKEN",observed.get().get("Authorization"));verifyNoInteractions(decoder);
 }
 @Test void fixedLibraryDownloadsUseCallerAuthenticationOnlyForTheExactFileRoute()throws Exception{
  String path="/api/open/v1/design/assets/design-template/qingjian-list/1/files/qingjian-source";
  complete(http.perform(get(path).header("Authorization","Bearer TEST_ONLY_OPAQUE_CALLER")).andExpect(request().asyncStarted()).andReturn());
  assertEquals(path,observed.get().get("path").substring(observed.get().get("path").indexOf("/api/open/")));verifyNoInteractions(decoder);
  assertNull(WorkbenchPaths.publicRoute(path+"/extra"));assertNull(WorkbenchPaths.publicRoute(path.replace("/1/","/latest/")));assertNull(WorkbenchPaths.publicRoute(path.replace("/files/qingjian-source","/files")));
 }
 @Test void safetyHeadersExistBeforeAnAsynchronousBodyCanStartWriting()throws Exception{
  var filter=actualSecurity.getFilters().stream().filter(f->f instanceof org.springframework.security.web.header.HeaderWriterFilter).findFirst().orElseThrow();
  var request=new org.springframework.mock.web.MockHttpServletRequest("GET","/api/workbench/overview");var response=new org.springframework.mock.web.MockHttpServletResponse();
  filter.doFilter(request,response,(req,res)->{
   var output=(jakarta.servlet.http.HttpServletResponse)res;
   assertEquals("nosniff",output.getHeader("X-Content-Type-Options"));assertEquals("DENY",output.getHeader("X-Frame-Options"));
   output.getOutputStream().write("TEST_ONLY".getBytes(StandardCharsets.UTF_8));output.flushBuffer();
  });
  assertEquals(1,response.getHeaders("X-Content-Type-Options").size());
 }
 @Test void databaseRolesOverrideJwtRoleClaimsAndTenantCannotBeSpoofed()throws Exception{
  var jwt=Jwt.withTokenValue("TEST_ONLY_VALID_JWT").header("alg","RS256").subject("external-user").issuer("https://identity.example.invalid/realm").audience(List.of("uap-core")).claim("tenant_id","tenant-a").claim("roles",List.of("ADMIN")).build();
  when(decoder.decode("TEST_ONLY_VALID_JWT")).thenReturn(jwt);when(users.resolve(any(Identity.class))).thenReturn(new Identity("tenant-a","persisted-user",Set.of("REVIEWER")));
  complete(http.perform(get("/api/workbench/overview").header("Authorization","Bearer TEST_ONLY_VALID_JWT").header("X-UAP-Tenant",encoded("foreign"))).andExpect(request().asyncStarted()).andReturn());
  assertEquals("REVIEWER",observed.get().get("X-UAP-Roles"));assertEquals(encoded("tenant-a"),observed.get().get("X-UAP-Tenant"));assertEquals(encoded("persisted-user"),observed.get().get("X-UAP-Subject"));
 }
 @Test void crossOriginMutationIsRejectedBeforeWorker()throws Exception{
  http.perform(post("/api/workbench/runs").with(authentication(principal("tenant-a","ADMIN"))).header("Origin","https://untrusted.example.invalid").contentType("application/json").content("{}")).andExpect(status().isForbidden());assertNull(observed.get());
 }
}
