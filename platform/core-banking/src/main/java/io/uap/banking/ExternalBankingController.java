package io.uap.banking;
import io.uap.core.Identity;
import java.util.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;

/** Private BFF bridge, authenticated with application client credentials, never bank-user login. */
@RestController
public class ExternalBankingController {
 final ExternalBankingService service;
 public ExternalBankingController(ExternalBankingService service){this.service=service;}
 @GetMapping("/api/external/banking/capabilities") Object capabilities(@AuthenticationPrincipal Identity who,@RequestParam(required=false) String userId){return service.capabilities(who,userId);}
 @PostMapping("/api/external/banking/sessions") Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return service.create(who,body);}
 @GetMapping("/api/external/banking/sessions/{id}") Object session(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestParam String userId){return service.session(who,userId,id);}
 @PostMapping("/api/external/banking/sessions/{id}/messages") Object message(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return service.message(who,id,body);}
 @GetMapping("/api/external/banking/runs/{id}") Object run(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestParam String userId){return service.run(who,userId,id);}
}
