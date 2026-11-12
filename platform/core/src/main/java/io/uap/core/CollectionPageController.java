package io.uap.core;
import java.util.Map;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

@RestController
public class CollectionPageController {
 final CollectionPageService pages;
 public CollectionPageController(CollectionPageService p){pages=p;}
 @GetMapping("/api/data/{kind}") Object page(@AuthenticationPrincipal Identity who,@PathVariable String kind,@RequestParam Map<String,String> query){return pages.page(who,kind,query);}
 @GetMapping("/api/data/objects/statistic") Object statistic(@AuthenticationPrincipal Identity who,@RequestParam Map<String,String> query){return pages.statistic(who,query);}
}
