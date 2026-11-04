package io.uap.core;
import java.security.Principal;
import java.util.Set;
public record Identity(String tenantId,String subject,Set<String> roles,String issuer,String email,String displayName,String externalSubject) implements Principal {
 public Identity {
  email=email==null?"":email;
  displayName=displayName==null||displayName.isBlank()?subject:displayName;
 }
 public Identity(String tenantId,String subject,Set<String> roles){this(tenantId,subject,roles,"_local","",subject,subject);}
 public Identity(String tenantId,String subject,Set<String> roles,String issuer){this(tenantId,subject,roles,issuer,"",subject,subject);}
 public Identity(String tenantId,String subject,Set<String> roles,String issuer,String email,String displayName){this(tenantId,subject,roles,issuer,email,displayName,subject);}
 public String getName(){return subject;}
 public void require(String... allowed){for(String role:allowed)if(roles.contains(role)||roles.contains("ADMIN"))return;throw new ApiException(403,"FORBIDDEN","Role does not permit this operation");}
}
