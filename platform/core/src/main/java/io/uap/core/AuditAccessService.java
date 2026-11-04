package io.uap.core;
import static io.uap.core.Json.*;
import java.util.*;
import org.springframework.stereotype.Service;
@Service
public class AuditAccessService {
 final PlatformService p;final RunService runs;
 @org.springframework.beans.factory.annotation.Autowired org.springframework.beans.factory.ObjectProvider<AnalyticsService> analytics;
 @org.springframework.beans.factory.annotation.Autowired org.springframework.beans.factory.ObjectProvider<ScheduleService> schedules;
 public AuditAccessService(PlatformService p,RunService r){this.p=p;runs=r;}
 boolean enhancementVisible(Identity who,Map<String,Object> row,String action,String resource){
  if(!who.tenantId().equals(p.text(row,"tenant_id")))return false;
  try{
   String payload=p.text(row,"details");if(payload.isBlank())return false;var details=p.json.read(payload);
   if(action.equals("ANALYTICS_QUERY_EXECUTED"))return who.subject().equals(p.text(row,"subject_id"))&&analytics.getObject().auditQueryVisible(who,resource,details);
   if(Set.of("ANALYTICS_CARD_CREATED","ANALYTICS_CARD_UPDATED").contains(action)){analytics.getObject().card(who,resource);return true;}
   if(Set.of("ANALYTICS_METRIC_CREATED","ANALYTICS_METRIC_UPDATED","ANALYTICS_METRIC_PUBLISHED").contains(action)){
    int separator=resource.lastIndexOf('@');if(separator<=0||separator==resource.length()-1)return false;analytics.getObject().metric(who,resource.substring(0,separator),resource.substring(separator+1));return true;
   }
   if(action.startsWith("SCHEDULE_")){
    schedules.getObject().checked(who,resource,false);
    // Earlier schedule revisions can name an earlier source. Current access to
    // the schedule must not reveal a now-forbidden historical source binding.
    if(details.containsKey("packageId"))p.governance.check(who,"package.read",str(details,"packageId"),null);
    if(details.containsKey("snapshotId"))p.snapshot(who,str(details,"snapshotId"));
    return true;
   }
   return false;
  }catch(ApiException denied){if(Set.of(400,403,404,409,422).contains(denied.status))return false;throw denied;}
 }
 public boolean visible(Identity who,Map<String,Object> row){try{var policy=p.governance.check(who,"audit.read",null,null);String action=p.text(row,"action_name"),resource=p.text(row,"resource_id");if(action.startsWith("ANALYTICS_")||action.startsWith("SCHEDULE_"))return enhancementVisible(who,row,action,resource);if(action.startsWith("RUN_")||action.startsWith("WORKFLOW_")){runs.row(who,resource);return true;}if(action.startsWith("ARTIFACT_")){runs.artifact(who,resource);return true;}if(action.startsWith("SNAPSHOT_")||action.startsWith("SEMANTIC_")){p.snapshot(who,resource);return true;}if(action.startsWith("OBJECT_")){String[] pieces=resource.split(":",4);if(pieces.length!=4)return false;p.governance.object(who,"data.read",pieces[0],pieces[2],pieces[3]);return true;}if(action.startsWith("PACKAGE_")&&!action.startsWith("PACKAGE_DEPLOY")){String[] pieces=resource.split(":",2);if(pieces.length!=2)return false;p.packageRow(who,pieces[0],pieces[1]);return true;}if(action.startsWith("MAPPING_")){var sync=p.one("SELECT * FROM source_syncs WHERE id=? AND tenant_id=?",resource,who.tenantId());p.governance.check(who,"mapping.read",p.text(sync,"package_id"),null);if(policy.containsKey("objectIds")||policy.containsKey("objectTypes"))return false;return true;}if(action.startsWith("CONNECTION_")){var connection=p.one("SELECT * FROM data_connections WHERE id=? AND tenant_id=?",resource,who.tenantId());return p.text(connection,"owner_subject").equals(who.subject())||p.text(connection,"scope").equals("shared");}if(action.startsWith("KNOWLEDGE_")){var doc=p.one("SELECT * FROM knowledge_documents WHERE id=? AND tenant_id=?",resource,who.tenantId());p.governance.check(who,"knowledge.read",p.text(doc,"dataset_id").equals("default")?null:p.text(doc,"dataset_id"),null);return p.text(doc,"owner_subject").equals(who.subject())||p.text(doc,"scope").equals("shared");}return p.governance.effective(who).roles().contains("ADMIN")&&!policy.containsKey("packageIds")&&!policy.containsKey("objectIds")&&!policy.containsKey("objectTypes");}catch(ApiException e){if(e.status==403||e.status==404)return false;throw e;}}
 public List<Map<String,Object>> list(Identity who){p.governance.effective(who).require("BUILDER","REVIEWER");p.governance.check(who,"audit.read",null,null);return p.db.queryForList("SELECT * FROM audit_events WHERE tenant_id=? ORDER BY created_at DESC LIMIT 500",who.tenantId()).stream().filter(row->visible(who,row)).map(p::lower).toList();}
}
