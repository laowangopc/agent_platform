package io.uap.core;
import static org.junit.jupiter.api.Assertions.*;
import static io.uap.core.Json.*;
import java.util.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;

class ControlGateServiceTest {
    final ControlGateService gates=new ControlGateService(new Json(new ObjectMapper()));
    Map<String,Object> raw(String execution,String outcome){var r=new LinkedHashMap<String,Object>();r.put("controlId","CTL-TEST");r.put("executionStatus",execution);r.put("checkOutcome",outcome);r.put("applicability","required");r.put("executionEvidenceRef","verified-result");return r;}
    @Test void onlyCompletedExpectedPassWithVerifiedEvidenceQualifies(){
        var pass=ControlGateService.mapControl(raw("completed","pass"),Set.of("verified-result"),false);assertEquals("eligible",pass.get("gateDecision"));
        assertEquals("blocked",ControlGateService.mapControl(raw("completed","fail"),Set.of("verified-result"),false).get("gateDecision"));
        assertEquals("EXECUTION_EVIDENCE_MISSING",ControlGateService.mapControl(raw("completed","pass"),Set.of(),false).get("reasonCode"));
    }
    @Test void incompleteAndUnknownStatusesNeverQualifyOrBecomeLogicalFalse(){
        for(String state:List.of("timeout","incomplete","not_supported","not_run","error","new_enum")){
            var result=ControlGateService.mapControl(raw(state,null),Set.of("verified-result"),false);assertEquals("blocked",result.get("gateDecision"));assertNull(result.get("checkOutcome"));assertFalse(result.containsKey("truth"));
            assertEquals("blocked",ControlGateService.mapControl(raw(state,"pass"),Set.of("verified-result"),false).get("gateDecision"));
        }
    }
    @Test void clientScopeBooleansAndStringsDoNotProveAuthority(){
        var scope=raw("not_run",null);scope.put("applicability","not_applicable");scope.put("notApplicableConfirmed",true);scope.put("applicabilityEvidenceRef","someone-said-approved");
        assertEquals("NON_APPLICABILITY_NOT_CONFIRMED",ControlGateService.mapControl(scope,Set.of(),false).get("reasonCode"));assertEquals("not_applicable",ControlGateService.mapControl(scope,Set.of(),true).get("controlResult"));
        scope.put("executionStatus","timeout");assertEquals("blocked",ControlGateService.mapControl(scope,Set.of(),true).get("gateDecision"));
    }
    @Test void conditionalUnknownAndContradictoryOutcomesAreBlocked(){
        var request=raw("not_run",null);request.put("applicability","conditional");assertEquals("CONDITION_NOT_RESOLVED",ControlGateService.mapControl(request,Set.of(),false).get("reasonCode"));
        request.put("conditionTriggered",true);assertEquals("blocked",ControlGateService.mapControl(request,Set.of(),true).get("gateDecision"));
        assertEquals("EXECUTION_OUTCOME_CONTRADICTION",ControlGateService.mapControl(raw("timeout","pass"),Set.of("verified-result"),true).get("reasonCode"));
    }
    @Test void emptyOrUnknownControlListsCannotPassAggregate(){
        assertEquals("blocked",ControlGateService.aggregate(List.of(),"binding","evidence").get("gateDecision"));
        var validation=Map.<String,Object>of("controlProtocol","uap.semantic-controls/1","controls",List.of());var checked=gates.assess(validation,"d",Map.of());assertEquals("blocked",checked.get("gateDecision"));
        assertThrows(ApiException.class,()->gates.assess(Map.of("controlProtocol","uap.semantic-controls/1","controls",List.of(Map.of("controlId","unknown","executionStatus","completed","checkOutcome","pass","executionEvidenceRef","any","applicability","required"))),"d",Map.of()));
    }
    @Test void diagnosisKeepsTruthSeparateFromDataQualityAndExplanationBudget(){
        var snapshot=Map.<String,Object>of("status","INVALID","digest","fixed","semantic",Map.of("validation",Map.of("validationProfileVersion","uap.semantic-validation/2","valid",false)));
        var result=Map.<String,Object>of("computeStatus","COMPLETE","truth","TRUE","explanation",Map.of("status","AVAILABLE"));var diagnostic=gates.diagnostic(snapshot,result,true);assertEquals(true,diagnostic.get("diagnosticOnly"));assertEquals(false,diagnostic.get("businessUseEligible"));assertNull(diagnostic.get("businessAction"));assertEquals("TRUE",result.get("truth"));
        var ready=Map.<String,Object>of("status","READY","digest","fixed","semantic",Map.of("validation",Map.of("validationProfileVersion","uap.semantic-validation/2","valid",true)));
        assertEquals(true,gates.diagnostic(ready,result,true).get("businessUseEligible"));
        assertEquals(false,gates.diagnostic(ready,Map.of("computeStatus","COMPLETE","truth","TRUE","explanation",Map.of("status","TIMEOUT")),true).get("businessUseEligible"));
        assertEquals(true,gates.diagnostic(ready,Map.of("computeStatus","COMPLETE","truth","TRUE","explanation",Map.of("status","TIMEOUT")),false).get("businessUseEligible"));
        assertEquals(false,gates.diagnostic(ready,Map.of("computeStatus","INCONSISTENT","explanation",Map.of("status","AVAILABLE")),true).get("businessUseEligible"));
        assertEquals(false,gates.diagnostic(ready,Map.of("computeStatus","COMPLETE","truth","UNKNOWN","explanation",Map.of("status","NOT_ENTAILED")),true).get("businessUseEligible"));
    }
    @Test void historicalSnapshotQualityIsNotSilentlyUpgraded(){
        var result=gates.diagnostic(Map.of("status","READY","digest","old"),Map.of("computeStatus","COMPLETE","truth","TRUE"),false);assertEquals("LEGACY_NOT_REASSESSED",result.get("inputQuality"));assertEquals(true,result.get("diagnosticOnly"));
    }
}
