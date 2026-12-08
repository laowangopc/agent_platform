package ai.uap.semantic;

import java.util.*;
import java.util.stream.Collectors;
import java.util.stream.Stream;
import org.semanticweb.owlapi.model.*;

/**
 * Chinese text for the axioms of a reasoning justification (refactor phase 4, slice 4, item 3). Every name is the
 * entity's rdfs:label, falling back to the IRI short form (ModelGenerator labels generated properties and their
 * inverses). Anonymous class expressions are translated down to a fixed depth; deeper ones, and any axiom type not
 * covered here, keep the OWL text ("规则：…") rather than a guessed meaning.
 */
final class AxiomText {
    static final int MAX_DEPTH = 4;
    private AxiomText() {}

    static String name(OWLEntity entity, OWLOntology ontology) {
        if (entity.isTopEntity() && entity.isOWLClass()) return "任何对象";
        if (entity.isBottomEntity() && entity.isOWLClass()) return "不存在的对象";
        return ReasoningEngine.name(entity, ontology);
    }

    static String q(String text) { return "“" + text + "”"; }

    static String property(OWLPropertyExpression expression, OWLOntology ontology) {
        if (expression instanceof OWLObjectInverseOf inverse) return property(inverse.getInverse(), ontology) + "的反向";
        if (expression.isNamed() && expression instanceof OWLEntity entity) return q(name(entity, ontology));
        return q(expression.toString());
    }

    static String individual(OWLIndividual individual, OWLOntology ontology) {
        return individual.isNamed() ? name(individual.asOWLNamedIndividual(), ontology) : individual.toString();
    }

    static String literal(OWLLiteral literal) { return q(literal.getLiteral()); }

    static String range(OWLDataRange range) { return range.isOWLDatatype() ? range.asOWLDatatype().getIRI().getShortForm() : range.toString(); }

    static String join(Stream<String> parts, String separator) { return parts.sorted().collect(Collectors.joining(separator)); }

    static String concept(OWLClassExpression expression, OWLOntology ontology) { return concept(expression, ontology, 0); }

    static String concept(OWLClassExpression e, OWLOntology o, int depth) {
        if (!e.isAnonymous()) return name(e.asOWLClass(), o);
        if (depth >= MAX_DEPTH) return e.toString();
        int d = depth + 1;
        if (e instanceof OWLObjectIntersectionOf x) return "（" + join(x.operands().map(c -> concept(c, o, d)), "且") + "）";
        if (e instanceof OWLObjectUnionOf x) return "（" + join(x.operands().map(c -> concept(c, o, d)), "或") + "）";
        if (e instanceof OWLObjectComplementOf x) return "不属于" + concept(x.getOperand(), o, d) + "的对象";
        if (e instanceof OWLObjectOneOf x) return "{" + join(x.individuals().map(i -> individual(i, o)), "、") + "}";
        if (e instanceof OWLObjectSomeValuesFrom x) return "至少有一个" + property(x.getProperty(), o) + "指向" + concept(x.getFiller(), o, d) + "的对象";
        if (e instanceof OWLObjectAllValuesFrom x) return property(x.getProperty(), o) + "只指向" + concept(x.getFiller(), o, d) + "的对象";
        if (e instanceof OWLObjectHasValue x) return property(x.getProperty(), o) + "为" + individual(x.getFiller(), o) + "的对象";
        if (e instanceof OWLObjectHasSelf x) return property(x.getProperty(), o) + "指向自身的对象";
        if (e instanceof OWLObjectCardinalityRestriction x) {
            String which = e instanceof OWLObjectMinCardinality ? "至少" : e instanceof OWLObjectMaxCardinality ? "至多" : "恰好";
            String filler = x.getFiller().isOWLThing() ? "" : "指向" + concept(x.getFiller(), o, d);
            return which + " " + x.getCardinality() + " 个" + property(x.getProperty(), o) + filler + "的对象";
        }
        if (e instanceof OWLDataSomeValuesFrom x) return "至少有一个" + property(x.getProperty(), o) + "取值属于 " + range(x.getFiller()) + " 的对象";
        if (e instanceof OWLDataAllValuesFrom x) return property(x.getProperty(), o) + "取值都属于 " + range(x.getFiller()) + " 的对象";
        if (e instanceof OWLDataHasValue x) return property(x.getProperty(), o) + "为" + literal(x.getFiller()) + "的对象";
        if (e instanceof OWLDataCardinalityRestriction x) {
            String which = e instanceof OWLDataMinCardinality ? "至少" : e instanceof OWLDataMaxCardinality ? "至多" : "恰好";
            return which + " " + x.getCardinality() + " 个" + property(x.getProperty(), o) + "取值的对象";
        }
        return e.toString();
    }

    static String describe(OWLAxiom axiom, OWLOntology o) {
        // Class and instance axioms (the first three phrasings are unchanged from before item 3).
        if (axiom instanceof OWLSubClassOfAxiom a) return concept(a.getSubClass(), o) + "属于" + concept(a.getSuperClass(), o);
        if (axiom instanceof OWLClassAssertionAxiom a && a.getIndividual().isNamed()) return name(a.getIndividual().asOWLNamedIndividual(), o) + "属于" + concept(a.getClassExpression(), o);
        if (axiom instanceof OWLObjectPropertyAssertionAxiom a && a.getSubject().isNamed() && a.getObject().isNamed() && !a.getProperty().isAnonymous())
            return name(a.getSubject().asOWLNamedIndividual(), o) + "与" + name(a.getObject().asOWLNamedIndividual(), o) + "存在“" + name(a.getProperty().asOWLObjectProperty(), o) + "”关系";
        if (axiom instanceof OWLEquivalentClassesAxiom a) return join(a.classExpressions().map(c -> concept(c, o)), "与") + "等价";
        if (axiom instanceof OWLDisjointClassesAxiom a) return join(a.classExpressions().map(c -> concept(c, o)), "、") + "互不相交，没有对象同时属于其中两个";
        if (axiom instanceof OWLDisjointUnionAxiom a) return name(a.getOWLClass(), o) + "恰好由互不相交的" + join(a.classExpressions().map(c -> concept(c, o)), "、") + "组成";
        if (axiom instanceof OWLDataPropertyAssertionAxiom a) return individual(a.getSubject(), o) + "的" + property(a.getProperty(), o) + "为" + literal(a.getObject());
        if (axiom instanceof OWLNegativeObjectPropertyAssertionAxiom a) return individual(a.getSubject(), o) + "与" + individual(a.getObject(), o) + "不存在" + property(a.getProperty(), o) + "关系";
        if (axiom instanceof OWLNegativeDataPropertyAssertionAxiom a) return individual(a.getSubject(), o) + "的" + property(a.getProperty(), o) + "不是" + literal(a.getObject());
        if (axiom instanceof OWLSameIndividualAxiom a) return join(a.individuals().map(i -> individual(i, o)), "、") + "是同一个对象";
        if (axiom instanceof OWLDifferentIndividualsAxiom a) return join(a.individuals().map(i -> individual(i, o)), "、") + "是不同的对象";
        // Relationship (object property) axioms.
        if (axiom instanceof OWLInverseObjectPropertiesAxiom a) return join(Stream.of(property(a.getFirstProperty(), o), property(a.getSecondProperty(), o)), "与") + "互为反向关系";
        if (axiom instanceof OWLFunctionalObjectPropertyAxiom a) return "每个对象最多有一个" + property(a.getProperty(), o);
        if (axiom instanceof OWLInverseFunctionalObjectPropertyAxiom a) return "每个对象最多被一个对象以" + property(a.getProperty(), o) + "关联";
        if (axiom instanceof OWLSymmetricObjectPropertyAxiom a) return "关系" + property(a.getProperty(), o) + "是对称的：甲与乙有此关系，乙与甲也有";
        if (axiom instanceof OWLAsymmetricObjectPropertyAxiom a) return "关系" + property(a.getProperty(), o) + "是非对称的：甲与乙有此关系时，乙与甲一定没有";
        if (axiom instanceof OWLReflexiveObjectPropertyAxiom a) return "每个对象都与自身有" + property(a.getProperty(), o) + "关系";
        if (axiom instanceof OWLIrreflexiveObjectPropertyAxiom a) return "任何对象都不与自身有" + property(a.getProperty(), o) + "关系";
        if (axiom instanceof OWLTransitiveObjectPropertyAxiom a) return "关系" + property(a.getProperty(), o) + "具有传递性";
        if (axiom instanceof OWLSubObjectPropertyOfAxiom a) return property(a.getSubProperty(), o) + "是" + property(a.getSuperProperty(), o) + "的一种";
        if (axiom instanceof OWLSubPropertyChainOfAxiom a)
            return "沿" + a.getPropertyChain().stream().map(p -> property(p, o)).collect(Collectors.joining("再经")) + "可推出" + property(a.getSuperProperty(), o);
        if (axiom instanceof OWLObjectPropertyDomainAxiom a) return "具有" + property(a.getProperty(), o) + "关系的对象属于" + concept(a.getDomain(), o);
        if (axiom instanceof OWLObjectPropertyRangeAxiom a) return property(a.getProperty(), o) + "关系指向的对象属于" + concept(a.getRange(), o);
        if (axiom instanceof OWLEquivalentObjectPropertiesAxiom a) return join(a.properties().map(p -> property(p, o)), "与") + "是等价的关系";
        if (axiom instanceof OWLDisjointObjectPropertiesAxiom a) return join(a.properties().map(p -> property(p, o)), "、") + "不会同时连接同一对对象";
        // Data property axioms.
        if (axiom instanceof OWLDataPropertyDomainAxiom a) return "具有" + property(a.getProperty(), o) + "的对象属于" + concept(a.getDomain(), o);
        if (axiom instanceof OWLDataPropertyRangeAxiom a) return property(a.getProperty(), o) + "的取值属于 " + range(a.getRange());
        if (axiom instanceof OWLFunctionalDataPropertyAxiom a) return "每个对象最多有一个" + property(a.getProperty(), o) + "取值";
        if (axiom instanceof OWLSubDataPropertyOfAxiom a) return property(a.getSubProperty(), o) + "是" + property(a.getSuperProperty(), o) + "的一种";
        return "规则：" + axiom;
    }
}
