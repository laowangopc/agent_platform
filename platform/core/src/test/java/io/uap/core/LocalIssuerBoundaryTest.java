package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;
import org.junit.jupiter.api.Test;

/** Deferred configuration cases; does not create a decoder or perform a network call. */
class LocalIssuerBoundaryTest {
 @Test void validHttpsAndActualLoopbackIssuersRemainSupported(){
  for(String issuer:new String[]{"https://identity.example.test/realm","http://localhost:8180/realms/uap","http://127.0.0.1:8180/realms/uap","http://127.0.0.10/realm","http://[::1]:8180/realm"})assertEquals(issuer,SecurityConfiguration.localIssuer(issuer));
  assertEquals("https://identity.example.test/realm",SecurityConfiguration.localIssuer("https://identity.example.test/realm/"));
 }
 @Test void lookalikeHostsAndAmbiguousAddressesCannotUseTheLoopbackException(){
  for(String issuer:new String[]{"http://localhost.attacker.example/realm","http://127.0.0.1.attacker.example/realm","http://localhost@attacker.example/realm","http://user:password@localhost/realm","http://localhost/realm?issuer=other","http://localhost/realm#fragment","http://127.256.0.1/realm","file:///realm","https://identity.example.test:0/realm"})assertThrows(IllegalStateException.class,()->SecurityConfiguration.localIssuer(issuer));
 }
}
