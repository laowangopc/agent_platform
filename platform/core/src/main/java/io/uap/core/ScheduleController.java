package io.uap.core;

import java.util.Map;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
public class ScheduleController {
 final ScheduleService schedules;
 public ScheduleController(ScheduleService schedules){this.schedules=schedules;}
 @GetMapping("/api/schedules") Object list(@AuthenticationPrincipal Identity who){return schedules.list(who);}
 @PostMapping("/api/schedules") Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return schedules.create(who,body);}
 @GetMapping("/api/schedules/{id}") Object get(@AuthenticationPrincipal Identity who,@PathVariable String id){return schedules.get(who,id);}
 @PutMapping("/api/schedules/{id}") Object update(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return schedules.update(who,id,body);}
 @PostMapping("/api/schedules/{id}/pause") Object pause(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return schedules.state(who,id,body,false);}
 @PostMapping("/api/schedules/{id}/resume") Object resume(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return schedules.state(who,id,body,true);}
 @PostMapping("/api/schedules/{id}/trigger") Object trigger(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return schedules.trigger(who,id,body);}
 @PostMapping("/api/schedules/{id}/sync") Object sync(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return schedules.sync(who,id,body);}
 @GetMapping("/api/schedules/{id}/batches") Object batches(@AuthenticationPrincipal Identity who,@PathVariable String id){return schedules.batches(who,id);}
 @GetMapping("/api/schedules/{id}/versions") Object versions(@AuthenticationPrincipal Identity who,@PathVariable String id){return schedules.versions(who,id);}
 @PostMapping("/api/internal/schedules/{id}/configuration") Object configuration(@PathVariable String id,@RequestBody Map<String,Object> body){return schedules.configuration(id,body);}
 @PostMapping("/api/internal/schedules/{id}/dispatch") Object dispatch(@PathVariable String id,@RequestBody Map<String,Object> body){return schedules.dispatch(id,body);}
 @PostMapping("/api/internal/schedules/{id}/batches/{batch}/status") Object status(@PathVariable String id,@PathVariable String batch,@RequestBody Map<String,Object> body){return schedules.batchStatus(id,batch,body);}
}
