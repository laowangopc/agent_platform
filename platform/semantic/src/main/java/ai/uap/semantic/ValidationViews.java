package ai.uap.semantic;

import java.util.*;
import org.apache.jena.graph.Node;
import org.apache.jena.rdf.model.*;
import org.apache.jena.reasoner.ReasonerRegistry;
import org.apache.jena.shacl.Shapes;
import org.apache.jena.shacl.engine.ValidationContext;
import org.apache.jena.shacl.validation.ValidationProc;
import org.apache.jena.vocabulary.*;

/** Per-root validation views and independent expected target coverage on a pinned graph. */
final class ValidationViews {
    static final String VERSION="uap.semantic-validation/2";
    private ValidationViews() {}
    static Map<String,Object> plan(Object input){
        if(input==null)return Map.of("version","1","defaultView","derived","shapes",List.of());
        if(!(input instanceof Map<?,?>))throw new IllegalArgumentException("validationPlan must be an object");
        var p=OntologyEngine.map(input);
        if(!Set.of("version","defaultView","shapes").containsAll(p.keySet())||!"1".equals(p.get("version"))||!Set.of("asserted","derived").contains(p.getOrDefault("defaultView","derived")))throw new IllegalArgumentException("Unsupported validationPlan version/view/field");
        var shapes=objects(p.getOrDefault("shapes",List.of()));if(shapes.size()>256)throw new IllegalArgumentException("Shape plan limit exceeded");
        var seen=new HashSet<String>();
        for(var item:shapes){
            if(!Set.of("shapeIri","view","expectedFocusNodes","minimumTargets","allowEmpty","scopeReason").containsAll(item.keySet()))throw new IllegalArgumentException("Unsupported shape validation field");
            String iri=ReasoningEngine.absolute(Json.string(item,"shapeIri"));if(!seen.add(iri))throw new IllegalArgumentException("Duplicate shape configuration");
            if(item.containsKey("view")&&!Set.of("asserted","derived").contains(item.get("view")))throw new IllegalArgumentException("Unsupported shape view");
            if(item.containsKey("minimumTargets"))ReasoningEngine.integer(item,"minimumTargets",0,0,10000);
            if(item.containsKey("allowEmpty")&&!(item.get("allowEmpty") instanceof Boolean))throw new IllegalArgumentException("allowEmpty must be boolean");
            if(Boolean.TRUE.equals(item.get("allowEmpty"))&&Json.string(item,"scopeReason").isBlank())throw new IllegalArgumentException("Empty target scope requires a recorded basis in the reviewed definition");
            if(item.containsKey("expectedFocusNodes")){if(!(item.get("expectedFocusNodes") instanceof List<?> values)||values.size()>10000)throw new IllegalArgumentException("Bounded expectedFocusNodes required");for(Object node:values)if(!(node instanceof String text)||!ReasoningEngine.absolute(text).equals(text))throw new IllegalArgumentException("Expected target must be an absolute IRI");}
        }
        return p;
    }
    static List<Map<String,Object>> objects(Object value){if(!(value instanceof List<?> list)||list.stream().anyMatch(x->!(x instanceof Map)))throw new IllegalArgumentException("Array of objects required");return OntologyEngine.maps(value);}

    /** Only declared DL vocabulary contributes extra instance facts from named dataset graphs. */
    static Model instanceProjection(Model schema,Model data){
        var result=ModelFactory.createDefaultModel();
        var classes=schema.listResourcesWithProperty(RDF.type,OWL.Class).toSet();
        var objects=schema.listResourcesWithProperty(RDF.type,OWL.ObjectProperty).toSet();
        var literals=schema.listResourcesWithProperty(RDF.type,OWL.DatatypeProperty).toSet();
        for(var st:data.listStatements().toList()){
            if(!st.getSubject().isURIResource())continue;
            if(st.getPredicate().equals(RDF.type)&&st.getObject().isURIResource()&&classes.contains(st.getResource()))result.add(st);
            else if(objects.contains(st.getPredicate())&&st.getObject().isURIResource())result.add(st);
            else if(literals.contains(st.getPredicate())&&st.getObject().isLiteral())result.add(st);
        }
        return result;
    }

    static Map<String,Object> validate(Model shapes,Model asserted,Model derived,boolean trusted,Object configuration){
        var plan=plan(configuration);int sparql=trusted?OntologyEngine.guardTrustedShapes(shapes):0;if(!trusted)EngineWorker.guardCoreShapes(shapes);
        var parsed=Shapes.parse(shapes.getGraph());var roots=parsed.getTargetShapes();
        var rules=new HashMap<String,Map<String,Object>>();for(var rule:objects(plan.getOrDefault("shapes",List.of())))rules.put(Json.string(rule,"shapeIri"),rule);
        var named=new HashSet<String>();for(var root:roots)if(root.getShapeNode().isURI())named.add(root.getShapeNode().getURI());
        if(!named.containsAll(rules.keySet()))throw new IllegalArgumentException("Validation plan references a shape without an executable target");
        var coverage=new ArrayList<Map<String,Object>>();var results=new ShaclResults();boolean conforms=true,covered=true;int executed=0;
        for(var root:roots){
            String shape=root.getShapeNode().isURI()?root.getShapeNode().getURI():root.getShapeNode().toString();var rule=rules.getOrDefault(shape,Map.of());
            String view=Objects.toString(rule.getOrDefault("view",plan.getOrDefault("defaultView","derived")));
            var graph=(view.equals("asserted")?asserted:derived).getGraph();var focus=new HashSet<Node>();
            if(!root.deactivated())for(var target:root.getTargets())focus.addAll(target.getFocusNodes(graph));
            if(focus.size()>10000)throw new IllegalArgumentException("Target count exceeds resource budget");
            var actual=focus.stream().map(ValidationViews::node).sorted().toList();var expected=OntologyEngine.array(rule.get("expectedFocusNodes")).stream().map(Object::toString).sorted().toList();
            var missing=expected.stream().filter(x->!actual.contains(x)).toList();int minimum=ReasoningEngine.integer(rule,"minimumTargets",0,0,10000);
            boolean scope=missing.isEmpty()&&focus.size()>=minimum&&!root.deactivated();
            boolean empty=focus.isEmpty();boolean allowed=empty&&Boolean.TRUE.equals(rule.get("allowEmpty"))&&expected.isEmpty()&&minimum==0;
            String state=scope&&(!empty||allowed)?"COMPLETE":!missing.isEmpty()||focus.size()<minimum?"TARGET_COVERAGE_GAP":empty&&!allowed?"TARGET_COVERAGE_UNCONFIRMED":"TARGET_COVERAGE_GAP";
            if(root.deactivated())state="SHAPE_DEACTIVATED";
            if(!state.equals("COMPLETE"))covered=false;
            var context=ValidationContext.create(parsed,graph);
            for(var target:focus)ValidationProc.execValidateShape(context,graph,root,target);
            var report=context.generateReport();boolean valid=report.conforms();conforms&=valid;executed+=focus.size();
            int before=results.counts.get("Violation");for(var entry:report.getEntries())results.add(entry);boolean shapeViolationFree=results.counts.get("Violation")==before;
            var item=new LinkedHashMap<String,Object>();item.put("shapeIri",shape);item.put("validationView",view);item.put("expectedFocusNodes",expected);item.put("actualFocusNodes",actual);item.put("expectedMinimum",minimum);item.put("actualCount",focus.size());item.put("missingFocusNodes",missing);item.put("coverageStatus",state);item.put("conforms",valid);item.put("violationFree",shapeViolationFree);item.put("applicability",allowed?"not_applicable":"required");item.put("scopeReason",Json.string(rule,"scopeReason"));item.put("executionStatus",empty?"not_run":"completed");coverage.add(item);
        }
        var result=new LinkedHashMap<String,Object>();result.put("valid",results.violationFree()&&covered);result.put("conforms",conforms);result.put("coverageComplete",covered);result.put("targetCoverage",coverage);result.put("checkedFocusCount",executed);result.put("targetShapeCount",roots.size());results.into(result);result.put("sparqlConstraintCount",sparql);result.put("allConstraintsExecuted",covered);result.put("validationPlan",plan);result.put("validationProfileVersion",VERSION);result.put("applicability",roots.isEmpty()?"not_applicable":"required");return result;
    }
    static String node(Node value){return value.isURI()?value.getURI():value.toString();}
    static Model derived(Model asserted,Model materialized){return ModelFactory.createInfModel(ReasonerRegistry.getRDFSReasoner(),ModelFactory.createDefaultModel().add(asserted).add(materialized));}
}
