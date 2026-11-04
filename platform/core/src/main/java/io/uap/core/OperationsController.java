package io.uap.core;

import static io.uap.core.Json.*;
import java.time.*;
import java.util.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** Tenant-scoped operational aggregates never include prompts or customer values. */
@RestController
public class OperationsController {
 final PlatformService p;final GovernanceService governance;
 public OperationsController(PlatformService p,GovernanceService governance){this.p=p;this.governance=governance;}
 @org.springframework.beans.factory.annotation.Autowired RuntimeSafetyService safety;
 @GetMapping("/api/operations/write-freeze") Object freeze(@AuthenticationPrincipal Identity who){return safety.get(who);}
 @PostMapping("/api/operations/write-freeze") Object freeze(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return safety.update(who,body);}
 @GetMapping("/api/operations/metrics") public Map<String,Object> metrics(@AuthenticationPrincipal Identity who){
  governance.effective(who).require("ADMIN");governance.check(who,"operations.read",null,null);
  var statuses=new TreeMap<String,Long>();for(var row:p.db.queryForList("SELECT status,COUNT(*) AS amount FROM agent_runs WHERE tenant_id=? GROUP BY status",who.tenantId()))statuses.put(p.text(row,"status"),((Number)PlatformService.col(row,"amount")).longValue());
  var queue=new TreeMap<String,Long>();for(var row:p.db.queryForList("SELECT state,COUNT(*) AS amount FROM execution_jobs WHERE tenant_id=? GROUP BY state",who.tenantId()))queue.put(p.text(row,"state"),((Number)PlatformService.col(row,"amount")).longValue());
  var latencies=new ArrayList<Long>();long tokens=0,modelCalls=0;
  var rows=p.db.queryForList("SELECT status,created_at,updated_at,result_payload FROM agent_runs WHERE tenant_id=? ORDER BY updated_at DESC LIMIT 500",who.tenantId());
  for(var row:rows){if(!Set.of("CREATED","RUNNING","WAITING_APPROVAL","PAUSED","APPROVED").contains(p.text(row,"status")))try{latencies.add(Duration.between(Instant.parse(p.text(row,"created_at")),Instant.parse(p.text(row,"updated_at"))).toMillis());}catch(Exception ignored){}
   var evidence=map(p.json.read(p.text(row,"result_payload")).get("evidence"));var routes=new ArrayList<>(list(evidence.get("modelRoutes")));if(evidence.get("modelRoute") instanceof Map<?,?>)routes.add(map(evidence.get("modelRoute")));
   for(var route:routes){modelCalls++;Object used=route.get("budgetTokens");if(used instanceof Number n)tokens+=n.longValue();}
  }
  latencies.sort(Long::compareTo);var latency=new LinkedHashMap<String,Object>();latency.put("sampleCount",latencies.size());if(!latencies.isEmpty())for(double quantile:List.of(.5,.95,.99))latency.put("p"+(int)(quantile*100),latencies.get(Math.min(latencies.size()-1,(int)Math.ceil(latencies.size()*quantile)-1)));
  p.audit(who,"OPERATIONS_METRICS_READ",who.tenantId(),Map.of("sampleLimit",500));
  return Map.of("generatedAt",PlatformService.now(),"runStates",statuses,"queueStates",queue,"unknownEffects",statuses.getOrDefault("UNKNOWN_EFFECT",0L),"submissionToTerminalLatencyMs",latency,"modelCallsInSample",modelCalls,"modelTokensInSample",tokens,"sampleLimit",500,"sampleSize",rows.size(),"scope","Current tenant; persisted records; latency includes queue and human waiting time");
 }
}
