package ai.uap.semantic;

import java.util.*;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.*;

class DecisionCompilationTest {
    @Test void acceptsDeclaredInputsWithoutExecutingMissingFacts() {
        var result = DecisionEngine.validateRules(Map.of("rules", List.of(Map.of("id", "allow", "expression", "amount > 100 and input.active = true")), "inputNames", List.of("amount", "input")));
        assertEquals(true, result.get("valid"));
        assertEquals(List.of(), result.get("issues"));
    }
    @Test void rejectsInvalidSyntaxAndHostFunctions() {
        for (String expression : List.of("if true then", "external java(\"java.lang.System\", \"exit\")"))
            assertEquals(false, DecisionEngine.validateRules(Map.of("rules", List.of(Map.of("id", "bad", "expression", expression)))).get("valid"));
    }
}
