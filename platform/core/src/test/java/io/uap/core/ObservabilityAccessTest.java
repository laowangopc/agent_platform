package io.uap.core;

import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;
import org.junit.jupiter.api.Nested;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

/** The gateway lets only platform ADMIN accounts reach Grafana and Jaeger. */
class ObservabilityAccessTest {
 static final String AUTH="Bearer observability-access-token";

 @Nested
 @SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:observability-admin;DB_CLOSE_DELAY=-1",
  "uap.dev-token=observability-access-token","uap.dev-tenant=observability","uap.dev-subject=observability-admin","uap.dev-roles=ADMIN",
  "uap.local-oidc-enabled=false","uap.service-token=observability-service-token","uap.outbox-enabled=false"})
 @AutoConfigureMockMvc
 class Administrator {
  @Autowired MockMvc http;
  @MockitoBean RemoteServices remote;
  @Test void adminPassesWithItsPlatformUserId() throws Exception {
   http.perform(get("/api/observability/access").header("Authorization",AUTH))
    .andExpect(status().isNoContent()).andExpect(header().string("X-UAP-Username","observability-admin"))
    .andExpect(header().string("Cache-Control",org.hamcrest.Matchers.containsString("no-store")));
  }
  @Test void missingTokenIsUnauthenticated() throws Exception {
   http.perform(get("/api/observability/access")).andExpect(status().isUnauthorized());
  }
  @Test void wrongTokenIsUnauthenticated() throws Exception {
   http.perform(get("/api/observability/access").header("Authorization","Bearer not-the-token")).andExpect(status().isUnauthorized());
  }
 }

 @Nested
 @SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:observability-builder;DB_CLOSE_DELAY=-1",
  "uap.dev-token=observability-access-token","uap.dev-tenant=observability","uap.dev-subject=observability-builder","uap.dev-roles=BUILDER,REVIEWER,OPERATOR",
  "uap.local-oidc-enabled=false","uap.service-token=observability-service-token","uap.outbox-enabled=false"})
 @AutoConfigureMockMvc
 class OtherRoles {
  @Autowired MockMvc http;
  @MockitoBean RemoteServices remote;
  @Test void everyOtherRoleIsForbidden() throws Exception {
   http.perform(get("/api/observability/access").header("Authorization",AUTH))
    .andExpect(status().isForbidden()).andExpect(jsonPath("$.code").value("OBSERVABILITY_ACCESS_DENIED"))
    .andExpect(header().doesNotExist("X-UAP-Username"));
  }
 }
}
