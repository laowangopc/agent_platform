package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.io.InputStream;
import java.util.*;
import org.junit.jupiter.api.Test;

/**
 * Phase 4 slice 4 item 4: an object model drafted from a data source goes through the item-1 generator unchanged.
 * The fixture is the Worker's draft of the TEST_ONLY PostgreSQL schema (worker/tests/fixtures/model_draft_setup.sql)
 * with the preview-only annotations removed, as Studio merges it; the Worker's contract test asserts that the live
 * draft still equals this file.
 */
class ModelDraftGenerationTest {
    @Test @SuppressWarnings("unchecked") void aDraftedModelGeneratesAConsistentOwl2DlOntology() throws Exception {
        Map<String,Object> draft;
        try (InputStream in = getClass().getResourceAsStream("/model-draft-postgres.json")) {
            draft = new ObjectMapper().readValue(in, Map.class);
        }
        var request = new LinkedHashMap<String,Object>(Map.of("operation", "model-generate", "packageId", "drafted-demo",
            "objectTypes", draft.get("objectTypes"), "relationships", draft.get("relationships")));
        var out = ModelGenerator.generate(request);
        assertEquals(true, out.get("valid"), String.valueOf(out.get("errors")));
        assertEquals("OWL2_DL", out.get("profile"));
        assertEquals(true, out.get("consistent"));
        String turtle = (String) out.get("generatedTurtle"), shapes = (String) out.get("generatedShapes");
        assertTrue(turtle.contains("uap:Customers a owl:Class ; rdfs:label \"客户\" ."), turtle);
        assertTrue(turtle.contains("uap:home_branch a owl:ObjectProperty ; rdfs:label \"home_branch\" ; rdfs:domain uap:Customers ; rdfs:range uap:Branches ."), turtle);
        assertTrue(shapes.contains("sh:path uap:home_branch ; sh:nodeKind sh:IRI ; sh:class uap:Branches ; sh:maxCount 1"), shapes);
        assertTrue(shapes.contains("sh:path uap:vip ; sh:datatype xsd:boolean ; sh:maxCount 1 ; sh:minCount 1"), shapes);
        var relationships = OntologyEngine.maps(out.get("relationships"));
        assertEquals(List.of("home_branch"), relationships.stream().map(r -> r.get("id")).toList());
        assertEquals(true, relationships.getFirst().get("declared"));
    }
}
