package ai.uap.semantic;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.apache.jena.rdf.model.*;
import org.apache.jena.riot.*;
import org.apache.jena.shacl.*;
import org.apache.jena.query.*;
import org.semanticweb.owlapi.apibinding.OWLManager;
import org.semanticweb.owlapi.io.StringDocumentSource;
import org.semanticweb.owlapi.model.*;
import org.semanticweb.owlapi.profiles.*;
import org.semanticweb.owlapi.reasoner.*;
import org.semanticweb.HermiT.Reasoner;

/** One request per process. The HTTP parent kills this entire JVM on timeout. */
public final class EngineWorker {
    private static final String SHACL = "http://www.w3.org/ns/shacl#";
    private static final Set<String> CORE_SHACL_TERMS = Set.of(
        "NodeShape", "PropertyShape", "PropertyGroup", "targetClass", "targetNode", "targetSubjectsOf", "targetObjectsOf",
        "path", "inversePath", "alternativePath", "zeroOrMorePath", "oneOrMorePath", "zeroOrOnePath",
        "class", "datatype", "nodeKind", "BlankNode", "IRI", "Literal", "BlankNodeOrIRI", "BlankNodeOrLiteral", "IRIOrLiteral",
        "minCount", "maxCount", "minExclusive", "minInclusive", "maxExclusive", "maxInclusive", "minLength", "maxLength",
        "pattern", "flags", "languageIn", "uniqueLang", "equals", "disjoint", "lessThan", "lessThanOrEquals",
        "not", "and", "or", "xone", "node", "property", "qualifiedValueShape", "qualifiedMinCount", "qualifiedMaxCount",
        "qualifiedValueShapesDisjoint", "closed", "ignoredProperties", "hasValue", "in", "severity", "Violation", "Warning", "Info",
        "deactivated", "message", "name", "description", "order", "group", "defaultValue");
    public static void main(String[] args) throws Exception {
        byte[] input=System.in.readAllBytes();
        Map<String, Object> request = Json.MAPPER.readValue(input, Map.class);
        if(Json.string(request,"operation").startsWith("jsonld-"))request=Json.MAPPER.readerFor(Map.class).with(com.fasterxml.jackson.databind.DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS).readValue(input);
        Map<String, Object> result;
        try {
            result = switch (Json.string(request, "operation")) {
                case "validate", "snapshot" -> validate(request);
                case "entails" -> entails(request);
                case "query" -> query(request);
                case "decide" -> DecisionEngine.decide(request);
                case "rules-validate" -> DecisionEngine.validateRules(request);
                case "model-generate" -> ModelGenerator.generate(request);
                case "ontology-compile" -> OntologyEngine.compile(request);
                case "ontology-query" -> OntologyEngine.query(request);
                case "classify" -> OntologyEngine.reason(request,true);
                case "satisfiable" -> OntologyEngine.reason(request,false);
                case "reason" -> ReasoningEngine.run(request);
                case "reason-vocabulary" -> ReasoningEngine.vocabulary(request);
                case "jsonld-decode" -> JsonLdExchange.decode(request);
                case "jsonld-encode" -> JsonLdExchange.encode(request);
                case "jsonld-contexts" -> JsonLdExchange.validateContexts(request);
                default -> throw new IllegalArgumentException("Unsupported worker operation");
            };
        } catch (Exception e) {
            result = new LinkedHashMap<>();
            result.put("workerError", e.getClass().getSimpleName());
            result.put("message", "Engine rejected this input; verify syntax, supported constructs and data types");
        }
        // stdout.encoding may differ from file.encoding on Windows. The parent
        // protocol always reads UTF-8, so write bytes rather than a PrintStream.
        System.out.write(("UAP_RESULT:" + Json.MAPPER.writeValueAsString(result) + "\n").getBytes(StandardCharsets.UTF_8));
        System.out.flush();
    }

    static Model rdf(String turtle) {
        Model model = ModelFactory.createDefaultModel();
        RDFParser.fromString(turtle).lang(Lang.TURTLE).parse(model);
        // Remote ontology imports are never resolved from untrusted domain packages.
        if (model.contains(null, model.createProperty("http://www.w3.org/2002/07/owl#imports")))
            throw new IllegalArgumentException("Remote ontology imports are disabled; bundle imported axioms explicitly");
        return model;
    }

    static OWLOntology ontology(String turtle) throws OWLOntologyCreationException {
        OWLOntologyManager manager = OWLManager.createOWLOntologyManager();
        return manager.loadOntologyFromOntologyDocument(new StringDocumentSource(turtle));
    }

    static Map<String, Object> query(Map<String, Object> request) {
        Query query = QueryFactory.create(Json.string(request, "query"), Syntax.syntaxSPARQL_11);
        if ((!query.isSelectType() && !query.isAskType()) || query.hasDatasetDescription()
            || java.util.regex.Pattern.compile("(?i)\\bSERVICE\\b|java:").matcher(query.toString()).find())
            throw new IllegalArgumentException("Only local SELECT/ASK queries without SERVICE, FROM or host functions are allowed");
        Model model = rdf(Json.string(request, "turtle"));
        if ("materialized".equals(Json.string(request, "mode"))) model.add(rdf(Json.string(request, "derivedTurtle")));
        List<Map<String, Object>> rows = new ArrayList<>();
        List<String> head = new ArrayList<>();
        try (QueryExecution execution = QueryExecution.model(model).query(query).timeout(15, java.util.concurrent.TimeUnit.SECONDS).build()) {
            if (query.isAskType()) { head.add("ask"); rows.add(Map.of("ask", execution.execAsk())); }
            else {
                ResultSet rs = execution.execSelect(); head.addAll(rs.getResultVars());
                while (rs.hasNext()) {
                    if (rows.size() == 1000) throw new IllegalArgumentException("Query exceeds 1000 rows; use LIMIT");
                    QuerySolution solution = rs.next(); Map<String, Object> row = new LinkedHashMap<>();
                    for (String name : head) {
                        RDFNode node = solution.get(name);
                        if (node == null) continue;
                        Map<String, Object> binding = new LinkedHashMap<>();
                        binding.put("type", node.isURIResource() ? "uri" : node.isAnon() ? "bnode" : "literal");
                        binding.put("value", node.isLiteral() ? node.asLiteral().getLexicalForm() : node.isURIResource() ? node.asResource().getURI() : node.asResource().getId().getLabelString());
                        if (node.isLiteral()) {
                            if (node.asLiteral().getDatatypeURI() != null) binding.put("datatype", node.asLiteral().getDatatypeURI());
                            if (!node.asLiteral().getLanguage().isBlank()) binding.put("lang", node.asLiteral().getLanguage());
                        }
                        row.put(name, binding);
                    }
                    rows.add(row);
                }
            }
        }
        return Map.of("head", head, "rows", rows, "mode", Json.string(request, "mode"), "snapshotId", Json.string(request, "id"));
    }

    static Map<String, Object> validate(Map<String, Object> request) throws Exception {
        String turtle=Json.string(request,"turtle");Model asserted=rdf(turtle);
        var plan=ValidationViews.plan(request.get("validationPlan"));
        Model qualityData=ModelFactory.createDefaultModel().add(asserted);
        if(!Json.string(request,"datasetTrig").isBlank()&&!request.containsKey("aboxManifest")){
            var dataset=OntologyEngine.dataset(Json.string(request,"datasetTrig"));qualityData.add(dataset.getDefaultModel());dataset.listNames().forEachRemaining(name->qualityData.add(dataset.getNamedModel(name)));
        }
        Model extra=request.containsKey("aboxManifest")?ModelFactory.createDefaultModel():ValidationViews.instanceProjection(asserted,qualityData);
        OWLOntology ont=ontology(turtle+"\n"+OntologyEngine.ttl(extra));
        OWLProfileReport profile=new OWL2DLProfile().checkOntology(ont);List<String> errors=new ArrayList<>();profile.getViolations().forEach(v->errors.add(v.toString()));
        Boolean consistent=null;Model derived=ModelFactory.createDefaultModel();
        if(profile.isInProfile()){
            OWLReasoner reasoner=new Reasoner.ReasonerFactory().createReasoner(ont);
            try{consistent=reasoner.isConsistent();if(consistent)materialize(ont,reasoner,ModelFactory.createDefaultModel().add(asserted).add(extra),derived);}
            finally{reasoner.dispose();}
        }
        Model shapeModel=Json.string(request,"shapes").isBlank()?ModelFactory.createDefaultModel():rdf(Json.string(request,"shapes"));
        var quality=ValidationViews.validate(shapeModel,qualityData,ValidationViews.derived(qualityData,derived),"trusted-sparql".equals(Json.string(request,"validationProfile")),plan);
        var result=new LinkedHashMap<String,Object>();result.put("valid",Boolean.TRUE.equals(quality.get("valid"))&&profile.isInProfile()&&Boolean.TRUE.equals(consistent));
        result.put("consistent",consistent);result.put("profile",profile.isInProfile()?"OWL2_DL":"UNSUPPORTED");result.put("violations",quality.get("violations"));result.put("shapeValidation",quality);result.put("errors",errors);result.put("engine",Json.engines());result.put("assertedCount",asserted.size());
        result.put("controlProtocol",SemanticControls.VERSION);result.put("controls",SemanticControls.validation(result,quality));
        if(request.containsKey("queries")){
            var declared=ValidationViews.objects(request.get("queries"));var checks=new ArrayList<Map<String,Object>>();var dataset=OntologyEngine.dataset(Json.string(request,"datasetTrig"));
            for(var q:declared){String asOf=Json.string(request,"asOf");if(asOf.isBlank())asOf=Json.string(q,"bundleAsOf");var answer=OntologyEngine.query(new LinkedHashMap<>(Map.of("datasetTrig",OntologyEngine.trig(dataset),"query",q,"asOf",asOf)));var errorsForQuery=QueryContracts.check(q,answer,Map.of("prefixes",OntologyEngine.map(q.get("contractPrefixes"))),asOf);checks.add(Map.of("id",Json.string(q,"id"),"passed",errorsForQuery.isEmpty(),"failures",errorsForQuery,"typedRows",answer.get("typedRows"),"rows",answer.get("rows"),"executionStatus","completed"));}
            boolean valid=checks.stream().allMatch(x->Boolean.TRUE.equals(x.get("passed")));result.put("queries",checks);result.put("declaredQueryCount",declared.size());result.put("executedQueryCount",checks.size());var controls=new ArrayList<>(OntologyEngine.maps(result.get("controls")));controls.add(SemanticControls.check("CTL-ONT-CQ",valid,"PINNED_SNAPSHOT_CQ","queries"));result.put("controls",controls);result.put("valid",Boolean.TRUE.equals(result.get("valid"))&&valid);
        }
        result.put("validationProfileVersion",ValidationViews.VERSION);result.put("effectiveExecutionProfile",Map.of("version",ValidationViews.VERSION,"assertedView",request.containsKey("aboxManifest")?"pinned schema and explicitly selected instance assertions":"pinned normalized RDF plus explicitly locked dataset graphs","derivedView","HermiT finite named individual facts plus RDFS","validationPlan",plan,"reasoner","HermiT 1.4.5.519","querySemantics","explicit or finite materialized graph; separate DL entailment"));
        if("snapshot".equals(Json.string(request,"operation"))){result.put("derivedTurtle",OntologyEngine.ttl(derived));result.put("derivedCount",derived.size());result.put("materialization","Finite positive types, sameAs and named object-property facts only. Does not enumerate anonymous existential witnesses or all OWL consequences.");}
        return result;
    }

    static Set<String> coreShapeTerms(){return CORE_SHACL_TERMS;}
    static void guardCoreShapes(Model shapes) {
        // Jena also supports executable target types and custom validators without sh:sparql.
        // Reserved SHACL vocabulary is therefore allowlisted before any Shapes parsing.
        var statements = shapes.listStatements();
        try {
            while (statements.hasNext()) {
                Statement statement = statements.next();
                for (RDFNode node : List.of(statement.getSubject(), statement.getPredicate(), statement.getObject())) {
                    if (!node.isURIResource()) continue;
                    String iri = node.asResource().getURI();
                    if (iri.startsWith(SHACL) && !CORE_SHACL_TERMS.contains(iri.substring(SHACL.length())))
                        throw new IllegalArgumentException("Only SHACL Core vocabulary is supported; executable or unknown SHACL extensions are disabled");
                }
            }
        } finally { statements.close(); }
    }

    private static void materialize(OWLOntology ont, OWLReasoner reasoner, Model asserted, Model derived) {
        OWLDataFactory df = ont.getOWLOntologyManager().getOWLDataFactory();
        for (OWLNamedIndividual ind : ont.getIndividualsInSignature()) {
            String s = ind.getIRI().toString();
            reasoner.getTypes(ind, false).entities().filter(c -> !c.isOWLThing()).forEach(c ->
                derived.add(derived.createResource(s), org.apache.jena.vocabulary.RDF.type, derived.createResource(c.getIRI().toString())));
            reasoner.getSameIndividuals(ind).entities().filter(other -> !other.equals(ind)).forEach(other ->
                derived.add(derived.createResource(s), derived.createProperty("http://www.w3.org/2002/07/owl#sameAs"), derived.createResource(other.getIRI().toString())));
            for (OWLObjectProperty property : ont.getObjectPropertiesInSignature()) {
                if (property.isOWLTopObjectProperty() || property.isOWLBottomObjectProperty()) continue;
                reasoner.getObjectPropertyValues(ind, property).entities().forEach(other ->
                    derived.add(derived.createResource(s), derived.createProperty(property.getIRI().toString()), derived.createResource(other.getIRI().toString())));
            }
        }
        derived.remove(asserted);
    }

    static Map<String, Object> entails(Map<String, Object> request) throws Exception {
        String turtle = Json.string(request, "turtle");
        rdf(turtle); // Same SSRF/import guard as validation.
        OWLOntology ont = ontology(turtle);
        if (!new OWL2DLProfile().checkOntology(ont).isInProfile())
            return answer(null, "UNSUPPORTED", "Ontology is outside the OWL 2 DL profile", request);
        OWLReasoner reasoner = new Reasoner.ReasonerFactory().createReasoner(ont);
        try {
            if (!reasoner.isConsistent()) return answer(null, "INCONSISTENT", "No inference is returned for an inconsistent snapshot", request);
            OWLDataFactory df = ont.getOWLOntologyManager().getOWLDataFactory();
            OWLNamedIndividual subject = df.getOWLNamedIndividual(iri(request, "subject"));
            OWLAxiom positive, negative;
            String kind = Json.string(request, "kind");
            if ("type".equals(kind)) {
                OWLClass target = df.getOWLClass(iri(request, "object"));
                positive = df.getOWLClassAssertionAxiom(target, subject);
                negative = df.getOWLClassAssertionAxiom(df.getOWLObjectComplementOf(target), subject);
            } else if ("objectProperty".equals(kind)) {
                OWLObjectProperty property = df.getOWLObjectProperty(iri(request, "predicate"));
                OWLNamedIndividual object = df.getOWLNamedIndividual(iri(request, "object"));
                positive = df.getOWLObjectPropertyAssertionAxiom(property, subject, object);
                negative = df.getOWLNegativeObjectPropertyAssertionAxiom(property, subject, object);
            } else return answer(null, "UNSUPPORTED", "Only named class and object-property entailment are supported", request);
            boolean yes = reasoner.isEntailed(positive);
            boolean no = reasoner.isEntailed(negative);
            if (yes && no) return answer(null, "INCONSISTENT", "Both assertion and its negation were entailed", request);
            return answer(yes ? "TRUE" : no ? "FALSE" : "UNKNOWN", "COMPLETE",
                yes ? "Assertion is entailed by the immutable snapshot" : no ? "Logical negation of the assertion is entailed" : "Neither assertion nor its negation is entailed under open-world semantics", request);
        } finally { reasoner.dispose(); }
    }

    private static IRI iri(Map<String, Object> request, String name) {
        String value = Json.string(request, name);
        if (value.isBlank() || !java.net.URI.create(value).isAbsolute()) throw new IllegalArgumentException("Absolute IRI required");
        return IRI.create(value);
    }

    static Map<String, Object> answer(String truth, String status, String explanation, Map<String, Object> request) {
        Map<String, Object> result = new LinkedHashMap<>();
        result.put("truth", truth); result.put("computeStatus", status); result.put("explanation", explanation);
        result.put("snapshotId", Json.string(request, "id")); result.put("engine", Json.engines());
        return result;
    }
}
