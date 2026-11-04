# 可选制造写动作集成

默认制造包只读取合成对象、计算库存缺口并输出调整建议。此补丁没有执行过外部写入，也不是完整领域包。

1. 管理员先配置实际 HTTP 或 SQLite 写连接，连接 id 为 manufacturing-write。当前 MCP、CSV、PostgreSQL、MySQL 适配器只读，不能用于此补丁的写动作。
2. HTTP 连接须使用真实业务地址、平台 allowedHosts 与服务端连接 allowlist，effect=write，approvalPolicy=human；凭据放 secrets.headers。输入/输出 JSON Schema、外部幂等协议及 expectedRevision CAS 必须匹配真实系统。不要把示例值当作成功凭据。
3. 克隆默认 manufacturing 领域包为新版本，例如 1.1.0，将本目录补丁的 capabilityBindings 与 actions 合入完整包。connectionRevision 必须使用实际连接当前 revision。
4. 调用 validate/publish；缺少连接、effect 不符、revision 变化或能力未授权必须失败。建立该版本对象和 READY 快照后，才能执行 action。
5. 调用 /api/actions/execute，提供 packageId、version、snapshotId、actionId、inputs、至少16字符的 idempotencyKey；需要对象并发控制时传 target:{type,id,expectedRevision} 与 expectedPackageVersion。
6. 人审请求保存为 WAITING_APPROVAL，REVIEWER 批准当前 revision 后由操作者 resume。外部超时或不确定效果进入 UNKNOWN_EFFECT，先核对源系统，禁止自动重试。

生产地址、凭据、外部对象ID及适配器契约由部署方填写；当前代码不模拟外部工单成功。
