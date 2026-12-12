package io.uap.core;

import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/**
 * Gateway sub-request for the monitoring UIs (Grafana, Jaeger) behind {@code /observability/}: only a platform
 * ADMIN of the user directory passes (204 with the platform user id in X-UAP-Username; 403 otherwise, 401 without a
 * valid token). The gateway calls this for every proxied request and gives Grafana nothing but that user id; no audit
 * row is written per request.
 */
@RestController
public class ObservabilityAccessController {
 final GovernanceService governance;
 public ObservabilityAccessController(GovernanceService governance){this.governance=governance;}
 @GetMapping("/api/observability/access") ResponseEntity<Void> access(@AuthenticationPrincipal Identity who){
  var effective=governance.effective(who);
  if(!effective.roles().contains("ADMIN"))throw new ApiException(403,"OBSERVABILITY_ACCESS_DENIED","Monitoring is limited to platform administrators");
  return ResponseEntity.noContent().header("X-UAP-Username",effective.subject()).build();
 }
}
