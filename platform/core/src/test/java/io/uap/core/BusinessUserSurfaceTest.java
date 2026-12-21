package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;
import java.util.Set;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

/** An account that is only BUSINESS_USER reaches the business-workbench endpoints and nothing else over HTTP. */
class BusinessUserSurfaceTest {
 static final String AUTH="Bearer business-surface-token";

 @Test void routeTable(){
  assertTrue(BusinessUserSurface.businessOnly(Set.of("BUSINESS_USER")));
  assertFalse(BusinessUserSurface.businessOnly(Set.of("BUSINESS_USER","OPERATOR")));
  assertFalse(BusinessUserSurface.businessOnly(Set.of("BUSINESS_USER","READER")));
  assertFalse(BusinessUserSurface.businessOnly(Set.of("READER")));
  for(String route:new String[]{"GET /api/me","GET /api/business/apps","GET /api/business/apps/a","POST /api/business/apps/a/tasks",
   "GET /api/business/tasks","GET /api/business/tasks/t","GET /api/data/business-apps","GET /api/data/business-tasks",
   "GET /api/artifacts/x","GET /api/artifacts/x/evidence","GET /api/artifacts/x/pdf",
   "GET /api/business/agent-chat/agents","GET /api/business/agent-chat/sessions","POST /api/business/agent-chat/sessions",
   "GET /api/business/agent-chat/sessions/s","POST /api/business/agent-chat/sessions/s/turns","GET /api/business/agent-chat/sessions/s/process",
   "GET /api/analytics/snapshots","GET /api/analytics/catalog","POST /api/analytics/query","GET /api/analytics/metrics",
   "GET /api/analytics/metrics/m/versions/1.0.0","GET /api/analytics/cards","GET /api/analytics/cards/c","POST /api/analytics/cards/c/execute",
   "GET /api/business/apps/a/runtime","GET /api/business/apps/a/objects/Order",
   "GET /api/collaboration/projects","GET /api/collaboration/projects/p/tasks","GET /api/collaboration/projects/p/decisions",
   "GET /api/collaboration/tasks/t","GET /api/collaboration/tasks/t/events","GET /api/collaboration/tasks/t/runs/r","GET /api/collaboration/tasks/t/files/f",
   "GET /api/change-templates","GET /api/change-evidence","GET /api/change-requests","GET /api/change-requests/c","GET /api/change-requests/c/events",
   "PUT /api/change-requests/c","POST /api/change-requests/c/submit","POST /api/change-requests/c/execute","POST /api/change-requests/c/reconcile",
   "POST /api/business/apps/a/change-requests"}){
   String[] part=route.split(" ");assertTrue(BusinessUserSurface.allowed(part[0],part[1]),route);}
  for(String route:new String[]{"GET /api/packages","POST /api/packages","GET /api/data/packages","GET /api/data/runs","POST /api/snapshots",
   "POST /api/runs","GET /api/runs/r","GET /api/audit","POST /api/business/tasks/t/approve","POST /api/business/tasks/t/resume",
   "POST /api/business/apps/a/actions/x/execute","POST /api/business/apps/a/workflows/w/start",
   "POST /api/business/apps/a/objects/Order","PUT /api/business/apps/a/objects/Order/o","DELETE /api/business/apps/a/objects/Order/o",
   "POST /api/analytics/metrics","PUT /api/analytics/metrics/m/versions/1.0.0","POST /api/analytics/metrics/m/versions/1.0.0/publish",
   "POST /api/analytics/cards","PUT /api/analytics/cards/c",
   "POST /api/collaboration/projects","PUT /api/collaboration/projects/p/members","POST /api/collaboration/projects/p/tasks",
   "POST /api/collaboration/projects/p/decisions","POST /api/collaboration/tasks/t/actions",
   "POST /api/change-requests","POST /api/change-requests/c/review","DELETE /api/change-requests/c","POST /api/change-templates",
   "POST /api/change-templates/t/versions/1.0.0/publish","POST /api/change-evidence","DELETE /api/change-evidence/e","POST /api/runs/r/approve",
   "GET /api/business/change-requests","GET /api/registry/project","DELETE /api/business/apps/a","GET /api/business/apps/a/tasks",
   "POST /api/artifacts/x/revisions","GET /api/strategies","GET /api/strategy-signing-key","GET /api/strategies/s/versions/1.0.0/grant","GET /api/events",
   "GET /api/harness/sessions","POST /api/harness/sessions","POST /api/harness/sessions/s/turns","POST /api/harness/sessions/s/cancel",
   "GET /api/harness/sessions/s/memories","DELETE /api/business/agent-chat/sessions/s","GET /api/v1/agents"}){
   String[] part=route.split(" ");assertFalse(BusinessUserSurface.allowed(part[0],part[1]),route);}
 }

 @Test void objectCollectionsOnlyInTheirBusinessForm(){
  for(String path:new String[]{"/api/data/objects","/api/data/objects/statistic"}){
   assertTrue(BusinessUserSurface.allowed("GET",path,new String[]{"true"}),path);
   assertFalse(BusinessUserSurface.allowed("GET",path,null),path);
   assertFalse(BusinessUserSurface.allowed("GET",path,new String[]{"false"}),path);
   assertFalse(BusinessUserSurface.allowed("GET",path,new String[]{"true","false"}),path);
   assertFalse(BusinessUserSurface.allowed("POST",path,new String[]{"true"}),path);
  }
  for(String path:new String[]{"/api/data/runs","/api/data/packages","/api/data/snapshots","/api/data/audit"})
   assertFalse(BusinessUserSurface.allowed("GET",path,new String[]{"true"}),path);
 }

 @Nested
 @SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:business-surface-only;DB_CLOSE_DELAY=-1",
  "uap.dev-token=business-surface-token","uap.dev-tenant=business-surface","uap.dev-subject=business-surface-user","uap.dev-roles=BUSINESS_USER",
  "uap.local-oidc-enabled=false","uap.service-token=business-surface-service-token","uap.outbox-enabled=false"})
 @AutoConfigureMockMvc
 class BusinessUserOnly {
  @Autowired MockMvc http;
  @MockitoBean RemoteServices remote;
  @Test void buildAndGovernanceEndpointsAreClosed() throws Exception {
   for(var request:new org.springframework.test.web.servlet.RequestBuilder[]{get("/api/packages"),get("/api/data/packages"),get("/api/data/runs"),
    get("/api/runs/any"),get("/api/strategies"),post("/api/snapshots").contentType("application/json").content("{}"),
    post("/api/runs").contentType("application/json").content("{}"),get("/api/harness/sessions"),
    post("/api/harness/sessions").contentType("application/json").content("{}"),post("/api/business/tasks/any/approve").contentType("application/json").content("{}"),
    post("/api/analytics/cards").contentType("application/json").content("{}"),post("/api/collaboration/projects").contentType("application/json").content("{}"),
    post("/api/collaboration/tasks/any/actions").contentType("application/json").content("{}"),
    post("/api/change-requests").contentType("application/json").content("{}"),post("/api/change-requests/any/review").contentType("application/json").content("{}"),
    post("/api/change-templates").contentType("application/json").content("{}"),post("/api/change-evidence").contentType("application/json").content("{}")})
    http.perform(withAuth(request)).andExpect(status().isForbidden()).andExpect(jsonPath("$.code").value("BUSINESS_SURFACE_ONLY"));
  }
  @Test void workbenchEndpointsPassTheGuard() throws Exception {
   http.perform(get("/api/me").header("Authorization",AUTH)).andExpect(status().isOk()).andExpect(jsonPath("$.roles[0]").value("BUSINESS_USER"));
   http.perform(get("/api/business/tasks").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/data/business-tasks").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/business/agent-chat/agents").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/business/agent-chat/sessions").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/analytics/snapshots").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/analytics/cards").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/collaboration/projects").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/change-requests").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/change-templates").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/change-evidence").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/data/objects").param("type","x").header("Authorization",AUTH)).andExpect(status().isForbidden()).andExpect(jsonPath("$.code").value("BUSINESS_SURFACE_ONLY"));
   // The business form passes the guard; the service then rejects the unknown application (not the guard's 403).
   http.perform(get("/api/data/objects").param("business","true").param("packageId","missing").param("version","1.0.0").param("type","x").header("Authorization",AUTH))
    .andExpect(result->assertNotEquals("BUSINESS_SURFACE_ONLY",com.jayway.jsonpath.JsonPath.read(result.getResponse().getContentAsString(),"$.code")));
  }
  org.springframework.test.web.servlet.RequestBuilder withAuth(org.springframework.test.web.servlet.RequestBuilder request){
   return servletContext->{var built=request.buildRequest(servletContext);built.addHeader("Authorization",AUTH);return built;};
  }
 }

 @Nested
 @SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:business-surface-staff;DB_CLOSE_DELAY=-1",
  "uap.dev-token=business-surface-token","uap.dev-tenant=business-surface","uap.dev-subject=business-surface-operator","uap.dev-roles=BUSINESS_USER,OPERATOR",
  "uap.local-oidc-enabled=false","uap.service-token=business-surface-service-token","uap.outbox-enabled=false"})
 @AutoConfigureMockMvc
 class StaffWithBusinessRole {
  @Autowired MockMvc http;
  @MockitoBean RemoteServices remote;
  @Test void staffRolesKeepTheirEndpoints() throws Exception {
   http.perform(get("/api/data/runs").header("Authorization",AUTH)).andExpect(status().isOk());
  }
 }
}
