package io.uap.core;
import java.util.*;
import static io.uap.core.Json.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Component;
import org.springframework.scheduling.annotation.Scheduled;
@Component
public class OutboxProjector {
 final PlatformService p;final boolean enabled;
 public OutboxProjector(PlatformService p,@Value("${uap.outbox-enabled}")boolean enabled){this.p=p;this.enabled=enabled;}
 @Scheduled(fixedDelayString="${UAP_OUTBOX_DELAY_MS:15000}",initialDelayString="${UAP_OUTBOX_INITIAL_DELAY_MS:15000}")
 public void project(){if(!enabled)return;var events=p.db.queryForList("SELECT * FROM projection_outbox WHERE status IN ('PENDING','RETRY') AND attempts<5 ORDER BY created_at LIMIT 50");var groups=new LinkedHashMap<String,Map<String,Object>>();for(var e:events)groups.put(p.text(e,"tenant_id")+"/"+p.text(e,"package_id")+"/"+p.text(e,"package_version"),e);
  for(var group:groups.values()){var identity=new Identity(p.text(group,"tenant_id"),"system:outbox",Set.of("ADMIN"));String packageId=p.text(group,"package_id"),version=p.text(group,"package_version");try{var snap=p.createSnapshot(identity,packageId,version);if(!str(snap,"status").equals("READY"))throw new IllegalStateException("Projection snapshot unavailable");var watermarks=map(snap.get("sourceWatermarks"));for(var event:events){if(!p.text(event,"tenant_id").equals(identity.tenantId())||!p.text(event,"package_id").equals(packageId)||!p.text(event,"package_version").equals(version))continue;String type=p.text(event,"object_type"),oid=p.text(event,"object_id");long rev=((Number)PlatformService.col(event,"revision")).longValue();Object watermark=watermarks.get(type+"/"+oid);boolean tombstone=watermark==null;boolean included=tombstone||(watermark instanceof Number&&((Number)watermark).longValue()>=rev);if(included){p.tx.execute(s->{p.db.update("UPDATE projection_outbox SET status='PROJECTED',last_error=NULL WHERE id=? AND status IN ('PENDING','RETRY')",p.text(event,"id"));p.db.update("UPDATE business_objects SET projection_status='PROJECTED' WHERE tenant_id=? AND package_id=? AND package_version=? AND object_type=? AND object_id=? AND revision=?",identity.tenantId(),packageId,version,type,oid,rev);return null;});}}}catch(Exception e){for(var event:events)if(p.text(event,"tenant_id").equals(identity.tenantId())&&p.text(event,"package_id").equals(packageId)&&p.text(event,"package_version").equals(version))p.db.update("UPDATE projection_outbox SET status='RETRY',attempts=attempts+1,last_error='SEMANTIC_PROJECTION_UNAVAILABLE' WHERE id=?",p.text(event,"id"));}}
 }
}
