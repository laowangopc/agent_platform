package io.uap.core;
import java.util.Map;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
@RestController
public class PackageAssemblyController {
 final PackageAssemblyService service;
 public PackageAssemblyController(PackageAssemblyService s){service=s;}
 @GetMapping("/api/package-assemblies") Object list(@AuthenticationPrincipal Identity who){return service.list(who);}
 @PostMapping("/api/package-assemblies") Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return service.create(who,body);}
 @GetMapping("/api/package-assemblies/{id}") Object get(@AuthenticationPrincipal Identity who,@PathVariable String id){return service.get(who,id);}
 @GetMapping("/api/package-assemblies/{id}/source-application") Object source(@AuthenticationPrincipal Identity who,@PathVariable String id){return service.sourceApplication(who,id);}
 @PostMapping("/api/package-assemblies/{id}/preview") Object preview(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return service.preview(who,id,body);}
 @PostMapping("/api/package-assemblies/{id}/seal") Object seal(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return service.seal(who,id,body);}
 @PostMapping("/api/package-assemblies/{id}/evaluate") Object evaluate(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return service.evaluate(who,id,body);}
 @PostMapping("/api/package-assemblies/{id}/publish") Object publish(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return service.publish(who,id,body);}
}
