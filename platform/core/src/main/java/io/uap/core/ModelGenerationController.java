package io.uap.core;

import static io.uap.core.Json.*;

import java.util.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/**
 * Generate a package's ontology and shapes from its object model with the semantic engine's single generator
 * (refactor phase 4, slice 4, item 1). Nothing is stored: Studio puts the returned Turtle into the draft it is
 * editing, and the draft is validated and published through the usual package flow.
 */
@RestController
public class ModelGenerationController {
    final RemoteServices remote;
    final GovernanceService governance;

    public ModelGenerationController(RemoteServices remote, GovernanceService governance) {
        this.remote = remote; this.governance = governance;
    }

    @PostMapping("/api/packages/generate-ontology")
    Object generate(@AuthenticationPrincipal Identity who, @RequestBody Map<String,Object> body) {
        governance.effective(who).require("BUILDER");
        governance.check(who, "package.manage", str(body, "packageId"), null);
        for (String key : body.keySet())
            if (!Set.of("packageId", "objectTypes", "relationships", "turtle", "shapes").contains(key)) throw ApiException.bad("Unsupported field: " + key);
        var model = new LinkedHashMap<String,Object>();
        model.put("objectTypes", body.getOrDefault("objectTypes", List.of()));
        model.put("relationships", body.getOrDefault("relationships", List.of()));
        id(required(body, "packageId"));
        RelationshipRules.validate(model);
        var request = new LinkedHashMap<String,Object>(body);
        request.putIfAbsent("relationships", List.of());
        return remote.semantic("/model/generate", request);
    }
}
