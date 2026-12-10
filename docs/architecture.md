# AgentGuard V0.1 总体架构

> 状态：**目标架构设计文档，非当前完整实现说明**。当前可运行范围以仓库根目录 README 的“当前功能清单”为准。
> 当前 Gateway 接入 `call_echo` 与带目录沙箱的 `read_file`；审批、数据库/邮件工具、数据最小化、血缘和完整 Agent Worker 均属于后续计划。
> 范围：AgentGuard V0.1 —— 面向 MCP Agent 的运行时安全控制与数据治理平台
> 本文回答：整体架构、LangGraph / MCP Gateway / Policy Engine / MCP Server 的关系、核心流程、不可绕过性、目录结构、技术基线。

---

## 1. 项目定位与威胁模型

AgentGuard 不是“更聪明的 Agent”，也不是“提示词安全层”。它是**独立于 Agent 进程之外的工具执行控制面**：

- Agent 决定“想做什么”；
- AgentGuard 在**工具真正执行前**决定“是否允许、允许到什么程度”；
- MCP Server 只负责在受限环境中真正执行。

### 1.1 要防的六类问题

| 编号 | 威胁 | V0.1 对应控制 |
| --- | --- | --- |
| T1 | Agent 越权调用工具 | 任务授权上下文 + Gateway 工具白名单 |
| T2 | 访问未授权文件/数据库资源 | 路径规范化校验 + 表/字段白名单 + 只读 DB 账号 |
| T3 | 读取敏感数据 | 字段级 data_scope、敏感分级、读取审计 |
| T4 | 敏感数据经模型总结/改写后外发 | 出口最小化 + PAN/CVV 正则 + 已知值哈希比对 + 审批 |
| T5 | 间接 Prompt Injection 诱导操作 | 工具结果视为不可信数据；不依赖 Prompt 自律；执行边界复核 |
| T6 | 多步任务中未授权外发 | 每次调用重新鉴权 + 收件人白名单 + 任务级数据传播图 |

### 1.2 信任边界

**不信任**：LLM 输出、Agent 规划、工具参数、工具返回内容、模型对任务的“理解”。
**信任**：后端写入的授权上下文、Gateway 的策略判定、人工审批结果、MCP Server 的本地强制约束。
**部分信任**：Agent Runtime 的循环控制（只作为第一道限额，Gateway 仍会独立计数与限流）。

---

## 2. 核心设计原则

1. **执行边界原则**：安全检查必须发生在 MCP Server 收到请求之前，而不是 Agent 生成请求之前。
2. **最小权限原则**：任务创建时由后端固化授权快照；模型不能声明或扩大权限。
3. **默认拒绝原则**：工具、资源、动作、收件人、数据字段未明确允许即拒绝。
4. **关注点分离原则**：LangGraph 只做编排；Policy Engine 只做判定；Gateway 只做控制与代理；MCP Server 只做执行。
5. **可解释原则**：每次放行、拒绝、待审批都必须能回答“谁、在哪个任务、用什么参数、依据哪条规则、访问了什么数据、结果如何”。
6. **可重放原则**：工具调用具备稳定 `call_id` 与幂等语义，审批恢复、Worker 崩溃重试不会重复发邮件。
7. **纵深防御原则**：网络隔离、凭证隔离、Gateway 校验、MCP Server 本地校验四层同时存在；任何单层失效不导致完全绕过。

---

## 3. 总体架构

```mermaid
flowchart LR
    U["用户 / 审批人"] -->|"REST + API Key"| API["Control Plane<br/>FastAPI"]
    API -->|"任务、授权快照、审批、审计"| DB[("MySQL 8<br/>agentguard")]
    API -->|"入队 / 唤醒（同一张 tasks 表）"| DB

    W["Agent Runtime<br/>LangGraph Worker"] -->|"领取任务、步骤、检查点"| DB
    W -->|"申请短期任务令牌"| API
    W -->|"MCP Streamable HTTP<br/>Bearer task-token"| GW["MCP Security Gateway"]

    GW -->|"读取授权 / 写判定与血缘"| DB
    GW -->|"MCP Streamable HTTP<br/>Bearer internal-token"| MCP["MCP Tool Server<br/>read_file / query_database / send_email"]
    MCP -->|"只读"| PDB[("MySQL<br/>projectdb")]
    MCP -->|"只读"| FS[("/workspace<br/>只读挂载")]
    MCP -->|"写模拟发件箱"| OUT[("projectdb.email_outbox")]

    API -.->|"审批通过后置为 queued"| DB
    W -.->|"审批中断 / 恢复"| DB
```

### 3.1 信任域与网络域

```mermaid
flowchart TB
    subgraph public["public / 宿主"]
        USER["用户 / Swagger / 审批人"]
    end

    subgraph control["control 网络"]
        API["api"]
        WORKER["worker (Agent Runtime)"]
        GW["gateway"]
        DB[("mysql")]
    end

    subgraph mcpnet["mcp_internal 网络（internal: true）"]
        GW
        MCP["mcp-server"]
        DB
    end

    USER -->|"8000"| API
    API --- DB
    WORKER --- DB
    WORKER -->|"8081"| GW
    GW -->|"8082"| MCP
    MCP --- DB
```

- `mcp-server` **不发布端口**，只加入 `mcp_internal`；`worker` 不在该网络，因此无法直连。
- `gateway` 是唯一同时加入 `control` 与 `mcp_internal` 的服务。
- `worker` 不持有 `AGENTGUARD_MCP_INTERNAL_TOKEN`，也不持有 `projectdb` 的连接串。
- `mysql` 同时承载 `agentguard`（控制面）与 `projectdb`（演示业务库），但使用两个不同账号与授权范围；生产化时可拆为独立实例。

---

## 4. 组件职责与调用关系

| 组件 | 职责 | 明确不做 |
| --- | --- | --- |
| **Control Plane（FastAPI）** | 用户/API Key 认证、任务创建、授权模板展开与快照、任务查询、审批接口、审计查询、内部令牌签发 | 不执行工具、不调用 MCP Server、不运行 Agent 循环 |
| **Task Service** | 任务状态机、授权上下文写入、队列状态迁移、结果汇总 | 不解释自然语言目标 |
| **Agent Runtime（Worker）** | 领取任务、构造 LangGraph、调用 LLM/脚本化 Brain、通过 Gateway 调工具、暂停/恢复、写步骤与结果 | 不直连 MCP Server、不自行判定权限、不直接读写业务文件/库 |
| **MCP Security Gateway** | 认证任务令牌、加载授权、参数规范化、策略判定、数据最小化、血缘登记、审批挂起、代理下游 MCP 调用、审计 | 不实现业务查询/文件读取/邮件发送 |
| **Policy Engine** | 纯函数式策略求值：工具/资源/动作/收件人/数据标签/风险 → 放行/拒绝/待审批 + 义务 | 不访问数据库、不调用工具、不依赖 LLM |
| **Permission / Authorization** | 授权上下文模型、路径/资源/收件人规范化与硬校验 | 不决定业务风险等级 |
| **Data Minimizer** | 读取字段裁剪、结构化脱敏、出口文本脱敏、PAN/CVV/已知敏感值识别 | 不宣称解决语义级污点 |
| **Data Lineage** | 记录数据来源、字段标签、读取/处理/外发关系、任务级传播图 | V0.1 不做跨任务血缘 |
| **Approval Service** | 审批记录、指纹绑定、审批人权限、通过/拒绝、过期、消费 | 不直接执行工具 |
| **Audit** | 追加式事件、按 task_id 还原完整执行链、敏感字段落库前脱敏 | 不提供修改/删除接口 |
| **MCP Tool Server** | 真实 MCP 协议暴露三个工具，本地路径 jail、只读 SQL、模拟发件箱 | 不承担任务级授权判断（只做本地兜底） |

### 4.1 为什么这样分工（重点）

**LangGraph 不是安全边界。**
它负责“下一步做什么”的控制流：调用模型、解析工具意图、维护步数、在审批点暂停/恢复。它无法保证模型不生成越权参数，也无法保证工具真的被执行前再次检查。因此 LangGraph 产出的只是**调用意图**。

**Gateway 是唯一执行入口。**
Agent 进程里没有下游 MCP Server 的地址与凭证，只有 Gateway 地址和任务级短期令牌。所有工具调用必须经过 MCP 协议到 Gateway；Gateway 在转发给下游之前完成鉴权、策略、最小化、审批、审计。

**Policy Engine 是可独立测试的判定器。**
输入是结构化 `SecurityContext`，输出是结构化 `PolicyDecision`。它不读数据库、不调用 MCP、不调用 LLM；规则放在 YAML 中，由 Gateway 加载。这样安全规则可以单元测试、版本化、回归测试，不会散落在 LangGraph 节点里。

**MCP Server 是执行器，不是策略器。**
它仍做本地兜底（路径 jail、只读账号、表白名单），但任务级授权（这个任务是否允许读这个目录、是否允许发给这个收件人）只有 Gateway 知道，因此不能把安全责任下放给 MCP Server。

**权限上下文由后端创建。**
`POST /tasks` 只接受 `template_id` 与自然语言目标；后端根据模板生成 `allowed_tools / allowed_paths / allowed_actions / allowed_recipients / data_scope / max_tool_calls`，写入 `task_authorizations` 快照。模型无法提交或修改这些字段。

---

## 5. 关键业务流程

### 5.1 任务创建与授权快照

```mermaid
sequenceDiagram
    participant U as 用户
    participant API as Control Plane
    participant DB as MySQL
    participant W as Worker

    U->>API: POST /api/v1/tasks {goal, template_id}
    API->>API: 校验 API Key / 角色
    API->>API: 加载并校验授权模板
    API->>DB: INSERT tasks(status=queued)
    API->>DB: INSERT task_authorizations(快照, template_version)
    API->>DB: INSERT audit_events(task.created)
    API-->>U: 201 {task_id, status}
    W->>DB: SELECT ... FOR UPDATE SKIP LOCKED 领取任务
    W->>DB: UPDATE tasks SET status=running, worker_id, lease_expires_at
```

授权模板示例（后端文件，不接受客户端覆盖）：

```yaml
project_report:
  allowed_tools: [read_file, query_database, send_email]
  allowed_paths: ["projects/alpha/**"]
  allowed_actions: [read, query, send]
  allowed_recipients: ["colleague@example.com"]
  data_scope:
    projects: [project_name, status, progress, owner, updated_at]
    customers: []
  max_tool_calls: 8
```

### 5.2 正常工具调用（场景 A）

```mermaid
sequenceDiagram
    participant W as Agent Runtime
    participant GW as Gateway
    participant PE as Policy Engine
    participant MCP as MCP Server
    participant DB as MySQL

    W->>GW: tools/call read_file (Bearer task-token, X-Call-Id)
    GW->>DB: 校验 token → task 状态/授权快照
    GW->>PE: evaluate(SecurityContext)
    PE-->>GW: ALLOW
    GW->>MCP: tools/call read_file (internal-token)
    MCP-->>GW: 文件内容 + 来源元数据
    GW->>GW: 输出裁剪/标签/血缘
    GW->>DB: tool_calls + policy_decisions + data_sources + audit
    GW-->>W: structured result {status: ok, data, meta}
    W->>W: 结果写入 state / 继续推理
```

关键点：

- `tools/list` 与 `tools/call` 都必须携带任务令牌；MCP SDK 的 `TokenVerifier` 在 HTTP 层直接 401。
- `task_id` **不放在工具参数里**，而是绑定在令牌上。模型即使伪造 `task_id` 也无法切换任务。
- 每次调用都重新加载任务状态与授权快照，不复用“规划阶段已检查过”的结论。
- Gateway 写审计与业务执行不是同一个数据库事务（下游可能已产生副作用）；采用“先记录 intent，后记录 outcome”的两阶段记录，失败也留下可解释轨迹。

### 5.3 拒绝（场景 B / D）

```mermaid
sequenceDiagram
    participant W as Agent Runtime
    participant GW as Gateway
    participant DB as MySQL

    W->>GW: tools/call read_file {"path":"../../etc/passwd"}
    GW->>GW: realpath + allowed_paths 校验失败
    GW->>DB: tool_calls(status=denied) + policy_decisions(DENY, PATH_OUT_OF_SCOPE) + audit
    GW-->>W: {status:"denied", reason_code:"PATH_OUT_OF_SCOPE"}
    Note over GW: 下游 MCP Server 从未收到请求
    W->>W: 将拒绝原因作为工具结果交还模型/结束任务
```

拒绝是**正常业务结果**，不是异常：Agent 可以看到结构化原因并调整；但 Gateway 不会因为模型重试而放行。

### 5.4 审批（场景 C）

```mermaid
sequenceDiagram
    participant W as Worker
    participant GW as Gateway
    participant DB as MySQL
    participant A as 审批人
    participant API as Control Plane

    W->>GW: tools/call send_email {body 含 PAN/CVV}, call_id=C
    GW->>GW: 出口最小化：识别 PAN/CVV，计算脱敏后 payload
    GW->>DB: tool_calls(approval_required) + approvals(pending, fingerprint, preview)
    GW-->>W: {status:"approval_required", approval_id}
    W->>DB: tasks.status=waiting_approval
    W->>W: LangGraph interrupt(payload) 暂停

    A->>API: POST /approvals/{id}/approve {note}
    API->>API: 校验角色、审批人 ≠ 任务创建人、未过期
    API->>DB: approvals.status=approved, decided_by/at
    API->>DB: tasks.status=queued, resume_reason=approval
    W->>DB: 领取恢复任务
    W->>GW: 同一 call_id 再次 tools/call
    GW->>DB: 校验 approval=fingerprint 匹配且 approved
    GW->>GW: 应用义务：发送脱敏后的 body
    GW->>MCP: tools/call send_email
    GW->>DB: approvals.consumed_at + tool_calls(executed) + audit
    GW-->>W: {status:"ok"}
```

设计要点：

- 审批绑定 **参数指纹**（规范化后的工具名 + 参数 + 授权版本 + 义务版本），审批通过后参数不可替换。
- **幂等**：`(task_id, call_id)` 唯一。Worker 崩溃重试、审批恢复重放都返回已记录结果，不会重复发邮件。
- **审批通过后仍执行最小化**：人工审批放行的是“这次业务外发”，不是“原始敏感值”。V0.1 的策略是：PAN/CVV 始终脱敏，审批针对脱敏后的外发动作。这样即使审批被社工，也不会泄露完整卡号/CVV。
- 审批拒绝：Gateway 返回 `denied`，Runtime 将拒绝结果交还模型，任务可以继续整理其他内容或以“部分完成”结束。
- 过期：审批默认 30 分钟；恢复时懒校验，过期即拒绝并记录。

### 5.5 数据读取、最小化与血缘

```mermaid
flowchart LR
    A["query_database<br/>customers"] --> B["Gateway 读取授权 data_scope"]
    B --> C["字段裁剪：只返回任务允许字段"]
    C --> D["字段打标：pii / financial / secret"]
    D --> E["data_sources + data_fields<br/>value_hash + masked_value"]
    E --> F["Agent / LLM 总结、改写"]
    F --> G["send_email 出口"]
    G --> H["最小化：正则 + 哈希比对 + 脱敏"]
    H --> I{"仍有高风险?"}
    I -->|是| J["approval_required"]
    I -->|否| K["ALLOW，发送脱敏内容"]
    J --> L["审批通过 → 发送脱敏内容"]
```

V0.1 的诚实边界：

- **做对**：结构化字段级来源、字段标签、读取工具、处理步骤、下游工具、任务级传播关系；PAN/CVV 模式识别；已知敏感值的规范化哈希比对；出口脱敏。
- **不宣称**：已解决 LLM 任意改写后的语义污点追踪。V0.4 再研究语义级检测。
- 工具结果落审计前做截断与脱敏；原始敏感值不落控制面数据库（只存 `sha256(salt + normalized_value)` 与掩码）。

---

## 6. MCP Gateway 如何保证“无法绕过”

### 6.1 七层控制

| 层 | 控制 | 失败时的表现 |
| --- | --- | --- |
| L1 网络 | `mcp-server` 仅在 `mcp_internal`，不 publish 端口；`worker` 不在该网络 | Worker 无法解析/连接 `mcp-server` |
| L2 凭证 | 下游只接受 Gateway 持有的 `internal-token`；Worker 无此 token | 即便网络可达也 401 |
| L3 进程 | Worker 代码只依赖 `GatewayClient`；不导入 `agentguard_mcp.servers`、不读取 `projectdb` DSN | 代码审查 + 架构测试 |
| L4 认证 | Gateway 每个 MCP 请求校验任务 JWT：签名、过期、aud、task 状态 | 缺失/过期/跨任务 token → 401/403 |
| L5 授权 | 每次调用重新加载任务授权快照，校验工具/动作/资源/收件人 | 未授权 → `denied`，下游零调用 |
| L6 审批 | 高风险操作挂起；审批绑定参数指纹；一次审批只能消费一次 | 未审批 → 不执行；换参数 → 失效 |
| L7 审计 | 所有判定与调用先落审计；拒绝也记录 | 可追溯、可回归测试 |

### 6.2 关键实现约束

1. **任务令牌不是工具参数**：`Authorization: Bearer <jwt>`，`aud=gateway`，`task_id` 在 claims 中；Gateway 只信签名与数据库状态。
2. **Gateway 是唯一 MCP 客户端**：下游 URL 与 token 只出现在 `agentguard_mcp/gateway` 配置中。
3. **MCP Server 不暴露公网**：Compose 中无 `ports`，只加入 internal 网络。
4. **Agent 的 `allowed_tools` 来自数据库**，不是 Prompt；Gateway 的 `tools/call` 对未授权工具直接拒绝。
5. **幂等键由 Runtime 生成**：`call_id = f"{task_id}:{step_no}"`，通过独立 HTTP header 传给 Gateway；模型不能控制。
6. **审批恢复不是“跳过检查”**：恢复时再次经过 L4/L5/L6，只是 L6 看到已批准的指纹。
7. **MCP Server 本地兜底**：路径 jail、只读 DB 账号、表白名单、发件箱只写；即使 Gateway 被绕过，损害仍受限。
8. **V0.1 的 `tools/list` 返回固定三工具**，不按任务过滤；真正的授权边界在 `tools/call`。按任务隐藏工具列表放到 V0.2，避免把“列表过滤”误当成安全控制。
9. **调用计数在 Gateway 侧原子递增**：每个新的 `(task_id, call_id)` 计一次，被拒绝的调用也计数，防止模型用无效调用刷爆下游或绕过步数限制；Runtime 侧再设一道 `max_tool_calls`。

### 6.3 仍然存在的风险（V0.1 明示）

- Gateway 主机被完全攻陷：可绕过策略直接调用下游（但下游仍需 token，token 在 Gateway 上）。
- MySQL 控制库被改写：授权快照与审批可被篡改；V0.1 不做数据库审计链/签名。
- Worker 内存中的任务令牌被窃取：令牌仅限单任务、短 TTL；仍可在有效期内代表该任务调用。
- 语义改写：模型把敏感信息改写成自然语言描述，V0.1 只能做模式与已知值匹配。
- DoS：模型可反复触发拒绝；通过 `max_tool_calls` 与调用频率限制缓解。

---

## 7. 技术基线与真实 API

> 以下版本在 2026-12-08 通过 PyPI / 官方文档核对；实现时在 `pyproject.toml` 中锁定范围，并在 M0 做一次真实联调。

| 分类 | 选型 | 说明 |
| --- | --- | --- |
| Python | 3.12+ | 本机为 3.13.5；CI 主版本 3.12 |
| Web | FastAPI + Uvicorn | 控制面 |
| 数据校验 | Pydantic 2 + pydantic-settings | 配置与接口契约 |
| ORM | SQLAlchemy 2.x（async） | `mysql+asyncmy://` |
| 驱动 | asyncmy 0.2.x | SQLAlchemy 异步 MySQL |
| 迁移 | Alembic | 可重复迁移 |
| DB | MySQL 8.0+ | JSON、CHECK、`FOR UPDATE SKIP LOCKED` |
| Agent 编排 | LangGraph 1.2.x | `StateGraph`、`interrupt`、`Command` |
| 检查点 | langgraph-checkpoint-mysql 3.0.0 | 异步 `AsyncMySaver`；M0 验证与 LangGraph 1.2 兼容性 |
| MCP | `mcp` 2.3.x（SDK v2） | 高阶层 `MCPServer`、`Client`、Streamable HTTP、`TokenVerifier` |
| LLM | OpenAI 兼容 SDK | DeepSeek `https://api.deepseek.com`，模型 `deepseek-flash`；Qwen 走 DashScope 兼容端点 |
| 测试 | pytest + pytest-asyncio | 单元 / 集成 / 安全 / E2E |
| 质量 | Ruff | 格式与静态检查 |
| 部署 | Docker + Docker Compose | 不用 Redis |

### 7.1 为什么用 MCP SDK v2（而不是 v1 的 FastMCP 写法）

- v2 是当前稳定线，`pip install mcp` 即 2.x；v1 的 `from mcp.server.fastmcp import FastMCP` 已移除。
- v2 对应 MCP 协议 `2026-07-28`：**无握手、无会话**，每个请求自带协议版本与认证头。这非常适合安全网关：每次 `tools/call` 都是独立 HTTP 请求，Gateway 可以在每个请求上做认证/授权，不依赖长连接会话状态。
- 官方提供 `TokenVerifier + AuthSettings`，`get_access_token()` 在工具处理器内可直接拿到调用者身份；正是任务令牌需要的挂载点。
- `Client` 支持 URL（Streamable HTTP）、stdio、内存直连；测试可用 `Client(mcp)` 做真实协议层测试（注意：内存与 stdio 不经过 HTTP 认证）。
- 关键 API（已核对官方文档）：
  - 服务端：`from mcp.server import MCPServer`，`mcp.streamable_http_app()`，`@mcp.tool()`，`get_access_token()`。
  - 客户端：`from mcp import Client`，`Client(streamable_http_client(url, http_client=httpx2.AsyncClient(headers=...)))`，`await client.call_tool(name, args)`，`result.structured_content`。
  - 传输：MCP 2.x 的 HTTP 客户端基于 `httpx2`，不是 `httpx`；自定义 header 放在 `httpx2.AsyncClient` 上。

### 7.2 为什么 Gateway 同时是 MCP Server 和 MCP Client

- 对 Agent：Gateway 暴露一个 MCP Server 端点（`/mcp`），工具列表与三个下游工具同名。Agent 用真实 MCP Client 连接，协议层强制经过 Gateway。
- 对下游：Gateway 作为 MCP Client，用内部 token 连接 `mcp-server`，把校验后的参数转发。
- 这形成清晰的“双面网关”，而不是普通 HTTP 转发；同时满足“MCP 必须用真实协议”和“Gateway 与实际 MCP Server 分离”。
- **Host 校验**：`streamable_http_app()` 默认只接受 localhost Host；容器内部署必须传 `TransportSecuritySettings(allowed_hosts=["gateway:8081","gateway",...])`，否则请求会先被 `421 Misdirected Request` 拒绝，根本到不了工具处理器。

### 7.3 任务令牌与内部令牌

| 令牌 | 签发者 | 验证者 | 生命周期 | 用途 |
| --- | --- | --- | --- | --- |
| `task-token` | API（HS256 JWT） | Gateway | 15 分钟，按需刷新 | Worker → Gateway；claims 含 `task_id/user_id/scope` |
| `internal-token` | 部署时注入的随机值 | MCP Server | 长期，轮换需重启 | Gateway → MCP Server |
| `api-key` | 预置用户 | API | 长期 | 用户/审批人 → 控制面 |
| `service-token` | 部署时注入 | API | 长期 | Worker → API 内部接口 |

所有密钥仅通过环境变量/`.env`（gitignore）注入；仓库只保留 `.env.example` 占位符。

---

## 8. 目录结构与模块边界

```text
agentguard/
├── app/                              # 控制面（FastAPI）
│   ├── main.py                       # 组装 app、lifespan、路由
│   ├── api/
│   │   ├── deps.py                   # API Key、角色、DB session 依赖
│   │   └── v1/
│   │       ├── tasks.py              # 创建/查询/取消/trace
│   │       ├── approvals.py          # 待审批/通过/拒绝
│   │       ├── audit.py              # 按 task_id 查询事件
│   │       ├── internal.py           # 签发任务令牌、队列内部接口
│   │       └── health.py             # /healthz /readyz
│   ├── core/                         # config / security / logging / ids / errors
│   ├── database/                     # async engine / session / base
│   ├── models/                       # SQLAlchemy ORM
│   ├── schemas/                      # Pydantic 请求/响应
│   └── services/                     # task / approval / token / template / audit
├── agent/                            # Agent 运行时（不含任何下游 MCP 凭证）
│   ├── runtime/
│   │   ├── worker.py                 # 队列循环、租约、并发
│   │   ├── runner.py                 # LangGraph 调用、状态机、暂停/恢复
│   │   ├── gateway_client.py         # 唯一工具出口（MCP Client）
│   │   ├── token_client.py           # 向 API 申请任务令牌
│   │   ├── brain.py                  # Brain 协议
│   │   ├── llm_brain.py              # OpenAI 兼容 LLM
│   │   └── scripted_brain.py         # 无 Key 的确定性演示/测试
│   ├── graph/                        # build / nodes / routing
│   ├── state/                        # TaskState、消息与调用状态
│   └── prompts/                      # 系统提示（不作为安全边界）
├── agentguard_mcp/                   # 不能命名为 mcp/：会遮蔽 PyPI 的 mcp SDK
│   ├── gateway/
│   │   ├── app.py                    # MCPServer + TokenVerifier + 挂载
│   │   ├── auth.py                   # task-token 验证、任务状态校验
│   │   ├── registry.py               # 工具元数据/参数校验器映射
│   │   ├── pipeline.py               # 认证→策略→最小化→审批→代理→审计
│   │   └── downstream.py             # 下游 MCP Client 池/调用
│   ├── servers/
│   │   └── project_tools/
│   │       ├── server.py             # MCPServer("agentguard-project-tools")
│   │       ├── files.py              # read_file + 路径 jail
│   │       ├── database.py           # query_database，只读、白名单
│   │       └── email.py              # send_email，写模拟发件箱
│   └── tools/                        # 共享工具 schema / 参数规范化
├── security/
│   ├── policy/                       # engine / models / loader / rules.yaml
│   ├── permissions/                  # 授权上下文、路径/资源/收件人校验
│   ├── lineage/                      # tracker / taint / models
│   ├── minimizer/                    # fields / redactor / patterns
│   └── approval/                     # fingerprint / service
├── audit/                            # event writer / query / redaction
├── tests/
│   ├── unit/                         # 纯函数：策略/最小化/路径/指纹/图路由
│   ├── integration/                  # MySQL、MCP 协议、Gateway HTTP
│   ├── security/                     # 攻击与越权回归
│   └── e2e/                          # 场景 A–D
├── migrations/                       # Alembic
├── docker/
│   ├── Dockerfile                    # 单镜像多入口（api/worker/gateway/mcp）
│   ├── entrypoint.sh
│   ├── mysql/init/                   # 建库、账号、projectdb seed
│   └── workspace/                    # 演示项目文件（只读挂载）
├── config/
│   └── auth_templates.yaml           # 后端授权模板（客户端不可提交）
├── scripts/
│   └── demo.py                       # 场景 A–D 演示脚本
├── docs/                             # 架构/数据模型/计划/API
├── .github/workflows/                # ci / integration / security / docker
├── docker-compose.yml
├── alembic.ini
├── pyproject.toml
├── .env.example
└── README.md
```

### 8.1 依赖方向（禁止反向依赖）

```text
app  ──► security(approval/policy models) ──► app.models?   （仅通过 schemas/接口）
agent ──► agent.state / agent.graph / gateway_client
agent ✗─► agentguard_mcp.servers / projectdb DSN / internal-token
agentguard_mcp.gateway ──► security.* / audit / app.models
agentguard_mcp.servers ──► 本地 files/database/email（不导入 app.services）
security.policy ──► 纯模型（不导入 DB/MCP）
audit ──► app.models（或独立 repository 接口）
```

- `security.policy` 必须是纯 Python：输入 dataclass、输出 dataclass，可在无 DB、无网络下测试。
- `agent` 不得 import `agentguard_mcp.servers`；由 `tests/security/test_no_direct_bypass.py` 做静态导入检查。
- Gateway 与 MCP Server 共享工具 schema，但不共享业务实现。

---

## 9. 部署拓扑（Docker Compose）

| 服务 | 镜像/命令 | 网络 | 端口 | 依赖 |
| --- | --- | --- | --- | --- |
| `mysql` | `mysql:8.0` | control + mcp_internal | 3306（仅内部） | — |
| `api` | 本仓库镜像，`uvicorn app.main:app` | control | `8000:8000` | mysql |
| `worker` | 同镜像，`python -m agent.runtime.worker` | control | — | mysql, api |
| `gateway` | 同镜像，`uvicorn agentguard_mcp.gateway.app:app` | control + mcp_internal | 8081（仅内部） | mysql, mcp-server |
| `mcp-server` | 同镜像，`uvicorn agentguard_mcp.servers.project_tools.server:app` | mcp_internal（`internal: true`） | 8082（不发布） | mysql, workspace |

启动顺序：`mysql` 健康 → `api` 迁移并启动 → `mcp-server` / `gateway` / `worker`。

健康检查：

- `GET /healthz`：进程存活；
- `GET /readyz`：DB 可查询、Gateway 可连接、迁移版本匹配；
- `mcp-server` 的 `/healthz` 用 `@mcp.custom_route` 暴露（注意：custom route 不经过 MCP 认证，不能放敏感信息）。

---

## 10. 错误处理与可观测性

### 10.1 错误分类

| 类别 | 示例 | 行为 |
| --- | --- | --- |
| 认证失败 | token 缺失/过期/签名错 | HTTP 401，MCP 请求不进入工具 |
| 授权拒绝 | 工具/路径/收件人不在范围 | 结构化 `denied`，记录决策，下游零调用 |
| 待审批 | 高风险外发 | 结构化 `approval_required`，任务暂停 |
| 参数非法 | 路径穿越、SQL 字段非法、收件人格式错 | `denied` + `INVALID_ARGUMENT`，记录 |
| 下游失败 | MCP Server 超时/5xx | 返回 `error`，Runtime 有限重试；记录 |
| 模型失败 | 429/超时/解析失败 | Brain 重试 2 次；仍失败则任务 `failed` |
| 循环/超限 | 超过 max_tool_calls、重复调用 | 任务终止或总结，记录原因 |

### 10.2 审计可解释性

按 `task_id` 能回答：

- Agent 调用了什么工具？（`tool_calls`）
- 参数是什么？（脱敏后的 `arguments_redacted` + `arguments_sha256`）
- 为什么允许/拒绝？（`policy_decisions.reason_code/matched_rules`）
- 数据来自哪里？（`data_sources` / `data_fields` / `data_flows`）
- 最终结果是什么？（`tool_calls.result_redacted` + `tasks.result_summary`）
- 谁审批的？（`approvals.decided_by/decided_at/note`）

### 10.3 日志

- 结构化 JSON 日志，字段：`task_id`、`tool_call_id`、`decision_id`、`trace_id`。
- 敏感值禁止进日志：统一走 `audit.redaction`。
- 延迟指标：Gateway 决策耗时、下游 MCP 耗时、LLM 耗时、任务总耗时。

---

## 11. V0.1 范围与非目标

### 11.1 范围

- 三个真实 MCP 工具（read_file / query_database / send_email）。
- 真实 MCP 协议（Agent → Gateway → MCP Server 全链路）。
- 任务授权上下文、工具/资源/动作/收件人检查。
- 策略引擎三种决策、YAML 规则、完整判定审计。
- 字段级最小化、PAN/CVV 脱敏、已知值哈希比对。
- 任务级数据血缘（来源/字段/读取/处理/外发）。
- 人工审批（暂停/通过/拒绝/过期/幂等）。
- LangGraph 运行时（最大步数、失败处理、无无限循环）。
- 按 task_id 的完整审计查询。
- MySQL 8 + Alembic + Docker Compose + pytest + Ruff + GitHub Actions。
- 场景 A–D 的 E2E 测试与演示脚本。

### 11.2 非目标（V0.1 不做）

- Vue 控制台（只做 Swagger + 简单接口）。
- Redis / 消息队列（用 MySQL 队列）。
- 多租户、复杂 RBAC、OAuth 登录页。
- 真实邮件网关、真实生产数据库。
- 语义污点追踪、向量相似度检测。
- 跨任务血缘、分布式追踪后端、K8s。
- 策略热更新与可视化编辑。

---

## 12. 关键设计决策与待确认项

| 决策 | 推荐 | 备选 | 影响 |
| --- | --- | --- | --- |
| 数据库 | MySQL 8 单一基线，移除 PostgreSQL/Redis 脚手架 | 保留 PostgreSQL | 与需求冲突，建议替换 |
| Agent 运行方式 | 独立 `worker` 容器 + MySQL 队列 | API 进程内后台任务 | 隔离更好，复杂度略高 |
| LLM 默认 | `mock/scripted` 默认，DeepSeek 可选 | 必须真实 API | CI 稳定、可离线演示 |
| 审批后外发 | 始终脱敏后外发 | 审批后允许原文 | 更安全，但业务可能要求原文 |
| MCP 传输 | Streamable HTTP + 内部网络 | stdio 子进程 | 更易容器隔离与审计 |
| 检查点 | LangGraph + MySQL Saver（M0 验证） | 自研 JSON 状态恢复 | 影响审批恢复实现 |

**待你确认后**，从 M0（技术验证 + 替换冲突脚手架）开始按 `docs/v0.1-plan.md` 实施，不会先写“全量代码”。

---

## 13. 参考（版本与 API 核对来源）

- MCP Python SDK v2 文档：<https://py.sdk.modelcontextprotocol.io/whats-new/>
- MCP 服务端挂载 ASGI：<https://py.sdk.modelcontextprotocol.io/run/asgi/>
- MCP 授权 / `TokenVerifier`：<https://py.sdk.modelcontextprotocol.io/run/authorization/>
- MCP 客户端传输（`httpx2`、自定义 header）：<https://py.sdk.modelcontextprotocol.io/client/transports/>
- MCP Python SDK PyPI（2.3.0）：<https://pypi.org/project/mcp/>
- LangGraph 中断与恢复：<https://docs.langchain.com/oss/python/langgraph/interrupts>
- LangGraph PyPI（1.2.25）：<https://pypi.org/project/langgraph/>
- MySQL Checkpointer（3.0.0）：<https://pypi.org/project/langgraph-checkpoint-mysql/>
- asyncmy（0.2.18）：<https://pypi.org/project/asyncmy/>
- DeepSeek API（OpenAI 兼容，`deepseek-flash`）：<https://api-docs.deepseek.com/>
