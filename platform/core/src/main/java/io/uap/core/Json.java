package io.uap.core;
import java.util.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.*;
import org.springframework.stereotype.Component;
@Component
public class Json {
 final ObjectMapper mapper;
 public Json(ObjectMapper m){mapper=m.copy().enable(SerializationFeature.ORDER_MAP_ENTRIES_BY_KEYS);}
 public String write(Object x){try{return mapper.writeValueAsString(x);}catch(Exception e){throw ApiException.bad("Data is not JSON serializable");}}
 public Map<String,Object> read(String s){try{return mapper.readValue(s,new TypeReference<LinkedHashMap<String,Object>>(){});}catch(Exception e){throw new IllegalStateException("Invalid persisted JSON",e);}}
 /** Exact business scalars; kept separate from historical package canonicalization. */
 public Map<String,Object> readData(String s){try{return mapper.readerFor(new TypeReference<LinkedHashMap<String,Object>>(){}).with(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS).readValue(s);}catch(Exception e){throw new IllegalStateException("Invalid business data JSON",e);}}
 /** HTTP business data: preserve decimal literals and reject malformed/ambiguous client input. */
 public Map<String,Object> readRequestData(String s){try{Map<String,Object> value=mapper.readerFor(new TypeReference<LinkedHashMap<String,Object>>(){}).with(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS,DeserializationFeature.FAIL_ON_TRAILING_TOKENS).with(com.fasterxml.jackson.core.JsonParser.Feature.STRICT_DUPLICATE_DETECTION).readValue(s);if(value==null)throw ApiException.bad("Request must be a JSON object");return value;}catch(Exception e){throw ApiException.bad("Request must contain one valid JSON object");}}
 public Object readDataValue(String s){try{return mapper.readerFor(Object.class).with(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS,DeserializationFeature.FAIL_ON_TRAILING_TOKENS).with(com.fasterxml.jackson.core.JsonParser.Feature.STRICT_DUPLICATE_DETECTION).readValue(s);}catch(Exception e){throw ApiException.bad("Invalid JSON-LD document JSON");}}
 public Object readAny(String s){try{return mapper.readValue(s,Object.class);}catch(Exception e){throw new IllegalStateException("Invalid persisted JSON",e);}}
 public String hash(String s){try{return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(s.getBytes(StandardCharsets.UTF_8)));}catch(Exception e){throw new IllegalStateException(e);}}
 @SuppressWarnings("unchecked") public static Map<String,Object> map(Object x){return x instanceof Map<?,?>?(Map<String,Object>)x:new LinkedHashMap<>();}
 @SuppressWarnings("unchecked") public static List<Map<String,Object>> list(Object x){if(x==null)return List.of();if(!(x instanceof List<?> l)||l.stream().anyMatch(i->!(i instanceof Map)))throw ApiException.bad("Expected an array of objects");return (List<Map<String,Object>>)x;}
 public static String str(Map<String,Object> m,String k){return Objects.toString(m.get(k),"");}
 public static String required(Map<String,Object> m,String k){String s=str(m,k);if(s.isBlank())throw ApiException.bad("Missing field: "+k);return s;}
 public static String id(String s){if(!s.matches("[A-Za-z0-9][A-Za-z0-9_.-]{0,119}"))throw ApiException.bad("Identifier must use letters, digits, dot, dash or underscore");return s;}
 public static String version(String s){if(!s.matches("(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)\\.(0|[1-9][0-9]*)"))throw ApiException.bad("Version must be numeric major.minor.patch");return s;}
}
