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
 * The access policy grants those accounts the internal reads that path needs (package, snapshot, run, analytics,
 * collaboration, change requests); this guard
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
   "GET /api/artifacts/{id}","GET /api/artifacts/{id}/evidence","GET /api/artifacts/{id}/pdf",
   // Read-only 自助查询: queries and card runs only record an audit event; metric and card writes stay closed.
   "GET /api/analytics/snapshots","GET /api/analytics/catalog","POST /api/analytics/query","GET /api/analytics/metrics",
   "GET /api/analytics/metrics/{id}/versions/{version}","GET /api/analytics/cards","GET /api/analytics/cards/{id}","POST /api/analytics/cards/{id}/execute",
   // Read-only 业务页面 inside an application; object writes, actions and workflows stay closed.
   "GET /api/business/apps/{id}/runtime","GET /api/business/apps/{id}/objects/{type}",
   // Read-only 项目协作 for projects an ADMIN added the account to; project, task, member and answer writes stay closed.
   "GET /api/collaboration/projects","GET /api/collaboration/projects/{project}/tasks","GET /api/collaboration/projects/{project}/decisions",
   "GET /api/collaboration/tasks/{task}","GET /api/collaboration/tasks/{task}/events","GET /api/collaboration/tasks/{task}/runs/{run}",
   "GET /api/collaboration/tasks/{task}/files/{file}",
   // 变更与工单 / 待对账: the user's own change requests, created only through the business entry (which binds the released
   // application and its latest snapshot), always reviewed by someone else. Generic creation, review, templates and
   // evidence registration stay closed.
   "GET /api/change-templates","GET /api/change-evidence","GET /api/change-requests","GET /api/change-requests/{id}",
   "GET /api/change-requests/{id}/events","PUT /api/change-requests/{id}","POST /api/change-requests/{id}/submit",
   "POST /api/change-requests/{id}/execute","POST /api/change-requests/{id}/reconcile","POST /api/business/apps/{id}/change-requests")){
   String[] part=route.split(" ",2);out.add(Map.entry(part[0],parser.parse(part[1])));}
  ALLOWED=List.copyOf(out);
 }
 /** 业务页面 lists and statistics: the generic object collection, only in its business form, which first requires the
  * application to be released to the caller; without business=true it reads any package version and stays closed. */
 static final Set<String> BUSINESS_FLAG_ROUTES=Set.of("/api/data/objects","/api/data/objects/statistic");
 final org.springframework.beans.factory.ObjectProvider<GovernanceService> governance;
 /** Web-layer test slices run without the governance service and register no guard; the application always has it. */
 public BusinessUserSurface(org.springframework.beans.factory.ObjectProvider<GovernanceService> governance){this.governance=governance;}
 static boolean businessOnly(Set<String> roles){return roles.contains("BUSINESS_USER")&&Collections.disjoint(roles,STAFF);}
 static boolean allowed(String method,String path){var container=PathContainer.parsePath(path);for(var entry:ALLOWED)if(entry.getKey().equals(method)&&entry.getValue().matches(container))return true;return false;}
 static boolean allowed(String method,String path,String[] businessFlag){
  if(allowed(method,path))return true;
  return method.equals("GET")&&BUSINESS_FLAG_ROUTES.contains(path)&&businessFlag!=null&&businessFlag.length==1&&businessFlag[0].equals("true");
 }
 @Override public void addInterceptors(InterceptorRegistry registry){
  var governance=this.governance.getIfAvailable();if(governance==null)return;
  registry.addInterceptor(new HandlerInterceptor(){
   @Override public boolean preHandle(HttpServletRequest request,HttpServletResponse response,Object handler){
    String path=request.getRequestURI().substring(request.getContextPath().length());
    if(!path.startsWith("/api/")||path.startsWith("/api/internal/"))return true;
    var auth=SecurityContextHolder.getContext().getAuthentication();
    if(auth==null||!(auth.getPrincipal() instanceof Identity who))return true;
    if(!businessOnly(governance.effective(who).roles())||allowed(request.getMethod(),path,request.getParameterValues("business")))return true;
    throw new ApiException(403,"BUSINESS_SURFACE_ONLY","Business users can only use the business workbench");
   }
  });
 }
}
