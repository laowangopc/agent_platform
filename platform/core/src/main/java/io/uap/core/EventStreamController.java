package io.uap.core;
import java.time.Instant;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import jakarta.annotation.PreDestroy;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.http.MediaType;
/** Tenant-scoped audit-backed SSE. Fetch streaming supports bearer authentication. */
@RestController
public class EventStreamController {
 final PlatformService p;final AuditAccessService audit; final ExecutorService executor=Executors.newVirtualThreadPerTaskExecutor();
 final ConcurrentMap<String,AtomicInteger> clients=new ConcurrentHashMap<>(); final AtomicInteger total=new AtomicInteger();
 public EventStreamController(PlatformService p,AuditAccessService a){this.p=p;audit=a;}
 @GetMapping(value="/api/events",produces=MediaType.TEXT_EVENT_STREAM_VALUE)
 public SseEmitter events(@AuthenticationPrincipal Identity who,@RequestHeader(value="Last-Event-ID",required=false)String previous,@RequestParam(required=false)String after,org.springframework.security.core.Authentication authentication){
  java.time.Instant expires=authentication.getCredentials() instanceof org.springframework.security.oauth2.jwt.Jwt jwt?jwt.getExpiresAt():null;p.governance.check(who,"audit.read",null,null); AtomicInteger count=clients.computeIfAbsent(who.tenantId(),k->new AtomicInteger());
  if(count.incrementAndGet()>8){count.decrementAndGet();throw new ApiException(429,"EVENT_STREAM_LIMIT","At most eight concurrent streams per tenant");}
  if(total.incrementAndGet()>128){total.decrementAndGet();count.decrementAndGet();throw new ApiException(429,"EVENT_STREAM_LIMIT","Event stream capacity reached");}
  String[] initial;try{initial=decode(after==null?previous:after);}catch(RuntimeException e){total.decrementAndGet();count.decrementAndGet();throw e;}
  var emitter=new SseEmitter(1800000L);var finished=new AtomicBoolean();
  Runnable release=()->{if(finished.compareAndSet(false,true)){count.decrementAndGet();total.decrementAndGet();}};
  emitter.onCompletion(release);emitter.onTimeout(release);emitter.onError(e->release.run());
  executor.submit(()->{String timestamp=initial[0],eventId=initial[1];int idle=0;try{
   emitter.send(SseEmitter.event().name("connected").data(Map.of("tenantId",who.tenantId(),"replay",after!=null||previous!=null,"scope","tenant-audit")));
   while(!finished.get()){if(expires!=null&&!Instant.now().isBefore(expires))break;p.governance.check(who,"audit.read",null,null);
    var rows=p.db.queryForList("SELECT * FROM audit_events WHERE tenant_id=? AND (created_at>? OR (created_at=? AND id>?)) ORDER BY created_at,id LIMIT 100",who.tenantId(),timestamp,timestamp,eventId);
    for(var row:rows){timestamp=p.text(row,"created_at");eventId=p.text(row,"id");if(!audit.visible(who,row))continue;var data=new LinkedHashMap<String,Object>();data.put("id",eventId);data.put("action",p.text(row,"action_name"));data.put("resourceId",p.text(row,"resource_id"));data.put("subject",p.text(row,"subject_id"));data.put("createdAt",timestamp);data.put("details",p.json.read(p.text(row,"details")));emitter.send(SseEmitter.event().name("audit").id(encode(timestamp,eventId)).data(data));}
    if(rows.isEmpty()&&++idle%10==0)emitter.send(SseEmitter.event().comment("keepalive"));
    if(rows.size()<100)Thread.sleep(1000);
   }
  }catch(Exception e){emitter.complete();}finally{emitter.complete();release.run();}});
  return emitter;
 }
 static String encode(String ts,String id){return Base64.getUrlEncoder().withoutPadding().encodeToString((ts+"|"+id).getBytes(StandardCharsets.UTF_8));}
 static String[] decode(String encoded){if(encoded==null||encoded.isBlank())return new String[]{Instant.now().toString(),""};try{String[] parts=new String(Base64.getUrlDecoder().decode(encoded),StandardCharsets.UTF_8).split("\\|",-1);if(parts.length!=2||parts[1].length()>50)throw new IllegalArgumentException();Instant.parse(parts[0]);return parts;}catch(Exception e){throw ApiException.bad("Invalid SSE replay cursor");}}
 @PreDestroy void close(){executor.shutdownNow();}
}
