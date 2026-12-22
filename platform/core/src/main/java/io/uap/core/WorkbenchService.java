package io.uap.core;

import jakarta.servlet.http.HttpServletRequest;
import java.io.*;
import java.net.URI;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.*;
import java.util.concurrent.*;
import org.springframework.core.env.Environment;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatusCode;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Service;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

/** One authenticated Core boundary; the Python runtime never receives browser JWTs. */
@Service
public class WorkbenchService {
 private final String serviceToken,publicOrigin;
 private final WorkerEndpoints workers;
 private final PlatformUserService users;
 private final HttpClient client;
 private static final int REQUEST_LIMIT=8_000_000;
 private static final long RESPONSE_LIMIT=300L*1024*1024;
 private static final ScheduledExecutorService DEADLINES=Executors.newSingleThreadScheduledExecutor(r->{var thread=new Thread(r,"workbench-stream-deadline");thread.setDaemon(true);return thread;});
 private static final Set<String> REQUEST_HEADERS=Set.of("accept","content-type","last-event-id","mcp-protocol-version","mcp-session-id");
 private static final Set<String> RESPONSE_HEADERS=Set.of("content-type","content-disposition","x-content-sha256","mcp-protocol-version","mcp-session-id","allow","retry-after");
 public WorkbenchService(Environment env,PlatformUserService users,WorkerEndpoints workers){
  this.users=users;this.workers=workers;
  client=workers.secure(HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(Duration.ofSeconds(5)).followRedirects(HttpClient.Redirect.NEVER)).build();
  serviceToken=env.getProperty("uap.service-token","");
  publicOrigin=env.getProperty("UAP_WORKBENCH_PUBLIC_ORIGIN", "").replaceAll("/+$","");
 }
 private static String encoded(String text){return Base64.getUrlEncoder().withoutPadding().encodeToString(text.getBytes(StandardCharsets.UTF_8));}
 private Identity managementIdentity(Identity identity){
  if(identity==null)throw new ApiException(401,"UNAUTHENTICATED","A valid platform account is required");
  users.requireEnabled(identity);identity=users.resolve(identity);identity.require("BUILDER","REVIEWER");return identity;
 }
 private void origin(HttpServletRequest request){
  String supplied=request.getHeader("Origin");
  if(supplied!=null&&!supplied.equals(publicOrigin))throw new ApiException(403,"ORIGIN_REJECTED","Use the current platform workspace");
  try{var uri=URI.create(publicOrigin);if(uri.getHost()==null||!Set.of("http","https").contains(uri.getScheme())||uri.getUserInfo()!=null||uri.getQuery()!=null||uri.getFragment()!=null||!(uri.getPath().isEmpty()||uri.getPath().equals("/")))throw new IllegalArgumentException();}
  catch(RuntimeException e){throw new ApiException(503,"WORKBENCH_UNAVAILABLE","Configure the public workspace origin");}
 }
 public ResponseEntity<StreamingResponseBody> management(HttpServletRequest request,Identity upstream)throws IOException{
  Identity identity=managementIdentity(upstream);String path=request.getRequestURI();
  if(!path.startsWith("/api/workbench/"))throw ApiException.missing();
  String suffix=path.substring("/api/workbench/".length());
  if(suffix.isBlank()||suffix.contains("..")||suffix.contains("\\"))throw ApiException.missing();
  return proxy(request,"/internal/workbench/manage/"+suffix,identity);
 }
 public ResponseEntity<StreamingResponseBody> external(HttpServletRequest request)throws IOException{
  var route=WorkbenchPaths.publicRoute(request.getRequestURI());if(route==null)throw ApiException.missing();
  return proxy(request,"/internal/workbench/public/"+route.tenantKey()+route.path(),null);
 }
 private HttpRequest.Builder builder(HttpServletRequest request,URI target,Identity identity,byte[] body){
  var builder=HttpRequest.newBuilder(target).timeout(Duration.ofSeconds(600)).header("X-UAP-Service-Token",serviceToken)
   .header("X-UAP-Workbench-Mode",identity==null?"public":"management");
  for(String name:REQUEST_HEADERS){String value=request.getHeader(name);if(value!=null)builder.header(name,value);}
  if(request.getHeader("Origin")!=null)builder.header("Origin",publicOrigin);
  if(identity!=null){builder.header("X-UAP-Tenant",encoded(identity.tenantId())).header("X-UAP-Subject",encoded(identity.subject())).header("X-UAP-Roles",String.join(",",identity.roles()));}
  else{String authorization=request.getHeader("Authorization");if(authorization!=null)builder.header("Authorization",authorization);}
  return builder.method(request.getMethod(),body.length==0?HttpRequest.BodyPublishers.noBody():HttpRequest.BodyPublishers.ofByteArray(body));
 }
 private ResponseEntity<StreamingResponseBody> proxy(HttpServletRequest request,String path,Identity identity)throws IOException{
  origin(request);if(serviceToken.isBlank())throw new ApiException(503,"WORKBENCH_UNAVAILABLE","Internal service identity is not configured");
  long declared=request.getContentLengthLong();if(declared>REQUEST_LIMIT)throw new ApiException(413,"REQUEST_TOO_LARGE","Request exceeds workspace size limit");
  byte[] body=request.getInputStream().readNBytes(REQUEST_LIMIT+1);if(body.length>REQUEST_LIMIT)throw new ApiException(413,"REQUEST_TOO_LARGE","Request exceeds workspace size limit");
  String query=request.getQueryString();String target=path+(query==null?"":"?"+query);
  try{URI.create(workers.primary()+target);}
  catch(RuntimeException error){throw new ApiException(400,"BAD_REQUEST","Invalid request path");}
  HttpResponse<InputStream> upstream;
  // Any Worker serves the workspace (shared state database and files); the next one is tried only when no connection opened.
  try{upstream=workers.call(base->OutboundTracing.send(client,builder(request,URI.create(base+target),identity,body),"uap-worker",path,HttpResponse.BodyHandlers.ofInputStream()));}
  catch(InterruptedException error){Thread.currentThread().interrupt();throw new ApiException(503,"WORKBENCH_UNAVAILABLE","Workspace request was interrupted");}
  catch(IOException error){throw new ApiException(503,"WORKBENCH_UNAVAILABLE","Workspace runtime is temporarily unavailable");}
  var deadline=DEADLINES.schedule(()->{try{upstream.body().close();}catch(IOException ignored){}},600,TimeUnit.SECONDS);
  var headers=new HttpHeaders();headers.setCacheControl("no-store");headers.set("X-Content-Type-Options","nosniff");headers.set("Referrer-Policy","no-referrer");
  for(String name:RESPONSE_HEADERS)upstream.headers().firstValue(name).ifPresent(value->headers.set(name,value));
  // Closing the upstream body on client disconnect cancels its stream; detached runs remain queryable.
  StreamingResponseBody response=output->{if(request.isAsyncStarted())request.getAsyncContext().setTimeout(600_000L);try(InputStream input=upstream.body()){
    byte[] buffer=new byte[64*1024];long count=0;int read;
    while((read=input.read(buffer))!=-1){count+=read;if(count>RESPONSE_LIMIT)throw new IOException("Workspace response size limit exceeded");output.write(buffer,0,read);output.flush();}
   }finally{deadline.cancel(false);}};
  return new ResponseEntity<>(response,headers,HttpStatusCode.valueOf(upstream.statusCode()));
 }
}
