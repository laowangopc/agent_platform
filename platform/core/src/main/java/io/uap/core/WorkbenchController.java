package io.uap.core;

import jakarta.servlet.http.HttpServletRequest;
import java.io.IOException;
import org.springframework.http.ResponseEntity;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

@RestController
public class WorkbenchController {
 private final WorkbenchService service;
 public WorkbenchController(WorkbenchService service){this.service=service;}
 @RequestMapping("/api/workbench/**")
 ResponseEntity<StreamingResponseBody> management(HttpServletRequest request,@AuthenticationPrincipal Identity who)throws IOException{return service.management(request,who);}
 @RequestMapping({"/api/open/v1/**","/open/v1/**","/api/reports/download","/a2a/**","/t/{tenantKey}/api/open/v1/**","/t/{tenantKey}/open/v1/**","/t/{tenantKey}/api/reports/download","/t/{tenantKey}/a2a/**"})
 ResponseEntity<StreamingResponseBody> external(HttpServletRequest request)throws IOException{return service.external(request);}
}
