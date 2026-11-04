package io.uap.core;
import java.util.Map;
import org.springframework.web.bind.annotation.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
@RestController
@RequestMapping("/api/analytics")
public class AnalyticsController {
 final AnalyticsService analytics;
 public AnalyticsController(AnalyticsService a){analytics=a;}
 @GetMapping("/snapshots") Object snapshots(@AuthenticationPrincipal Identity who){return analytics.snapshots(who);}
 @GetMapping("/catalog") Object catalog(@AuthenticationPrincipal Identity who,@RequestParam String snapshotId){return analytics.catalog(who,snapshotId);}
 @PostMapping("/query") Object query(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return analytics.query(who,body);}
 @GetMapping("/metrics") Object metrics(@AuthenticationPrincipal Identity who,@RequestParam(required=false)String packageId,@RequestParam(required=false)String packageVersion){return analytics.metrics(who,packageId,packageVersion);}
 @PostMapping("/metrics") Object createMetric(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return analytics.createMetric(who,body);}
 @GetMapping("/metrics/{id}/versions/{version}") Object metric(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version){return analytics.metric(who,id,version);}
 @PutMapping("/metrics/{id}/versions/{version}") Object updateMetric(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@RequestBody Map<String,Object> body){return analytics.updateMetric(who,id,version,body);}
 @PostMapping("/metrics/{id}/versions/{version}/publish") Object publishMetric(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@RequestBody Map<String,Object> body){return analytics.publishMetric(who,id,version,body);}
 @GetMapping("/cards") Object cards(@AuthenticationPrincipal Identity who){return analytics.cards(who);}
 @PostMapping("/cards") Object createCard(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return analytics.createCard(who,body);}
 @GetMapping("/cards/{id}") Object card(@AuthenticationPrincipal Identity who,@PathVariable String id){return analytics.card(who,id);}
 @PutMapping("/cards/{id}") Object updateCard(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return analytics.updateCard(who,id,body);}
 @PostMapping("/cards/{id}/execute") Object executeCard(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody(required=false)Map<String,Object> body){return analytics.executeCard(who,id,body==null?Map.of():body);}
}
