package ai.uap.semantic;

import java.util.*;
import java.util.regex.Pattern;
import org.semanticweb.owlapi.model.OWLOntology;
import org.semanticweb.owlapi.profiles.OWL2DLProfile;

/**
 * The single generator of a package's ontology (TBox + RBox) and SHACL shapes from its object model
 * (refactor phase 4, slice 4, item 1; ADR 0006). Studio (through Core) and the offline package generators
 * call this one implementation, so every package gets the same axioms for the same object model.
 *
 * <p>Relationships are first-class: {@code relationships[]} names a reference field ({@code sourceField}) on
 * the source type and adds a label, an inverse name, the multiplicity seen from the target ({@code cardinality}:
 * {@code many} = many-to-one, {@code one} = one-to-one), whether every target needs a source
 * ({@code inverse.required}), OWL property characteristics, and optionally a link object type that carries the
 * relationship's own properties (a plain object type with two reference fields; no RDF reification). A reference
 * field without an explicit relationship gets a default one (many-to-one, required as the field says), so older
 * packages generate exactly what they did before plus domain, range and labels.
 *
 * <p>OWL carries meaning (domain, range, inverse, characteristics); counts are checked by SHACL only, so no OWL
 * cardinality restriction ever meets a transitive property and the result stays in OWL 2 DL. The generated
 * ontology is checked against the OWL 2 DL profile and for consistency before it is returned.
 */
final class ModelGenerator {
    static final String BEGIN = "# BEGIN UAP GENERATED", END = "# END UAP GENERATED";
    static final Pattern ID = Pattern.compile("[A-Za-z][A-Za-z0-9_-]*");
    static final Pattern IRI = Pattern.compile("[A-Za-z][A-Za-z0-9+.-]*:[^\\s<>\"{}|^`\\\\]+");
    static final Set<String> CHARACTERISTICS = Set.of("functional", "inverseFunctional", "symmetric", "asymmetric", "irreflexive", "transitive");
    static final Map<String,String> OWL_CHARACTERISTIC = Map.of("functional", "owl:FunctionalProperty", "inverseFunctional", "owl:InverseFunctionalProperty",
        "symmetric", "owl:SymmetricProperty", "asymmetric", "owl:AsymmetricProperty", "irreflexive", "owl:IrreflexiveProperty", "transitive", "owl:TransitiveProperty");
    static final Set<String> NEEDS_SIMPLE = Set.of("functional", "inverseFunctional", "asymmetric", "irreflexive");
    static final Set<String> OWL_DATATYPES = Set.of("string", "number", "integer", "boolean");
    static final Map<String,String> DATATYPE = Map.of("number", "decimal", "integer", "integer", "boolean", "boolean", "date", "date", "string", "string");

    final String ns;
    final List<Map<String,Object>> types;
    final List<Map<String,Object>> errors = new ArrayList<>();
    final Map<String,Map<String,Object>> byId = new LinkedHashMap<>();

    ModelGenerator(String packageId, List<Map<String,Object>> types) {
        this.ns = "urn:uap:" + packageId + ":";
        this.types = types;
        for (var t : types) byId.putIfAbsent(Json.string(t, "id"), t);
    }

    void error(String code, String message) { errors.add(Map.of("code", code, "message", message)); }

    static String lit(String value) {
        return "\"" + value.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n").replace("\r", "\\r") + "\"";
    }

    String iri(String value) {
        if (!IRI.matcher(value).matches()) { error("IRI_INVALID", "语义标识必须是安全的绝对 URI：" + value); return "<urn:invalid>"; }
        return "<" + value + ">";
    }

    String classTerm(Map<String,Object> type) {
        String explicit = Json.string(type, "classIri");
        return explicit.isBlank() ? "uap:" + Json.string(type, "id") : iri(explicit);
    }

    String propertyTerm(Map<String,Object> field) {
        String explicit = Json.string(field, "propertyIri");
        if (!explicit.isBlank()) return iri(explicit);
        String id = Json.string(field, "propertyId").isBlank() ? Json.string(field, "name") : Json.string(field, "propertyId");
        return "uap:" + id;
    }

    static Map<String,Object> field(Map<String,Object> type, String name) {
        for (var f : OntologyEngine.maps(type.get("fields"))) if (Json.string(f, "name").equals(name)) return f;
        return null;
    }

    /** Explicit relationships, plus a default one for every reference field not named by an explicit relationship. */
    List<Map<String,Object>> relationships(List<Map<String,Object>> declared) {
        var out = new ArrayList<Map<String,Object>>();
        var covered = new HashSet<String>();
        var ids = new HashSet<String>();
        for (var r : declared) {
            String id = Json.string(r, "id"), source = Json.string(r, "source"), target = Json.string(r, "target"), sourceField = Json.string(r, "sourceField");
            if (!ID.matcher(id).matches() || !ids.add(id)) { error("RELATIONSHIP_ID_INVALID", "关系标识缺失、不合法或重复：" + id); continue; }
            var s = byId.get(source);
            if (s == null || !byId.containsKey(target)) { error("RELATIONSHIP_END_MISSING", "关系 " + id + " 的两端对象类型必须存在"); continue; }
            var f = field(s, sourceField);
            if (f == null || !target.equals(Json.string(f, "refType"))) { error("RELATIONSHIP_FIELD_MISMATCH", "关系 " + id + " 的源字段必须是 " + source + " 上指向 " + target + " 的关联字段"); continue; }
            if (!covered.add(source + "." + sourceField)) { error("RELATIONSHIP_FIELD_REUSED", "同一个关联字段只能对应一条关系：" + source + "." + sourceField); continue; }
            String cardinality = Json.string(r, "cardinality").isBlank() ? "many" : Json.string(r, "cardinality");
            if (!Set.of("one", "many").contains(cardinality)) { error("RELATIONSHIP_CARDINALITY_INVALID", "关系 " + id + " 的数量只能是 one 或 many"); continue; }
            var characteristics = new TreeSet<String>();
            for (Object c : r.get("characteristics") instanceof List<?> list ? list : List.of()) {
                if (!CHARACTERISTICS.contains(String.valueOf(c))) { error("RELATIONSHIP_CHARACTERISTIC_INVALID", "关系 " + id + " 含不支持的特征：" + c); continue; }
                characteristics.add(String.valueOf(c));
            }
            if (characteristics.contains("symmetric") && characteristics.contains("asymmetric")) error("RELATIONSHIP_CHARACTERISTIC_CONFLICT", "关系 " + id + " 不能同时对称和非对称");
            if (characteristics.contains("transitive") && characteristics.stream().anyMatch(NEEDS_SIMPLE::contains))
                error("RELATIONSHIP_CHARACTERISTIC_CONFLICT", "关系 " + id + " 可传递时，不能同时声明函数性、反函数性、非对称或非自反（OWL 2 DL 限制）");
            if (characteristics.contains("symmetric") && !source.equals(target)) error("RELATIONSHIP_CHARACTERISTIC_CONFLICT", "关系 " + id + " 声明对称时，两端必须是同一对象类型");
            if (characteristics.contains("transitive") && !source.equals(target)) error("RELATIONSHIP_CHARACTERISTIC_CONFLICT", "关系 " + id + " 声明可传递时，两端必须是同一对象类型");
            var inverse = OntologyEngine.map(r.get("inverse"));
            if (!inverse.isEmpty() && (!ID.matcher(Json.string(inverse, "id")).matches())) error("RELATIONSHIP_INVERSE_INVALID", "关系 " + id + " 的反向标识不合法");
            String link = Json.string(r, "linkObjectType");
            if (!link.isBlank()) {
                var l = byId.get(link);
                var refs = l == null ? List.<String>of() : OntologyEngine.maps(l.get("fields")).stream().map(x -> Json.string(x, "refType")).filter(x -> !x.isBlank()).sorted().toList();
                if (!refs.equals(new ArrayList<>(List.of(source, target)).stream().sorted().toList()))
                    error("RELATIONSHIP_LINK_INVALID", "关系 " + id + " 的关联对象类型必须恰好有两个关联字段，分别指向 " + source + " 和 " + target);
            }
            var e = new LinkedHashMap<String,Object>();
            e.put("id", id); e.put("label", Json.string(r, "label")); e.put("source", source); e.put("target", target); e.put("sourceField", sourceField);
            e.put("cardinality", cardinality); e.put("required", Boolean.TRUE.equals(f.get("required")));
            if (!inverse.isEmpty()) e.put("inverse", inverse);
            e.put("characteristics", new ArrayList<>(characteristics));
            if (!link.isBlank()) e.put("linkObjectType", link);
            e.put("declared", true);
            out.add(e);
        }
        for (var t : types) for (var f : OntologyEngine.maps(t.get("fields"))) {
            String ref = Json.string(f, "refType");
            if (ref.isBlank() || covered.contains(Json.string(t, "id") + "." + Json.string(f, "name"))) continue;
            var e = new LinkedHashMap<String,Object>();
            e.put("id", Json.string(f, "propertyId").isBlank() ? Json.string(f, "name") : Json.string(f, "propertyId"));
            e.put("label", Json.string(f, "label")); e.put("source", Json.string(t, "id")); e.put("target", ref); e.put("sourceField", Json.string(f, "name"));
            e.put("cardinality", "many"); e.put("required", Boolean.TRUE.equals(f.get("required"))); e.put("characteristics", List.of()); e.put("declared", false);
            out.add(e);
        }
        return out;
    }

    Map<String,Object> generate(List<Map<String,Object>> declared) {
        var owl = new ArrayList<String>(List.of("@prefix uap: <" + ns + "> .", "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
            "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .", "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> ."));
        var shacl = new ArrayList<String>(List.of("@prefix uap: <" + ns + "> .", "@prefix sh: <http://www.w3.org/ns/shacl#> .", "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> ."));
        var axioms = new ArrayList<Map<String,Object>>();
        var seenTypes = new HashSet<String>();
        // Which types use each property, so domain/range are stated only where they are unambiguous.
        var uses = new LinkedHashMap<String,Set<String>>(); var ranges = new LinkedHashMap<String,Set<String>>(); var kinds = new LinkedHashMap<String,Set<String>>();
        for (var t : types) {
            String id = Json.string(t, "id");
            if (!ID.matcher(id).matches() || !seenTypes.add(id)) { error("OBJECT_TYPE_ID_INVALID", "对象标识需要以英文字母开头，只能包含字母、数字、下划线和连字符，且不能重复：" + id); continue; }
            for (var f : OntologyEngine.maps(t.get("fields"))) {
                String name = Json.string(f, "name");
                if (!ID.matcher(name).matches()) { error("FIELD_ID_INVALID", "字段标识不合法：" + name); continue; }
                if (!Json.string(f, "propertyId").isBlank() && !ID.matcher(Json.string(f, "propertyId")).matches()) { error("FIELD_ID_INVALID", "属性标识不合法：" + Json.string(f, "propertyId")); continue; }
                String ref = Json.string(f, "refType");
                if (!ref.isBlank() && !byId.containsKey(ref)) { error("REFERENCE_TYPE_MISSING", "关联对象不存在：" + ref); continue; }
                String p = propertyTerm(f);
                uses.computeIfAbsent(p, k -> new TreeSet<>()).add(classTerm(t));
                // xsd:date is outside the OWL 2 datatype map: such a field gets no OWL range (SHACL still checks it).
                ranges.computeIfAbsent(p, k -> new TreeSet<>()).add(ref.isBlank() ? (OWL_DATATYPES.contains(Json.string(f, "type")) ? "xsd:" + DATATYPE.get(Json.string(f, "type")) : "") : classTerm(byId.get(ref)));
                kinds.computeIfAbsent(p, k -> new TreeSet<>()).add(ref.isBlank() ? "DatatypeProperty" : "ObjectProperty");
            }
        }
        for (var e : kinds.entrySet()) if (e.getValue().size() > 1) error("PROPERTY_KIND_CONFLICT", "同一属性不能既是数据属性又是关联属性：" + e.getKey());
        var relationships = relationships(OntologyEngine.maps(declared));
        if (!errors.isEmpty()) return result(null, null, relationships, axioms);

        var relByField = new LinkedHashMap<String,Map<String,Object>>();
        for (var r : relationships) relByField.put(Json.string(r, "source") + "." + Json.string(r, "sourceField"), r);
        var declaredProps = new LinkedHashSet<String>();
        var inverseConstraints = new LinkedHashMap<String,List<String>>();
        for (var t : types) {
            String id = Json.string(t, "id"), cls = classTerm(t);
            owl.add(cls + " a owl:Class" + (Json.string(t, "name").isBlank() ? "" : " ; rdfs:label " + lit(Json.string(t, "name"))) + " .");
            axioms.add(Map.of("kind", "Class", "subject", cls));
            var constraints = new ArrayList<String>();
            for (var f : OntologyEngine.maps(t.get("fields"))) {
                String p = propertyTerm(f), ref = Json.string(f, "refType");
                var rel = relByField.get(id + "." + Json.string(f, "name"));
                if (declaredProps.add(p)) {
                    String label = rel != null && !Json.string(rel, "label").isBlank() ? Json.string(rel, "label") : Json.string(f, "label");
                    var stmt = new StringBuilder(p + " a owl:" + (ref.isBlank() ? "DatatypeProperty" : "ObjectProperty"));
                    if (!label.isBlank()) stmt.append(" ; rdfs:label ").append(lit(label));
                    if (uses.get(p).size() == 1) { stmt.append(" ; rdfs:domain ").append(uses.get(p).iterator().next()); axioms.add(Map.of("kind", "PropertyDomain", "subject", p, "object", uses.get(p).iterator().next())); }
                    if (ranges.get(p).size() == 1 && !ranges.get(p).iterator().next().isEmpty()) { stmt.append(" ; rdfs:range ").append(ranges.get(p).iterator().next()); axioms.add(Map.of("kind", "PropertyRange", "subject", p, "object", ranges.get(p).iterator().next())); }
                    owl.add(stmt + " .");
                    if (rel != null) {
                        for (Object c : (List<?>) rel.get("characteristics")) { owl.add(p + " a " + OWL_CHARACTERISTIC.get(c.toString()) + " ."); axioms.add(Map.of("kind", OWL_CHARACTERISTIC.get(c.toString()).substring(4), "subject", p)); }
                        var inverse = OntologyEngine.map(rel.get("inverse"));
                        if (!inverse.isEmpty()) {
                            String inv = "uap:" + Json.string(inverse, "id");
                            owl.add(inv + " a owl:ObjectProperty ; owl:inverseOf " + p + (Json.string(inverse, "label").isBlank() ? "" : " ; rdfs:label " + lit(Json.string(inverse, "label"))) + " .");
                            axioms.add(Map.of("kind", "InverseObjectProperties", "subject", inv, "object", p));
                        }
                    }
                }
                constraints.add("sh:property [ sh:path " + p + " ; " + (ref.isBlank() ? "sh:datatype xsd:" + DATATYPE.getOrDefault(Json.string(f, "type"), "string")
                    : "sh:nodeKind sh:IRI ; sh:class " + classTerm(byId.get(ref))) + " ; sh:maxCount 1" + (Boolean.TRUE.equals(f.get("required")) ? " ; sh:minCount 1" : "") + " ]");
                if (rel != null) {
                    var inverse = OntologyEngine.map(rel.get("inverse"));
                    boolean one = "one".equals(rel.get("cardinality")), required = Boolean.TRUE.equals(inverse.get("required"));
                    if (one || required) inverseConstraints.computeIfAbsent(ref, k -> new ArrayList<>())
                        .add("sh:property [ sh:path [ sh:inversePath " + p + " ]" + (one ? " ; sh:maxCount 1" : "") + (required ? " ; sh:minCount 1" : "") + " ]");
                }
            }
            shacl.add("uap:" + id + "Shape a sh:NodeShape ; sh:targetClass " + cls + "%INVERSE:" + id + "%" + (constraints.isEmpty() ? "" : " ; " + String.join(" ; ", constraints)) + " .");
        }
        var shapes = new ArrayList<String>();
        for (String line : shacl) {
            var m = java.util.regex.Pattern.compile("%INVERSE:([A-Za-z0-9_-]+)%").matcher(line);
            if (!m.find()) { shapes.add(line); continue; }
            var extra = inverseConstraints.getOrDefault(m.group(1), List.of());
            shapes.add(line.replace(m.group(0), extra.isEmpty() ? "" : " ; " + String.join(" ; ", extra)));
        }
        return result(String.join("\n", owl), String.join("\n", shapes), relationships, axioms);
    }

    Map<String,Object> result(String turtle, String shapes, List<Map<String,Object>> relationships, List<Map<String,Object>> axioms) {
        var out = new LinkedHashMap<String,Object>();
        out.put("valid", errors.isEmpty() && turtle != null);
        out.put("errors", errors);
        out.put("relationships", relationships);
        if (turtle != null) { out.put("generatedTurtle", turtle); out.put("generatedShapes", shapes); out.put("axioms", axioms); }
        return out;
    }

    static String merge(String existing, String generated) {
        String kept = (existing == null ? "" : existing).replaceAll("(?s)" + Pattern.quote(BEGIN) + ".*?" + Pattern.quote(END) + "\\n?", "").strip();
        return kept + "\n\n" + BEGIN + "\n" + generated + "\n" + END + "\n";
    }

    /** operation "model-generate": {packageId, objectTypes, relationships?, turtle?, shapes?}. */
    static Map<String,Object> generate(Map<String,Object> request) throws Exception {
        String packageId = Json.string(request, "packageId");
        if (!Pattern.compile("[A-Za-z0-9][A-Za-z0-9_.-]{0,119}").matcher(packageId).matches()) throw new IllegalArgumentException("packageId");
        var generator = new ModelGenerator(packageId, OntologyEngine.maps(request.get("objectTypes")));
        var out = generator.generate(OntologyEngine.maps(request.get("relationships")));
        if (!Boolean.TRUE.equals(out.get("valid"))) return out;
        String turtle = merge(Json.string(request, "turtle"), (String) out.get("generatedTurtle"));
        String shapes = merge(Json.string(request, "shapes"), (String) out.get("generatedShapes"));
        EngineWorker.rdf(shapes);
        OWLOntology ont = EngineWorker.ontology(turtle);
        var profile = new OWL2DLProfile().checkOntology(ont);
        out.put("profile", profile.isInProfile() ? "OWL2_DL" : "UNSUPPORTED");
        if (!profile.isInProfile()) {
            out.put("valid", false);
            generator.errors.add(Map.of("code", "OWL2_DL_PROFILE_VIOLATION", "message", "生成的本体不在 OWL 2 DL 范围内：" + profile.getViolations().stream().limit(5).map(Object::toString).toList()));
            out.remove("generatedTurtle"); out.remove("generatedShapes"); out.remove("axioms");
            return out;
        }
        var reasoner = new org.semanticweb.HermiT.Reasoner.ReasonerFactory().createReasoner(ont);
        try { out.put("consistent", reasoner.isConsistent()); } finally { reasoner.dispose(); }
        if (!Boolean.TRUE.equals(out.get("consistent"))) {
            out.put("valid", false);
            generator.errors.add(Map.of("code", "ONTOLOGY_INCONSISTENT", "message", "生成的本体与包中手写的定义合在一起不一致"));
            out.remove("generatedTurtle"); out.remove("generatedShapes"); out.remove("axioms");
            return out;
        }
        out.put("turtle", turtle);
        out.put("shapes", shapes);
        return out;
    }
}
