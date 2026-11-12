package ai.uap.semantic;

import java.math.BigDecimal;
import java.util.*;
import org.apache.jena.rdf.model.RDFNode;

/** Typed, declared answer comparisons; raw lexical rows remain backward compatible. */
final class QueryContracts {
    static final String VERSION="uap.cq-comparison/2";
    static Map<String,Object> resolve(Map<String,Object> definition,Map<String,String> files){
        Object raw=definition.getOrDefault("queryContracts",Map.of());if(!(raw instanceof Map))throw new IllegalArgumentException("queryContracts must be an object");
        var out=new LinkedHashMap<>(OntologyEngine.map(raw));
        if(definition.containsKey("queries")){
            var supplied=ValidationViews.objects(definition.get("queries"));
            if(out.containsKey("queries")&&!Objects.equals(supplied,out.get("queries")))throw new IllegalArgumentException("queries and queryContracts.queries disagree");
            out.put("queries",supplied);
        }
        var values=ValidationViews.objects(out.getOrDefault("queries",List.of()));if(values.size()>256)throw new IllegalArgumentException("CQ count limit exceeded");
        var ids=new HashSet<String>();var paths=new HashSet<String>();
        for(var value:values){
            String id=Json.string(value,"id"),file=Json.string(value,"file");
            if(!id.matches("[A-Za-z0-9][A-Za-z0-9_.-]{0,119}")||!ids.add(id)||!file.matches("[A-Za-z0-9][A-Za-z0-9_.-]{0,159}\\.rq"))throw new IllegalArgumentException("CQ requires a unique safe id and locked .rq file");
            if(!files.containsKey("queries/cq/"+file))throw new IllegalArgumentException("CQ file is not locked");paths.add("queries/cq/"+file);
            validate(value);
            for(var expectation:OntologyEngine.maps(value.get("expectations_by_as_of"))){var effective=new LinkedHashMap<>(value);effective.putAll(expectation);validate(effective);}
        }
        if(files.keySet().stream().anyMatch(x->x.startsWith("queries/cq/")&&x.endsWith(".rq")&&!paths.contains(x)))throw new IllegalArgumentException("Locked CQ query file has no execution contract");
        out.put("queries",values);return out;
    }
    static void validate(Map<String,Object> c){
        var allowed=Set.of("id","file","question","name","title","description","mode","graph","metadata_graph","expected_state","min_rows","max_rows","required_values","forbidden_values","required_columns","support_assertions","source","gap","expectations_by_as_of","comparison","expectedBindings","expectedBoolean","tolerances","expectedType","queryView","knowledgeView","requirementRefs","consumer","inputScope","semanticConfigRef","completenessScopeRef","query","bundleAsOf","projection","contractPrefixes","from","through");
        if(!allowed.containsAll(c.keySet()))throw new IllegalArgumentException("Unknown CQ execution contract field");
        if(c.containsKey("queryView")&&!"pinned-dataset".equals(c.get("queryView")))throw new IllegalArgumentException("Unsupported query view");
        if(c.containsKey("knowledgeView")&&!"pinned-dataset".equals(c.get("knowledgeView")))throw new IllegalArgumentException("Unsupported knowledge view; no silent mode fallback");
        String compare=Json.string(c,"comparison");
        if(!compare.isBlank()&&!Set.of("exact_set","multiset","ordered","numeric_tolerance","ask").contains(compare))throw new IllegalArgumentException("Unsupported CQ comparison");
        if(Set.of("exact_set","multiset","ordered","numeric_tolerance").contains(compare))ValidationViews.objects(c.get("expectedBindings"));
        if(compare.equals("ask")&&!(c.get("expectedBoolean") instanceof Boolean))throw new IllegalArgumentException("ASK comparison requires expectedBoolean");
        if(c.get("query") instanceof String text){boolean ask=OntologyEngine.safeQuery(text,false).isAskType();if(ask&&!compare.equals("ask")||!ask&&compare.equals("ask"))throw new IllegalArgumentException("Query answer type and comparison disagree");}
        if(c.containsKey("expectedType")&&!Objects.equals(c.get("expectedType"),compare.equals("ask")?"boolean":"bindings"))throw new IllegalArgumentException("Unsupported or mismatched expectedType");
        if(compare.equals("ordered")&&c.get("query") instanceof String query&&!OntologyEngine.safeQuery(query,false).hasOrderBy())throw new IllegalArgumentException("Ordered comparison requires deterministic ORDER BY");
        if(compare.equals("numeric_tolerance")){
            var tolerances=OntologyEngine.map(c.get("tolerances"));if(tolerances.isEmpty())throw new IllegalArgumentException("Numeric comparison requires per-column tolerances");
            for(var entry:tolerances.entrySet()){var tolerance=new BigDecimal(entry.getValue().toString());if(tolerance.signum()<0)throw new IllegalArgumentException("Negative numeric tolerance");}
        }
        if(compare.isBlank()&&!c.containsKey("min_rows")&&!c.containsKey("max_rows")&&!c.containsKey("required_values")&&!c.containsKey("forbidden_values")&&!c.containsKey("required_columns"))throw new IllegalArgumentException("CQ has no independent expected assertion");
    }
    static Map<String,Object> term(RDFNode value){
        var out=new LinkedHashMap<String,Object>();out.put("termType",value.isURIResource()?"iri":value.isAnon()?"bnode":"literal");out.put("value",value.isLiteral()?value.asLiteral().getLexicalForm():value.isURIResource()?value.asResource().getURI():value.asResource().getId().getLabelString());
        if(value.isLiteral()){String lang=value.asLiteral().getLanguage();if(!lang.isBlank())out.put("language",lang);else out.put("datatype",Objects.toString(value.asLiteral().getDatatypeURI(),"http://www.w3.org/2001/XMLSchema#string"));}
        return out;
    }
    static Map<String,Object> normalized(Object value){
        if(!(value instanceof Map))throw new IllegalArgumentException("Expected binding must contain typed RDF terms");var m=OntologyEngine.map(value);
        if(!Set.of("termType","value","datatype","language").containsAll(m.keySet())||!Set.of("iri","literal","bnode").contains(m.get("termType"))||!(m.get("value") instanceof String))throw new IllegalArgumentException("Invalid typed term");
        var out=new TreeMap<String,Object>(m);
        if(m.get("termType").equals("literal")){if(m.containsKey("language")){if(m.containsKey("datatype"))throw new IllegalArgumentException("Literal cannot specify language and datatype");out.put("language",m.get("language").toString().toLowerCase(Locale.ROOT));}else out.putIfAbsent("datatype","http://www.w3.org/2001/XMLSchema#string");}
        else if(m.containsKey("datatype")||m.containsKey("language"))throw new IllegalArgumentException("Only literals have datatype/language");
        return out;
    }
    static String row(Map<String,Object> row){var out=new TreeMap<String,Object>();row.forEach((k,v)->out.put(k,normalized(v)));try{return Json.MAPPER.writeValueAsString(out);}catch(Exception e){throw new IllegalArgumentException("Invalid result row");}}
    static List<String> check(Map<String,Object> specification,Map<String,Object> result,Map<String,Object> all,String asOf){
        var c=OntologyEngine.effective(specification,asOf);validate(c);var failures=new ArrayList<String>();var rows=OntologyEngine.maps(result.get("rows"));var typed=OntologyEngine.maps(result.get("typedRows"));
        if(rows.size()<((Number)c.getOrDefault("min_rows",0)).intValue())failures.add("below_minimum_rows");
        if(c.containsKey("max_rows")&&rows.size()>((Number)c.get("max_rows")).intValue())failures.add("above_maximum_rows");
        if(Set.of("knowledge_gap","empty_by_policy","not_yet_effective_as_of").contains(Json.string(c,"expected_state"))&&!rows.isEmpty())failures.add("unexpected_rows_for_gap");
        var terms=typed.stream().flatMap(x->x.values().stream()).filter(x->x instanceof Map).map(OntologyEngine::map).toList();
        for(Object required:OntologyEngine.array(c.get("required_values")))if(terms.stream().noneMatch(t->matches(t,expand(required.toString(),all))))failures.add("missing_required_value:"+required);
        for(Object forbidden:OntologyEngine.array(c.get("forbidden_values")))if(terms.stream().anyMatch(t->matches(t,expand(forbidden.toString(),all))))failures.add("forbidden_value:"+forbidden);
        for(Object column:OntologyEngine.array(c.get("required_columns")))if(rows.stream().anyMatch(r->!r.containsKey(column.toString())))failures.add("missing_binding:"+column);
        String comparison=Json.string(c,"comparison");var expected=OntologyEngine.maps(c.get("expectedBindings"));
        boolean emptyDeclared=Set.of("knowledge_gap","empty_by_policy","not_yet_effective_as_of").contains(Json.string(c,"expected_state"))
            ||c.containsKey("min_rows")&&new BigDecimal(c.get("min_rows").toString()).compareTo(BigDecimal.ZERO)==0
            ||c.containsKey("max_rows")&&new BigDecimal(c.get("max_rows").toString()).compareTo(BigDecimal.ZERO)==0;
        if(rows.isEmpty()&&comparison.isBlank()&&!emptyDeclared)failures.add("unexpected_empty_result_without_explicit_expectation");
        if(comparison.equals("ask")){if(!Objects.equals(result.get("boolean"),c.get("expectedBoolean")))failures.add("ask_mismatch");}
        else if(!comparison.isBlank()){
            var actualKeys=typed.stream().map(QueryContracts::row).toList();var expectedKeys=expected.stream().map(QueryContracts::row).toList();boolean same;
            if(comparison.equals("exact_set"))same=new HashSet<>(actualKeys).equals(new HashSet<>(expectedKeys));
            else if(comparison.equals("multiset"))same=actualKeys.stream().sorted().toList().equals(expectedKeys.stream().sorted().toList());
            else if(comparison.equals("ordered"))same=actualKeys.equals(expectedKeys);
            else same=numeric(typed,expected,OntologyEngine.map(c.get("tolerances")));
            if(!same)failures.add("answer_mismatch:"+comparison);
        }
        return failures;
    }
    static String expand(String value,Map<String,Object> all){for(var prefix:OntologyEngine.map(all.get("prefixes")).entrySet())if(value.startsWith(prefix.getKey()+":"))return prefix.getValue()+value.substring(prefix.getKey().length()+1);return value;}
    static boolean matches(Map<String,Object> term,String expected){
        String actual=Json.string(term,"value");if(actual.equals(expected))return true;
        // Legacy short ontology names match a whole IRI local name, never a prefix or substring.
        if("iri".equals(term.get("termType"))&&!expected.contains(":")){int index=Math.max(actual.lastIndexOf('#'),Math.max(actual.lastIndexOf('/'),actual.lastIndexOf(':')));return actual.substring(index+1).equals(expected);}
        return false;
    }
    static boolean numeric(List<Map<String,Object>> actual,List<Map<String,Object>> expected,Map<String,Object> tolerances){
        if(actual.size()!=expected.size())return false;
        for(int n=0;n<actual.size();n++){
            var a=actual.get(n);var e=expected.get(n);if(!a.keySet().equals(e.keySet()))return false;
            for(String column:e.keySet()){
                var av=normalized(a.get(column));var ev=normalized(e.get(column));
                if(!tolerances.containsKey(column)){if(!av.equals(ev))return false;continue;}
                if(!"literal".equals(av.get("termType"))||!"literal".equals(ev.get("termType"))||!Objects.equals(av.get("datatype"),ev.get("datatype")))return false;
                try{if(new BigDecimal(av.get("value").toString()).subtract(new BigDecimal(ev.get("value").toString())).abs().compareTo(new BigDecimal(tolerances.get(column).toString()))>0)return false;}
                catch(NumberFormatException invalid){return false;}
            }
        }
        return true;
    }
}
