package io.uap.core;
import java.util.*;
import jakarta.servlet.http.*;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.server.PathContainer;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.web.servlet.HandlerInterceptor;
import org.springframework.web.servlet.config.annotation.*;
import org.springframework.web.util.pattern.*;
/**
 * Accounts whose effective roles are only BUSINESS_USER may call the business-workbench surface and nothing else.
 * The access policy grants those accounts the internal reads that path needs (package, snapshot, run); this guard
 * keeps the build, governance and generic run endpoints closed to them, whatever the policy says.
 */
@Configuration
public class BusinessUserSurface implements WebMvcConfigurer {
 static final Set<String> STAFF=Set.of("ADMIN","BUILDER","OPERATOR","REVIEWER","READER");
 static final List<Map.Entry<String,PathPattern>> ALLOWED;
 static {
  var parser=new PathPatternParser();var out=new ArrayList<Map.Entry<String,PathPattern>>();
  for(String route:List.of("GET /api/me","GET /api/business/apps","GET /api/business/apps/{id}","POST /api/business/apps/{id}/tasks",
   "GET /api/business/tasks","GET /api/business/tasks/{id}","GET /api/data/business-apps","GET /api/data/business-tasks",
   "GET /api/business/agent-chat/agents","GET /api/business/agent-chat/sessions","POST /api/business/agent-chat/sessions",
   "GET /api/business/agent-chat/sessions/{id}","POST /api/business/agent-chat/sessions/{id}/turns","GET /api/business/agent-chat/sessions/{id}/process",
   "GET /api/artifacts/{id}","GET /api/artifacts/{id}/evidence","GET /api/artifacts/{id}/pdf")){
   String[] part=route.split(" ",2);out.add(Map.entry(part[0],parser.parse(part[1])));}
  ALLOWED=List.copyOf(out);
 }
 final org.springframework.beans.factory.ObjectProvider<GovernanceService> governance;
 /** Web-layer test slices run without the governance service and register no guard; the application always has it. */
 public BusinessUserSurface(org.springframework.beans.factory.ObjectProvider<GovernanceService> governance){this.governance=governance;}
 static boolean businessOnly(Set<String> roles){return roles.contains("BUSINESS_USER")&&Collections.disjoint(roles,STAFF);}
 static boolean allowed(String method,String path){var container=PathContainer.parsePath(path);for(var entry:ALLOWED)if(entry.getKey().equals(method)&&entry.getValue().matches(container))return true;return false;}
 @Override public void addInterceptors(InterceptorRegistry registry){
  var governance=this.governance.getIfAvailable();if(governance==null)return;
  registry.addInterceptor(new HandlerInterceptor(){
   @Override public boolean preHandle(HttpServletRequest request,HttpServletResponse response,Object handler){
    String path=request.getRequestURI().substring(request.getContextPath().length());
    if(!path.startsWith("/api/")||path.startsWith("/api/internal/"))return true;
    var auth=SecurityContextHolder.getContext().getAuthentication();
    if(auth==null||!(auth.getPrincipal() instanceof Identity who))return true;
    if(!businessOnly(governance.effective(who).roles())||allowed(request.getMethod(),path))return true;
    throw new ApiException(403,"BUSINESS_SURFACE_ONLY","Business users can only use the business workbench");
   }
  });
 }
}
