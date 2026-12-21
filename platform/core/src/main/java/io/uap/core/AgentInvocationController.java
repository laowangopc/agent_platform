package io.uap.core;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.tags.Tag;
import java.util.List;
import java.util.Map;
import org.springframework.security.core.annotation.AuthenticationPrincipal;
import org.springframework.web.bind.annotation.*;

/**
 * Public, channel-neutral agent API (ADR 0003). Every channel — the platform workbench, a mobile-bank BFF, a product
 * studio, any customer application — uses the same calls. {@code X-UAP-Channel} names a registered application
 * channel (omit it for the workbench); {@code X-UAP-End-User} carries the channel's current end user when that channel
 * binds end users. Business identity is always resolved on the server.
 */
@RestController
@RequestMapping("/api/v1")
@Tag(name = "Agents", description = "与渠道无关的智能体调用接口")
public class AgentInvocationController {

    static final String CHANNEL = "X-UAP-Channel", END_USER = "X-UAP-End-User";

    final AgentInvocationService service;
    final AgentChannelService channels;

    public AgentInvocationController(AgentInvocationService service, AgentChannelService channels) {
        this.service = service;
        this.channels = channels;
    }

    AgentCaller caller(Identity who, String channel, String endUser) {
        return service.caller(who, channel, endUser);
    }

    @Operation(summary = "当前渠道和调用方可用的智能体")
    @GetMapping("/agents")
    public Map<String, Object> agents(@AuthenticationPrincipal Identity who,
                                      @Parameter(description = "已登记的渠道编号；工作台不传") @RequestHeader(value = CHANNEL, required = false) String channel,
                                      @Parameter(description = "渠道当前终端用户；仅绑定终端用户的渠道传") @RequestHeader(value = END_USER, required = false) String endUser,
                                      @RequestParam(defaultValue = "") String q, @RequestParam(defaultValue = "0") int offset) {
        return service.agents(caller(who, channel, endUser), q, offset);
    }

    @Operation(summary = "新建或按 clientSessionId 幂等取回会话", description = "body: {agentKey, clientSessionId}")
    @PostMapping("/sessions")
    public Map<String, Object> create(@AuthenticationPrincipal Identity who, @RequestHeader(value = CHANNEL, required = false) String channel,
                                      @RequestHeader(value = END_USER, required = false) String endUser, @RequestBody Map<String, Object> body) {
        return service.create(caller(who, channel, endUser), body);
    }

    @Operation(summary = "当前调用方在此渠道下的会话")
    @GetMapping("/sessions")
    public Map<String, Object> sessions(@AuthenticationPrincipal Identity who, @RequestHeader(value = CHANNEL, required = false) String channel,
                                        @RequestHeader(value = END_USER, required = false) String endUser,
                                        @RequestParam(defaultValue = "") String agentKey, @RequestParam(defaultValue = "0") int offset) {
        return service.sessions(caller(who, channel, endUser), agentKey, offset);
    }

    @Operation(summary = "会话与消息")
    @GetMapping("/sessions/{id}")
    public Map<String, Object> get(@AuthenticationPrincipal Identity who, @RequestHeader(value = CHANNEL, required = false) String channel,
                                   @RequestHeader(value = END_USER, required = false) String endUser, @PathVariable String id) {
        return service.get(caller(who, channel, endUser), id);
    }

    @Operation(summary = "提交一轮对话", description = "body: {clientTurnId, expectedRevision, prompt, inputs?}。同一 clientTurnId 重放不会再次执行；结果未知时只续查原会话")
    @PostMapping("/sessions/{id}/turns")
    public Map<String, Object> turn(@AuthenticationPrincipal Identity who, @RequestHeader(value = CHANNEL, required = false) String channel,
                                    @RequestHeader(value = END_USER, required = false) String endUser, @PathVariable String id,
                                    @RequestBody Map<String, Object> body) {
        return service.turn(caller(who, channel, endUser), id, body);
    }

    @Operation(summary = "一次运行的可审计执行过程（事件元数据、工具步骤、Skill、模型路由）")
    @GetMapping("/sessions/{id}/process")
    public Map<String, Object> process(@AuthenticationPrincipal Identity who, @RequestHeader(value = CHANNEL, required = false) String channel,
                                       @RequestHeader(value = END_USER, required = false) String endUser, @PathVariable String id,
                                       @RequestParam(defaultValue = "") String runId, @RequestParam(defaultValue = "0") long after) {
        return service.process(caller(who, channel, endUser), id, runId, after);
    }

    @Operation(summary = "通过本渠道会话产生的运行")
    @GetMapping("/runs/{id}")
    public Map<String, Object> run(@AuthenticationPrincipal Identity who, @RequestHeader(value = CHANNEL, required = false) String channel,
                                   @RequestHeader(value = END_USER, required = false) String endUser, @PathVariable String id) {
        return service.run(caller(who, channel, endUser), id);
    }

    @Operation(summary = "下载一次运行的工件", description = "只有自带运行记录的执行方式（产研智能体）提供文件；路径来自运行结果 decision.reportFiles[].downloadPath")
    @GetMapping("/runs/{id}/files/{file}")
    public org.springframework.http.ResponseEntity<org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody> file(
            @AuthenticationPrincipal Identity who, @RequestHeader(value = CHANNEL, required = false) String channel,
            @RequestHeader(value = END_USER, required = false) String endUser, @PathVariable String id, @PathVariable String file) {
        return service.download(caller(who, channel, endUser), id, file);
    }

    @Operation(summary = "渠道列表（管理员）")
    @GetMapping("/channels")
    public List<Map<String, Object>> channels(@AuthenticationPrincipal Identity who) {
        return channels.list(who);
    }

    @Operation(summary = "登记或修改应用渠道（管理员）", description = "body: {name, principal, agents, endUserBinding, status, expectedRevision?}")
    @PutMapping("/channels/{id}")
    public Map<String, Object> putChannel(@AuthenticationPrincipal Identity who, @PathVariable String id, @RequestBody Map<String, Object> body) {
        return channels.put(who, id, body);
    }
}
