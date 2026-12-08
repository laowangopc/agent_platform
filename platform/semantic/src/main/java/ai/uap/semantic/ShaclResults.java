package ai.uap.semantic;

import java.util.*;
import org.apache.jena.graph.Node;
import org.apache.jena.shacl.validation.ReportEntry;
import org.apache.jena.shacl.validation.Severity;

/**
 * Structured SHACL results (refactor phase 4, slice 4, item 2). Pass/fail is decided by severity: only
 * sh:Violation results fail a validation; sh:Warning and sh:Info are recorded and reported. A result with
 * no declared or an unrecognised severity counts as a Violation (SHACL's default). The raw `conforms`
 * of the SHACL report stays alongside for audit.
 */
final class ShaclResults {
    static final int LIMIT = 1000;
    final List<Map<String,Object>> results = new ArrayList<>();
    final List<String> violations = new ArrayList<>();
    final Map<String,Integer> counts = new LinkedHashMap<>(Map.of("Violation", 0, "Warning", 0, "Info", 0));

    static String severity(ReportEntry entry) {
        Severity value = entry.severity();
        if (Severity.Warning.equals(value)) return "Warning";
        if (Severity.Info.equals(value)) return "Info";
        return "Violation";
    }

    static String text(Node node) {
        if (node == null) return null;
        return node.isURI() ? node.getURI() : node.isLiteral() ? node.getLiteralLexicalForm() : node.toString();
    }

    void add(ReportEntry entry) {
        if (results.size() >= LIMIT) throw new IllegalArgumentException("SHACL result limit exceeded");
        String level = severity(entry);
        counts.merge(level, 1, Integer::sum);
        var item = new LinkedHashMap<String,Object>();
        item.put("severity", level);
        item.put("focusNode", text(entry.focusNode()));
        item.put("resultPath", entry.resultPath() == null ? null : entry.resultPath().toString());
        item.put("value", text(entry.value()));
        item.put("sourceShape", text(entry.source()));
        item.put("constraintComponent", text(entry.sourceConstraintComponent()));
        item.put("message", entry.message());
        results.add(item);
        if (level.equals("Violation")) violations.add(entry.toString());
    }

    boolean violationFree() { return counts.get("Violation") == 0; }

    void into(Map<String,Object> out) {
        out.put("violationFree", violationFree());
        out.put("severityCounts", new LinkedHashMap<>(counts));
        out.put("results", results);
        out.put("violations", violations);
    }
}
