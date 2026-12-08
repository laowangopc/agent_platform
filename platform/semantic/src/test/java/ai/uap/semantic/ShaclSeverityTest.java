package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

/** Phase 4 slice 4 item 2: structured SHACL results; only sh:Violation fails a validation. */
class ShaclSeverityTest {
    static final String PREFIX = "@prefix :<urn:severity:>. @prefix owl:<http://www.w3.org/2002/07/owl#>. @prefix sh:<http://www.w3.org/ns/shacl#>. @prefix xsd:<http://www.w3.org/2001/XMLSchema#>. ";
    static final String DATA = PREFIX + ":Account a owl:Class. :status a owl:DatatypeProperty. :note a owl:DatatypeProperty. :A1 a owl:NamedIndividual,:Account; :status \"OPEN\".";
    static final List<Map<String,Object>> PLAN = List.of(Map.of("shapeIri", "urn:severity:AccountShape", "expectedFocusNodes", List.of("urn:severity:A1")));

    static String shapes(String severity) {
        return PREFIX + ":AccountShape a sh:NodeShape; sh:targetClass :Account; sh:property [sh:path :note; sh:minCount 1"
            + (severity == null ? "" : "; sh:severity sh:" + severity) + "; sh:message \"备注缺失\"].";
    }

    static Map<String,Object> validate(String shapes) throws Exception {
        return EngineWorker.validate(Map.of("operation", "validate", "turtle", DATA, "shapes", shapes, "validationPlan", Map.of("version", "1", "defaultView", "asserted", "shapes", PLAN)));
    }

    static Map<String,Object> quality(Map<String,Object> result) { return OntologyEngine.map(result.get("shapeValidation")); }

    @Test void aWarningIsRecordedButDoesNotFail() throws Exception {
        var result = validate(shapes("Warning"));
        var q = quality(result);
        assertEquals(true, result.get("valid"));
        assertEquals(false, q.get("conforms"));          // raw SHACL verdict kept for audit
        assertEquals(true, q.get("violationFree"));
        assertEquals(Map.of("Violation", 0, "Warning", 1, "Info", 0), q.get("severityCounts"));
        assertEquals(List.of(), q.get("violations"));
        var item = OntologyEngine.maps(q.get("results")).getFirst();
        assertEquals("Warning", item.get("severity"));
        assertEquals("urn:severity:A1", item.get("focusNode"));
        assertEquals("urn:severity:AccountShape", OntologyEngine.maps(q.get("targetCoverage")).getFirst().get("shapeIri"));
        assertEquals("http://www.w3.org/ns/shacl#MinCountConstraintComponent", item.get("constraintComponent"));
        assertEquals("备注缺失", item.get("message"));
        var data = SemanticControls.validation(Map.of("profile", "OWL2_DL", "consistent", true), q).stream().filter(c -> c.get("controlId").equals("CTL-ONT-DATA")).findFirst().orElseThrow();
        assertEquals("pass", data.get("checkOutcome"));
    }

    @Test void anInfoIsRecordedButDoesNotFail() throws Exception {
        var result = validate(shapes("Info"));
        assertEquals(true, result.get("valid"));
        assertEquals(Map.of("Violation", 0, "Warning", 0, "Info", 1), quality(result).get("severityCounts"));
    }

    @Test void aViolationStillFailsAndAnUndeclaredSeverityIsAViolation() throws Exception {
        for (String severity : new String[] {"Violation", null}) {
            var result = validate(shapes(severity));
            var q = quality(result);
            assertEquals(false, result.get("valid"), String.valueOf(severity));
            assertEquals(false, q.get("violationFree"));
            assertEquals(1, ((List<?>) q.get("violations")).size());
            assertEquals("Violation", OntologyEngine.maps(q.get("results")).getFirst().get("severity"));
            var data = SemanticControls.validation(Map.of("profile", "OWL2_DL", "consistent", true), q).stream().filter(c -> c.get("controlId").equals("CTL-ONT-DATA")).findFirst().orElseThrow();
            assertEquals("fail", data.get("checkOutcome"));
        }
    }

    static org.apache.jena.rdf.model.Model model(String turtle) {
        var m = org.apache.jena.rdf.model.ModelFactory.createDefaultModel();
        m.read(new java.io.StringReader(turtle), null, "TTL");
        return m;
    }

    @Test void theOntologyBundlePathDecidesBySeverityToo() {
        var warned = OntologyEngine.shacl(model(shapes("Warning")), model(DATA), false);
        assertEquals(true, warned.get("valid"));
        assertEquals(false, warned.get("conforms"));
        assertEquals(Map.of("Violation", 0, "Warning", 1, "Info", 0), warned.get("severityCounts"));
        var violated = OntologyEngine.shacl(model(shapes(null)), model(DATA), false);
        assertEquals(false, violated.get("valid"));
        assertEquals(1, ((List<?>) violated.get("violations")).size());
    }

    @Test void aConformingGraphHasNoResults() throws Exception {
        var result = EngineWorker.validate(Map.of("operation", "validate", "turtle", DATA + " :A1 :note \"ok\".", "shapes", shapes("Warning"), "validationPlan", Map.of("version", "1", "defaultView", "asserted", "shapes", PLAN)));
        var q = quality(result);
        assertEquals(true, result.get("valid"));
        assertEquals(true, q.get("conforms"));
        assertEquals(List.of(), q.get("results"));
    }
}
