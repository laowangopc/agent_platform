package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

/** Terminal diagnostics preserve the failing phase without exposing node values. */
class RunDiagnosticsTest {
 @Test void failedWorkflowKeepsCodeAndFailingNodeWithoutBusinessPayload(){
  var result=Map.<String,Object>of("errorType","CONNECTOR_FAILED","outputs",Map.of("secret","private-business-value"),
   "nodeStates",Map.of("root:archive:1",Map.of("nodeId","archive","status","FAILED","errorType","CONNECTOR_FAILED","inputs","private-business-value"),
                       "root:review:1",Map.of("nodeId","review","status","COMPLETED","formData","private-business-value")));
  var safe=RunService.workflowDiagnostics(result);
  assertEquals("CONNECTOR_FAILED",safe.get("errorType"));assertEquals("archive",safe.get("failedNodeId"));
  assertEquals(Map.of("nodeId","archive","status","FAILED","errorType","CONNECTOR_FAILED"),map(safe.get("nodeStates")).get("root:archive:1"));
  assertFalse(safe.toString().contains("private-business-value"));assertFalse(safe.containsKey("outputs"));
 }
 @Test void malformedUpstreamDiagnosticsCannotEchoArbitraryBusinessStrings(){
  var safe=RunService.workflowDiagnostics(Map.of("errorType","failure for customer private-business-value", "nodeStates",Map.of("root:valid:1",Map.of("nodeId","valid","status","FAILED","errorType","private-business-value with spaces"),"bad private-business-value",Map.of("nodeId","valid","status","FAILED"))));
  assertEquals("EXECUTION_FAILURE",safe.get("errorType"));assertEquals(1,map(safe.get("nodeStates")).size());assertFalse(safe.toString().contains("private-business-value"));
 }
 @Test void successfulPayloadDoesNotInventFailure(){assertTrue(RunService.workflowDiagnostics(Map.of("result",Map.of("summary","completed"))).isEmpty());}
}
