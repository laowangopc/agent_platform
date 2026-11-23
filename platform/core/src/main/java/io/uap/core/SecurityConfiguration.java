package io.uap.core;
import jakarta.servlet.*;
import jakarta.servlet.http.*;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.*;
import org.springframework.security.authentication.UsernamePasswordAuthenticationToken;
import org.springframework.security.config.annotation.web.builders.HttpSecurity;
import org.springframework.security.core.authority.SimpleGrantedAuthority;
import org.springframework.security.core.context.SecurityContextHolder;
import org.springframework.security.oauth2.jwt.Jwt;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.security.oauth2.jwt.NimbusJwtDecoder;
import org.springframework.security.oauth2.core.DelegatingOAuth2TokenValidator;
import org.springframework.security.oauth2.jwt.JwtValidators;
import org.springframework.boot.autoconfigure.condition.ConditionalOnMissingBean;
import org.springframework.security.oauth2.server.resource.authentication.AbstractOAuth2TokenAuthenticationToken;
import org.springframework.security.web.SecurityFilterChain;
import org.springframework.security.web.authentication.UsernamePasswordAuthenticationFilter;
import org.springframework.web.cors.*;
import org.springframework.web.filter.OncePerRequestFilter;
@Configuration
public class SecurityConfiguration {
 @Bean SecurityFilterChain security(HttpSecurity http,org.springframework.core.env.Environment env,
  PlatformUserService users,
  @Value("${uap.dev-token}") String token,@Value("${uap.dev-subject}") String subject,@Value("${uap.dev-tenant}") String tenant,
  @Value("${uap.dev-roles}") String roles,@Value("${uap.allowed-origins}") String origins) throws Exception {
  boolean production=Arrays.asList(env.getActiveProfiles()).contains("production");
  boolean oidc=production||env.getProperty("uap.local-oidc-enabled","false").equalsIgnoreCase("true");
  boolean strict=env.getProperty("UAP_RELEASE_MODE",System.getenv().getOrDefault("UAP_RELEASE_MODE","local")).equals("strict");
  if(strict&&!production)throw new IllegalStateException("Strict release mode requires production JWT identity; developer tokens are disabled");
  if(strict&&!Set.of("mock","live").contains(env.getProperty("UAP_DATA_MODE",System.getenv().getOrDefault("UAP_DATA_MODE","unknown"))))throw new IllegalStateException("Strict release mode requires an explicit mock or live data mode");
  if(production&&!token.isBlank())throw new IllegalStateException("Production must not configure a developer bearer token");
  var cors=new CorsConfiguration();cors.setAllowedOrigins(Arrays.asList(origins.split(",")));cors.setAllowedMethods(List.of("GET","POST","PUT","DELETE","OPTIONS"));cors.setAllowedHeaders(List.of("Authorization","Content-Type","X-Request-Id","traceparent","tracestate"));cors.setExposedHeaders(List.of("X-Request-Id"));
  var source=new UrlBasedCorsConfigurationSource();source.registerCorsConfiguration("/**",cors);
  // Keep authentication for this request's ASYNC continuation without creating a session.
  var requestContexts=new org.springframework.security.web.context.RequestAttributeSecurityContextRepository();
  http.securityContext(c->c.securityContextRepository(requestContexts));
  // Streaming bodies can finish before the original filter thread unwinds.
  // Write once before dispatch to avoid concurrent mutation of Tomcat response headers.
  http.headers(h->h.withObjectPostProcessor(new org.springframework.security.config.annotation.ObjectPostProcessor<org.springframework.security.web.header.HeaderWriterFilter>(){
   @Override public <O extends org.springframework.security.web.header.HeaderWriterFilter> O postProcess(O filter){filter.setShouldWriteHeadersEagerly(true);return filter;}
  }));
  http.csrf(c->c.disable()).cors(c->c.configurationSource(source)).sessionManagement(c->c.sessionCreationPolicy(org.springframework.security.config.http.SessionCreationPolicy.STATELESS))
   .authorizeHttpRequests(a->a.requestMatchers("/health","/api/health").permitAll().requestMatchers(req->ManagementPort.isManagementRequest(req,env)).permitAll().requestMatchers(WorkbenchPaths::isPublicRequest).permitAll().requestMatchers("/api/internal/**").hasRole("SERVICE").anyRequest().authenticated())
   .exceptionHandling(e->e.authenticationEntryPoint((req,res,ex)->error(res,401,"UNAUTHENTICATED","A valid bearer token is required"))
    .accessDeniedHandler((req,res,ex)->error(res,403,"FORBIDDEN","Access denied")));
  // Directory/database outages during JWT conversion are service failures, not expired credentials.
  http.addFilterBefore(new OncePerRequestFilter(){@Override protected void doFilterInternal(HttpServletRequest req,HttpServletResponse res,FilterChain chain)throws IOException,ServletException{try{chain.doFilter(req,res);}catch(org.springframework.dao.DataAccessException ex){SecurityContextHolder.clearContext();if(res.isCommitted())throw ex;error(res,503,"SERVICE_UNAVAILABLE","Identity store is temporarily unavailable");}}},UsernamePasswordAuthenticationFilter.class);
  if(oidc) {
   http.oauth2ResourceServer(o->o.bearerTokenResolver(request->WorkbenchPaths.isPublicRequest(request)?null:new org.springframework.security.oauth2.server.resource.web.DefaultBearerTokenResolver().resolve(request)).jwt(j->j.jwtAuthenticationConverter(jwt->{
    String t=jwt.getClaimAsString("tenant_id");String sub=jwt.getSubject();String audience=env.getProperty("uap.jwt-audience","uap-core");if(!jwt.getAudience().contains(audience))throw new org.springframework.security.oauth2.core.OAuth2AuthenticationException("Invalid token audience");
    if(t==null||t.isBlank()||sub==null||sub.isBlank())throw new org.springframework.security.oauth2.core.OAuth2AuthenticationException("Missing identity claims");
    Object claim=jwt.getClaims().get("roles");var rr=new HashSet<String>();
    if(claim instanceof Collection<?> c)c.forEach(x->rr.add(x.toString()));rr.remove("SERVICE");
    String issuer=jwt.getIssuer()==null?"":jwt.getIssuer().toString();String email=jwt.getClaimAsString("email");String display=jwt.getClaimAsString("name");if(display==null||display.isBlank())display=jwt.getClaimAsString("preferred_username");
    var upstream=new Identity(t,sub,rr,issuer,email,display==null||display.isBlank()?sub:display);users.ensure(upstream);users.requireEnabled(upstream);var identity=users.resolve(upstream);
    return new UsernamePasswordAuthenticationToken(identity,jwt,identity.roles().stream().map(x->new SimpleGrantedAuthority("ROLE_"+x)).toList());
   })));
  }
  if(!production) {
   var identity=new Identity(tenant,subject,new HashSet<>(Arrays.asList(roles.split(","))));
   http.addFilterBefore(new OncePerRequestFilter(){@Override protected void doFilterInternal(HttpServletRequest req,HttpServletResponse res,FilterChain chain)throws IOException,ServletException{
    if(WorkbenchPaths.isPublicRequest(req)){chain.doFilter(req,res);return;}
    String h=req.getHeader("Authorization");boolean developer= !token.isBlank()&&h!=null&&h.startsWith("Bearer ")&&MessageDigest.isEqual(token.getBytes(StandardCharsets.UTF_8),h.substring(7).getBytes(StandardCharsets.UTF_8));
    if(developer){var context=SecurityContextHolder.createEmptyContext();context.setAuthentication(new UsernamePasswordAuthenticationToken(identity,null,identity.roles().stream().map(r->new SimpleGrantedAuthority("ROLE_"+r)).toList()));SecurityContextHolder.setContext(context);requestContexts.saveContext(context,req,res);HttpServletRequest sanitized=new HttpServletRequestWrapper(req){@Override public String getHeader(String name){return "Authorization".equalsIgnoreCase(name)?null:super.getHeader(name);}@Override public Enumeration<String> getHeaders(String name){return "Authorization".equalsIgnoreCase(name)?Collections.emptyEnumeration():super.getHeaders(name);}};chain.doFilter(sanitized,res);return;}
    chain.doFilter(req,res);
   }},UsernamePasswordAuthenticationFilter.class);
  }
  String internalToken=env.getProperty("uap.service-token","");http.addFilterBefore(new OncePerRequestFilter(){@Override protected void doFilterInternal(HttpServletRequest req,HttpServletResponse res,FilterChain chain)throws IOException,ServletException{if(req.getRequestURI().startsWith("/api/internal/")){String supplied=req.getHeader("X-UAP-Service-Token");if(internalToken.isBlank()||supplied==null||!MessageDigest.isEqual(internalToken.getBytes(StandardCharsets.UTF_8),supplied.getBytes(StandardCharsets.UTF_8))){error(res,401,"SERVICE_UNAUTHENTICATED","A valid internal service token is required");return;}SecurityContextHolder.getContext().setAuthentication(new UsernamePasswordAuthenticationToken(new Identity("_internal","worker",Set.of("SERVICE")),null,List.of(new SimpleGrantedAuthority("ROLE_SERVICE"))));}chain.doFilter(req,res);}},UsernamePasswordAuthenticationFilter.class);return http.build();
 }
 @Bean @org.springframework.boot.autoconfigure.condition.ConditionalOnExpression("'${uap.local-oidc-enabled:false}' == 'true'")
 @ConditionalOnMissingBean(JwtDecoder.class) JwtDecoder localJwtDecoder(@Value("${uap.local-oidc-issuer}") String issuer){
  String normalized=localIssuer(issuer);
  var decoder=NimbusJwtDecoder.withJwkSetUri(normalized+"/protocol/openid-connect/certs").build();
  decoder.setJwtValidator(new DelegatingOAuth2TokenValidator<>(JwtValidators.createDefaultWithIssuer(normalized)));
  return decoder;
 }
 static String localIssuer(String issuer){
  try{
   String normalized=issuer.replaceAll("/$","");var uri=java.net.URI.create(normalized);String host=Objects.toString(uri.getHost(),"").toLowerCase(Locale.ROOT),scheme=Objects.toString(uri.getScheme(),"").toLowerCase(Locale.ROOT);
   if(host.isBlank()||uri.getUserInfo()!=null||uri.getRawQuery()!=null||uri.getRawFragment()!=null||uri.getPort()==0||uri.getPort()>65535)throw new IllegalArgumentException();
   boolean loopback=Set.of("localhost","localhost.","::1","[::1]").contains(host);
   if(host.matches("127[.][0-9]{1,3}[.][0-9]{1,3}[.][0-9]{1,3}"))loopback=Arrays.stream(host.split("[.]")).allMatch(part->Integer.parseInt(part)<=255);
   if(!scheme.equals("https")&&!(scheme.equals("http")&&loopback))throw new IllegalArgumentException();return normalized;
  }catch(RuntimeException error){throw new IllegalStateException("Local OIDC issuer must be an absolute HTTPS or loopback HTTP URL without credentials, query or fragment");}
 }
 static void error(HttpServletResponse res,int status,String code,String message)throws IOException{res.setStatus(status);res.setContentType("application/json");res.getWriter().write("{\"code\":\""+code+"\",\"message\":\""+message+"\",\"requestId\":\""+RequestIdFilter.current()+"\"}");}
}
