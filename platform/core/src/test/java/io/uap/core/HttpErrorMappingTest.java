package io.uap.core;

import static org.hamcrest.Matchers.containsString;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.http.MediaType;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;

/** Protocol errors keep their HTTP status and the platform's error body; they are not reported as 500. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:http-error-mapping;DB_CLOSE_DELAY=-1",
 "uap.dev-token=http-error-mapping-token","uap.dev-tenant=http-errors","uap.dev-subject=http-errors-admin","uap.dev-roles=ADMIN",
 "uap.local-oidc-enabled=false","uap.service-token=http-error-mapping-service-token","uap.outbox-enabled=false"})
@AutoConfigureMockMvc
class HttpErrorMappingTest {
 @Autowired MockMvc http;
 @MockitoBean RemoteServices remote;
 static final String AUTH="Bearer http-error-mapping-token";

 @Test void unsupportedMethodIs405WithAllowHeader() throws Exception {
  http.perform(get("/api/users/someone").header("Authorization",AUTH))
   .andExpect(status().isMethodNotAllowed()).andExpect(header().string("Allow",containsString("PUT")))
   .andExpect(jsonPath("$.code").value("METHOD_NOT_ALLOWED")).andExpect(jsonPath("$.requestId").exists());
 }

 @Test void unknownPathIs404() throws Exception {
  http.perform(get("/api/no-such-resource").header("Authorization",AUTH))
   .andExpect(status().isNotFound()).andExpect(jsonPath("$.code").value("NOT_FOUND"));
 }

 @Test void unsupportedContentTypeIs415() throws Exception {
  http.perform(put("/api/users/someone").header("Authorization",AUTH).contentType(MediaType.TEXT_PLAIN).content("x"))
   .andExpect(status().isUnsupportedMediaType()).andExpect(jsonPath("$.code").value("UNSUPPORTED_MEDIA_TYPE"));
 }
}
