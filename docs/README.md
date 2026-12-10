# AgentGuard 设计文档

> **当前状态：M0/M1 基础与 M2 策略网关原型已落地。** 当前有任务创建/查询、后端授权快照、MCP Gateway、`call_echo` 与沙箱 `read_file`、默认拒绝策略、调用额度和 allow/deny 审计。
> 本目录包含目标架构与后续设计；审批、数据库/邮件工具、字段脱敏、数据血缘和完整 Agent Worker 尚未实现。当前可运行范围以根目录 README 为准。

## 阅读顺序

1. [总体架构](architecture.md) —— 组件职责、调用关系、核心流程、不可绕过性、目录结构、技术基线。
2. [数据模型](data-model.md) —— MySQL 表、状态机、血缘/审计、迁移与保留策略。
3. [V0.1 开发计划](v0.1-plan.md) —— 里程碑、验收场景 A–D、安全回归矩阵、CI/CD。
4. [接口与契约](api.md) —— 控制面 API、MCP 工具 schema、授权模板、策略输入输出、错误码。
5. [M0 技术验证报告](m0-report.md) —— 实际执行命令、测试结果、未解决问题。

## 一页结论

```text
用户 → FastAPI 控制面 → MySQL(tasks/授权快照/审批/审计)
                         ↓ 队列
                 LangGraph Worker → MCP Gateway → MCP Tool Server
                                        ↓
                              Policy / Minimize / Lineage / Approval
```

- **LangGraph 只编排**，不是安全边界。
- **Gateway 是唯一工具执行入口**，每次调用重新鉴权。
- **Policy Engine 纯函数**，根据任务快照默认拒绝；当前已接入工具/动作/文件路径检查。
- **MCP 使用真实协议**：Agent → Gateway → MCP Server 全链路 Streamable HTTP；Gateway 同时是 MCP Server 与 MCP Client。
- **权限由后端模板生成并快照**，模型不能声明权限。
- 审批参数指纹、恢复幂等和完整数据血缘是目标设计，尚未实现。

## 技术基线

Python 3.12+、FastAPI、Pydantic 2、SQLAlchemy 2 + asyncmy、Alembic、MySQL 8、LangGraph 1.2.x、MCP Python SDK 2.3.x（SDK v2）、OpenAI 兼容 LLM、pytest、Ruff、Docker Compose、GitHub Actions。

## 当前仓库状态说明

当前代码以 MySQL 8（`mysql+asyncmy` + Alembic）为数据库基线；MCP 包因与官方 `mcp` SDK 重名，已改名为 `agentguard_mcp`。`m0/` 同时承载已验证的 MCP Gateway 原型和早期 LangGraph/队列技术验证；它还不是完整生产级 Agent Runtime。
