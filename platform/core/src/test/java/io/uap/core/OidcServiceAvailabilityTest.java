package io.uap.core;

import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;
import java.time.Instant;
import java.util.List;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.security.oauth2.jwt.*;

/** A valid signed identity must not become an expired-login error when its directory is unavailable. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:oidc-availability;DB_CLOSE_DELAY=-1","uap.local-oidc-enabled=true","uap.local-oidc-issuer=http://localhost:8180/realms/uap","uap.outbox-enabled=false"})
@AutoConfigureMockMvc
class OidcServiceAvailabilityTest {
 @Autowired MockMvc http;
 @MockitoBean JwtDecoder decoder;
 @MockitoBean PlatformUserService users;
 @MockitoBean RemoteServices remote;
 @Test void unavailableIdentityDirectoryReturns503WithoutLeakingDetails()throws Exception{
  var jwt=Jwt.withTokenValue("valid-test-token").header("alg","RS256").issuer("http://localhost:8180/realms/uap").subject("reader").audience(List.of("uap-core")).claim("tenant_id","tenant").claim("roles",List.of("READER")).issuedAt(Instant.now()).expiresAt(Instant.now().plusSeconds(300)).build();
  when(decoder.decode("valid-test-token")).thenReturn(jwt);when(users.ensure(any())).thenThrow(new org.springframework.jdbc.CannotGetJdbcConnectionException("private database detail"));
  http.perform(get("/api/me").header("Authorization","Bearer valid-test-token")).andExpect(status().isServiceUnavailable()).andExpect(jsonPath("$.code").value("SERVICE_UNAVAILABLE")).andExpect(jsonPath("$.message").value("Identity store is temporarily unavailable"));
 }
 @Test void invalidCredentialsStillReturn401()throws Exception{
  when(decoder.decode("invalid-test-token")).thenThrow(new BadJwtException("Invalid fixture signature"));
  http.perform(get("/api/me").header("Authorization","Bearer invalid-test-token")).andExpect(status().isUnauthorized());verifyNoInteractions(users);
 }
}
