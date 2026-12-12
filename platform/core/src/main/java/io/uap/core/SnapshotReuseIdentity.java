package io.uap.core;

import org.springframework.stereotype.Component;
import java.io.File;
import java.io.InputStream;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;

/**
 * Identities that decide whether a READY business snapshot projected earlier may be reused (PlatformService.reusableSnapshot).
 * coreBuild: SHA-256 over the running Core jar plus every extension jar on LOADER_PATH (by name), so a Core upgrade or a
 * changed extension never reuses a snapshot the previous build captured; null when Core does not run as `java -jar`
 * (development, tests), meaning "unknown". The semantic engine reports its own build and snapshot store id on /health;
 * they are read at most once a minute. When any identity is unknown, reuse falls back to snapshots this process created.
 */
@Component
public class SnapshotReuseIdentity {
 static final long ENGINE_CACHE_MILLIS=60_000;
 final RemoteServices remote;final String coreBuild;
 private volatile Map<String,Object> engine;private volatile long engineReadAt;
 @org.springframework.beans.factory.annotation.Autowired public SnapshotReuseIdentity(RemoteServices r){this(r,coreBuild(System.getProperty("java.class.path"),System.getenv("LOADER_PATH")));}
 SnapshotReuseIdentity(RemoteServices r,String build){remote=r;coreBuild=build;}

 /** The identities a snapshot projected now carries, or null when any of them is unknown. */
 public Map<String,Object> current(){
  if(coreBuild==null)return null;
  long now=System.currentTimeMillis();var cached=engine;
  if(cached==null||now-engineReadAt>ENGINE_CACHE_MILLIS){cached=readEngine();engine=cached;engineReadAt=now;}
  if(cached.get("engineBuild")==null||cached.get("snapshotStore")==null)return null;
  var out=new LinkedHashMap<String,Object>();out.put("coreBuild",coreBuild);out.putAll(cached);return out;
 }
 /** The identities to record with a snapshot the engine just projected (its /snapshot result), or null when any is unknown. */
 public Map<String,Object> record(Map<String,Object> projected){
  if(coreBuild==null||!(projected.get("engineBuild") instanceof String b&&b.matches("sha256:[0-9a-f]{64}"))||!(projected.get("snapshotStore") instanceof String s&&s.matches("[0-9a-f-]{36}")))return null;
  var out=new LinkedHashMap<String,Object>();out.put("coreBuild",coreBuild);out.put("engineBuild",b);out.put("snapshotStore",s);return out;
 }
 Map<String,Object> readEngine(){
  var health=remote.health(remote.semantic);if(!"REACHABLE".equals(Json.str(health,"status")))return Map.of();
  var details=Json.map(health.get("details"));var out=new LinkedHashMap<String,Object>();
  if(details.get("build") instanceof String b&&b.matches("sha256:[0-9a-f]{64}"))out.put("engineBuild",b);
  if(details.get("snapshotStore") instanceof String s&&s.matches("[0-9a-f-]{36}"))out.put("snapshotStore",s);
  return out;
 }

 static String coreBuild(String classPath,String loaderPath){
  if(classPath==null||classPath.isBlank()||classPath.contains(File.pathSeparator)||!classPath.endsWith(".jar"))return null;
  var jars=new ArrayList<Path>();jars.add(Path.of(classPath));
  if(loaderPath!=null&&!loaderPath.isBlank())for(String entry:loaderPath.split(",")){Path dir=Path.of(entry.trim());if(!Files.isDirectory(dir))continue;
   try(var listed=Files.list(dir)){listed.filter(p->p.getFileName().toString().endsWith(".jar")&&Files.isRegularFile(p)).sorted(Comparator.comparing(p->p.getFileName().toString())).forEach(jars::add);}catch(Exception e){return null;}}
  try{var all=MessageDigest.getInstance("SHA-256");
   for(Path jar:jars){if(!Files.isRegularFile(jar))return null;var one=MessageDigest.getInstance("SHA-256");try(InputStream in=Files.newInputStream(jar)){byte[] buffer=new byte[65536];for(int n;(n=in.read(buffer))>0;)one.update(buffer,0,n);}
    all.update((jar.getFileName()+"\u0000"+HexFormat.of().formatHex(one.digest())+"\n").getBytes(java.nio.charset.StandardCharsets.UTF_8));}
   return "sha256:"+HexFormat.of().formatHex(all.digest());}catch(Exception e){return null;}
 }
}
