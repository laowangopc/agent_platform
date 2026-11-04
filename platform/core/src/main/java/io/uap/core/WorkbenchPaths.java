package io.uap.core;

import jakarta.servlet.http.HttpServletRequest;
import java.util.regex.Pattern;

/** The caller-token exception is limited to implemented protocol endpoints. */
final class WorkbenchPaths {
 private static final Pattern TENANT=Pattern.compile("^/t/([0-9a-f]{64})(/.*)$");
 private static final Pattern OPEN=Pattern.compile("(?:/(?:api/)?open/v1/(?:me|agent/chat(?:/stream)?|agent/runs/[A-Za-z0-9_.-]+|report/download|mcp/agent)|/api/reports/download|/a2a/(?:[A-Za-z0-9_.:@-]|%3[Aa]|%40)+(?:/\\.well-known/agent\\.json)?)");
 record PublicRoute(String tenantKey,String path){}
 static PublicRoute publicRoute(String path){
  String key="legacy";var match=TENANT.matcher(path);if(match.matches()){key=match.group(1);path=match.group(2);}
  return OPEN.matcher(path).matches()?new PublicRoute(key,path):null;
 }
 static boolean isPublicRequest(HttpServletRequest request){return publicRoute(request.getRequestURI())!=null;}
 private WorkbenchPaths(){}
}
