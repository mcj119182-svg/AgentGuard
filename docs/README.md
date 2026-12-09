# AgentGuard 设计文档

> 架构已确认；**M0 技术验证完成**（MySQL 8 基线、MCP v2 认证/代理、LangGraph 中断恢复、MySQL 队列、Mock LLM）。
> **M1 控制面基础进行中**：任务创建/查询、后端授权快照、审计事件、Alembic 0001 已落地；策略/审批/工具执行尚未开始。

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
- **Policy Engine 纯函数**，规则在 YAML，默认拒绝。
- **MCP 使用真实协议**：Agent → Gateway → MCP Server 全链路 Streamable HTTP；Gateway 同时是 MCP Server 与 MCP Client。
- **权限由后端模板生成并快照**，模型不能声明权限。
- **审批绑定参数指纹**，恢复时再次校验；`(task_id, call_id)` 保证幂等。

## 技术基线

Python 3.12+、FastAPI、Pydantic 2、SQLAlchemy 2 + asyncmy、Alembic、MySQL 8、LangGraph 1.2.x、MCP Python SDK 2.3.x（SDK v2）、OpenAI 兼容 LLM、pytest、Ruff、Docker Compose、GitHub Actions。

## 当前仓库状态说明

M0 已把数据库基线替换为 MySQL 8（`mysql+asyncmy` + asyncmy + Alembic），移除 PostgreSQL/Redis 依赖；MCP 包因与官方 `mcp` SDK 重名，已改名为 `agentguard_mcp`。`m0/` 是技术验证代码，M1 起替换为正式业务模块。
