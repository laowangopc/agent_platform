package ai.uap.semantic;
import java.util.*;

/** Engine receipts are evidence of computed checks. Core still owns authorization and release. */
final class SemanticControls {
    static final String VERSION="uap.semantic-controls/1";
    static Map<String,Object> check(String id,boolean passed,String reason,String ref){return receipt(id,"completed",passed?"pass":"fail","required",reason,ref);}
    static Map<String,Object> receipt(String id,String execution,String outcome,String applicability,String reason,String evidence){
        var value=new LinkedHashMap<String,Object>();value.put("controlId",id);value.put("executionStatus",execution);value.put("checkOutcome",outcome);value.put("applicability",applicability);value.put("reasonCode",reason);value.put("executionEvidenceRef",evidence);return value;
    }
    static List<Map<String,Object>> validation(Map<String,Object> engine,Map<String,Object> quality){
        var out=new ArrayList<Map<String,Object>>();out.add(check("CTL-ONT-PROFILE","OWL2_DL".equals(engine.get("profile")),"PROFILE_CHECK","engine.profile"));
        if(engine.get("consistent") instanceof Boolean b)out.add(check("CTL-ONT-CONSISTENCY",b,"CONSISTENCY_CHECK","engine.consistent"));else out.add(receipt("CTL-ONT-CONSISTENCY","not_supported",null,"required","PROFILE_UNSUPPORTED",""));
        // Only sh:Violation fails the data control; Warning/Info are reported in shapeValidation.results.
        out.add(check("CTL-ONT-DATA",Boolean.TRUE.equals(quality.get("violationFree")),"SHACL_CHECK","shapeValidation"));
        out.add(check("CTL-ONT-VIEW",Boolean.TRUE.equals(quality.get("coverageComplete")),"TARGET_COVERAGE_CHECK","shapeValidation.targetCoverage"));
        return out;
    }
}
