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
 @ExceptionHandler(Exception.class) ResponseEntity<?> other(Exception e){return response(500,"INTERNAL_ERROR","Operation failed; inspect server audit using requestId");}
 private ResponseEntity<?> response(int status,String code,String message){String id=UUID.randomUUID().toString();return ResponseEntity.status(status).header("X-Request-Id",id).body(Map.of("code",code,"message",message,"requestId",id));}
}
