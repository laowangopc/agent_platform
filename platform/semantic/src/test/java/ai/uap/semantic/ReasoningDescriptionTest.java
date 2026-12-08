package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.semanticweb.owlapi.model.*;

/** Phase 4 slice 4 item 3: reasoning justifications read in Chinese, using labels; uncovered axioms keep the OWL text. */
class ReasoningDescriptionTest {
    static final String P = "@prefix :<urn:desc:>. @prefix owl:<http://www.w3.org/2002/07/owl#>. @prefix rdfs:<http://www.w3.org/2000/01/rdf-schema#>. @prefix xsd:<http://www.w3.org/2001/XMLSchema#>.\n";
    static final String DECL = P + """
        :Customer a owl:Class; rdfs:label "客户". :Account a owl:Class; rdfs:label "账户". :Vip a owl:Class; rdfs:label "贵宾".
        :Org a owl:Class; rdfs:label "机构". :Robot a owl:Class.
        :holder a owl:ObjectProperty; rdfs:label "持有人". :holds a owl:ObjectProperty; rdfs:label "持有".
        :partOf a owl:ObjectProperty; rdfs:label "隶属". :peer a owl:ObjectProperty; rdfs:label "同业".
        :owner a owl:ObjectProperty. :manages a owl:ObjectProperty; rdfs:label "管理".
        :name a owl:DatatypeProperty; rdfs:label "名称". :balance a owl:DatatypeProperty; rdfs:label "余额".
        :a1 a owl:NamedIndividual; rdfs:label "账户一". :c1 a owl:NamedIndividual; rdfs:label "客户甲". :c2 a owl:NamedIndividual.
        """;

    /** The Chinese text of the single non-declaration, non-annotation axiom that {@code axiom} adds to the declarations. */
    static String text(String axiom) throws Exception {
        OWLOntology base = EngineWorker.ontology(DECL), full = EngineWorker.ontology(DECL + axiom);
        var added = full.logicalAxioms().filter(a -> !base.containsAxiom(a)).toList();
        assertEquals(1, added.size(), added.toString());
        return ReasoningEngine.describe(added.getFirst(), full);
    }

    @Test void relationshipAxiomsUseLabels() throws Exception {
        assertEquals("“持有”与“持有人”互为反向关系", text(":holds owl:inverseOf :holder."));
        assertEquals("每个对象最多有一个“持有人”", text(":holder a owl:FunctionalProperty."));
        assertEquals("每个对象最多被一个对象以“持有人”关联", text(":holder a owl:InverseFunctionalProperty."));
        assertEquals("关系“同业”是对称的：甲与乙有此关系，乙与甲也有", text(":peer a owl:SymmetricProperty."));
        assertEquals("关系“隶属”是非对称的：甲与乙有此关系时，乙与甲一定没有", text(":partOf a owl:AsymmetricProperty."));
        assertEquals("任何对象都不与自身有“隶属”关系", text(":partOf a owl:IrreflexiveProperty."));
        assertEquals("关系“隶属”具有传递性", text(":partOf a owl:TransitiveProperty."));
        assertEquals("“管理”是“持有”的一种", text(":manages rdfs:subPropertyOf :holds."));
        assertEquals("沿“隶属”再经“隶属”可推出“管理”", text(":manages owl:propertyChainAxiom (:partOf :partOf)."));
        assertEquals("具有“持有人”关系的对象属于账户", text(":holder rdfs:domain :Account."));
        assertEquals("“持有人”关系指向的对象属于客户", text(":holder rdfs:range :Customer."));
        assertEquals("“持有”与“管理”是等价的关系", text(":manages owl:equivalentProperty :holds."));
        assertEquals("“同业”、“持有”不会同时连接同一对对象", text(":peer owl:propertyDisjointWith :holds."));
    }

    @Test void anUnlabelledEntityFallsBackToItsShortName() throws Exception {
        assertEquals("每个对象最多有一个“owner”", text(":owner a owl:FunctionalProperty."));
        assertEquals("具有“owner”关系的对象属于Robot", text(":owner rdfs:domain :Robot."));
    }

    @Test void classAndInstanceAxioms() throws Exception {
        assertEquals("贵宾属于客户", text(":Vip rdfs:subClassOf :Customer."));
        assertEquals("客户、机构互不相交，没有对象同时属于其中两个", text(":Customer owl:disjointWith :Org."));
        assertEquals("客户甲的“名称”为“甲”", text(":c1 :name \"甲\"."));
        assertEquals("账户一与客户甲存在“持有人”关系", text(":a1 :holder :c1."));
        assertEquals("c2、客户甲是同一个对象", text(":c1 owl:sameAs :c2."));
        assertEquals("“余额”的取值属于 decimal", text(":balance rdfs:range xsd:decimal."));
        assertEquals("每个对象最多有一个“余额”取值", text(":balance a owl:FunctionalProperty."));
    }

    @Test void classExpressionsAreTranslated() throws Exception {
        assertEquals("贵宾属于至少有一个“持有”指向账户的对象", text(":Vip rdfs:subClassOf [a owl:Restriction; owl:onProperty :holds; owl:someValuesFrom :Account]."));
        assertEquals("账户属于“持有人”只指向客户的对象", text(":Account rdfs:subClassOf [a owl:Restriction; owl:onProperty :holder; owl:allValuesFrom :Customer]."));
        assertEquals("账户属于至多 1 个“持有人”的对象", text(":Account rdfs:subClassOf [a owl:Restriction; owl:onProperty :holder; owl:maxCardinality 1]."));
        assertEquals("贵宾属于至少 2 个“持有”指向账户的对象", text(":Vip rdfs:subClassOf [a owl:Restriction; owl:onProperty :holds; owl:minQualifiedCardinality 2; owl:onClass :Account]."));
        assertEquals("贵宾属于（客户且至少有一个“持有”指向账户的对象）", text(":Vip rdfs:subClassOf [owl:intersectionOf (:Customer [a owl:Restriction; owl:onProperty :holds; owl:someValuesFrom :Account])]."));
        assertEquals("机构属于不属于客户的对象", text(":Org rdfs:subClassOf [owl:complementOf :Customer]."));
        assertEquals("贵宾属于“持有”的反向为客户甲的对象", text(":Vip rdfs:subClassOf [a owl:Restriction; owl:onProperty [owl:inverseOf :holds]; owl:hasValue :c1]."));
    }

    @Test void deepExpressionsAndUncoveredAxiomsKeepTheOwlText() throws Exception {
        String deep = ":Vip rdfs:subClassOf " + "[a owl:Restriction; owl:onProperty :holds; owl:someValuesFrom ".repeat(5) + ":Account" + "]".repeat(5) + ".";
        String described = text(deep);
        assertTrue(described.startsWith("贵宾属于至少有一个“持有”指向至少有一个“持有”指向"), described);
        assertTrue(described.contains("ObjectSomeValuesFrom"), "beyond the depth limit the OWL text is kept: " + described);
        assertTrue(text(":Customer owl:hasKey (:name).").startsWith("规则："));
    }

    @Test void aGeneratedPackageExplainsItsRelationshipInChinese() throws Exception {
        var types = List.<Map<String,Object>>of(
            Map.of("id", "Customer", "name", "客户", "fields", List.of(Map.of("name", "name", "type", "string", "required", true))),
            Map.of("id", "Account", "name", "账户", "fields", List.of(Map.of("name", "holder", "type", "string", "required", true, "refType", "Customer"))));
        var rel = Map.<String,Object>of("id", "heldBy", "label", "持有人", "source", "Account", "target", "Customer", "sourceField", "holder", "inverse", Map.of("id", "holds", "label", "持有"));
        var generated = ModelGenerator.generate(Map.of("operation", "model-generate", "packageId", "desc-demo", "objectTypes", types, "relationships", List.of(rel)));
        assertEquals(true, generated.get("valid"), String.valueOf(generated.get("errors")));
        String facts = "@prefix uap:<urn:uap:desc-demo:>. @prefix owl:<http://www.w3.org/2002/07/owl#>. uap:a1 a owl:NamedIndividual. uap:c1 a owl:NamedIndividual. uap:a1 uap:holder uap:c1.";
        String schema = (String) generated.get("turtle");
        var request = new LinkedHashMap<String,Object>(Map.of("id", "desc-pinned", "turtle", schema + "\n" + facts, "questionType", "entails", "kind", "objectProperty",
            "subject", "urn:uap:desc-demo:c1", "predicate", "urn:uap:desc-demo:holds", "object", "urn:uap:desc-demo:a1"));
        request.put("sourceDocuments", List.of(
            Map.of("sourceId", "schema", "path", "schema/generated.ttl", "kind", "ONTOLOGY_FILE", "content", schema, "sha256", SnapshotStore.digest(schema)),
            Map.of("sourceId", "facts", "path", "business-facts.ttl", "kind", "BUSINESS_FACTS", "content", facts, "sha256", SnapshotStore.digest(facts))));
        var result = ReasoningEngine.run(request);
        assertEquals("TRUE", result.get("truth"), result.toString());
        var descriptions = OntologyEngine.maps(OntologyEngine.map(result.get("explanation")).get("justifications")).stream()
            .flatMap(g -> OntologyEngine.maps(g.get("axioms")).stream()).map(a -> a.get("description").toString()).toList();
        assertTrue(descriptions.contains("“持有”与“持有人”互为反向关系"), descriptions.toString());
        assertTrue(descriptions.stream().noneMatch(d -> d.startsWith("规则：")), descriptions.toString());
    }
}
