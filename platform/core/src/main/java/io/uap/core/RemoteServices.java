package io.uap.core;
import org.springframework.stereotype.Component;
import org.springframework.beans.factory.annotation.Value;
import java.net.URI;
import java.net.http.*;
import java.time.Duration;
import java.util.*;
@Component
public class RemoteServices {
 final String semantic,worker,token; final Json json; final WorkerEndpoints workers;
 // Request budget for semantic engine calls (UAP_SEMANTIC_TIMEOUT_SECONDS, default 90 s); keep it above the engine's own
 // UAP_ENGINE_TIMEOUT_MS so the engine reports ENGINE_TIMEOUT instead of the call being cut. Worker calls keep 90 s.
 final int semanticTimeoutSeconds;
 final HttpClient client=HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(4)).followRedirects(HttpClient.Redirect.NEVER).build();
 // Worker calls use the cluster TLS context when Workers on other hosts are configured (https, mutual TLS).
 final HttpClient workerClient;
 RemoteServices(Json j,String s,String w,String t,int semanticTimeout){this(j,s,new WorkerEndpoints(WorkerEndpoints.parse("",w)),t,semanticTimeout);}
 // Worker calls go to WorkerEndpoints (uap.worker-urls, else uap.worker-url): round-robin, moving on only when no connection could be opened.
 @org.springframework.beans.factory.annotation.Autowired public RemoteServices(Json j,@Value("${uap.semantic-url}")String s,WorkerEndpoints w,@Value("${uap.service-token}")String t,@Value("${uap.semantic-timeout-seconds:90}")int semanticTimeout){json=j;semantic=s;workers=w;worker=w.primary();workerClient=w.secure(HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(4)).followRedirects(HttpClient.Redirect.NEVER)).build();token=t;if(semanticTimeout<1||semanticTimeout>600)throw new IllegalArgumentException("uap.semantic-timeout-seconds must be between 1 and 600");semanticTimeoutSeconds=semanticTimeout;}
 int timeoutSeconds(String base,String path){return path.equals("/harness/execute")?240:base.equals(semantic)?semanticTimeoutSeconds:90;}
 public Map<String,Object> semantic(String path,Map<String,Object> payload){return post(semantic,path,payload);}
 public Map<String,Object> worker(String path,Map<String,Object> payload){return post(worker,path,payload);}
 public Map<String,Object> workerGet(String path){return json.read(new String(send(worker,path,"GET",null,null),java.nio.charset.StandardCharsets.UTF_8));}
 public byte[] workerBytes(String path,Map<String,Object> payload){return send(worker,path,"POST",json.write(payload).getBytes(java.nio.charset.StandardCharsets.UTF_8),"application/json");}
 public Map<String,Object> workerFile(String path,String name,byte[] file,Map<String,String> fields){
  try{String boundary="uap-"+UUID.randomUUID();var out=new java.io.ByteArrayOutputStream();for(var entry:fields.entrySet()){out.write(("--"+boundary+"\r\nContent-Disposition: form-data; name=\""+entry.getKey()+"\"\r\n\r\n"+entry.getValue()+"\r\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));}String safe=name.replaceAll("[^A-Za-z0-9._-]","_");out.write(("--"+boundary+"\r\nContent-Disposition: form-data; name=\"file\"; filename=\""+safe+"\"\r\nContent-Type: application/octet-stream\r\n\r\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));out.write(file);out.write(("\r\n--"+boundary+"--\r\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));return json.read(new String(send(worker,path,"POST",out.toByteArray(),"multipart/form-data; boundary="+boundary),java.nio.charset.StandardCharsets.UTF_8));}catch(ApiException e){throw e;}catch(Exception e){throw new ApiException(503,"UPLOAD_FORWARD_FAILED","Document could not be sent to the extraction service");}
 }
 private byte[] send(String base,String path,String method,byte[] body,String contentType){if(token.isBlank())throw new ApiException(503,"SERVICE_AUTH_UNCONFIGURED","Configure UAP_SERVICE_TOKEN for authenticated internal service calls");try{var response=call(base,target->{var builder=HttpRequest.newBuilder(URI.create(target+path)).timeout(Duration.ofSeconds(90)).header("X-UAP-Service-Token",token);if(contentType!=null)builder.header("Content-Type",contentType);return OutboundTracing.send(clientFor(target),builder.method(method,body==null?HttpRequest.BodyPublishers.noBody():HttpRequest.BodyPublishers.ofByteArray(body)),peer(target),path,HttpResponse.BodyHandlers.ofByteArray());});if(response.statusCode()<200||response.statusCode()>=300)throw rejection(response.statusCode(),new String(response.body(),java.nio.charset.StandardCharsets.UTF_8));return response.body();}catch(ApiException e){throw e;}catch(Exception e){throw new ApiException(503,"SERVICE_UNAVAILABLE","Internal service unavailable or timed out; no successful effect is assumed");}}
 private Map<String,Object> post(String base,String path,Map<String,Object> payload){
  if(token.isBlank())throw new ApiException(503,"SERVICE_AUTH_UNCONFIGURED","Configure UAP_SERVICE_TOKEN for authenticated internal service calls");
  try{String body=json.write(payload);
   var res=call(base,target->OutboundTracing.send(clientFor(target),HttpRequest.newBuilder(URI.create(target+path)).timeout(Duration.ofSeconds(timeoutSeconds(base,path))).header("Content-Type","application/json").header("X-UAP-Service-Token",token).POST(HttpRequest.BodyPublishers.ofString(body)),peer(target),path,HttpResponse.BodyHandlers.ofString()));
   if(res.statusCode()<200||res.statusCode()>=300)throw rejection(res.statusCode(),res.body());
   return path.startsWith("/exchange/jsonld/")?json.readData(res.body()):json.read(res.body());
  }catch(ApiException e){throw e;}catch(Exception e){throw new ApiException(503,"SERVICE_UNAVAILABLE","Internal service unavailable or timed out; no successful effect is assumed");}
 }
 private ApiException rejection(int status,String body){String code="UPSTREAM_FAILURE";try{var error=json.read(body);Object nested=error.get("error");if(nested instanceof Map<?,?>)error=Json.map(nested);String candidate=Json.str(error,"code");if(candidate.matches("[A-Z][A-Z0-9_]{1,79}"))code=candidate;}catch(Exception ignored){}return new ApiException(status>=400&&status<500?status:502,code,"Internal service rejected request (HTTP "+status+")");}
 private <T> T call(String base,WorkerEndpoints.Attempt<T> attempt)throws java.io.IOException,InterruptedException{return base.equals(worker)?workers.call(attempt):attempt.apply(base);}
 HttpClient clientFor(String base){return workers.contains(base)?workerClient:client;}
 String peer(String base){return workers.contains(base)?"uap-worker":base.equals(semantic)?"uap-semantic":"internal";}
 public Map<String,Object> health(String base){try{var b=HttpRequest.newBuilder(URI.create(base+"/health")).timeout(Duration.ofSeconds(3));if(!token.isBlank())b.header("X-UAP-Service-Token",token);var r=OutboundTracing.send(clientFor(base),b.GET(),peer(base),"/health",HttpResponse.BodyHandlers.ofString());if(r.statusCode()!=200)return Map.of("status","UNAVAILABLE","httpStatus",r.statusCode());return Map.of("status","REACHABLE","details",json.read(r.body()));}catch(Exception e){return Map.of("status","UNAVAILABLE","reason","Connection failed or timed out");}}
}
