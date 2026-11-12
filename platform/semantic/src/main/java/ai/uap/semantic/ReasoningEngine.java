package ai.uap.semantic;

import java.util.*;
import java.util.stream.Collectors;
import org.semanticweb.HermiT.Reasoner;
import org.semanticweb.owlapi.apibinding.OWLManager;
import org.semanticweb.owlapi.expression.OWLEntityChecker;
import org.semanticweb.owlapi.model.*;
import org.semanticweb.owlapi.profiles.OWL2DLProfile;
import org.semanticweb.owlapi.reasoner.*;
import org.semanticweb.owl.explanation.api.*;
import org.semanticweb.owl.explanation.impl.blackbox.checker.InconsistentOntologyExplanationGeneratorFactory;

/** Pinned, local DL queries and bounded subset-minimal justifications. Never a proof-tree claim. */
final class ReasoningEngine {
    static final String PROTOCOL = "uap.semantic-reasoning/1";
    static final int MAX_AXIOMS = 5000;
    private ReasoningEngine() {}

    static Map<String,Object> vocabulary(Map<String,Object> request)throws Exception {
        EngineWorker.rdf(Json.string(request,"turtle"));var ontology=EngineWorker.ontology(Json.string(request,"turtle"));
        String search=Json.string(request,"search").toLowerCase(Locale.ROOT);if(search.length()>200)throw new IllegalArgumentException("Vocabulary search limit exceeded");
        var output=new LinkedHashMap<String,Object>();output.put("snapshotId",Json.string(request,"id"));
        var groups=Map.<String,java.util.stream.Stream<? extends OWLEntity>>of("classes",ontology.classesInSignature(),"objectProperties",ontology.objectPropertiesInSignature(),"dataProperties",ontology.dataPropertiesInSignature(),"individuals",ontology.individualsInSignature());
        var truncated=new ArrayList<String>();
        for(var entry:groups.entrySet()){
            var values=entry.getValue().filter(e->!e.isBuiltIn()).map(e->Map.of("iri",e.getIRI().toString(),"label",name(e,ontology))).filter(e->search.isBlank()||e.get("iri").toLowerCase(Locale.ROOT).contains(search)||e.get("label").toLowerCase(Locale.ROOT).contains(search)).sorted(Comparator.comparing(e->e.get("iri"))).limit(2001).toList();
            if(values.size()>2000)truncated.add(entry.getKey());output.put(entry.getKey(),values.stream().limit(2000).toList());
        }
        output.put("truncatedGroups",truncated);return output;
    }

    static Map<String,Object> run(Map<String,Object> request) throws Exception {
        String turtle = Json.string(request,"turtle");
        EngineWorker.rdf(turtle);
        OWLOntology ontology = EngineWorker.ontology(turtle);
        var result = new LinkedHashMap<String,Object>(EngineWorker.answer(null,"COMPLETE","",request));
        result.put("protocolVersion",PROTOCOL);
        result.put("questionType",request.getOrDefault("questionType","entails"));
        result.put("proofTreeAvailable",false);
        result.put("resolvedOntologyManifest",request.getOrDefault("resolvedOntologyManifest",List.of()));
        result.put("explanation",Map.of("status","NOT_REQUESTED","kind","MINIMAL_JUSTIFICATIONS"));
        if (!new OWL2DLProfile().checkOntology(ontology).isInProfile())
            return status(result,"UNSUPPORTED","本体超出当前 OWL 2 DL 支持范围。",null);
        if (ontology.getLogicalAxiomCount() > MAX_AXIOMS)
            return status(result,"RESOURCE_LIMIT","本次查询超出固定公理数量预算。",null);
        String question = Objects.toString(result.get("questionType"));
        if (!Set.of("entails","satisfiable","classify","consistency").contains(question))
            throw new IllegalArgumentException("Unsupported reasoning question");
        int maximum = integer(request,"maxExplanations",1,1,3);
        int budget = integer(request,"explanationTimeoutMs",8000,100,10000);
        if (request.containsKey("includeExplanation") && !(request.get("includeExplanation") instanceof Boolean))
            throw new IllegalArgumentException("includeExplanation must be boolean");
        boolean explain = !Boolean.FALSE.equals(request.get("includeExplanation"));
        var df = ontology.getOWLOntologyManager().getOWLDataFactory();
        OWLReasoner reasoner = new Reasoner.ReasonerFactory().createReasoner(ontology,new SimpleConfiguration(20000));
        OWLAxiom conclusion = null;
        boolean inconsistent = false;
        try {
            boolean consistent = reasoner.isConsistent();
            result.put("consistent",consistent);
            if (!consistent) {
                inconsistent = true;
                status(result,"INCONSISTENT","固定数据版本存在逻辑矛盾，不返回断言的真假。",null);
                conclusion = df.getOWLSubClassOfAxiom(df.getOWLThing(),df.getOWLNothing());
            } else if (question.equals("consistency")) {
                result.put("explanation",Map.of("status","NOT_APPLICABLE","kind","MINIMAL_JUSTIFICATIONS","message","本体一致不等于每项业务要求均已满足。"));
            } else if (question.equals("classify")) {
                var classified = OntologyEngine.reason(request,true);
                result.putAll(classified);
                result.put("explanation",Map.of("status","NOT_APPLICABLE","kind","MINIMAL_JUSTIFICATIONS","message","分类结果可通过单独的概念包含查询检查依据。"));
            } else {
                ExpressionReader expressions = new ExpressionReader(ontology);
                if (question.equals("satisfiable")) {
                    OWLClassExpression expression = expressions.readRequest(request,"classExpression","expressionText","classIri");
                    expressions.profile(expression);
                    boolean possible = reasoner.isSatisfiable(expression);
                    result.put("satisfiable",possible);
                    result.put("target",expression.toString());
                    result.put("explanationMessage",possible ? "概念在当前公理下可能有实例；不代表已有实际对象。" : "概念在当前公理下不可能有实例。");
                    if (!possible) conclusion = df.getOWLSubClassOfAxiom(expression,df.getOWLNothing());
                    else result.put("explanation",Map.of("status","NOT_APPLICABLE","kind","MINIMAL_JUSTIFICATIONS"));
                } else {
                    String kind = Json.string(request,"kind");
                    OWLAxiom positive;
                    OWLAxiom negative = null;
                    if (kind.equals("type")) {
                        var subject = expressions.individual(Json.string(request,"subject"));
                        var expression = expressions.readRequest(request,"classExpression","expressionText","object");
                        expressions.profile(expression);
                        positive = df.getOWLClassAssertionAxiom(expression,subject);
                        negative = df.getOWLClassAssertionAxiom(df.getOWLObjectComplementOf(expression),subject);
                    } else if (kind.equals("objectProperty")) {
                        var subject = expressions.individual(Json.string(request,"subject"));
                        var property = expressions.property(Json.string(request,"predicate"));
                        var object = expressions.individual(Json.string(request,"object"));
                        positive = df.getOWLObjectPropertyAssertionAxiom(property,subject,object);
                        negative = df.getOWLNegativeObjectPropertyAssertionAxiom(property,subject,object);
                    } else if (kind.equals("dataProperty")) {
                        var subject = expressions.individual(Json.string(request,"subject"));
                        String iri = absolute(Json.string(request,"predicate"));
                        if (!ontology.containsDataPropertyInSignature(IRI.create(iri))) throw new IllegalArgumentException("Unknown data property");
                        var property = df.getOWLDataProperty(IRI.create(iri));
                        var literal = OntologyEngine.map(request.get("literal"));
                        String lexical = Json.string(literal,"value"), datatype = Json.string(literal,"datatype");
                        if (!Set.of("http://www.w3.org/2001/XMLSchema#string","http://www.w3.org/2001/XMLSchema#integer","http://www.w3.org/2001/XMLSchema#decimal","http://www.w3.org/2001/XMLSchema#boolean").contains(datatype)) throw new IllegalArgumentException("Unsupported literal datatype");
                        if (lexical.length()>4000) throw new IllegalArgumentException("Literal limit exceeded");
                        var value = df.getOWLLiteral(lexical,df.getOWLDatatype(IRI.create(datatype)));
                        positive = df.getOWLDataPropertyAssertionAxiom(property,subject,value);
                        negative = df.getOWLNegativeDataPropertyAssertionAxiom(property,subject,value);
                    } else if (kind.equals("subClassOf") || kind.equals("equivalentClasses")) {
                        var sub = expressions.readRequest(request,"subClassExpression","subExpressionText","subject");
                        var sup = expressions.readRequest(request,"classExpression","expressionText","object");
                        expressions.profile(sub); expressions.profile(sup);
                        positive = kind.equals("subClassOf") ? df.getOWLSubClassOfAxiom(sub,sup) : df.getOWLEquivalentClassesAxiom(sub,sup);
                    } else throw new IllegalArgumentException("Unsupported entailment kind");
                    result.put("target",positive.toString());
                    boolean yes = reasoner.isEntailed(positive);
                    boolean no = negative != null && reasoner.isEntailed(negative);
                    result.put("truth",yes ? "TRUE" : no ? "FALSE" : "UNKNOWN");
                    if (yes || no) {
                        conclusion = yes ? positive : negative;
                        result.put("explanationMessage",yes ? "固定事实与公理可以推出该结论。" : "固定事实与公理可以推出该断言的否定。");
                    } else {
                        result.put("explanationMessage","现有事实与公理无法证明该结论；不能将未知当成不成立。");
                        result.put("explanation",Map.of("status","NOT_ENTAILED","kind","MINIMAL_JUSTIFICATIONS","justifications",List.of(),"message","没有已证明结论，因此不生成证明依据，也不补造缺失事实。"));
                    }
                }
            }
        } finally { reasoner.dispose(); }
        if (conclusion != null && explain) explain(ontology,conclusion,inconsistent,request,result,maximum,budget);
        result.put("graph",graph(result));
        return result;
    }

    static Map<String,Object> status(Map<String,Object> result,String state,String message,String truth) {
        result.put("computeStatus",state); result.put("truth",truth); result.put("explanationMessage",message);
        return result;
    }

    private static void explain(OWLOntology ontology,OWLAxiom conclusion,boolean inconsistent,Map<String,Object> request,Map<String,Object> result,int maximum,int budget) throws Exception {
        long deadline = System.nanoTime() + java.util.concurrent.TimeUnit.MILLISECONDS.toNanos(budget);
        var found = new ArrayList<Explanation<OWLAxiom>>();
        ExplanationProgressMonitor<OWLAxiom> monitor = new ExplanationProgressMonitor<>() {
            public void foundExplanation(ExplanationGenerator<OWLAxiom> generator,Explanation<OWLAxiom> item,Set<Explanation<OWLAxiom>> all) { if (found.size()<maximum) found.add(item); }
            public boolean isCancelled() { return System.nanoTime()>=deadline; }
        };
        String state = "AVAILABLE";
        try {
            ExplanationGeneratorFactory<OWLAxiom> factory = inconsistent
                ? new InconsistentOntologyExplanationGeneratorFactory(new Reasoner.ReasonerFactory(),ontology.getOWLOntologyManager().getOWLDataFactory(),OWLManager::createOWLOntologyManager,budget)
                : ExplanationManager.createExplanationGeneratorFactory(new Reasoner.ReasonerFactory(),OWLManager::createOWLOntologyManager);
            var generated = factory.createExplanationGenerator(ontology,monitor).getExplanations(conclusion,maximum);
            for (var item:generated) if (found.stream().noneMatch(x->x.equals(item)) && found.size()<maximum) found.add(item);
        } catch (Exception error) {
            state = monitor.isCancelled() ? "TIMEOUT" : "ERROR";
        }
        if (monitor.isCancelled()) state = "TIMEOUT";
        var provenance = new SourceIndex(request,ontology);
        var justifications = new ArrayList<Map<String,Object>>();
        for (var explanation:found) {
            if (explanation.getAxioms().size()>100) { state="RESOURCE_LIMIT"; continue; }
            if (System.nanoTime()>=deadline) { state="TIMEOUT"; break; }
            if (!verify(explanation.getAxioms(),conclusion,inconsistent,Math.max(1,(deadline-System.nanoTime())/1_000_000))) { state="ERROR"; continue; }
            var axioms = new ArrayList<Map<String,Object>>();
            for (var axiom:explanation.getAxioms().stream().sorted(Comparator.comparing(Object::toString)).toList()) {
                String text = axiom.getAxiomWithoutAnnotations().toString();
                var item = new LinkedHashMap<String,Object>();
                item.put("id","axiom-"+SnapshotStore.digest(text)); item.put("axiomType",axiom.getAxiomType().getName());
                item.put("text",text); item.put("description",describe(axiom,ontology));
                item.put("sources",provenance.sources(axiom));
                axioms.add(item);
            }
            justifications.add(Map.of("id","justification-"+SnapshotStore.digest(Json.MAPPER.writeValueAsString(axioms)),"axioms",axioms,"sufficiencyVerified",true,"minimality","LIBRARY_SUBSET_MINIMAL"));
        }
        if (justifications.isEmpty() && state.equals("AVAILABLE")) state="ERROR";
        var explanation = new LinkedHashMap<String,Object>();
        explanation.put("status",state); explanation.put("kind","MINIMAL_JUSTIFICATIONS");
        explanation.put("provider","OWL Explanation 5.0.1 + HermiT 1.4.5.519");
        explanation.put("justifications",justifications); explanation.put("enumerationComplete",false);
        explanation.put("maxExplanations",maximum); explanation.put("budgetMs",budget);
        explanation.put("message","展示有界搜索得到的充分依据集合；不宣称枚举全部解释、最少条数或逐步证明树。");
        explanation.put("sourceCoverage",provenance.fallbackUsed ? "SNAPSHOT_ONLY_OR_PARTIAL" : "PINNED_DOCUMENTS");
        result.put("explanation",explanation);
    }

    static boolean verify(Set<OWLAxiom> axioms,OWLAxiom conclusion,boolean inconsistent,long budget) throws Exception {
        var manager = OWLManager.createOWLOntologyManager();
        var subset = manager.createOntology(axioms);
        var reasoner = new Reasoner.ReasonerFactory().createReasoner(subset,new SimpleConfiguration(budget));
        try { return inconsistent ? !reasoner.isConsistent() : reasoner.isConsistent() && reasoner.isEntailed(conclusion); }
        finally { reasoner.dispose(); manager.removeOntology(subset); }
    }

    static String absolute(String text) {
        if (text.length()>2000 || text.isBlank() || !java.net.URI.create(text).isAbsolute() || text.matches(".*[<>\\s\"{}].*")) throw new IllegalArgumentException("A bounded absolute IRI is required");
        return text;
    }
    static int integer(Map<String,Object> input,String name,int fallback,int min,int max) {
        Object value=input.getOrDefault(name,fallback);
        if (!(value instanceof Number n) || n.doubleValue()!=n.intValue() || n.intValue()<min || n.intValue()>max) throw new IllegalArgumentException("Invalid bounded integer "+name);
        return n.intValue();
    }

    static void verifySources(Map<String,Object> request) throws Exception {
        var documents=OntologyEngine.maps(request.get("sourceDocuments"));
        if (documents.size()>512) throw new IllegalArgumentException("Source document limit exceeded");
        long size=0;
        var ids=new HashSet<String>();
        for (var doc:documents) {
            String content=Json.string(doc,"content"),id=Json.string(doc,"sourceId");size+=content.length();
            if (id.isBlank() || !ids.add(id) || !SnapshotStore.digest(content).equals(Json.string(doc,"sha256"))) throw new IllegalArgumentException("Pinned source identity/digest mismatch");
            if (size>10_000_000) throw new IllegalArgumentException("Pinned source size limit exceeded");
        }
    }

    static String name(OWLEntity entity,OWLOntology ontology) {
        var property=ontology.getOWLOntologyManager().getOWLDataFactory().getRDFSLabel();
        var label=ontology.annotationAssertionAxioms(entity.getIRI()).filter(a->a.getProperty().equals(property)).map(OWLAnnotationAssertionAxiom::getValue).filter(x->x instanceof OWLLiteral).map(x->((OWLLiteral)x).getLiteral()).findFirst();
        return label.orElse(entity.getIRI().getShortForm());
    }
    static String concept(OWLClassExpression expression,OWLOntology ontology) { return expression.isAnonymous()?expression.toString():name(expression.asOWLClass(),ontology); }
    static String describe(OWLAxiom axiom,OWLOntology ontology) {
        if (axiom instanceof OWLSubClassOfAxiom a) return concept(a.getSubClass(),ontology)+"属于"+concept(a.getSuperClass(),ontology);
        if (axiom instanceof OWLClassAssertionAxiom a && a.getIndividual().isNamed()) return name(a.getIndividual().asOWLNamedIndividual(),ontology)+"属于"+concept(a.getClassExpression(),ontology);
        if (axiom instanceof OWLObjectPropertyAssertionAxiom a && a.getSubject().isNamed() && a.getObject().isNamed() && !a.getProperty().isAnonymous()) return name(a.getSubject().asOWLNamedIndividual(),ontology)+"与"+name(a.getObject().asOWLNamedIndividual(),ontology)+"存在“"+name(a.getProperty().asOWLObjectProperty(),ontology)+"”关系";
        if (axiom instanceof OWLTransitiveObjectPropertyAxiom a) return "关系“"+a.getProperty().getNamedProperty().getIRI().getShortForm()+"”具有传递性";
        return "规则："+axiom;
    }

    static Map<String,Object> graph(Map<String,Object> result) {
        var nodes=new ArrayList<Map<String,Object>>();var edges=new ArrayList<Map<String,Object>>();var seen=new HashSet<String>();
        nodes.add(Map.of("id","conclusion","kind","CONCLUSION","label",Objects.toString(result.get("explanationMessage"),"查询结论")));
        for (var justification:OntologyEngine.maps(OntologyEngine.map(result.get("explanation")).get("justifications"))) {
            String jid=Json.string(justification,"id");nodes.add(Map.of("id",jid,"kind","JUSTIFICATION","label","充分依据集合"));edges.add(Map.of("from",jid,"to","conclusion","kind","supports"));
            for (var axiom:OntologyEngine.maps(justification.get("axioms"))) {
                String aid=Json.string(axiom,"id");if(seen.add(aid))nodes.add(Map.of("id",aid,"kind","AXIOM","label",axiom.get("description")));
                edges.add(Map.of("from",aid,"to",jid,"kind","member_of"));
                for(var source:OntologyEngine.maps(axiom.get("sources"))){String sid=Json.string(source,"sourceId");if(seen.add(sid))nodes.add(Map.of("id",sid,"kind","SOURCE","label",source.getOrDefault("path",sid)));edges.add(Map.of("from",sid,"to",aid,"kind","asserted_in"));}
            }
        }
        return Map.of("kind","JUSTIFICATION_GRAPH","proofTree",false,"nodes",nodes,"edges",edges);
    }

    static final class SourceIndex {
        final Map<OWLAxiom,List<Map<String,Object>>> index=new HashMap<>();
        final Map<String,Object> fallback;
        boolean fallbackUsed;
        SourceIndex(Map<String,Object> request,OWLOntology ontology) throws Exception {
            verifySources(request);
            fallback=Map.of("sourceId","snapshot-"+Json.string(request,"id"),"kind","PINNED_SNAPSHOT","path","固定数据版本","snapshotId",Json.string(request,"id"),"sha256",SnapshotStore.digest(Json.string(request,"turtle")),"mappingStatus","SNAPSHOT_ONLY");
            var declarations=new StringBuilder();ontology.signature().forEach(entity->{String kind=entity.isOWLClass()?"Class":entity.isOWLObjectProperty()?"ObjectProperty":entity.isOWLDataProperty()?"DatatypeProperty":entity.isOWLNamedIndividual()?"NamedIndividual":entity.isOWLAnnotationProperty()?"AnnotationProperty":null;if(kind!=null)declarations.append('<').append(entity.getIRI()).append("> a <http://www.w3.org/2002/07/owl#").append(kind).append("> .\n");});
            for(var doc:OntologyEngine.maps(request.get("sourceDocuments"))) {
                String content=Json.string(doc,"content");
                try {
                    EngineWorker.rdf(content);var source=EngineWorker.ontology(declarations+content);var metadata=new LinkedHashMap<>(doc);metadata.remove("content");metadata.remove("objects");metadata.put("snapshotId",Json.string(request,"id"));metadata.put("mappingStatus","AXIOM_MATCH_WITH_PINNED_DECLARATIONS");
                    var objects=OntologyEngine.map(doc.get("objects"));
                    source.logicalAxioms().forEach(a->{var match=new LinkedHashMap<>(metadata);var matched=a.individualsInSignature().map(i->objects.get(i.getIRI().toString())).filter(Objects::nonNull).toList();if(!matched.isEmpty())match.put("objects",matched);index.computeIfAbsent(a.getAxiomWithoutAnnotations(),x->new ArrayList<>()).add(match);});
                    source.getOWLOntologyManager().removeOntology(source);
                } catch(Exception ignored) { /* RDF-only modules remain in the bundle, never misattributed as DL axioms. */ }
            }
        }
        List<Map<String,Object>> sources(OWLAxiom axiom) { var found=index.get(axiom.getAxiomWithoutAnnotations());if(found!=null)return found;fallbackUsed=true;return List.of(fallback); }
    }

    static final class ExpressionReader {
        final OWLOntology ontology;final OWLDataFactory df;int nodes;
        ExpressionReader(OWLOntology ontology){this.ontology=ontology;df=ontology.getOWLOntologyManager().getOWLDataFactory();}
        OWLClass named(String iri){absolute(iri);if(!ontology.containsClassInSignature(IRI.create(iri))&&!Set.of("http://www.w3.org/2002/07/owl#Thing","http://www.w3.org/2002/07/owl#Nothing").contains(iri))throw new IllegalArgumentException("Concept outside pinned knowledge space");return df.getOWLClass(IRI.create(iri));}
        OWLObjectProperty property(String iri){absolute(iri);if(!ontology.containsObjectPropertyInSignature(IRI.create(iri)))throw new IllegalArgumentException("Property outside pinned knowledge space");return df.getOWLObjectProperty(IRI.create(iri));}
        OWLNamedIndividual individual(String iri){absolute(iri);if(!ontology.containsIndividualInSignature(IRI.create(iri)))throw new IllegalArgumentException("Individual outside pinned knowledge space");return df.getOWLNamedIndividual(IRI.create(iri));}
        OWLClassExpression readRequest(Map<String,Object> request,String ast,String text,String iri){int count=(request.containsKey(ast)?1:0)+(request.containsKey(text)?1:0)+(Json.string(request,iri).isBlank()?0:1);if(count!=1)throw new IllegalArgumentException("Exactly one expression representation is required");return request.containsKey(ast)?read(OntologyEngine.map(request.get(ast)),0):request.containsKey(text)?parse(Json.string(request,text)):named(Json.string(request,iri));}
        OWLClassExpression read(Map<String,Object> input,int depth){
            if(depth>10||++nodes>64)throw new IllegalArgumentException("Expression complexity limit exceeded");
            String op=Json.string(input,"op");
            return switch(op){
                case "class"->named(Json.string(input,"iri"));
                case "and","or"->{var list=OntologyEngine.maps(input.get("operands"));if(list.size()<2||list.size()>10)throw new IllegalArgumentException("Bounded operands required");var values=list.stream().map(v->read(v,depth+1)).collect(Collectors.toSet());yield op.equals("and")?df.getOWLObjectIntersectionOf(values):df.getOWLObjectUnionOf(values);}
                case "not"->df.getOWLObjectComplementOf(read(OntologyEngine.map(input.get("operand")),depth+1));
                case "some","only","min","max","exactly"->{var p=property(Json.string(input,"propertyIri"));var filler=read(OntologyEngine.map(input.get("operand")),depth+1);yield switch(op){case "some"->df.getOWLObjectSomeValuesFrom(p,filler);case "only"->df.getOWLObjectAllValuesFrom(p,filler);case "min"->df.getOWLObjectMinCardinality(integer(input,"cardinality",0,0,100),p,filler);case "max"->df.getOWLObjectMaxCardinality(integer(input,"cardinality",0,0,100),p,filler);default->df.getOWLObjectExactCardinality(integer(input,"cardinality",0,0,100),p,filler);};}
                case "hasValue"->df.getOWLObjectHasValue(property(Json.string(input,"propertyIri")),individual(Json.string(input,"valueIri")));
                default->throw new IllegalArgumentException("Unsupported expression operator");
            };
        }
        OWLClassExpression parse(String text){
            if(text.isBlank()||text.length()>8000)throw new IllegalArgumentException("Bounded expression required");
            var parser=OWLManager.createManchesterParser();parser.setStringToParse(text);parser.setDefaultOntology(ontology);
            parser.setOWLEntityChecker(new OWLEntityChecker(){
                String iri(String value){return value.startsWith("<")&&value.endsWith(">")?value.substring(1,value.length()-1):value;}
                public OWLClass getOWLClass(String value){try{return named(iri(value));}catch(Exception e){return null;}}
                public OWLObjectProperty getOWLObjectProperty(String value){try{return property(iri(value));}catch(Exception e){return null;}}
                public OWLNamedIndividual getOWLIndividual(String value){try{return individual(iri(value));}catch(Exception e){return null;}}
                public OWLDataProperty getOWLDataProperty(String value){return null;}
                public OWLDatatype getOWLDatatype(String value){return null;}
                public OWLAnnotationProperty getOWLAnnotationProperty(String value){return null;}
            });
            var value=parser.parseClassExpression();
            if(value.nestedClassExpressions().count()>64)throw new IllegalArgumentException("Expression complexity limit exceeded");
            value.signature().forEach(e->{if(!e.isBuiltIn()&&!ontology.containsEntityInSignature(e))throw new IllegalArgumentException("Expression contains an unknown entity");});
            return value;
        }
        void profile(OWLClassExpression expression) throws Exception {
            var manager=OWLManager.createOWLOntologyManager();var check=manager.createOntology(ontology.getAxioms());
            manager.addAxiom(check,df.getOWLSubClassOfAxiom(df.getOWLThing(),expression));
            try{if(!new OWL2DLProfile().checkOntology(check).isInProfile())throw new IllegalArgumentException("Expression exceeds OWL 2 DL profile");}
            finally{manager.removeOntology(check);}
        }
    }
}
