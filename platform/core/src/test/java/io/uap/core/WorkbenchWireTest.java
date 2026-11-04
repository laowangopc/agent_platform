package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;
import com.sun.net.httpserver.HttpServer;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.AfterAll;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** TEST_ONLY: actual Tomcat framing, actual developer filter and a local Worker stand-in. */
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties={
 "spring.datasource.url=jdbc:h2:mem:workbench-wire;DB_CLOSE_DELAY=-1",
 "spring.profiles.active=local","uap.local-oidc-enabled=false","uap.outbox-enabled=false",
 "uap.dev-token=TEST_ONLY_WIRE_DEVELOPER_TOKEN","uap.dev-subject=TEST_ONLY-wire-admin",
 "uap.dev-tenant=TEST_ONLY-tenant","uap.dev-roles=ADMIN","uap.service-token=TEST_ONLY_WIRE_SERVICE_TOKEN",
 "uap.allowed-origins=http://127.0.0.1:15173","UAP_WORKBENCH_PUBLIC_ORIGIN=http://127.0.0.1:15173"})
class WorkbenchWireTest {
 @LocalServerPort int port;
 @MockitoBean RemoteServices remote;
 static HttpServer worker;
 static final AtomicReference<String> upgrade=new AtomicReference<>();
 static final AtomicReference<String> forwardedAuthorization=new AtomicReference<>();
 static final byte[] PAYLOAD=("{\"source\":\"TEST_ONLY\",\"text\":\""+"TEST_ONLY_中文".repeat(25000)+"\"}").getBytes(StandardCharsets.UTF_8);
 @DynamicPropertySource static void worker(DynamicPropertyRegistry registry)throws Exception{
  worker=HttpServer.create(new InetSocketAddress("127.0.0.1",0),0);
  worker.createContext("/internal/workbench/manage/overview",exchange->{
   upgrade.set(exchange.getRequestHeaders().getFirst("Upgrade"));
   forwardedAuthorization.set(exchange.getRequestHeaders().getFirst("Authorization"));
   exchange.getRequestBody().readAllBytes();
   exchange.getResponseHeaders().set("Content-Type","application/json");
   exchange.sendResponseHeaders(200,PAYLOAD.length);
   exchange.getResponseBody().write(PAYLOAD);exchange.close();
  });worker.start();registry.add("uap.worker-url",()->"http://127.0.0.1:"+worker.getAddress().getPort());
 }
 @AfterAll static void stop(){if(worker!=null)worker.stop(0);}
 static String sha(byte[] value)throws Exception{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(value));}
 @Test void actualDeveloperAuthenticatedLargeResponseHasCompleteHttpEndWithoutSession()throws Exception{
  var connection=(HttpURLConnection)new URI("http://127.0.0.1:"+port+"/api/workbench/overview").toURL().openConnection();
  connection.setConnectTimeout(3000);connection.setReadTimeout(7000);
  connection.setRequestProperty("Authorization","Bearer TEST_ONLY_WIRE_DEVELOPER_TOKEN");
  try{
   assertEquals(200,connection.getResponseCode());
   byte[] received;try(var input=connection.getInputStream()){received=input.readAllBytes();}
   assertEquals(PAYLOAD.length,received.length);assertEquals(sha(PAYLOAD),sha(received));
   assertNull(connection.getHeaderField("Set-Cookie"),"Authentication must stay request scoped");
   assertNull(upgrade.get(),"Internal Worker transport must not send h2c upgrades");
   assertNull(forwardedAuthorization.get(),"Browser credentials must not reach the Worker");
  }finally{connection.disconnect();}
 }
}
