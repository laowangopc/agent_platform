package ai.uap.semantic;

import com.fasterxml.jackson.databind.ObjectMapper;
import java.util.Map;

final class Json {
    static final ObjectMapper MAPPER = new ObjectMapper();
    static String string(Map<String, Object> data, String key) {
        Object value = data.get(key);
        return value == null ? "" : value.toString();
    }
    static Map<String, Object> engines() {
        return Map.of("rdf", "Apache Jena 5.2.0", "shacl", "Apache Jena SHACL 5.2.0", "ontology", "OWLAPI 5.1.20", "reasoner", "HermiT 1.4.5.519", "decisions", "KIE DMN/FEEL 8.44.0.Final", "querySemantics", "asserted or finite named-individual materialization; OWL entailment is separate");
    }
}
