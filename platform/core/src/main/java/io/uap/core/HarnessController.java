package io.uap.core;
import java.util.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/harness/sessions")
public class HarnessController {
 final HarnessService service;
 public HarnessController(HarnessService service){this.service=service;}
 @GetMapping Object list(@AuthenticationPrincipal Identity who){return service.list(who);}
 @PostMapping Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return service.create(who,body);}
 @GetMapping("/{id}") Object get(@AuthenticationPrincipal Identity who,@PathVariable String id){return service.get(who,id);}
 @PostMapping("/{id}/turns") Object turn(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return service.turn(who,id,body);}
 @GetMapping("/{id}/events") Object events(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestParam(defaultValue="0") long after){return service.events(who,id,after);}
 @GetMapping("/{id}/runtime") Object runtime(@AuthenticationPrincipal Identity who,@PathVariable String id){return service.inspect(who,id);}
 @PostMapping("/{id}/{action:pause|resume|cancel|close}") Object control(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String action,@RequestBody Map<String,Object> body){return service.control(who,id,action,body);}
 @GetMapping("/{id}/memories") Object memories(@AuthenticationPrincipal Identity who,@PathVariable String id){return service.memories(who,id);}
 @PostMapping("/{id}/memories") Object memory(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return service.saveMemory(who,id,body);}
 @PutMapping("/{id}/memories/{memory}") Object updateMemory(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String memory,@RequestBody Map<String,Object> body){return service.updateMemory(who,id,memory,body);}
 @DeleteMapping("/{id}/memories/{memory}") Object deleteMemory(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String memory,@RequestParam long expectedRevision){return service.deleteMemory(who,id,memory,expectedRevision);}
}
