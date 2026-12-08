package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

/** Phase 4 slice 4 item 1: one generator for TBox, RBox and SHACL from the object model; relationships are first-class. */
class ModelGeneratorTest {
    static Map<String,Object> field(String name, String type, boolean required, String refType) {
        var f = new LinkedHashMap<String,Object>(Map.of("name", name, "type", type, "required", required));
        if (refType != null) f.put("refType", refType);
        return f;
    }

    static List<Map<String,Object>> types() {
        return List.of(
            Map.of("id", "Customer", "name", "客户", "fields", List.of(field("name", "string", true, null))),
            Map.of("id", "Account", "name", "账户", "fields", List.of(field("balance", "number", false, null), field("holder", "string", true, "Customer"))));
    }

    static Map<String,Object> generate(List<Map<String,Object>> types, List<Map<String,Object>> relationships, String turtle) throws Exception {
        var request = new LinkedHashMap<String,Object>(Map.of("operation", "model-generate", "packageId", "bank-demo", "objectTypes", types, "relationships", relationships));
        if (turtle != null) request.put("turtle", turtle);
        return ModelGenerator.generate(request);
    }

    static Map<String,Object> holder(Object... extra) {
        var r = new LinkedHashMap<String,Object>(Map.of("id", "heldBy", "label", "持有人", "source", "Account", "target", "Customer", "sourceField", "holder"));
        for (int i = 0; i < extra.length; i += 2) r.put(extra[i].toString(), extra[i + 1]);
        return r;
    }

    @Test void aPackageWithoutRelationshipsGetsTheOldShapesPlusDomainRangeAndLabels() throws Exception {
        var out = generate(types(), List.of(), null);
        assertEquals(true, out.get("valid"), String.valueOf(out.get("errors")));
        // The shapes are exactly what Studio's former generatedOntology() produced.
        assertEquals(String.join("\n",
            "@prefix uap: <urn:uap:bank-demo:> .", "@prefix sh: <http://www.w3.org/ns/shacl#> .", "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
            "uap:CustomerShape a sh:NodeShape ; sh:targetClass uap:Customer ; sh:property [ sh:path uap:name ; sh:datatype xsd:string ; sh:maxCount 1 ; sh:minCount 1 ] .",
            "uap:AccountShape a sh:NodeShape ; sh:targetClass uap:Account ; sh:property [ sh:path uap:balance ; sh:datatype xsd:decimal ; sh:maxCount 1 ] ; sh:property [ sh:path uap:holder ; sh:nodeKind sh:IRI ; sh:class uap:Customer ; sh:maxCount 1 ; sh:minCount 1 ] ."),
            out.get("generatedShapes"));
        String turtle = (String) out.get("generatedTurtle");
        assertTrue(turtle.contains("uap:holder a owl:ObjectProperty ; rdfs:domain uap:Account ; rdfs:range uap:Customer ."), turtle);
        assertTrue(turtle.contains("uap:balance a owl:DatatypeProperty ; rdfs:domain uap:Account ; rdfs:range xsd:decimal ."), turtle);
        assertTrue(turtle.contains("uap:Customer a owl:Class ; rdfs:label \"客户\" ."), turtle);
        assertFalse(turtle.contains("FunctionalProperty"), "no characteristic is invented for a default relationship");
        assertEquals("OWL2_DL", out.get("profile"));
        assertEquals(true, out.get("consistent"));
        assertEquals(false, OntologyEngine.maps(out.get("relationships")).getFirst().get("declared"));
    }

    @Test void theOutputIsDeterministic() throws Exception {
        var rel = List.of(holder("inverse", Map.of("id", "holds", "label", "持有"), "cardinality", "one", "characteristics", List.of("inverseFunctional", "functional")));
        assertEquals(generate(types(), rel, null), generate(types(), rel, null));
    }

    @Test void aDeclaredRelationshipGeneratesItsInverseLabelsAndCharacteristics() throws Exception {
        var out = generate(types(), List.of(holder("inverse", Map.of("id", "holds", "label", "持有"), "characteristics", List.of("functional"))), null);
        assertEquals(true, out.get("valid"), String.valueOf(out.get("errors")));
        String turtle = (String) out.get("generatedTurtle");
        assertTrue(turtle.contains("uap:holder a owl:ObjectProperty ; rdfs:label \"持有人\" ; rdfs:domain uap:Account ; rdfs:range uap:Customer ."), turtle);
        assertTrue(turtle.contains("uap:holder a owl:FunctionalProperty ."), turtle);
        assertTrue(turtle.contains("uap:holds a owl:ObjectProperty ; owl:inverseOf uap:holder ; rdfs:label \"持有\" ."), turtle);
        var kinds = OntologyEngine.maps(out.get("axioms")).stream().map(a -> a.get("kind")).toList();
        assertTrue(kinds.containsAll(List.of("InverseObjectProperties", "FunctionalProperty", "PropertyDomain", "PropertyRange")), kinds.toString());
        assertEquals("OWL2_DL", out.get("profile"));
    }

    static Map<String,Object> shapeCheck(Map<String,Object> generated, String data) throws Exception {
        var result = EngineWorker.validate(Map.of("operation", "validate", "turtle", generated.get("turtle") + "\n" + data, "shapes", generated.get("shapes")));
        return OntologyEngine.map(result.get("shapeValidation"));
    }

    static final String DATA = "@prefix uap: <urn:uap:bank-demo:> . @prefix owl: <http://www.w3.org/2002/07/owl#> . ";

    @Test void oneToOneAndRequiredInverseAreCheckedBySHACL() throws Exception {
        var out = generate(types(), List.of(holder("cardinality", "one", "inverse", Map.of("id", "holds", "required", true))), null);
        assertEquals(true, out.get("valid"), String.valueOf(out.get("errors")));
        String ok = DATA + "uap:c1 a owl:NamedIndividual, uap:Customer ; uap:name \"甲\" . uap:a1 a owl:NamedIndividual, uap:Account ; uap:holder uap:c1 .";
        assertEquals(true, shapeCheck(out, ok).get("violationFree"));
        String twoAccounts = ok + " uap:a2 a owl:NamedIndividual, uap:Account ; uap:holder uap:c1 .";
        var q = shapeCheck(out, twoAccounts);
        assertEquals(false, q.get("violationFree"));
        assertTrue(OntologyEngine.maps(q.get("results")).stream().anyMatch(r -> "urn:uap:bank-demo:c1".equals(r.get("focusNode"))), q.toString());
        String noAccount = ok + " uap:c2 a owl:NamedIndividual, uap:Customer ; uap:name \"乙\" .";
        assertEquals(false, shapeCheck(out, noAccount).get("violationFree"));
        // many-to-one (the default) allows two accounts per customer
        var many = generate(types(), List.of(holder()), null);
        assertEquals(true, shapeCheck(many, twoAccounts).get("violationFree"));
    }

    @Test void invalidRelationshipsAreRefusedWithReasons() throws Exception {
        var selfTypes = List.<Map<String,Object>>of(Map.of("id", "Org", "fields", List.of(field("parent", "string", false, "Org"))), types().get(0), types().get(1));
        Map<String,Map<String,Object>> cases = new LinkedHashMap<>();
        cases.put("RELATIONSHIP_FIELD_MISMATCH", holder("sourceField", "balance"));
        cases.put("RELATIONSHIP_END_MISSING", holder("target", "Branch"));
        cases.put("RELATIONSHIP_CARDINALITY_INVALID", holder("cardinality", "several"));
        cases.put("RELATIONSHIP_CHARACTERISTIC_INVALID", holder("characteristics", List.of("reflexive")));
        cases.put("RELATIONSHIP_CHARACTERISTIC_CONFLICT", holder("characteristics", List.of("symmetric")));
        cases.put("RELATIONSHIP_LINK_INVALID", holder("linkObjectType", "Customer"));
        cases.put("RELATIONSHIP_INVERSE_INVALID", holder("inverse", Map.of("id", "9bad")));
        for (var e : cases.entrySet()) {
            var out = generate(types(), List.of(e.getValue()), null);
            assertEquals(false, out.get("valid"), e.getKey());
            assertFalse(out.containsKey("generatedTurtle"), e.getKey());
            assertTrue(OntologyEngine.maps(out.get("errors")).stream().anyMatch(x -> e.getKey().equals(x.get("code"))), e.getKey() + " " + out.get("errors"));
        }
        var transitiveFunctional = Map.<String,Object>of("id", "partOf", "source", "Org", "target", "Org", "sourceField", "parent", "characteristics", List.of("transitive", "functional"));
        assertEquals("RELATIONSHIP_CHARACTERISTIC_CONFLICT", OntologyEngine.maps(generate(selfTypes, List.of(transitiveFunctional), null).get("errors")).getFirst().get("code"));
        var transitive = Map.<String,Object>of("id", "partOf", "source", "Org", "target", "Org", "sourceField", "parent", "characteristics", List.of("transitive"));
        var ok = generate(selfTypes, List.of(transitive), null);
        assertEquals(true, ok.get("valid"), String.valueOf(ok.get("errors")));
        assertEquals("OWL2_DL", ok.get("profile"));
        assertEquals("RELATIONSHIP_ID_INVALID", OntologyEngine.maps(generate(types(), List.of(holder(), holder()), null).get("errors")).getFirst().get("code"));
    }

    @Test void aLinkObjectTypeCarriesTheRelationshipsOwnProperties() throws Exception {
        var guarantee = Map.<String,Object>of("id", "Guarantee", "name", "担保", "fields", List.of(field("guarantor", "string", true, "Customer"), field("account", "string", true, "Account"), field("startDate", "date", true, null)));
        var all = new ArrayList<>(types()); all.add(guarantee);
        var rel = Map.<String,Object>of("id", "guarantees", "label", "担保", "source", "Guarantee", "target", "Account", "sourceField", "account", "linkObjectType", "Guarantee");
        var out = generate(all, List.of(rel), null);
        assertEquals(false, out.get("valid"), "the link type must point at the relationship's two ends: Guarantee->Account is not Customer<->Account");
        var proper = Map.<String,Object>of("id", "guaranteedAccount", "label", "被担保账户", "source", "Account", "target", "Customer", "sourceField", "holder", "linkObjectType", "Guarantee");
        var ok = generate(all, List.of(proper), null);
        assertEquals(true, ok.get("valid"), String.valueOf(ok.get("errors")));
        // xsd:date is not an OWL 2 datatype, so a date field gets no OWL range (SHACL still checks xsd:date).
        assertTrue(((String) ok.get("generatedTurtle")).contains("uap:startDate a owl:DatatypeProperty ; rdfs:domain uap:Guarantee ."));
        assertTrue(((String) ok.get("generatedShapes")).contains("sh:path uap:startDate ; sh:datatype xsd:date"));
    }

    @Test void mergeKeepsHandWrittenDefinitionsAndReplacesTheGeneratedBlock() throws Exception {
        String hand = "@prefix uap: <urn:uap:bank-demo:> . @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . @prefix owl: <http://www.w3.org/2002/07/owl#> .\nuap:VipCustomer a owl:Class ; rdfs:subClassOf uap:Customer .";
        var first = generate(types(), List.of(), hand);
        assertEquals(true, first.get("valid"), String.valueOf(first.get("errors")));
        var second = generate(types(), List.of(holder("inverse", Map.of("id", "holds"))), (String) first.get("turtle"));
        String turtle = (String) second.get("turtle");
        assertTrue(turtle.startsWith(hand), turtle);
        assertEquals(1, turtle.split(ModelGenerator.BEGIN, -1).length - 1);
        assertTrue(turtle.contains("owl:inverseOf uap:holder"));
    }

    @Test void aResultOutsideOwl2DlIsNotReturned() throws Exception {
        String hand = "@prefix uap: <urn:uap:bank-demo:> . @prefix owl: <http://www.w3.org/2002/07/owl#> .\nuap:holder a owl:TransitiveProperty .";
        var out = generate(types(), List.of(holder("characteristics", List.of("functional"))), hand);
        assertEquals(false, out.get("valid"));
        assertEquals("UNSUPPORTED", out.get("profile"));
        assertFalse(out.containsKey("turtle"));
        assertEquals("OWL2_DL_PROFILE_VIOLATION", OntologyEngine.maps(out.get("errors")).getFirst().get("code"));
    }
}
