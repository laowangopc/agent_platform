package io.uap.core;
import java.util.Map;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
public class DomainAssetController {
 final DomainAssetService service;
 public DomainAssetController(DomainAssetService s){service=s;}
 String kind(String family){return family.equals("domain-profiles")?"profile":"mapping";}
 @GetMapping("/api/{family:domain-profiles|semantic-mappings}") Object list(@AuthenticationPrincipal Identity who,@PathVariable String family){return service.list(who,kind(family));}
 @PostMapping("/api/{family:domain-profiles|semantic-mappings}") Object create(@AuthenticationPrincipal Identity who,@PathVariable String family,@RequestBody Map<String,Object> body){return service.create(who,kind(family),body);}
 @GetMapping("/api/{family:domain-profiles|semantic-mappings}/{id}") Object get(@AuthenticationPrincipal Identity who,@PathVariable String family,@PathVariable String id){return service.get(who,kind(family),id);}
 @GetMapping("/api/{family:domain-profiles|semantic-mappings}/{id}/versions/{version}") Object version(@AuthenticationPrincipal Identity who,@PathVariable String family,@PathVariable String id,@PathVariable String version){return service.getVersion(who,kind(family),id,version);}
 @PostMapping("/api/{family:domain-profiles|semantic-mappings}/{id}/versions") Object version(@AuthenticationPrincipal Identity who,@PathVariable String family,@PathVariable String id,@RequestBody Map<String,Object> body){return service.newVersion(who,kind(family),id,body);}
 @PutMapping("/api/{family:domain-profiles|semantic-mappings}/{id}/versions/{version}") Object update(@AuthenticationPrincipal Identity who,@PathVariable String family,@PathVariable String id,@PathVariable String version,@RequestBody Map<String,Object> body){return service.update(who,kind(family),id,version,body);}
 @PostMapping("/api/{family:domain-profiles|semantic-mappings}/{id}/versions/{version}/validate") Object validate(@AuthenticationPrincipal Identity who,@PathVariable String family,@PathVariable String id,@PathVariable String version,@RequestBody Map<String,Object> body){return service.validate(who,kind(family),id,version,body);}
 @PostMapping("/api/{family:domain-profiles|semantic-mappings}/{id}/versions/{version}/{operation:submit-review|submit|review|deprecate|retire}") Object transition(@AuthenticationPrincipal Identity who,@PathVariable String family,@PathVariable String id,@PathVariable String version,@PathVariable String operation,@RequestBody Map<String,Object> body){return service.transition(who,kind(family),id,version,operation,body);}
 @GetMapping("/api/{family:domain-profiles|semantic-mappings}/{id}/{usage:impact|usage}") Object impact(@AuthenticationPrincipal Identity who,@PathVariable String family,@PathVariable String id){return service.impact(who,kind(family),id);}
}
