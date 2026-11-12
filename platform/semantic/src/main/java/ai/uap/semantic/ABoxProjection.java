package ai.uap.semantic;

import java.util.*;
import org.apache.jena.query.Dataset;
import org.apache.jena.rdf.model.*;
import org.apache.jena.vocabulary.*;
import org.semanticweb.owlapi.model.*;

/** Explicit, pinned instance selection. Unselected research/provenance never becomes a DL assertion. */
final class ABoxProjection {
    static final String VERSION="uap.abox-projection/1";
    record Result(Model facts,Map<String,Object> manifest,List<Map<String,Object>> documents) {}
    static Map<String,Object> configuration(Map<String,Object> projection){
        if(!projection.containsKey("abox"))return Map.of("version","1","graphs",List.of(),"includeDefaultGraph",false);
        if(!(projection.get("abox") instanceof Map<?,?>))throw new IllegalArgumentException("ABox selection must be an object");
        var c=OntologyEngine.map(projection.get("abox"));
        if(!Set.of("version","graphs","includeDefaultGraph").containsAll(c.keySet())||!"1".equals(c.get("version")))throw new IllegalArgumentException("Unsupported ABox selection version/field");
        Object raw=c.getOrDefault("graphs",List.of());if(!(raw instanceof List<?> list)||list.size()>128)throw new IllegalArgumentException("Bounded graph selection required");
        var seen=new HashSet<String>();for(Object value:(List<?>)raw)if(!(value instanceof String iri)||!ReasoningEngine.absolute(iri).equals(iri)||!seen.add(iri))throw new IllegalArgumentException("Unique absolute graph IRIs required");
        if(c.containsKey("includeDefaultGraph")&&!(c.get("includeDefaultGraph") instanceof Boolean))throw new IllegalArgumentException("includeDefaultGraph must be boolean");
        return Map.of("version","1","graphs",raw,"includeDefaultGraph",c.getOrDefault("includeDefaultGraph",false));
    }
    static Result select(Map<String,Object> definition,Dataset dataset,Model schema,Map<String,Dataset> files,Map<String,Model> evidenceViews,Map<String,Set<Resource>> selectedAssertions)throws Exception{
        var projection=OntologyEngine.map(definition.get("projection"));var config=configuration(projection);var names=OntologyEngine.array(config.get("graphs")).stream().map(Object::toString).toList();boolean includeDefault=Boolean.TRUE.equals(config.get("includeDefaultGraph"));
        var graphs=OntologyEngine.map(projection.get("graphs"));var protectedNames=new HashSet<>(Set.of("urn:uap:graph:ontology-schema","urn:uap:graph:ontology-vocabulary","urn:uap:graph:business-facts"));
        for(String key:List.of("schema","vocabulary","provenance","candidates"))if(!OntologyEngine.s(graphs,key).isBlank())protectedNames.add(OntologyEngine.s(graphs,key));
        var selected=ModelFactory.createDefaultModel();
        for(String name:names){
            if(protectedNames.contains(name)||name.startsWith("urn:uap:graph:standard-reference:"))throw new IllegalArgumentException("Evidence/schema graphs cannot be promoted as instance facts");
            boolean exists=files.values().stream().anyMatch(ds->ds.containsNamedModel(name));
            if(!exists&&!evidenceViews.containsKey(name))throw new IllegalArgumentException("Selected ABox graph is not in the locked input");
            selected.add(evidenceViews.containsKey(name)?evidenceViews.get(name):dataset.getNamedModel(name));
        }
        if(includeDefault){boolean exists=files.values().stream().anyMatch(ds->!ds.getDefaultModel().isEmpty());if(!exists)throw new IllegalArgumentException("Selected default graph has no locked ABox input");for(var ds:files.values())selected.add(ds.getDefaultModel());}
        if(selected.size()>10000)throw new IllegalArgumentException("ABox selection exceeds 10000 triples");
        validateAssertions(schema,selected);
        var documents=new ArrayList<Map<String,Object>>();var sourceByPath=new TreeMap<String,Map<String,Object>>();for(var f:OntologyEngine.maps(definition.get("files")))sourceByPath.put(OntologyEngine.s(f,"path"),f);
        var contexts=OntologyEngine.maps(definition.get("jsonLdContexts"));var fields=OntologyEngine.map(projection.get("evidenceModel"));
        Model evidence=ModelFactory.createDefaultModel();for(String key:List.of("candidates","provenance"))if(!OntologyEngine.s(graphs,key).isBlank())evidence.add(dataset.getNamedModel(OntologyEngine.s(graphs,key)));
        for(var entry:files.entrySet()){
            String path=entry.getKey();Dataset original=entry.getValue();var facts=ModelFactory.createDefaultModel();var used=new TreeSet<String>();var assertions=new TreeSet<String>();
            for(String name:names){
                if(!evidenceViews.containsKey(name)){Model model=original.getNamedModel(name);if(!model.isEmpty()){facts.add(model);used.add(name);}continue;}
                Model originalUnion=ModelFactory.createDefaultModel().add(original.getDefaultModel());original.listNames().forEachRemaining(n->originalUnion.add(original.getNamedModel(n)));
                for(Resource assertion:selectedAssertions.getOrDefault(name,Set.of())){
                    RDFNode subject=OntologyEngine.one(evidence,assertion,OntologyEngine.s(fields,"subject")),predicate=OntologyEngine.one(evidence,assertion,OntologyEngine.s(fields,"predicate")),object=OntologyEngine.one(evidence,assertion,OntologyEngine.s(fields,"object"));
                    if(subject==null||!subject.isURIResource()||predicate==null||!predicate.isURIResource()||object==null||!originalUnion.containsResource(assertion))continue;
                    var st=selected.createStatement(subject.asResource(),selected.createProperty(predicate.asResource().getURI()),object);
                    if(evidenceViews.get(name).contains(st)){facts.add(st);used.add(name);assertions.add(assertion.toString());}
                }
            }
            if(includeDefault&&!original.getDefaultModel().isEmpty()){facts.add(original.getDefaultModel());used.add("@default");}
            if(facts.isEmpty())continue;
            String content=OntologyEngine.ttl(facts);var source=sourceByPath.get(path);var doc=new LinkedHashMap<String,Object>();doc.put("sourceId","abox-"+OntologyEngine.hash(path+"\u0000"+source.get("sha256")+"\u0000"+String.join("\u0000",used)+"\u0000"+content));doc.put("kind",assertions.isEmpty()?"ABOX_FILE":"ABOX_PROJECTED_FACTS");doc.put("path",path);doc.put("content",content);doc.put("sha256",OntologyEngine.hash(content));doc.put("originalSha256",source.get("sha256"));doc.put("originalPath",path);doc.put("originalMediaType",path.endsWith(".jsonld")?"application/ld+json":path.endsWith(".trig")?"application/trig":"text/turtle");doc.put("graphIris",new ArrayList<>(used));doc.put("sourceAssertionIds",new ArrayList<>(assertions));doc.put("projectionVersion",VERSION);doc.put("asOf",definition.get("asOf"));doc.put("contentRole","NORMALIZED_SELECTED_ASSERTIONS");doc.put("factCount",facts.size());
            String contextId=OntologyEngine.s(source,"contextId");if(path.endsWith(".jsonld")){var matches=contexts.stream().filter(c->contextId.isBlank()||OntologyEngine.s(c,"id").equals(contextId)).toList();if(matches.size()!=1)throw new IllegalArgumentException("ABox source context is ambiguous");doc.put("contextId",matches.getFirst().get("id"));doc.put("contextDigest",matches.getFirst().get("digest"));}
            documents.add(doc);
        }
        var accounted=ModelFactory.createDefaultModel();for(var d:documents)accounted.add(EngineWorker.rdf(OntologyEngine.s(d,"content")));if(!selected.isIsomorphicWith(accounted))throw new IllegalArgumentException("Selected facts lack complete locked-source provenance");
        String content=OntologyEngine.ttl(selected);var manifest=new LinkedHashMap<String,Object>();manifest.put("protocolVersion",VERSION);manifest.put("selection",config);manifest.put("status",names.isEmpty()&&!includeDefault?"EVIDENCE_ONLY":"SELECTED");manifest.put("selectedGraphs",names);manifest.put("includeDefaultGraph",includeDefault);manifest.put("factCount",selected.size());manifest.put("factsSha256",OntologyEngine.hash(content));manifest.put("asOf",definition.get("asOf"));manifest.put("sources",documents.stream().map(doc->{var row=new LinkedHashMap<>(doc);row.remove("content");return row;}).toList());manifest.put("businessAuthorization",false);manifest.put("digest",OntologyEngine.hash(JsonLdExchange.canonical(manifest)));
        return new Result(selected,manifest,documents);
    }
    static void validateAssertions(Model schema,Model facts)throws Exception{
        var classes=schema.listResourcesWithProperty(RDF.type,OWL.Class).toSet();var objects=schema.listResourcesWithProperty(RDF.type,OWL.ObjectProperty).toSet();var literals=schema.listResourcesWithProperty(RDF.type,OWL.DatatypeProperty).toSet();var annotations=schema.listResourcesWithProperty(RDF.type,OWL.AnnotationProperty).toSet();
        var structural=Set.of(OWL.NS+"sameAs",OWL.NS+"differentFrom",OWL.NS+"complementOf",OWL.NS+"sourceIndividual",OWL.NS+"assertionProperty",OWL.NS+"targetIndividual",OWL.NS+"targetValue",OWL.NS+"members",OWL.NS+"distinctMembers",RDF.first.getURI(),RDF.rest.getURI());
        var grounded=new HashSet<Resource>();var pending=new ArrayDeque<Resource>();
        for(var st:facts.listStatements().toList())if(st.getPredicate().equals(RDF.type)){
            if(st.getObject().isAnon())pending.add(st.getResource());
            else if(st.getObject().isURIResource()&&Set.of(OWL.NS+"NegativePropertyAssertion",OWL.NS+"AllDifferent").contains(st.getResource().getURI()))pending.add(st.getSubject());
        }
        while(!pending.isEmpty()){var node=pending.remove();if(!grounded.add(node))continue;for(var st:facts.listStatements(node,null,(RDFNode)null).toList())if(st.getObject().isAnon())pending.add(st.getResource());}
        for(var st:facts.listStatements().toList()){
            var p=st.getPredicate();boolean okay=objects.contains(p)&&st.getObject().isResource()||literals.contains(p)&&st.getObject().isLiteral()||annotations.contains(p)||Set.of(RDFS.label,RDFS.comment).contains(p)||structural.contains(p.getURI());
            if(structural.contains(p.getURI())&&!Set.of(OWL.NS+"sameAs",OWL.NS+"differentFrom").contains(p.getURI())&&!grounded.contains(st.getSubject()))okay=false;
            if(p.equals(RDF.type))okay=st.getObject().isAnon()||st.getObject().isURIResource()&&(classes.contains(st.getResource())||Set.of(OWL.NS+"NamedIndividual",OWL.NS+"NegativePropertyAssertion",OWL.NS+"AllDifferent").contains(st.getResource().getURI()));
            if(!okay)throw new IllegalArgumentException("Selected ABox contains an undeclared property, ungrounded RDF structure or schema statement");
        }
        var before=EngineWorker.ontology(OntologyEngine.ttl(schema));var combined=EngineWorker.ontology(OntologyEngine.ttl(schema)+"\n"+OntologyEngine.ttl(facts));
        try{
            for(var axiom:combined.getLogicalAxioms())if(!before.containsAxiom(axiom)&&!(axiom instanceof OWLClassAssertionAxiom||axiom instanceof OWLObjectPropertyAssertionAxiom||axiom instanceof OWLDataPropertyAssertionAxiom||axiom instanceof OWLNegativeObjectPropertyAssertionAxiom||axiom instanceof OWLNegativeDataPropertyAssertionAxiom||axiom instanceof OWLSameIndividualAxiom||axiom instanceof OWLDifferentIndividualsAxiom))throw new IllegalArgumentException("ABox selection cannot introduce schema axioms");
            for(var entity:combined.getSignature())if(!entity.isOWLNamedIndividual()&&!entity.isOWLDatatype()&&!entity.isBuiltIn()&&!before.containsEntityInSignature(entity))throw new IllegalArgumentException("ABox references an undeclared schema entity");
            if(combined.getLogicalAxiomCount()>5000)throw new IllegalArgumentException("Selected logical view exceeds 5000 axioms");
        }finally{before.getOWLOntologyManager().removeOntology(before);combined.getOWLOntologyManager().removeOntology(combined);}
    }
}
