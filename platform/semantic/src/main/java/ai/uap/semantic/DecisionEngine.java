package ai.uap.semantic;

import java.io.*;
import java.math.BigDecimal;
import java.nio.charset.StandardCharsets;
import java.util.*;
import javax.xml.XMLConstants;
import javax.xml.parsers.DocumentBuilderFactory;
import org.kie.dmn.api.core.*;
import org.kie.dmn.api.feel.runtime.events.FEELEvent;
import org.kie.dmn.core.internal.utils.DMNRuntimeBuilder;
import org.kie.dmn.feel.FEEL;
import org.kie.internal.io.ResourceFactory;
import org.w3c.dom.*;

final class DecisionEngine {
    private DecisionEngine() {}

    /** Compile without executing; null/missing business facts are not validation failures. */
    static Map<String, Object> validateRules(Map<String, Object> request) {
        List<?> rules = request.get("rules") instanceof List<?> r ? r : List.of();
        List<?> names = request.get("inputNames") instanceof List<?> n ? n : List.of();
        if (rules.size() > 200 || names.size() > 500) throw new IllegalArgumentException("Rule validation limit exceeded");
        List<Map<String,Object>> issues = new ArrayList<>();
        for (Object raw : rules) {
            Map<String,Object> rule = object(raw);
            List<FEELEvent> events = new ArrayList<>();
            try {
                String expression = Json.string(rule, "expression");
                guardExpression(expression);
                FEEL feel = FEEL.newInstance();
                feel.addListener(events::add);
                var context = feel.newCompilerContext();
                for (Object name : names) {
                    if (!(name instanceof String text) || text.isBlank() || text.length() > 180)
                        throw new IllegalArgumentException("Bounded input names required");
                    context.addInputVariableType(text, org.kie.dmn.feel.lang.types.BuiltInType.UNKNOWN);
                }
                var compiled = feel.compile(expression, context);
                if (compiled == null || events.stream().anyMatch(e -> e.getSeverity() == FEELEvent.Severity.ERROR))
                    issues.add(Map.of("id", Json.string(rule, "id"), "code", "FEEL_COMPILE_INVALID", "message", "Expression cannot be compiled against the declared inputs"));
            } catch (Exception error) {
                issues.add(Map.of("id", Json.string(rule, "id"), "code", "FEEL_COMPILE_INVALID", "message", "Expression is invalid, unsupported or exceeds its bounds"));
            }
        }
        return Map.of("valid", issues.isEmpty(), "issues", issues, "engine", "KIE FEEL 8.44.0.Final");
    }

    static Map<String, Object> decide(Map<String, Object> request) throws Exception {
        List<Map<String, Object>> decisions = new ArrayList<>();
        Map<String, Object> inputs = object(request.get("inputs"));
        List<?> rules = request.get("rules") instanceof List<?> r ? r : List.of();
        if (rules.size() > 200) throw new IllegalArgumentException("At most 200 rules per execution");
        for (Object raw : rules) {
            Map<String, Object> rule = object(raw);
            String expression = Json.string(rule, "expression");
            List<FEELEvent> events = new ArrayList<>();
            Object value = null;
            String error = null;
            try {
                guardExpression(expression);
                FEEL feel = FEEL.newInstance();
                feel.addListener(events::add);
                Map<String, Object> context = new LinkedHashMap<>(object(rule.get("inputs")));
                context.putAll(inputs);
                value = feel.evaluate(expression, normalizeMap(context));
                if (events.stream().anyMatch(e -> e.getSeverity() == FEELEvent.Severity.ERROR)) error = "FEEL evaluation failed; check expression, input names and types";
            } catch (Exception e) { error = "FEEL expression is invalid or unsupported"; }
            decisions.add(decision(Json.string(rule, "id"), Json.string(rule, "name"), value, error, "KIE FEEL 8.44.0.Final"));
        }
        String dmn = Json.string(request, "dmn");
        if (!dmn.isBlank()) {
            guardDmn(dmn);
            DMNRuntime runtime = DMNRuntimeBuilder.fromDefaults().buildConfiguration()
                .fromResources(List.of(ResourceFactory.newByteArrayResource(dmn.getBytes(StandardCharsets.UTF_8))))
                .getOrElseThrow(e -> new IllegalArgumentException("DMN model cannot be built", e));
            for (DMNModel model : runtime.getModels()) {
                DMNContext context = runtime.newContext();
                normalizeMap(inputs).forEach(context::set);
                if (model.hasErrors()) {
                    decisions.add(decision(model.getNamespace() + ":" + model.getName(), model.getName(), null, "DMN model has validation errors", "KIE DMN 8.44.0.Final"));
                    continue;
                }
                DMNResult result = runtime.evaluateAll(model, context);
                for (DMNDecisionResult d : result.getDecisionResults()) {
                    boolean complete = d.getEvaluationStatus() == DMNDecisionResult.DecisionEvaluationStatus.SUCCEEDED;
                    decisions.add(decision(d.getDecisionId(), d.getDecisionName(), complete ? d.getResult() : null,
                        complete ? null : "DMN decision was not successfully evaluated; inputs may be missing or invalid", "KIE DMN 8.44.0.Final"));
                }
            }
        }
        return Map.of("decisions", decisions, "engine", Json.engines());
    }

    private static Map<String, Object> decision(String id, String name, Object value, String error, String engine) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("id", id); result.put("name", name);
        result.put("status", error != null || value == null ? "unknown" : value instanceof Boolean bool && !bool ? "fail" : "pass");
        result.put("value", error == null ? value : null);
        result.put("reason", error != null ? error : value == null ? "FEEL/DMN returned null: no positive or negative business conclusion" : value instanceof Boolean ? "Boolean business decision evaluated by KIE" : "Decision value computed successfully; non-boolean pass means computation succeeded, not business approval");
        result.put("engine", engine);
        return result;
    }

    private static void guardExpression(String expression) {
        if (expression.isBlank() || expression.length() > 50_000) throw new IllegalArgumentException("Expression required and limited to 50000 characters");
        // Keep the expression language pure: no host-language external function binding.
        if (java.util.regex.Pattern.compile("(?i)\\bexternal\\b|\\bjava\\s*\\(").matcher(expression).find())
            throw new IllegalArgumentException("External FEEL functions are disabled");
    }

    private static void guardDmn(String xml) throws Exception {
        DocumentBuilderFactory factory = DocumentBuilderFactory.newInstance();
        factory.setNamespaceAware(true);
        factory.setFeature("http://apache.org/xml/features/disallow-doctype-decl", true);
        factory.setFeature("http://xml.org/sax/features/external-general-entities", false);
        factory.setFeature("http://xml.org/sax/features/external-parameter-entities", false);
        factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_DTD, "");
        factory.setAttribute(XMLConstants.ACCESS_EXTERNAL_SCHEMA, "");
        Document document = factory.newDocumentBuilder().parse(new ByteArrayInputStream(xml.getBytes(StandardCharsets.UTF_8)));
        if (!"definitions".equals(document.getDocumentElement().getLocalName())) throw new IllegalArgumentException("DMN definitions root required");
        NodeList all = document.getElementsByTagNameNS("*", "*");
        for (int i = 0; i < all.getLength(); i++) {
            Element node = (Element) all.item(i);
            if ("import".equals(node.getLocalName()) || "extensionElements".equals(node.getLocalName()))
                throw new IllegalArgumentException("DMN imports and implementation extensions are disabled");
            if ("functionDefinition".equals(node.getLocalName()) && node.hasAttribute("kind") && !"FEEL".equalsIgnoreCase(node.getAttribute("kind")))
                throw new IllegalArgumentException("Only FEEL functions are supported");
            if ("text".equals(node.getLocalName()) && !node.getTextContent().isBlank()) guardExpression(node.getTextContent());
        }
    }

    @SuppressWarnings("unchecked")
    private static Map<String, Object> object(Object value) {
        return value instanceof Map<?, ?> map ? (Map<String, Object>) map : Map.of();
    }
    private static Map<String, Object> normalizeMap(Map<String, Object> context) {
        Map<String, Object> out = new LinkedHashMap<>();
        context.forEach((k, v) -> out.put(k, normalize(v)));
        return out;
    }
    private static Object normalize(Object value) {
        if (value instanceof Number n) return new BigDecimal(n.toString());
        if (value instanceof Map<?, ?> m) return normalizeMap(object(m));
        if (value instanceof List<?> l) return l.stream().map(DecisionEngine::normalize).toList();
        return value;
    }
}
