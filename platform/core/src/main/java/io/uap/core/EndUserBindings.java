package io.uap.core;

import static io.uap.core.Json.str;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.springframework.stereotype.Service;

/** Registry of {@link EndUserBinding} implementations. The kernel depends on this, never on a concrete binding. */
@Service
public class EndUserBindings {

    private final Map<String, EndUserBinding> byType = new LinkedHashMap<>();
    private final Map<String, EndUserBinding> byProtocol = new LinkedHashMap<>();

    public EndUserBindings(List<EndUserBinding> bindings) {
        for (EndUserBinding binding : bindings) {
            if (byType.put(binding.type(), binding) != null || byProtocol.put(binding.protocol(), binding) != null) {
                throw new IllegalStateException("Duplicate end-user binding " + binding.type());
            }
        }
    }

    public EndUserBinding byType(String type) {
        EndUserBinding binding = byType.get(type);
        if (binding == null) {
            throw new ApiException(503, "END_USER_BINDING_UNAVAILABLE", "渠道配置的终端用户绑定方式不可用：" + type);
        }
        return binding;
    }

    /** Binding that produced a saved subject, chosen by its protocolVersion. */
    public EndUserBinding forSaved(Map<String, Object> saved) {
        EndUserBinding binding = byProtocol.get(str(saved, "protocolVersion"));
        if (binding == null) {
            throw new ApiException(403, "END_USER_BINDING_UNKNOWN", "原运行的终端用户绑定方式已不可用");
        }
        return binding;
    }

    public boolean has(String type) {
        return byType.containsKey(type);
    }
}
