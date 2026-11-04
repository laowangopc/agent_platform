package io.uap.core;

import java.util.Map;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
public class BusinessApplicationController {
    final BusinessApplicationService business;
    public BusinessApplicationController(BusinessApplicationService business){this.business=business;}
    @GetMapping("/api/business/apps") Object apps(@AuthenticationPrincipal Identity who){return business.apps(who);}
    @GetMapping("/api/business/apps/{id}") Object app(@AuthenticationPrincipal Identity who,@PathVariable String id){return business.app(who,id);}
    @PostMapping("/api/business/apps/{id}/tasks") Object task(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return business.task(who,id,body);}
    @GetMapping("/api/business/tasks") Object tasks(@AuthenticationPrincipal Identity who,@RequestParam(defaultValue="mine")String scope){return business.tasks(who,scope);}
    @GetMapping("/api/business/tasks/{id}") Object task(@AuthenticationPrincipal Identity who,@PathVariable String id){return business.getTask(who,id);}
    @PostMapping("/api/business/tasks/{id}/approve") Object approve(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return business.approve(who,id,body);}
    @PostMapping("/api/business/tasks/{id}/resume") Object resume(@AuthenticationPrincipal Identity who,@PathVariable String id){return business.resume(who,id);}
    @GetMapping("/api/business/apps/{id}/runtime") Object runtime(@AuthenticationPrincipal Identity who,@PathVariable String id){return business.runtime(who,id);}
    @PostMapping("/api/business/apps/{id}/change-requests") Object createChange(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestParam String appVersion,@RequestBody Map<String,Object> body){return business.createChangeRequest(who,id,appVersion,body);}
    @GetMapping("/api/business/apps/{id}/objects/{type}") Object objects(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String type,@RequestParam String appVersion){return business.objects(who,id,appVersion,type);}
    @PostMapping("/api/business/apps/{id}/objects/{type}") Object createObject(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String type,@RequestParam String appVersion,@RequestBody Map<String,Object> body){return business.createObject(who,id,appVersion,type,body);}
    @PutMapping("/api/business/apps/{id}/objects/{type}/{object}") Object updateObject(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String type,@PathVariable String object,@RequestParam String appVersion,@RequestBody Map<String,Object> body){return business.updateObject(who,id,appVersion,type,object,body,false);}
    @DeleteMapping("/api/business/apps/{id}/objects/{type}/{object}") Object deleteObject(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String type,@PathVariable String object,@RequestParam String appVersion,@RequestParam long expectedVersion){return business.updateObject(who,id,appVersion,type,object,Map.of("expectedVersion",expectedVersion),true);}
    @PostMapping("/api/business/apps/{id}/actions/{action}/execute") Object action(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String action,@RequestParam String appVersion,@RequestBody Map<String,Object> body){return business.execute(who,id,appVersion,"action",action,body);}
    @PostMapping("/api/business/apps/{id}/workflows/{workflow}/start") Object workflow(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String workflow,@RequestParam String appVersion,@RequestBody Map<String,Object> body){return business.execute(who,id,appVersion,"workflow",workflow,body);}
}
