package io.uap.core;

import java.util.Map;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
public class CustomerChangeController {
 final CustomerChangeService changes;
 public CustomerChangeController(CustomerChangeService changes){this.changes=changes;}
 @GetMapping("/api/change-templates") Object templates(@AuthenticationPrincipal Identity who){return changes.templates(who);}
 @PostMapping("/api/change-templates") Object template(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> input){return changes.saveTemplate(who,input);}
 @PostMapping("/api/change-templates/{id}/versions/{version}/publish") Object publish(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@RequestBody Map<String,Object> input){return changes.publishTemplate(who,id,version,input);}
 @GetMapping("/api/change-evidence") Object evidence(@AuthenticationPrincipal Identity who){return changes.evidence(who);}
 @PostMapping("/api/change-evidence") Object evidence(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> input){return changes.registerEvidence(who,input);}
 @DeleteMapping("/api/change-evidence/{id}") Object revoke(@AuthenticationPrincipal Identity who,@PathVariable String id){return changes.revokeEvidence(who,id);}
 @GetMapping("/api/change-requests") Object requests(@AuthenticationPrincipal Identity who){return changes.list(who);}
 @PostMapping("/api/change-requests") Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> input){return changes.create(who,input);}
 @GetMapping("/api/change-requests/{id}") Object get(@AuthenticationPrincipal Identity who,@PathVariable String id){return changes.get(who,id);}
 @GetMapping("/api/change-requests/{id}/events") Object events(@AuthenticationPrincipal Identity who,@PathVariable String id){return changes.events(who,id);}
 @PutMapping("/api/change-requests/{id}") Object update(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> input){return changes.update(who,id,input);}
 @PostMapping("/api/change-requests/{id}/submit") Object submit(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> input){return changes.submit(who,id,input);}
 @PostMapping("/api/change-requests/{id}/review") Object review(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> input){return changes.review(who,id,input);}
 @PostMapping("/api/change-requests/{id}/execute") Object execute(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> input){return changes.execute(who,id,input);}
 @PostMapping("/api/change-requests/{id}/reconcile") Object reconcile(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> input){return changes.reconcile(who,id,input);}
}
