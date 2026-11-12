package io.uap.core;
import java.util.Map;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/operations/history")
public class HistoryRetentionController {
 final HistoryRetentionService history;
 public HistoryRetentionController(HistoryRetentionService h){history=h;}
 @GetMapping("/policy") Object policy(@AuthenticationPrincipal Identity who){return history.get(who);}
 @PutMapping("/policy") Object policy(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return history.update(who,body);}
 @GetMapping("/preview") Object preview(@AuthenticationPrincipal Identity who){return history.preview(who);}
 @PostMapping("/execute") Object execute(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return history.execute(who,body);}
 @GetMapping("/batches") Object batches(@AuthenticationPrincipal Identity who){return history.batches(who);}
 @GetMapping("/archives/{category}/{id}") Object archive(@AuthenticationPrincipal Identity who,@PathVariable String category,@PathVariable String id){return history.read(who,category,id);}
}
