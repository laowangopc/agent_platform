package io.uap.core;
import java.util.*;
import org.springframework.web.bind.annotation.*;
@RestController
public class InternalExecutionController {
 @org.springframework.beans.factory.annotation.Autowired DraftService drafts;
 final ExecutionAuthorizationService auth;final CapabilityResolver capabilities;
 public InternalExecutionController(ExecutionAuthorizationService a,CapabilityResolver c){auth=a;capabilities=c;}
 @PostMapping("/api/internal/executions/{id}/authorize") Object authorize(@PathVariable String id,@RequestBody Map<String,Object> request){return auth.authorize(id,request);}
 @PostMapping("/api/internal/executions/{id}/ontology-query") Object ontologyQuery(@PathVariable String id,@RequestBody Map<String,Object> request){return auth.ontologyQuery(id,request);}
 @PostMapping("/api/internal/executions/{id}/document-draft") Object documentDraft(@PathVariable String id,@RequestBody Map<String,Object> request){return drafts.binding(id,request);}
 @GetMapping("/api/internal/executions/{id}/capabilities/{tool}") Object capability(@PathVariable String id,@PathVariable String tool,@RequestParam String tenantId,@RequestParam String subject){return capabilities.resolve(id,tool,tenantId,subject);}
}
