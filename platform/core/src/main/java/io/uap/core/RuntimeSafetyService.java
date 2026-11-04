package io.uap.core;
import static io.uap.core.Json.*;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

/** Recovery freezes stop external writes while preserving read-only effect reconciliation. */
@Service
public class RuntimeSafetyService {
 final PlatformService p;final GovernanceService governance;final boolean forced;
 public RuntimeSafetyService(PlatformService p,GovernanceService g,@Value("${UAP_EXTERNAL_WRITES_FROZEN:false}")boolean forced){this.p=p;governance=g;this.forced=forced;}
 Map<String,Object> state(String tenant){var items=p.db.queryForList("SELECT * FROM runtime_safety WHERE tenant_id=?",tenant);if(items.isEmpty())return Map.of("frozen",forced,"forcedByEnvironment",forced,"revision",0,"reason",forced?"Deployment recovery freeze":"");var row=items.getFirst();return Map.of("frozen",forced||Boolean.TRUE.equals(PlatformService.col(row,"writes_frozen")),"forcedByEnvironment",forced,"revision",PlatformService.col(row,"revision"),"reason",p.text(row,"reason"));}
 public Map<String,Object> get(Identity who){governance.effective(who).require("ADMIN");return state(who.tenantId());}
 public Map<String,Object> update(Identity who,Map<String,Object> input){governance.effective(who).require("ADMIN");governance.check(who,"operations.manage",null,null);if(!(input.get("frozen") instanceof Boolean frozen))throw ApiException.bad("frozen must be boolean");if(forced&&!frozen)throw new ApiException(409,"RECOVERY_ENVIRONMENT_FREEZE","Remove the deployment recovery freeze only after source-system reconciliation");long expected=((Number)input.getOrDefault("expectedRevision",-1)).longValue();if(expected<0)throw ApiException.bad("expectedRevision is required");String reason=required(input,"reason");
  return p.tx.execute(tx->{var current=state(who.tenantId());if(((Number)current.get("revision")).longValue()!=expected)throw ApiException.conflict("Freeze revision changed");if(expected==0)p.db.update("INSERT INTO runtime_safety(tenant_id,writes_frozen,revision,reason,updated_at) VALUES (?,?,1,?,?)",who.tenantId(),frozen,reason,PlatformService.now());else if(p.db.update("UPDATE runtime_safety SET writes_frozen=?,revision=revision+1,reason=?,updated_at=? WHERE tenant_id=? AND revision=?",frozen,reason,PlatformService.now(),who.tenantId(),expected)!=1)throw ApiException.conflict("Freeze revision changed");p.audit(who,"EXTERNAL_WRITE_FREEZE_CHANGED",who.tenantId(),Map.of("frozen",frozen,"reason",reason));return state(who.tenantId());});
 }
 public void requireWrites(Identity who){if(Boolean.TRUE.equals(state(who.tenantId()).get("frozen")))throw new ApiException(403,"EXTERNAL_WRITES_FROZEN","External writes are frozen; use read-only source effect queries to reconcile before unfreezing");}
}
