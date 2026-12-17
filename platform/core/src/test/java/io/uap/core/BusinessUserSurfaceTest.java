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
   "GET /api/business/agent-chat/sessions/s","POST /api/business/agent-chat/sessions/s/turns","GET /api/business/agent-chat/sessions/s/process"}){
   String[] part=route.split(" ");assertTrue(BusinessUserSurface.allowed(part[0],part[1]),route);}
  for(String route:new String[]{"GET /api/packages","POST /api/packages","GET /api/data/packages","GET /api/data/runs","POST /api/snapshots",
   "POST /api/runs","GET /api/runs/r","GET /api/audit","POST /api/business/tasks/t/approve","POST /api/business/tasks/t/resume",
   "GET /api/business/apps/a/runtime","POST /api/business/apps/a/actions/x/execute","DELETE /api/business/apps/a","GET /api/business/apps/a/tasks",
   "POST /api/artifacts/x/revisions","GET /api/strategies","GET /api/events",
   "GET /api/harness/sessions","POST /api/harness/sessions","POST /api/harness/sessions/s/turns","POST /api/harness/sessions/s/cancel",
   "GET /api/harness/sessions/s/memories","DELETE /api/business/agent-chat/sessions/s","GET /api/v1/agents"}){
   String[] part=route.split(" ");assertFalse(BusinessUserSurface.allowed(part[0],part[1]),route);}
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
    post("/api/harness/sessions").contentType("application/json").content("{}"),post("/api/business/tasks/any/approve").contentType("application/json").content("{}")})
    http.perform(withAuth(request)).andExpect(status().isForbidden()).andExpect(jsonPath("$.code").value("BUSINESS_SURFACE_ONLY"));
  }
  @Test void workbenchEndpointsPassTheGuard() throws Exception {
   http.perform(get("/api/me").header("Authorization",AUTH)).andExpect(status().isOk()).andExpect(jsonPath("$.roles[0]").value("BUSINESS_USER"));
   http.perform(get("/api/business/tasks").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/data/business-tasks").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/business/agent-chat/agents").header("Authorization",AUTH)).andExpect(status().isOk());
   http.perform(get("/api/business/agent-chat/sessions").header("Authorization",AUTH)).andExpect(status().isOk());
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
