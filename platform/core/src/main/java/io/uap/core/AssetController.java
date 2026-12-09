package io.uap.core;
import static io.uap.core.Json.*;
import java.util.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.http.*;
@RestController
public class AssetController {
 @org.springframework.beans.factory.annotation.Autowired ConnectionHistoryService history;
 @GetMapping("/api/connections/{id}/revisions") Object connectionHistory(@AuthenticationPrincipal Identity who,@PathVariable String id){return history.list(who,id);}
 @PostMapping("/api/connections/{id}/revisions/{revision}/revoke") Object revokeConnection(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable long revision){return history.revoke(who,id,revision);}
 final AssetService assets;final PlatformService p;final GovernanceService governance;
 public AssetController(AssetService a,PlatformService p,GovernanceService g){assets=a;this.p=p;governance=g;}
 @PutMapping("/api/packages/{id}/versions/{version}") Object update(@AuthenticationPrincipal Identity who,@PathVariable String id,@PathVariable String version,@RequestBody Map<String,Object> body){return p.updateDraft(who,id,version,body);}
 @GetMapping("/api/connections") Object connections(@AuthenticationPrincipal Identity who){return assets.connections(who);}
 @PostMapping("/api/connections") Object create(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return assets.saveConnection(who,null,body,true);}
 @PutMapping("/api/connections/{id}") Object updateConnection(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return assets.saveConnection(who,id,body,false);}
 @DeleteMapping("/api/connections/{id}") Object delete(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestParam(required=false) Long expectedRevision,@RequestBody(required=false) Map<String,Object> body){return assets.deleteConnection(who,id,PlatformService.revision(expectedRevision==null?map(body).get("expectedRevision"):expectedRevision));}
 @PostMapping("/api/connections/{id}/discover") Object discover(@AuthenticationPrincipal Identity who,@PathVariable String id){return assets.discover(who,id);}
 @PostMapping("/api/connections/{id}/draft-model") Object draftModel(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody(required=false) Map<String,Object> body){return assets.draftModel(who,id,body==null?Map.of():body);}
 @PostMapping("/api/connections/{id}/call") Object call(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){if(body.containsKey("_connectionRevision"))throw ApiException.bad("Connection revision is fixed by published mappings or capability bindings");return assets.call(who,id,body);}
 @PostMapping("/api/mappings/preview") Object preview(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return assets.mapping(who,body,false);}
 @PostMapping("/api/mappings/sync") Object sync(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return assets.mapping(who,body,true);}
 @PostMapping(value="/api/knowledge/documents",consumes=MediaType.MULTIPART_FORM_DATA_VALUE) Object upload(@AuthenticationPrincipal Identity who,@RequestPart MultipartFile file,@RequestParam(required=false)String packageId,@RequestParam(defaultValue="personal")String scope){return assets.upload(who,file,packageId,scope);}
 @GetMapping("/api/knowledge/documents") Object documents(@AuthenticationPrincipal Identity who){return assets.documents(who);}
 @PostMapping("/api/knowledge/search") Object search(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return assets.search(who,body);}
 @GetMapping("/api/artifacts/{id}/revisions") Object revisions(@AuthenticationPrincipal Identity who,@PathVariable String id){return assets.revisions(who,id);}
 @PostMapping("/api/artifacts/{id}/revisions") Object revise(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return assets.revise(who,id,body);}
 @PostMapping("/api/artifacts/preview") Object previewReport(@AuthenticationPrincipal Identity who,@RequestBody Map<String,Object> body){return assets.preview(who,body);}
 @GetMapping("/api/artifacts/{id}/pdf") ResponseEntity<byte[]> pdf(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestParam(required=false)Integer revision){return ResponseEntity.ok().contentType(MediaType.APPLICATION_PDF).header("Content-Disposition","attachment; filename=report-"+Json.id(id)+".pdf").body(assets.pdf(who,id,revision));}
 @GetMapping("/api/governance/policies") Object policies(@AuthenticationPrincipal Identity who){governance.effective(who).require("ADMIN");governance.check(who,"governance.read",null,null);return p.db.queryForList("SELECT subject_id,revision,payload,updated_at FROM access_policies WHERE tenant_id=?",who.tenantId()).stream().map(r->{var d=p.lower(r);d.put("policy",p.json.read(p.text(r,"payload")));d.remove("payload");return d;}).toList();}
 @PutMapping("/api/governance/policies/{subject}") Object policy(@AuthenticationPrincipal Identity who,@PathVariable String subject,@RequestBody Map<String,Object> body){var result=governance.put(who,subject,body);p.audit(who,"ACCESS_POLICY_UPDATED",subject,Map.of("revision",result.get("revision")));return result;}
}
