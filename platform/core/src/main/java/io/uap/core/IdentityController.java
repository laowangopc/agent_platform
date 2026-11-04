package io.uap.core;

import java.util.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** User directory and tenant membership administration. No password endpoint exists here. */
@RestController
public class IdentityController {
 final PlatformUserService users;
 final GovernanceService governance;
 final PlatformService platform;
 public IdentityController(PlatformUserService u,GovernanceService g,PlatformService p){users=u;governance=g;platform=p;}

 @GetMapping("/api/users") Object users(@AuthenticationPrincipal Identity who){governance.effective(who).require("ADMIN");governance.check(who,"governance.read",null,null);return users.list(who);}
 @PostMapping("/api/users") Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){governance.effective(who).require("ADMIN");governance.check(who,"governance.write",null,null);var result=users.create(who,body);var details=new LinkedHashMap<String,Object>();details.put("roles",result.getOrDefault("roles",List.of()));details.put("identities",result.getOrDefault("identities",List.of()));platform.audit(who,"PLATFORM_USER_CREATED",Objects.toString(result.get("subject")),details);return result;}
 @PutMapping("/api/users/{subject}") Object update(@AuthenticationPrincipal Identity who,@PathVariable String subject,@RequestBody Map<String,Object> body){governance.effective(who).require("ADMIN");governance.check(who,"governance.write",null,null);var result=users.update(who,subject,body);platform.audit(who,"PLATFORM_USER_UPDATED",subject,Map.of("revision",result.get("revision")));return result;}
 @PostMapping("/api/users/{subject}/identities") Object bind(@AuthenticationPrincipal Identity who,@PathVariable String subject,@RequestBody Map<String,Object> body){governance.effective(who).require("ADMIN");governance.check(who,"governance.write",null,null);var result=users.bind(who,subject,body);var details=new LinkedHashMap<String,Object>();details.put("issuer",Objects.toString(body.get("issuer"),""));details.put("externalSubject",Objects.toString(body.get("externalSubject"),""));platform.audit(who,"PLATFORM_IDENTITY_BOUND",subject,details);return result;}
}
