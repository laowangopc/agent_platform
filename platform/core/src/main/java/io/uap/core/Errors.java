package io.uap.core;
import java.util.*;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.*;
import org.springframework.dao.DuplicateKeyException;
@RestControllerAdvice
public class Errors {
 @ExceptionHandler(ApiException.class) ResponseEntity<?> api(ApiException e){return response(e.status,e.code,e.getMessage());}
 @ExceptionHandler(DuplicateKeyException.class) ResponseEntity<?> duplicate(){return response(409,"CONFLICT","Resource already exists");}
 @ExceptionHandler(org.springframework.dao.DataAccessResourceFailureException.class) ResponseEntity<?> database(){return response(503,"SERVICE_UNAVAILABLE","Database is temporarily unavailable");}
 @ExceptionHandler({org.springframework.http.converter.HttpMessageNotReadableException.class,IllegalArgumentException.class}) ResponseEntity<?> malformed(){return response(400,"INVALID_REQUEST","Request format or values are invalid");}
 // Protocol errors keep their HTTP meaning instead of falling through to 500 (found 2026-11-14: GET on a PUT-only path).
 @ExceptionHandler(org.springframework.web.HttpRequestMethodNotSupportedException.class)
 ResponseEntity<?> method(org.springframework.web.HttpRequestMethodNotSupportedException e){
  var allowed=e.getSupportedHttpMethods()==null?Set.<org.springframework.http.HttpMethod>of():e.getSupportedHttpMethods();
  return withHeader(response(405,"METHOD_NOT_ALLOWED","Request method is not supported for this resource"),"Allow",String.join(", ",allowed.stream().map(org.springframework.http.HttpMethod::name).sorted().toList()));
 }
 @ExceptionHandler(org.springframework.web.HttpMediaTypeNotSupportedException.class) ResponseEntity<?> mediaType(){return response(415,"UNSUPPORTED_MEDIA_TYPE","Request content type is not supported");}
 @ExceptionHandler({org.springframework.web.servlet.resource.NoResourceFoundException.class,org.springframework.web.servlet.NoHandlerFoundException.class}) ResponseEntity<?> notFound(){return response(404,"NOT_FOUND","Resource does not exist");}
 @ExceptionHandler(Exception.class) ResponseEntity<?> other(Exception e){return response(500,"INTERNAL_ERROR","Operation failed; inspect server audit using requestId");}
 private ResponseEntity<?> response(int status,String code,String message){String id=UUID.randomUUID().toString();return ResponseEntity.status(status).header("X-Request-Id",id).body(Map.of("code",code,"message",message,"requestId",id));}
 private static ResponseEntity<?> withHeader(ResponseEntity<?> response,String name,String value){
  if(value.isEmpty())return response;
  var headers=new org.springframework.http.HttpHeaders();headers.putAll(response.getHeaders());headers.set(name,value);
  return new ResponseEntity<>(response.getBody(),headers,response.getStatusCode());
 }
}
