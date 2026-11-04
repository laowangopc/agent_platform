package io.uap.core;

import static io.uap.core.Json.*;
import java.util.*;

/** Pure source classification; unknown history is never silently promoted to live. */
public final class SourceProvenance {
 private SourceProvenance() {}
 public static String mode(Object value){String s=Objects.toString(value,"unknown");return Set.of("mock","live","mixed","unknown").contains(s)?s:"unknown";}
 public static String aggregate(List<Map<String,Object>> sources){var modes=new HashSet<String>();for(var source:sources)modes.add(mode(source.get("sourceMode")));if(modes.isEmpty()||modes.contains("unknown"))return "unknown";return modes.size()==1?modes.iterator().next():"mixed";}
 public static Map<String,Object> capture(Map<String,Object> pkg,List<Map<String,Object>> objects,List<Map<String,Object>> syncs,List<Map<String,Object>> ownership){
  var bySync=new HashMap<String,Map<String,Object>>();for(var sync:syncs)bySync.put(str(sync,"syncId"),sync);
  var owners=new HashMap<String,Map<String,Object>>();for(var owner:ownership)owners.put(str(owner,"object_type")+"/"+str(owner,"object_id"),owner);
  var sources=new ArrayList<Map<String,Object>>();
  for(var object:objects){String key=str(object,"type")+"/"+str(object,"id");var owner=owners.get(key);var source=new LinkedHashMap<String,Object>();source.put("objectKey",key);source.put("objectRevision",object.get("revision"));
   if(owner!=null&&Objects.toString(owner.get("object_revision")).equals(Objects.toString(object.get("revision")))){var sync=bySync.getOrDefault(str(owner,"sync_id"),Map.of());source.putAll(map(sync.get("sourceProvenance")));source.put("sourceMode",mode(source.get("sourceMode")));source.put("connectionId",str(owner,"connection_id"));source.put("connectionRevision",owner.get("connection_revision"));source.put("sourceDigest",str(owner,"source_digest"));}
   else{String configured=mode(map(pkg.get("dataSource")).get("sourceMode"));source.put("sourceMode",configured.equals("mock")?"mock":"unknown");source.put("provider","platform-object");source.put("dataVersion",str(pkg,"version"));}
   sources.add(source);
  }
  return Map.of("sourceMode",aggregate(sources),"sources",sources);
 }
 public static void requireWrite(Map<String,Object> config,Map<String,Object> snapshot,String environmentMode){
  String target=mode(config.get("sourceMode"));if(System.getenv().getOrDefault("UAP_RELEASE_MODE","local").equals("strict")&&!Set.of("mock","live").contains(environmentMode))throw new ApiException(403,"WRITE_SOURCE_MODE_REQUIRED","Strict runtime requires an explicit data mode");if(Set.of("mock","live").contains(environmentMode)&&!Set.of("mock","live").contains(target))throw new ApiException(403,"WRITE_SOURCE_MODE_REQUIRED","Unknown or mixed target cannot execute a write");if(environmentMode.equals("mock")&&!mode(snapshot.get("sourceMode")).equals("mock"))throw new ApiException(403,"MOCK_SOURCE_REQUIRED","Mock write requires a complete Mock snapshot");if(environmentMode.equals("mock")&&!target.equals("mock"))throw new ApiException(403,"MOCK_ENVIRONMENT_WRITE_DENIED","Mock runtime cannot invoke non-Mock business writes");
  if(environmentMode.equals("live")||target.equals("live")){if(!environmentMode.equals("live")||!target.equals("live")||!mode(snapshot.get("sourceMode")).equals("live"))throw new ApiException(403,"LIVE_SOURCE_REQUIRED","Live mutation requires live environment, connection and complete live input sources");var guarantees=map(config.get("writeGuarantees"));for(String key:List.of("atomicVersionCheck","idempotency","effectQuery"))if(!Boolean.TRUE.equals(guarantees.get(key)))throw new ApiException(403,"LIVE_WRITE_GUARANTEES_REQUIRED","Atomic source version, idempotency and effect lookup are required");}
 }
}
