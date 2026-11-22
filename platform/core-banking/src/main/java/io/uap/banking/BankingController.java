package io.uap.banking;
import io.uap.core.Identity;
import java.util.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
@RestController
public class BankingController {
 final BankingService service;
 public BankingController(BankingService service){this.service=service;}
 @GetMapping("/api/banking/capabilities") Object capabilities(@AuthenticationPrincipal Identity who){return service.capabilities(who);}
 @PostMapping("/api/banking/sessions") Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return service.create(who,body);}
 @GetMapping("/api/banking/sessions/{id}") Object session(@AuthenticationPrincipal Identity who,@PathVariable String id){return service.session(who,id);}
 @PostMapping("/api/banking/sessions/{id}/messages") Object message(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return service.message(who,id,body);}
 @GetMapping("/api/banking/runs/{id}") Object run(@AuthenticationPrincipal Identity who,@PathVariable String id){return service.run(who,id);}
}
