package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.junit.jupiter.api.Test;

class DecisionEditorCompatibilityTest {
 private String model() throws Exception {try(var input=getClass().getResourceAsStream("/editor-decision-table.dmn")){assertNotNull(input);return new String(input.readAllBytes(),StandardCharsets.UTF_8);}}
 @SuppressWarnings("unchecked") private Map<String,Object> decision(Object amount) throws Exception {var inputs=new LinkedHashMap<String,Object>();if(amount!=null)inputs.put("amount",amount);var response=DecisionEngine.decide(Map.of("dmn",model(),"inputs",inputs));return ((List<Map<String,Object>>)response.get("decisions")).stream().filter(d->"review_level".equals(d.get("id"))).findFirst().orElseThrow();}
 @Test void standardEditorTableExecutesBoundaryAmounts() throws Exception {assertEquals("常规复核",decision(999).get("value"));assertEquals("重点复核",decision(1000).get("value"));assertEquals("重点复核",decision(1001).get("value"));}
 @Test void missingInputNeverBecomesAResult() throws Exception {var result=decision(null);assertEquals("unknown",result.get("status"));assertNull(result.get("value"));}
 @Test void importingRemoteModelsRemainsForbidden() throws Exception {String xml=model().replace("<dmn:inputData", "<dmn:import namespace=\"https://example.invalid/model\" locationURI=\"https://example.invalid/model.dmn\"/><dmn:inputData");assertThrows(IllegalArgumentException.class,()->DecisionEngine.decide(Map.of("dmn",xml,"inputs",Map.of("amount",1000))));}
}
