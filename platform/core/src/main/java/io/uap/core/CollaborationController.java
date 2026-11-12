package io.uap.core;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
@RestController
public class CollaborationController {
 final CollaborationService service;
 public CollaborationController(CollaborationService s){service=s;}
 @GetMapping("/api/collaboration/projects") Object projects(@AuthenticationPrincipal Identity who){return service.projects(who);}
 @PostMapping("/api/collaboration/projects") Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return service.project(who,body);}
 @PutMapping("/api/collaboration/projects/{project}/members") Object member(@AuthenticationPrincipal Identity who,@PathVariable String project,@RequestBody Map<String,Object> body){service.member(who,project,body);return Map.of("saved",true);}
 @GetMapping("/api/collaboration/projects/{project}/tasks") Object tasks(@AuthenticationPrincipal Identity who,@PathVariable String project){return service.tasks(who,project);}
 @PostMapping("/api/collaboration/projects/{project}/tasks") Object task(@AuthenticationPrincipal Identity who,@PathVariable String project,@RequestBody Map<String,Object> body){return service.create(who,project,body);}
 @GetMapping("/api/collaboration/projects/{project}/decisions") Object decisions(@AuthenticationPrincipal Identity who,@PathVariable String project){return service.decisions(who,project);}
 @PostMapping("/api/collaboration/projects/{project}/decisions") Object answers(@AuthenticationPrincipal Identity who,@PathVariable String project,@RequestBody Map<String,Object> body){return service.answer(who,project,body);}
 @GetMapping("/api/collaboration/tasks/{task}") Object get(@AuthenticationPrincipal Identity who,@PathVariable String task){return service.get(who,task);}
 @PostMapping("/api/collaboration/tasks/{task}/actions") Object action(@AuthenticationPrincipal Identity who,@PathVariable String task,@RequestBody Map<String,Object> body){return service.action(who,task,body);}
 @GetMapping("/api/collaboration/tasks/{task}/events") Object events(@AuthenticationPrincipal Identity who,@PathVariable String task){return service.events(who,task);}
 @GetMapping("/api/collaboration/tasks/{task}/runs/{run}") Object run(@AuthenticationPrincipal Identity who,@PathVariable String task,@PathVariable String run){return service.historicalRun(who,task,run);}
 @GetMapping("/api/collaboration/tasks/{task}/files/{file}") ResponseEntity<byte[]> file(@AuthenticationPrincipal Identity who,@PathVariable String task,@PathVariable String file){var f=service.file(who,task,file);return ResponseEntity.ok().contentType(MediaType.APPLICATION_OCTET_STREAM).header("Content-Disposition",ContentDisposition.attachment().filename(service.p.text(f,"name"),StandardCharsets.UTF_8).build().toString()).header("X-Content-SHA256",service.p.text(f,"digest")).body(service.p.text(f,"content").getBytes(StandardCharsets.UTF_8));}
 @GetMapping("/api/internal/collaboration/ready") Object ready(){return service.ready();}
 @PostMapping("/api/internal/collaboration/tasks/{task}/activate") Object activate(@PathVariable String task,@RequestBody Map<String,Object> body){return service.activate(task,body);}
 @PostMapping("/api/internal/collaboration/tasks/{task}/inspect") Object inspect(@PathVariable String task,@RequestBody Map<String,Object> body){return service.inspect(task,body);}
 @PostMapping("/api/internal/collaboration/tasks/{task}/events") Object event(@PathVariable String task,@RequestBody Map<String,Object> body){service.event(task,body);return Map.of("saved",true);}
 @PostMapping("/api/internal/collaboration/tasks/{task}/finish") Object finish(@PathVariable String task,@RequestBody Map<String,Object> body){return service.finish(task,body);}
}
