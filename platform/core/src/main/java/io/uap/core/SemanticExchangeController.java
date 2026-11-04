package io.uap.core;

import java.util.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.http.*;
import io.swagger.v3.oas.annotations.Operation;

@RestController
public class SemanticExchangeController {
 final SemanticExchangeService exchange;
 public SemanticExchangeController(SemanticExchangeService exchange){this.exchange=exchange;}
 @Operation(summary="查询固定领域包的离线 JSON-LD 上下文")
 @GetMapping("/api/packages/{id}/versions/{version}/jsonld-contexts")
 Object contexts(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version){return exchange.contexts(who,id,version);}
 @Operation(summary="导出当前授权快照的显式业务对象及来源清单")
 @GetMapping("/api/snapshots/{id}/jsonld")
 Object export(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestParam(required=false) String contextId){return exchange.export(who,id,contextId);}
 @Operation(summary="以标准 JSON-LD 媒体类型下载实例文档，来源清单由相邻导出接口提供")
 @GetMapping(value="/api/snapshots/{id}/jsonld/document",produces="application/ld+json")
 ResponseEntity<Object> document(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestParam(required=false) String contextId){return ResponseEntity.ok().contentType(MediaType.parseMediaType("application/ld+json")).header("Cache-Control","no-store").header("X-Content-Type-Options","nosniff").body(exchange.export(who,id,contextId).get("document"));}
 @Operation(summary="预览 JSON-LD 导入，验证类型、字段、关系、权限与本体约束")
 @PostMapping("/api/semantic/jsonld/imports")
 Object preview(@AuthenticationPrincipal Identity who,@RequestBody String body){if(body.getBytes(java.nio.charset.StandardCharsets.UTF_8).length>4_200_000)throw ApiException.bad("JSON-LD import request exceeds its size limit");Map<String,Object> input;try{input=exchange.json.readData(body);}catch(Exception e){throw ApiException.bad("JSON-LD import requires a valid JSON object");}return exchange.preview(who,input);}
 @GetMapping("/api/semantic/jsonld/imports/{id}")
 Object get(@AuthenticationPrincipal Identity who,@PathVariable String id){return exchange.get(who,id);}
 @Operation(summary="按预览摘要确认导入本平台对象，并生成不可变快照")
 @PostMapping("/api/semantic/jsonld/imports/{id}/commit")
 Object commit(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return exchange.commit(who,id,body);}
}
