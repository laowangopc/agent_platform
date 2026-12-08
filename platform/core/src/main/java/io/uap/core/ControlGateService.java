package io.uap.core;
import static io.uap.core.Json.*;
import java.util.*;
import org.springframework.stereotype.Service;

/** Technical control adapter. Evidence is resolved from internal results/persisted review, never a user boolean. */
@Service
public class ControlGateService {
    static final String VERSION="uap.control-gate/1";
    final Json json;
    public ControlGateService(Json json){this.json=json;}
    public Map<String,Object> assess(Map<String,Object> validation,String binding,Map<String,Object> independentReview){
        if(!"uap.semantic-controls/1".equals(str(validation,"controlProtocol")))return Map.of("protocolVersion",VERSION,"gateDecision","blocked","reasonCode","LEGACY_VALIDATION_RECHECK_REQUIRED","controls",List.of(),"scope","technical_candidate_only","businessAuthorization",false);
        String digest=json.hash(json.write(canonical(validation)));String evidence="sha256:"+digest;
        var source=list(validation.get("controls"));var expected=validation.containsKey("declaredQueryCount")?Set.of("CTL-ONT-PROFILE","CTL-ONT-CONSISTENCY","CTL-ONT-DATA","CTL-ONT-VIEW","CTL-ONT-CQ"):Set.of("CTL-ONT-PROFILE","CTL-ONT-CONSISTENCY","CTL-ONT-DATA","CTL-ONT-VIEW");
        var receipts=new ArrayList<Map<String,Object>>();var found=new HashSet<String>();
        for(var raw:source){String id=required(raw,"controlId");if(!expected.contains(id)||!found.add(id))throw ApiException.bad("Unknown or duplicate engine control");
            String field=str(raw,"executionEvidenceRef");boolean verified=field.equals("engine.profile")||field.equals("engine.consistent")||field.equals("shapeValidation")||field.equals("shapeValidation.targetCoverage")||field.equals("queries");
            var engine=validation.containsKey("dl")?map(validation.get("dl")):validation;var shape=validation.containsKey("shacl")?map(validation.get("shacl")):map(validation.get("shapeValidation"));
            boolean actual=switch(id){case "CTL-ONT-PROFILE"->"OWL2_DL".equals(str(engine,"profile"));case "CTL-ONT-CONSISTENCY"->Boolean.TRUE.equals(engine.get("consistent"));case "CTL-ONT-DATA"->shape.containsKey("violationFree")?Boolean.TRUE.equals(shape.get("violationFree")):Boolean.TRUE.equals(shape.get("conforms"));case "CTL-ONT-VIEW"->Boolean.TRUE.equals(shape.get("coverageComplete"));case "CTL-ONT-CQ"->validation.get("declaredQueryCount") instanceof Number count&&validation.get("executedQueryCount") instanceof Number executed&&count.intValue()==executed.intValue()&&count.intValue()==list(validation.get("queries")).size()&&list(validation.get("queries")).stream().allMatch(q->Boolean.TRUE.equals(q.get("passed")));default->false;};
            var checked=new LinkedHashMap<>(raw);if("completed".equals(str(raw,"executionStatus"))&&"pass".equals(str(raw,"checkOutcome"))&&!actual){checked.put("checkOutcome","fail");checked.put("engineStateMismatch",true);}
            var receipt=mapControl(checked,verified?Set.of(field):Set.of(),false);receipt.put("engineEvidenceField",field);receipt.put("executionEvidenceRef",verified?evidence:null);receipt.put("bindingDigest",binding);receipt.put("evidenceVerifiedBy","CORE_INTERNAL_RESULT");receipts.add(receipt);
        }
        if(!found.equals(expected))receipts.add(mapControl(Map.of("controlId","CTL-CONTROL-COVERAGE","executionStatus","not_run","applicability","required","reasonCode","CONTROL_LIST_INCOMPLETE"),Set.of(),false));
        var quality=validation.containsKey("shacl")?map(validation.get("shacl")):map(validation.get("shapeValidation"));
        boolean reviewed="approve".equals(str(independentReview,"decision"))&&binding.equals(str(independentReview,"definitionDigest"))&&!str(independentReview,"subject").isBlank();
        for(var item:list(quality.get("targetCoverage")))if("not_applicable".equals(str(item,"applicability"))){
            var perShape=map(map(independentReview.get("scopeReviews")).get(str(item,"shapeIri")));boolean scopeReviewed=reviewed||"approve".equals(str(perShape,"decision"))&&!str(perShape,"subject").isBlank()&&!str(perShape,"definitionDigest").isBlank();
            var raw=new LinkedHashMap<String,Object>();raw.put("controlId","SCOPE-"+str(item,"shapeIri"));raw.put("executionStatus","not_run");raw.put("applicability","not_applicable");raw.put("applicabilityEvidenceRef",str(item,"scopeReason"));raw.put("notApplicableConfirmed",scopeReviewed&&!str(item,"scopeReason").isBlank());
            var proof=reviewed?independentReview:perShape;var receipt=mapControl(raw,Set.of(),scopeReviewed);receipt.put("bindingDigest",binding);receipt.put("reviewSubject",proof.get("subject"));receipt.put("applicabilityEvidenceRef",scopeReviewed?"review:"+json.hash(json.write(canonical(proof))):null);receipts.add(receipt);
        }
        return aggregate(receipts,binding,digest);
    }
    static Object canonical(Object value){if(value instanceof Map<?,?> map){var out=new TreeMap<String,Object>();map.forEach((k,v)->out.put(k.toString(),canonical(v)));return out;}if(value instanceof List<?> list)return list.stream().map(ControlGateService::canonical).toList();return value;}
    static Map<String,Object> mapControl(Map<String,Object> raw,Set<String> verifiedReferences,boolean applicabilityVerified){
        var out=new LinkedHashMap<>(raw);out.put("checkOutcome",raw.get("checkOutcome"));String execution=str(raw,"executionStatus"),applicability=str(raw,"applicability"),outcome=str(raw,"checkOutcome");String control="fail",reason="UNKNOWN_EXECUTION_STATUS";boolean eligible=false;
        if(!Set.of("completed","not_run","timeout","incomplete","not_supported","error").contains(execution)){}
        else if(!Set.of("required","conditional","not_applicable").contains(applicability))reason="UNKNOWN_APPLICABILITY";
        else if(!execution.equals("completed")&&!outcome.isBlank())reason="EXECUTION_OUTCOME_CONTRADICTION";
        else if(applicability.equals("conditional")&&!(raw.get("conditionTriggered") instanceof Boolean)){control="not_run";reason="CONDITION_NOT_RESOLVED";}
        else if(applicability.equals("not_applicable")||applicability.equals("conditional")&&Boolean.FALSE.equals(raw.get("conditionTriggered"))){
            if(!Set.of("completed","not_run").contains(execution))reason="NON_APPLICABILITY_EXECUTION_CONTRADICTION";
            else if(!applicabilityVerified||!Boolean.TRUE.equals(raw.get("notApplicableConfirmed"))||str(raw,"applicabilityEvidenceRef").isBlank())reason="NON_APPLICABILITY_NOT_CONFIRMED";
            else if(execution.equals("completed")&&(!outcome.equals("not_applicable")||!verifiedReferences.contains(str(raw,"executionEvidenceRef"))))reason="NON_APPLICABILITY_OUTCOME_CONTRADICTION";
            else{control="not_applicable";reason="CONFIRMED_NOT_APPLICABLE";eligible=true;}
        }
        else if(execution.equals("error"))reason="EXECUTION_ERROR";
        else if(!execution.equals("completed")){control="not_run";reason=switch(execution){case "timeout"->"EXECUTION_TIMEOUT";case "incomplete"->"EXECUTION_INCOMPLETE";case "not_supported"->"EXECUTION_NOT_SUPPORTED";default->str(raw,"reasonCode").isBlank()?"EXECUTION_NOT_RUN":str(raw,"reasonCode");};}
        else if(!Set.of("pass","fail").contains(outcome))reason="UNKNOWN_CHECK_OUTCOME";
        else if(str(raw,"executionEvidenceRef").isBlank()||!verifiedReferences.contains(str(raw,"executionEvidenceRef")))reason="EXECUTION_EVIDENCE_MISSING";
        else{control=outcome;reason=outcome.equals("pass")?"CHECK_PASSED":"CHECK_FAILED";eligible=outcome.equals("pass");}
        out.put("controlResult",control);out.put("reasonCode",reason);out.put("gateDecision",eligible?"eligible":"blocked");return out;
    }
    static Map<String,Object> aggregate(List<Map<String,Object>> receipts,String binding,String digest){
        var out=new LinkedHashMap<String,Object>();boolean eligible=!receipts.isEmpty()&&receipts.stream().allMatch(x->"eligible".equals(x.get("gateDecision")));out.put("protocolVersion",VERSION);out.put("gateDecision",eligible?"eligible":"blocked");out.put("reasonCode",eligible?"ALL_APPLICABLE_CONTROLS_SATISFIED":receipts.isEmpty()?"CONTROL_LIST_EMPTY":"APPLICABLE_CONTROL_BLOCKED");out.put("controls",receipts);out.put("bindingDigest",binding);out.put("executionEvidenceDigest",digest);out.put("scope","technical_candidate_only");out.put("businessAuthorization",false);return out;
    }
    public void require(Map<String,Object> validation,boolean submit){
        var gate=map(validation.get("controlGate"));if(gate.isEmpty()){
            if(submit)throw new ApiException(409,"CONTROL_GATE_RECHECK_REQUIRED","New release submissions require current technical controls");
            return; // Existing published assets retain their historical evidence; new transitions are reassessed.
        }
        if("eligible".equals(gate.get("gateDecision")))return;
        if(submit&&!list(gate.get("controls")).isEmpty()&&list(gate.get("controls")).stream().filter(x->!"eligible".equals(x.get("gateDecision"))).allMatch(x->"NON_APPLICABILITY_NOT_CONFIRMED".equals(x.get("reasonCode"))))return;
        throw new ApiException(409,"CONTROL_GATE_BLOCKED","One or more applicable technical controls are failed, unexecuted or lack verified evidence");
    }
    public Map<String,Object> diagnostic(Map<String,Object> snapshot,Map<String,Object> result,boolean explanationRequested){
        var quality=map(snapshot.get("semantic"));var validation=map(quality.get("validation"));boolean current="uap.semantic-validation/2".equals(str(validation,"validationProfileVersion"));boolean dataReady="READY".equals(str(snapshot,"status"))&&current&&Boolean.TRUE.equals(validation.get("valid"));
        var receipts=new ArrayList<Map<String,Object>>();String digest=json.hash(json.write(canonical(result)));String evidence="sha256:"+digest;
        var check=Map.<String,Object>of("controlId","CTL-INPUT-QUALITY","executionStatus",current?"completed":"not_run","applicability","required","executionEvidenceRef",current?evidence:"");var raw=new LinkedHashMap<>(check);if(current)raw.put("checkOutcome",dataReady?"pass":"fail");raw.put("reasonCode",current?"SNAPSHOT_QUALITY":"LEGACY_VALIDATION_RECHECK_REQUIRED");receipts.add(mapControl(raw,Set.of(evidence),false));
        String compute=str(result,"computeStatus");boolean complete=Set.of("COMPLETE","INCONSISTENT").contains(compute);raw=new LinkedHashMap<>(Map.of("controlId","CTL-QUERY-COMPUTATION","executionStatus",complete?"completed":compute.equals("TIMEOUT")?"timeout":compute.equals("UNSUPPORTED")?"not_supported":compute.equals("RESOURCE_LIMIT")?"incomplete":"error","applicability","required","executionEvidenceRef",evidence));if(complete)raw.put("checkOutcome","pass");receipts.add(mapControl(raw,Set.of(evidence),false));
        raw=new LinkedHashMap<>(Map.of("controlId","CTL-QUERY-CONSISTENCY","executionStatus",complete?"completed":"not_run","applicability","required","executionEvidenceRef",evidence));if(complete)raw.put("checkOutcome",compute.equals("INCONSISTENT")?"fail":"pass");receipts.add(mapControl(raw,Set.of(evidence),false));
        boolean unknown="UNKNOWN".equals(str(result,"truth"));if(unknown)receipts.add(mapControl(Map.of("controlId","CTL-QUERY-DETERMINACY","executionStatus","completed","checkOutcome","fail","applicability","required","executionEvidenceRef",evidence),Set.of(evidence),false));
        if(explanationRequested){String status=str(map(result.get("explanation")),"status");boolean okay=Set.of("AVAILABLE","NOT_APPLICABLE").contains(status);raw=new LinkedHashMap<>(Map.of("controlId","CTL-QUERY-EXPLANATION","executionStatus",okay?"completed":status.equals("TIMEOUT")?"timeout":status.equals("RESOURCE_LIMIT")?"incomplete":"not_run","applicability","required","executionEvidenceRef",evidence));if(okay)raw.put("checkOutcome","pass");receipts.add(mapControl(raw,Set.of(evidence),false));}
        var gate=aggregate(receipts,str(snapshot,"digest"),digest);var meta=new LinkedHashMap<String,Object>();meta.put("snapshotStatus",str(snapshot,"status"));meta.put("validationProfileVersion",str(validation,"validationProfileVersion"));meta.put("snapshotDigest",str(snapshot,"digest"));meta.put("inputQuality",current?(dataReady?"VERIFIED":"INVALID"):"LEGACY_NOT_REASSESSED");meta.put("diagnosticOnly",!dataReady);meta.put("purpose",dataReady?"controlled_read_evidence":"diagnostic");meta.put("businessUseEligible",dataReady&&"eligible".equals(gate.get("gateDecision")));meta.put("businessAction",null);meta.put("controlGate",gate);return meta;
    }
}
