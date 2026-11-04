package io.uap.core;
import java.util.Map;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
public class OntologyBundleController {
 final OntologyBundleService bundles;
 public OntologyBundleController(OntologyBundleService b){bundles=b;}
 @GetMapping("/api/ontology-bundles") Object list(@AuthenticationPrincipal Identity who){return bundles.list(who);}
 @PostMapping("/api/ontology-bundles") Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return bundles.create(who,body);}
 @GetMapping("/api/ontology-bundles/{id}") Object get(@AuthenticationPrincipal Identity who,@PathVariable String id){return bundles.get(who,id);}
 @PostMapping("/api/ontology-bundles/{id}/versions") Object version(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return bundles.newVersion(who,id,body);}
 @GetMapping("/api/ontology-bundles/{id}/versions/{version}") Object version(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version){return bundles.getVersion(who,id,version);}
 @PutMapping("/api/ontology-bundles/{id}/versions/{version}") Object update(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@RequestBody Map<String,Object> body){return bundles.update(who,id,version,body);}
 @PostMapping("/api/ontology-bundles/{id}/versions/{version}/validate") Object validate(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@RequestBody Map<String,Object> body){return bundles.validate(who,id,version,body);}
 @PostMapping("/api/ontology-bundles/{id}/versions/{version}/{operation:submit|review|deprecate|retire}") Object transition(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@PathVariable String operation,@RequestBody Map<String,Object> body){return bundles.transition(who,id,version,operation,body);}
 @GetMapping("/api/ontology-bundles/{id}/usage") Object usage(@AuthenticationPrincipal Identity who,@PathVariable String id){return bundles.usage(who,id);}
 @PostMapping("/api/ontology-bundles/{id}/versions/{version}/queries/{queryId}") Object query(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@PathVariable String queryId,@RequestBody Map<String,Object> body){return bundles.bundleQuery(who,id,version,queryId,body);}
 @PostMapping("/api/packages/{id}/versions/{version}/ontology/queries/{queryId}") Object packageQuery(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@PathVariable String queryId,@RequestBody Map<String,Object> body){return bundles.packageQuery(who,id,version,queryId,body);}
 @PostMapping("/api/packages/{id}/versions/{version}/ontology/{operation:classify|satisfiable}") Object reason(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@PathVariable String operation,@RequestBody Map<String,Object> body){return bundles.reason(who,id,version,operation,body);}
}
