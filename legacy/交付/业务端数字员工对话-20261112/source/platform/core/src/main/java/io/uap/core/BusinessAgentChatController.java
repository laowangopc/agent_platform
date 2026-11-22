package io.uap.core;
import java.util.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/business/agent-chat")
public class BusinessAgentChatController {
 final BusinessAgentChatService service;
 public BusinessAgentChatController(BusinessAgentChatService service){this.service=service;}
 @GetMapping("/agents") Object agents(@AuthenticationPrincipal Identity who,@RequestParam(defaultValue="")String q,@RequestParam(defaultValue="0")int offset){return service.agents(who,q,offset);}
 @GetMapping("/sessions") Object sessions(@AuthenticationPrincipal Identity who,@RequestParam(defaultValue="")String agentKey,@RequestParam(defaultValue="0")int offset){return service.sessions(who,agentKey,offset);}
 @PostMapping("/sessions") Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return service.create(who,body);}
 @GetMapping("/sessions/{id}") Object get(@AuthenticationPrincipal Identity who,@PathVariable String id){return service.get(who,id);}
 @PostMapping("/sessions/{id}/turns") Object turn(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return service.turn(who,id,body);}
 @GetMapping("/sessions/{id}/process") Object process(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestParam(defaultValue="")String runId,@RequestParam(defaultValue="0")long after){return service.process(who,id,runId,after);}
}
