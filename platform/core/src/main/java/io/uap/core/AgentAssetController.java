package io.uap.core;

import java.util.Map;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
public class AgentAssetController {
    final AgentAssetService assets;
    public AgentAssetController(AgentAssetService assets) { this.assets = assets; }
    Identity access(Identity who) { assets.governance.effective(who).require("BUILDER", "REVIEWER"); return who; }
    @GetMapping("/api/agent-assets") Object list(@AuthenticationPrincipal Identity who) { return assets.list(access(who)); }
    @PostMapping("/api/agent-assets") Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body) { return assets.create(access(who),body); }
    @GetMapping("/api/agent-assets/{id}") Object get(@AuthenticationPrincipal Identity who,@PathVariable String id) { return assets.get(access(who),id); }
    @PostMapping("/api/agent-assets/{id}/versions") Object version(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body) { return assets.newVersion(access(who),id,body); }
    @GetMapping("/api/agent-assets/{id}/versions/{version}") Object getVersion(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version) { return assets.getVersion(access(who),id,version); }
    @PutMapping("/api/agent-assets/{id}/versions/{version}") Object update(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@RequestBody Map<String,Object> body) { return assets.update(access(who),id,version,body); }
    @PostMapping("/api/agent-assets/{id}/versions/{version}/{operation:submit|review|deprecate|retire}") Object transition(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@PathVariable String operation,@RequestBody Map<String,Object> body) { return assets.transition(access(who),id,version,operation,body); }
    @GetMapping("/api/agent-assets/{id}/versions/{version}/evaluations") Object evaluations(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version) { return assets.evaluations(access(who),id,version); }
    @PostMapping("/api/agent-assets/{id}/versions/{version}/evaluations") Object evaluate(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@RequestBody Map<String,Object> body) { return assets.evaluate(access(who),id,version,body); }
    @GetMapping("/api/agent-assets/{id}/versions/{version}/export") Object export(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version) { return assets.export(access(who),id,version); }
    @GetMapping("/api/agent-assets/{id}/usage") Object usage(@AuthenticationPrincipal Identity who,@PathVariable String id) { return assets.usage(access(who),id); }
}
