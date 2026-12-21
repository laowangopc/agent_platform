package io.uap.core;

import java.util.Map;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/** Ranking strategy registry: register, submit, independent review (signs), retire, activate, roll back. */
@RestController
public class StrategyRegistryController {
    final StrategyRegistryService strategies;
    public StrategyRegistryController(StrategyRegistryService strategies) { this.strategies = strategies; }
    @GetMapping("/api/strategies") Object list(@AuthenticationPrincipal Identity who) { return strategies.list(who); }
    @PostMapping("/api/strategies") Object register(@AuthenticationPrincipal Identity who, @RequestBody Map<String,Object> body) { return strategies.register(who, body); }
    @GetMapping("/api/strategies/{id}") Object get(@AuthenticationPrincipal Identity who, @PathVariable String id) { return strategies.get(who, id); }
    @GetMapping("/api/strategies/{id}/versions/{version}") Object version(@AuthenticationPrincipal Identity who, @PathVariable String id, @PathVariable String version) { return strategies.getVersion(who, id, version); }
    @GetMapping("/api/strategies/{id}/versions/{version}/grant") Object grant(@AuthenticationPrincipal Identity who, @PathVariable String id, @PathVariable String version) { return strategies.signedGrant(who, id, version); }
    @GetMapping("/api/strategy-signing-key") Object signingKey(@AuthenticationPrincipal Identity who) { return strategies.signingKey(who); }
    @PostMapping("/api/strategies/{id}/versions/{version}/{operation:submit|review|retire}") Object transition(@AuthenticationPrincipal Identity who, @PathVariable String id, @PathVariable String version, @PathVariable String operation, @RequestBody Map<String,Object> body) { return strategies.transition(who, id, version, operation, body); }
    @PostMapping("/api/strategies/{id}/activate") Object activate(@AuthenticationPrincipal Identity who, @PathVariable String id, @RequestBody Map<String,Object> body) { return strategies.activate(who, id, body); }
    @PostMapping("/api/strategies/{id}/rollback") Object rollback(@AuthenticationPrincipal Identity who, @PathVariable String id, @RequestBody Map<String,Object> body) { return strategies.rollback(who, id, body); }
}
