package io.uap.core;

import static io.uap.core.Json.*;

import java.util.*;

/**
 * Structural rules for first-class relationships (refactor phase 4, slice 4, item 1). The semantic engine's
 * ModelGenerator re-checks the same rules and additionally the OWL 2 DL profile of the generated ontology; Core
 * rejects a malformed package before any engine call.
 */
final class RelationshipRules {
    static final Set<String> CHARACTERISTICS = Set.of("functional", "inverseFunctional", "symmetric", "asymmetric", "irreflexive", "transitive");
    static final Set<String> NEEDS_SIMPLE = Set.of("functional", "inverseFunctional", "asymmetric", "irreflexive");

    private RelationshipRules() {}

    static void validate(Map<String,Object> pkg) {
        var types = new LinkedHashMap<String,Map<String,Object>>();
        var predicates = new HashSet<String>();
        for (var t : list(pkg.get("objectTypes"))) {
            types.put(str(t, "id"), t);
            for (var f : list(t.get("fields"))) predicates.add(Objects.toString(f.getOrDefault("propertyId", f.get("name"))));
        }
        var ids = new HashSet<String>();
        var fields = new HashSet<String>();
        var inverses = new HashSet<String>();
        for (var r : list(pkg.get("relationships"))) {
            for (String key : r.keySet())
                if (!Set.of("id", "label", "description", "source", "target", "sourceField", "cardinality", "inverse", "characteristics", "linkObjectType").contains(key))
                    throw ApiException.bad("Unsupported relationship field: " + key);
            String id = id(required(r, "id")), source = required(r, "source"), target = required(r, "target"), sourceField = required(r, "sourceField");
            if (!ids.add(id)) throw ApiException.bad("Duplicate relationship identifier: " + id);
            if (!types.containsKey(source) || !types.containsKey(target)) throw ApiException.bad("Relationship ends must be declared object types: " + id);
            var field = list(types.get(source).get("fields")).stream().filter(f -> str(f, "name").equals(sourceField)).findFirst().orElse(null);
            if (field == null || !target.equals(str(field, "refType"))) throw ApiException.bad("Relationship " + id + " must name a reference field on " + source + " pointing to " + target);
            if (!fields.add(source + "." + sourceField)) throw ApiException.bad("A reference field can back only one relationship: " + source + "." + sourceField);
            String cardinality = str(r, "cardinality");
            if (!cardinality.isBlank() && !Set.of("one", "many").contains(cardinality)) throw ApiException.bad("Relationship cardinality must be one or many: " + id);
            var characteristics = new HashSet<String>();
            for (Object c : PlatformService.array(r.get("characteristics"))) {
                if (!CHARACTERISTICS.contains(c.toString())) throw ApiException.bad("Unsupported relationship characteristic: " + c);
                characteristics.add(c.toString());
            }
            if (characteristics.contains("symmetric") && characteristics.contains("asymmetric")) throw ApiException.bad("Relationship " + id + " cannot be both symmetric and asymmetric");
            if (characteristics.contains("transitive") && characteristics.stream().anyMatch(NEEDS_SIMPLE::contains))
                throw ApiException.bad("Relationship " + id + ": a transitive relationship cannot also be functional, inverse functional, asymmetric or irreflexive (OWL 2 DL)");
            if ((characteristics.contains("symmetric") || characteristics.contains("transitive")) && !source.equals(target))
                throw ApiException.bad("Relationship " + id + ": symmetric or transitive relationships need the same object type at both ends");
            if (r.containsKey("inverse")) {
                var inverse = map(r.get("inverse"));
                String inverseId = id(required(inverse, "id"));
                if (predicates.contains(inverseId) || ids.contains(inverseId) || !inverses.add(inverseId)) throw ApiException.bad("Inverse relationship identifier is already used: " + inverseId);
                for (String key : inverse.keySet()) if (!Set.of("id", "label", "required").contains(key)) throw ApiException.bad("Unsupported inverse field: " + key);
            }
            String link = str(r, "linkObjectType");
            if (!link.isBlank()) {
                var linkType = types.get(link);
                var refs = linkType == null ? List.<String>of() : list(linkType.get("fields")).stream().map(f -> str(f, "refType")).filter(x -> !x.isBlank()).sorted().toList();
                if (!refs.equals(new ArrayList<>(List.of(source, target)).stream().sorted().toList()))
                    throw ApiException.bad("Link object type " + link + " must have exactly two reference fields, to " + source + " and " + target);
            }
        }
    }
}
