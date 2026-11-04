package io.uap.core;
import java.util.Map;
import org.springframework.http.MediaType;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.multipart.MultipartFile;
@RestController
public class TabularImportController {
 final TabularImportService imports;
 public TabularImportController(TabularImportService imports){this.imports=imports;}
 @PostMapping(value="/api/tables/parse",consumes=MediaType.MULTIPART_FORM_DATA_VALUE)
 Object parse(@AuthenticationPrincipal Identity who,@RequestPart MultipartFile file,@RequestParam String packageId,@RequestParam String version,@RequestParam(required=false)String sheet){return imports.parse(who,file,packageId,version,sheet);}
 @PostMapping("/api/tables/{id}/preview") Object preview(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return imports.preview(who,id,body);}
 @PostMapping("/api/tables/{id}/commit") Object commit(@AuthenticationPrincipal Identity who,@PathVariable String id,@RequestBody Map<String,Object> body){return imports.commit(who,id,body);}
}
