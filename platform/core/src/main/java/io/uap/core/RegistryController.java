package io.uap.core;
import java.util.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
@RestController
public class RegistryController {
 @org.springframework.beans.factory.annotation.Autowired EnvironmentBindingService environmentBinding;
 final RegistryService registry;final GovernanceService governance;final PlatformService p;
 public RegistryController(RegistryService r,GovernanceService g,PlatformService p){registry=r;governance=g;this.p=p;}
 @GetMapping("/api/environment-binding") Object currentEnvironment(@AuthenticationPrincipal Identity who){governance.check(who,"registry.read",null,null);return environmentBinding.settings();}
 @GetMapping("/api/projects") Object projects(@AuthenticationPrincipal Identity who){return registry.list(who,"project");}
 @PostMapping("/api/projects") Object project(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> request){return registry.save(who,"project",null,request);}
 @PutMapping("/api/projects/{id}") Object projectUpdate(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> request){return registry.save(who,"project",id,request);}
 @GetMapping("/api/environments") Object environments(@AuthenticationPrincipal Identity who){return registry.list(who,"environment");}
 @PostMapping("/api/environments") Object environment(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> request){return registry.save(who,"environment",null,request);}
 @PutMapping("/api/environments/{id}") Object environmentUpdate(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> request){return registry.save(who,"environment",id,request);}
 @GetMapping("/api/registry/assets") Object assets(@AuthenticationPrincipal Identity who){return registry.list(who,"asset");}
 @PostMapping("/api/registry/assets") Object asset(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> request){return registry.save(who,"asset",null,request);}
 @PutMapping("/api/registry/assets/{id}") Object assetUpdate(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> request){return registry.save(who,"asset",id,request);}
 @GetMapping("/api/environments/{id}/deployments") Object deployments(@AuthenticationPrincipal Identity who,@PathVariable String id){return registry.deployments(who,id);}
 @GetMapping("/api/environments/{id}/deployment-history") Object history(@AuthenticationPrincipal Identity who,@PathVariable String id){return registry.history(who,id);}
 @PostMapping("/api/environments/{id}/deploy") Object deploy(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return registry.deploy(who,id,body,false);}
 @PostMapping("/api/environments/{id}/rollback") Object rollback(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return registry.deploy(who,id,body,true);}
 @GetMapping("/api/policies") Object policies(@AuthenticationPrincipal Identity who){governance.effective(who).require("ADMIN");governance.check(who,"governance.read",null,null);return p.db.queryForList("SELECT * FROM access_policies WHERE tenant_id=?",who.tenantId()).stream().map(row->{var d=p.json.read(p.text(row,"payload"));return Map.of("subject",p.text(row,"subject_id"),"revision",PlatformService.col(row,"revision"),"policy",d);}).toList();}
 @PutMapping("/api/policies") Object policy(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){var result=governance.put(who,Json.required(body,"subject"),body);p.audit(who,"ACCESS_POLICY_UPDATED",Json.required(body,"subject"),Map.of("revision",result.get("revision")));return result;}
}
