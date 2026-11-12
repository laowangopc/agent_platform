package io.uap.core;

import java.util.Map;
import org.springframework.http.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
public class ReasoningController {
    final ReasoningService reasoning;
    public ReasoningController(ReasoningService reasoning){this.reasoning=reasoning;}
    @PostMapping("/api/semantic/reasoning") Object start(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return reasoning.start(who,body);}
    @GetMapping("/api/semantic/reasoning/runs/{id}") Object get(@AuthenticationPrincipal Identity who,@PathVariable String id){return reasoning.get(who,id);}
    @GetMapping("/api/semantic/reasoning/vocabulary") Object vocabulary(@AuthenticationPrincipal Identity who,@RequestParam String snapshotId,@RequestParam(defaultValue="")String search){return reasoning.vocabulary(who,snapshotId,search);}
    @GetMapping("/api/semantic/reasoning/runs") Object history(@AuthenticationPrincipal Identity who,@RequestParam String snapshotId){return reasoning.history(who,snapshotId);}
    @GetMapping("/api/semantic/reasoning/runs/{id}/evidence") ResponseEntity<byte[]> evidence(@AuthenticationPrincipal Identity who,@PathVariable String id){
        byte[] bytes=reasoning.evidence(who,id);
        return ResponseEntity.ok().contentType(MediaType.APPLICATION_JSON).contentLength(bytes.length).header(HttpHeaders.CONTENT_DISPOSITION,"attachment; filename=\"reasoning-evidence-"+id+".json\"").cacheControl(CacheControl.noStore()).body(bytes);
    }
    @PostMapping("/api/internal/executions/{id}/reasoning") Object internal(@PathVariable String id,@RequestBody Map<String,Object> body){return reasoning.forExecution(id,body);}
}
