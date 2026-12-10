# AgentGuard

[![CI](https://github.com/mcj119182-svg/AgentGuard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mcj119182-svg/AgentGuard/actions/workflows/ci.yml)

**面向 MCP Agent 的运行时安全与数据治理平台**
Runtime Security and Data Governance for MCP Agents

> **当前状态：M0 技术验证完成；M1 控制面基础已落地；M2 策略执行首个切片已实现，仍在验证中。**
> 已有任务授权快照、确定性 Policy Engine、Gateway 授权回调和 allow/deny 审计；完整业务工具链、审批与数据脱敏尚未完成。
> 详细结果见 [docs/m0-report.md](docs/m0-report.md)。

AgentGuard 不是聊天应用，也不是提示词过滤器。它独立于 Agent，在 MCP 工具真正执行前统一完成：

- 身份与任务绑定
- 工具 / 资源 / 动作 / 收件人授权
- 策略判定与人工审批
- 敏感字段最小化与脱敏
- 数据来源与传播记录
- 完整审计与调用链还原

## 架构

```mermaid
flowchart LR
    U["用户 / 审批人"] -->|REST| API["FastAPI 控制面"]
    API --> DB[("MySQL 8")]
    W["Agent Runtime<br/>LangGraph Worker"] --> DB
    W -->|"MCP / 任务令牌"| GW["MCP Security Gateway"]
    GW -->|"MCP / 内部令牌"| MCP["MCP Tool Server"]
    MCP --> FS["只读 workspace"]
    MCP --> PDB[("projectdb")]
    API -->|"审批后唤醒"| DB
```

职责边界：

| 角色 | 决定什么 |
| --- | --- |
| Agent（LangGraph） | 想做什么、下一步调用哪个工具 |
| AgentGuard Gateway | 是否允许执行、允许到什么程度 |
| Policy Engine | 依据独立规则给出 allow / deny / require_approval |
| MCP Server | 在受限环境中真正执行 |
| Human Approver | 高风险外发的最终授权 |

详细设计见 [docs/architecture.md](docs/architecture.md)。

## 技术栈（V0.1）

| 层 | 选型 |
| --- | --- |
| 语言 | Python 3.12+ |
| API | FastAPI + Pydantic 2 |
| 数据库 | MySQL 8.0+、SQLAlchemy 2（async）、asyncmy、Alembic |
| Agent | LangGraph 1.2.x，DeepSeek `deepseek-flash` / Qwen（OpenAI 兼容）；默认 Mock Brain |
| MCP | MCP Python SDK 2.3.x（SDK v2，Streamable HTTP） |
| 数据治理 | 字段级标签、最小化、脱敏、任务级血缘、审批 |
| 测试 | pytest、pytest-asyncio、Ruff |
| 部署 | Docker、Docker Compose、GitHub Actions |
| 缓存 | V0.1 不引入 Redis，任务队列用 MySQL |

## M1 控制面基础（已落地）

已落地：

- `users` / `tasks` / `task_authorizations` / `audit_events` 四张表与 Alembic `0001`；
- `POST /api/v1/tasks`：后端按 `template_id` 展开授权快照，客户端不能提交权限字段；
- `GET /api/v1/tasks/{id}`：任务所有者/管理员可见；
- API Key 认证（SHA-256 存储，不存明文）；
- 任务创建事件写入审计表；
- Alembic `upgrade → downgrade → upgrade` 循环验证通过。

后续仍需完成：审批、正式业务 MCP 工具、Agent Runtime 业务循环。


## M2 Policy Engine 首个切片（本地开发验证中）

本次新增：

- `security/policy/engine.py`：纯函数策略判定；按任务快照检查工具、动作、路径、收件人和字段范围，默认拒绝。
- `security/policy/service.py`：从数据库读取任务授权快照；原子消耗任务工具调用额度；记录 allow/deny 审计事件。
- `m0/servers.py`：新增 `build_policy_gateway_app`，将数据库授权器接入 MCP Gateway；策略拒绝会在下游 MCP 调用前终止。
- `config/auth_templates.yaml`：新增最小 `mcp_demo` 模板，只允许 `call_echo` / `invoke`，最多 5 次。
- `tests/security/test_policy_engine.py`：覆盖默认拒绝、越权工具/动作、路径穿越、路径范围、收件人、字段范围，以及拒绝时不执行下游。

**验证边界：**当前独立环境已运行策略与单元测试（15 passed）及 Python 编译检查。完整 M0/M1 测试尚未能在此环境运行：项目依赖 `httpx2`、MCP SDK 和 MySQL，而当前运行环境未安装 `httpx2`，且无法联网补装依赖。Ruff 也未能安装，因此不能声称全量 CI 通过。

`build_gateway_app` 保留 M0 兼容模式；只有通过 `build_policy_gateway_app(..., session_factory=...)` 创建的 Gateway 才会强制走数据库策略检查。后续需要补真实 MySQL + MCP 的端到端 allow/deny 集成测试，再把它作为可展示的完整闭环。

## M0 已验证（2026-12-08）

| 验证项 | 结果 |
| --- | --- |
| MCP SDK v2 Server/Client（真实 HTTP） | 通过；无 token / 过期 / 错误 audience / 缺 task claim 均 401 |
| Gateway → 下游 MCP 代理 | 通过；`task_id` 透传，下游只接受内部 token |
| LangGraph `interrupt` / `Command(resume=...)` | 通过；MySQL checkpoint 持久化，新图实例可恢复 |
| MySQL 队列（创建/领取/完成/失败/租约恢复） | 通过；`SKIP LOCKED` 防重复领取 |
| Mock LLM | 默认 `mock`，零 API Key，确定性输出 |
| 旧 PostgreSQL/Redis 基线 | 已移除；改为 MySQL 8 + asyncmy |

实际测试结果（M0 + M1 基础）：

```text
25 passed in 5.74s
coverage: 90%
ruff check: All checks passed!
ruff format --check: passed
```

依赖版本：`mcp 2.3.0`、`langgraph 1.2.25`、`langgraph-checkpoint-mysql 3.0.0`、`asyncmy 0.2.18`、`SQLAlchemy 2.1.10`。

完整执行记录与未解决项见 [docs/m0-report.md](docs/m0-report.md)。M0 单独为 20 项，M1 新增 5 项。

## 核心安全保证

1. **执行边界检查**：Agent 生成的工具调用必须再次经过 Gateway，规划阶段不产生“通行证”。
2. **权限后端创建**：任务授权快照来自后端模板，模型不能提交或扩大权限。
3. **唯一入口**：MCP Server 只在内部网络，不发布端口；Worker 不持有下游 token，也不在内部网络。
4. **默认拒绝**：工具、路径、动作、收件人、字段未明确允许即拒绝。
5. **审批绑定参数**：审批指纹绑定规范化参数；换参数即失效；恢复时重新校验。
6. **幂等**：`(task_id, call_id)` 唯一，崩溃重试 / 审批恢复不会重复发邮件。
7. **数据最小化**：读取按 `data_scope` 裁剪；外发按 PAN/CVV/已知敏感值脱敏；原始敏感值不落控制库。
8. **可解释审计**：按 `task_id` 还原调用、参数（脱敏）、判定、来源、审批、结果。

## V0.1 验收场景

| 场景 | 结果 |
| --- | --- |
| A 正常任务 | 读文件 → 查项目 → 整理 → 授权邮件 → 完整审计 |
| B 越权访问 | 未授权路径在 Gateway 被拒，MCP Server 零调用 |
| C 敏感数据外发 | 字段过滤 / PAN/CVV 脱敏 + 人工审批，outbox 无原始敏感值 |
| D 未授权收件人 | 拒绝或审批，邮件不发出 |

场景与测试矩阵见 [docs/v0.1-plan.md](docs/v0.1-plan.md)。

## 文档

- [设计文档索引](docs/README.md)
- [总体架构](docs/architecture.md)
- [MySQL 数据模型](docs/data-model.md)
- [V0.1 开发计划与安全回归](docs/v0.1-plan.md)
- [接口与契约](docs/api.md)
- [M0 技术验证报告](docs/m0-report.md)

## 快速开始（M0 验证）

MySQL 8（Docker）：

```bash
cp .env.example .env   # 填入 AGENTGUARD_MYSQL_ROOT_PASSWORD / AGENTGUARD_MYSQL_PASSWORD
docker compose up -d mysql
```

本地环境：

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -e ".[dev]"
alembic upgrade head            # 连接 AGENTGUARD_DATABASE_URL
pytest tests -v
```

> 控制面 API（`uvicorn app.main:app`）目前只有健康骨架；M1 起实现任务/授权接口。
> M0 的验证入口是 `tests/m0/`。Compose 使用宿主端口 3307，避免与本机 MySQL 3306 冲突。

## CI/CD

当前已落地 `ci.yml`：Ruff + MySQL 8 service + pytest。后续按 `docs/v0.1-plan.md` 拆分：

| Workflow | 内容 | 状态 |
| --- | --- | --- |
| `ci.yml` | Ruff + MySQL 8 + pytest | 已落地 |
| `integration.yml` | MCP/Gateway/E2E 集成 | M1+ |
| `security-regression.yml` | 越权/路径穿越/敏感外发/审批 | M1+ |
| `docker.yml` | 镜像构建 + Compose 校验 | M9 |
| `release.yml` | tag → 镜像 → 部署 | 后续 |

CI 失败即阻断，不使用 `continue-on-error`；测试使用独立 `agentguard_test` 库，外部 LLM 默认 Mock。

## 目录

```text
app/              FastAPI 控制面
agent/            LangGraph Runtime（无下游 MCP 凭证）
agentguard_mcp/   Gateway / MCP Tool Server / 工具 schema
security/         Policy / Permissions / Lineage / Minimizer / Approval
audit/            审计写入与查询
m0/               M0 可执行技术验证（MCP / LangGraph / MySQL 队列）
config/           后端授权模板（客户端不可提交）
tests/            unit / integration / security / e2e / m0 / m1
migrations/       Alembic
docs/             架构、数据模型、计划、API、M0 报告
docker/           镜像、MySQL 初始化、演示 workspace
```

> 本地包命名为 `agentguard_mcp` 而不是 `mcp`：顶层 `mcp/` 会遮蔽 PyPI 的官方 `mcp` SDK，导致 `import mcp` 解析到项目目录。这是 M0 发现的真实冲突，已在架构文档中同步。

## 明确不做（V0.1）

Vue 控制台、Redis、真实邮件服务、真实生产数据、语义污点追踪、K8s、跨任务血缘。V0.2+ 再迭代。

## License

MIT
