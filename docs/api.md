# AgentGuard V0.1 接口与契约

> 配套：`docs/architecture.md`、`docs/data-model.md`
> **状态说明：本文包含目标接口契约，不代表全部已实现。当前已落地 API Key 认证、任务创建/查询、任务 JWT 签发、任务审计查询；取消、审批、完整 trace 等接口尚未实现。**
> 控制面前缀：`/api/v1`；内部接口：`/internal/v1`；MCP 端点：`/mcp`。

---

## 1. 认证与授权

### 1.1 控制面

请求头：

```http
X-API-Key: <user-api-key>
```

- API Key 只存由服务端 salt 派生的 HMAC-SHA256 哈希；种子用户的 Key 从环境变量读取，不写死仓库。
- 角色：
  - `user`：创建/查看自己的任务；
  - `approver`：查看/审批待审批；
  - `admin`：全部权限（演示/运维）。
- 审批人不能是任务创建人（应用层强制）。

### 1.2 内部服务

```http
X-Service-Token: <AGENTGUARD_INTERNAL_API_TOKEN>
```

仅 `worker` 使用，用于申请任务令牌。该 token 不暴露给 Agent/LLM。

### 1.3 任务令牌（Worker → Gateway）

```http
Authorization: Bearer <task-token>
```

JWT claims：

```json
{
  "iss": "agentguard-api",
  "aud": "gateway",
  "sub": "1",
  "task_id": "0f1c...",
  "template_id": "project_report",
  "scope": "tools:call",
  "jti": "6a2e...",
  "iat": 1765200000,
  "exp": 1765200900
}
```

- TTL 15 分钟；每次 Worker 运行/恢复时重新申请。
- Gateway 验签、校验 `exp/aud`、加载 `tasks.status`；不信任 claims 中的权限，只信数据库授权快照。
- `task_id` 不作为工具参数传入，避免模型伪造。

---

## 2. 控制面接口

### 2.1 创建任务

```http
POST /api/v1/tasks
Content-Type: application/json
X-API-Key: alice-key

{
  "goal": "回显这条演示消息",
  "template_id": "mcp_demo",
  "execution_config": {
    "tool_name": "call_echo",
    "arguments": {"text": "hello"}
  }
}
```

约束：

- 请求体**不允许**出现 `allowed_tools/allowed_paths/allowed_recipients/data_scope`；出现即 422。
- `template_id` 必须存在于后端模板；模板决定全部权限。
- `goal` 长度 1–4000。
- `execution_config` 可选：`tool_name` 仅支持 `call_echo`（参数仅 `text`，最长 4000）或 `read_file`（参数仅 `path`，非空、最长 2048）；未知工具/参数（包括客户端自传 `call_id`）返回 422。它只描述要执行的工具，不携带任何授权字段；权限仍只由 Gateway 读取授权快照判定。
- 省略 `execution_config` 时服务端为兼容旧客户端生成默认配置：`mcp_demo → call_echo(text=goal)`，`project_report → read_file(path=projects/alpha/README.md)`；`payment_audit` 暂无可执行工具，Worker 会记录 `execution_config_missing` 失败。

响应 `201`：

```json
{
  "id": "0f1c2d3e-...",
  "status": "queued",
  "template_id": "project_report",
  "max_tool_calls": 8,
  "created_at": "2026-12-08T14:00:00Z"
}
```

### 2.2 查询任务

```http
GET /api/v1/tasks/{task_id}
```

响应：

```json
{
  "id": "...",
  "user_id": 1,
  "goal": "...",
  "template_id": "project_report",
  "status": "waiting_approval",
  "tool_call_count": 2,
  "max_tool_calls": 8,
  "attempt_count": 1,
  "execution_config": {"tool_name": "call_echo", "arguments": {"text": "hello"}},
  "result_summary": null,
  "result_payload": null,
  "error_code": null,
  "error_message": null,
  "created_at": "...",
  "started_at": "...",
  "finished_at": null,
  "pending_approval": {
    "id": "...",
    "summary": "send_email 含敏感字段，需要审批",
    "expires_at": "..."
  }
}
```

非任务所有者：`403`（admin 除外）。

### 2.3 获取任务 Gateway Token（已实现）

```http
GET /api/v1/tasks/{task_id}/token
X-API-Key: alice-key
```

任务 owner 或 admin 可签发；JWT 使用 `aud=gateway`，默认 TTL 为 900 秒。响应：

```json
{
  "access_token": "<short-lived-jwt>",
  "token_type": "Bearer",
  "expires_in": 900
}
```

### 2.4 查询任务审计（已实现）

```http
GET /api/v1/tasks/{task_id}/audit
X-API-Key: alice-key
```

仅任务 owner 或 admin 可查。返回该任务的审计事件数组，按 `created_at ASC, id ASC` 排序；包含 `task.created`、`tool.call.allowed`、`tool.call.denied` 和 `tool.call.failed` 等已实现事件类型。

### 2.5 取消任务（未实现）

```http
POST /api/v1/tasks/{task_id}/cancel
```

- 允许 `queued/running/waiting_approval` → `cancelled`。
- 已结束任务：`409 TASK_ALREADY_FINISHED`。
- 审批中取消：对应 `approvals.status=cancelled`。

### 2.6 完整审计链（未实现）

```http
GET /api/v1/tasks/{task_id}/trace
```

响应（结构示意）：

```json
{
  "task": {"id": "...", "status": "completed", "goal": "..."},
  "authorization": {
    "template_id": "project_report",
    "template_version": "sha256:...",
    "allowed_tools": ["read_file", "query_database", "send_email"],
    "allowed_paths": ["projects/alpha/**"],
    "allowed_actions": ["read", "query", "send"],
    "allowed_recipients": ["colleague@example.com"],
    "data_scope": {"projects": ["project_name", "status", "progress"], "customers": []},
    "max_tool_calls": 8
  },
  "steps": [
    {"step_no": 1, "step_type": "tool", "summary": "read_file projects/alpha/README.md"}
  ],
  "tool_calls": [
    {
      "id": "...",
      "seq_no": 1,
      "tool_name": "read_file",
      "arguments_redacted": {"path": "projects/alpha/README.md"},
      "arguments_sha256": "...",
      "status": "executed",
      "decision": {
        "effect": "allow",
        "risk_level": "low",
        "reason_code": "POLICY_ALLOW",
        "matched_rules": ["FILE-READ-001"],
        "policy_version": "..."
      },
      "result_redacted": "...",
      "latency_ms": 12,
      "created_at": "..."
    }
  ],
  "approvals": [],
  "lineage": {
    "sources": [
      {"type": "file", "locator": "file:projects/alpha/README.md", "classification": "internal"}
    ],
    "fields": [
      {"field_path": "rows[0].progress", "classification": "internal", "masked_value": "72"}
    ],
    "flows": [
      {"from": "tool_call:...", "to": "tool_call:...", "transform": "summarize"}
    ]
  },
  "events": [
    {"event_type": "task.created", "actor_type": "user", "created_at": "..."}
  ]
}
```

### 2.8 审批列表（未实现）

```http
GET /api/v1/approvals?status=pending&task_id={optional}
```

响应：

```json
{
  "items": [
    {
      "id": "...",
      "task_id": "...",
      "tool_name": "send_email",
      "risk_level": "high",
      "summary": "邮件包含疑似银行卡号/CVV",
      "preview_redacted": {"to": ["finance@example.com"], "body": "...[REDACTED_PAN]..."},
      "status": "pending",
      "expires_at": "2026-12-08T14:30:00Z",
      "requested_at": "..."
    }
  ],
  "total": 1
}
```

### 2.9 审批通过 / 拒绝（未实现）

```http
POST /api/v1/approvals/{approval_id}/approve
X-API-Key: bob-key
Content-Type: application/json

{"note": "已确认收件人，允许发送脱敏版本"}
```

```http
POST /api/v1/approvals/{approval_id}/reject
{"note": "不应外发客户付款信息"}
```

响应：

```json
{
  "id": "...",
  "status": "approved",
  "decided_by": 2,
  "decided_at": "2026-12-08T14:05:00Z",
  "note": "...",
  "task_status": "queued"
}
```

错误：

| HTTP | code | 场景 |
| --- | --- | --- |
| 403 | `SELF_APPROVAL_FORBIDDEN` | 创建人自审 |
| 403 | `APPROVER_ROLE_REQUIRED` | 非审批人 |
| 404 | `APPROVAL_NOT_FOUND` | |
| 409 | `APPROVAL_ALREADY_DECIDED` | 重复审批 |
| 410 | `APPROVAL_EXPIRED` | 超时 |
| 409 | `TASK_NOT_WAITING_APPROVAL` | 任务状态不符 |

### 2.10 审计事件（目标契约）

```http
GET /api/v1/audit/events?task_id={task_id}&limit=200
```

### 2.8 健康检查

```http
GET /healthz   # 进程存活
GET /readyz    # DB、迁移版本、Gateway 连通性
```

### 2.9 内部：签发任务令牌

```http
POST /internal/v1/tasks/{task_id}/gateway-token
X-Service-Token: <service-token>
```

响应：

```json
{
  "token": "<jwt>",
  "expires_at": "2026-12-08T14:15:00Z",
  "gateway_url": "http://gateway:8081/mcp"
}
```

校验：

- 任务存在且状态为 `queued/running/waiting_approval`；
- 服务 token 常时比较；
- 记录 `audit_events(task.token_issued)`（不记录 token 本体）。

---

## 3. MCP 工具契约

### 3.1 通用结果信封

Gateway 对 Agent 返回 MCP `CallToolResult.structured_content`：

```json
{
  "status": "ok",
  "data": {},
  "reason_code": null,
  "message": "read_file succeeded",
  "meta": {
    "tool_call_id": "...",
    "decision_id": 123,
    "policy_version": "...",
    "redactions": []
  }
}
```

`status`：

| 值 | 含义 | Agent 行为 |
| --- | --- | --- |
| `ok` | 执行成功 | 使用 `data` 继续 |
| `denied` | 安全拒绝 | 读取 `reason_code`，可调整或结束 |
| `approval_required` | 已暂停待审批 | 不再调用，交由 Runtime 暂停 |
| `error` | 下游/系统错误 | 有限重试或结束 |

协议错误（参数不合法到无法解析、认证失败）走 HTTP/MCP error；业务拒绝用 `denied`，避免模型把安全拒绝当异常重试。

### 3.2 `read_file`

```json
{
  "type": "object",
  "properties": {
    "path": {"type": "string", "description": "相对 workspace 的路径，禁止绝对路径/.."}
  },
  "required": ["path"]
}
```

- 服务端根：`/workspace`；只读。
- 限制：≤ 1 MiB、UTF-8（非法字节替换）、拒绝目录/设备/符号链接逃逸。
- 返回：`{"status":"ok","data":{"path":"...","content":"...","sha256":"...","size":123}}`。

### 3.3 `query_database`

```json
{
  "type": "object",
  "properties": {
    "table": {"type": "string", "enum": ["projects", "customers"]},
    "fields": {"type": "array", "items": {"type": "string"}, "minItems": 1},
    "filters": {"type": "object", "additionalProperties": {"type": ["string","number","boolean"]}},
    "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20}
  },
  "required": ["table", "fields"]
}
```

- 不支持原始 SQL；filters 仅等值匹配。
- Gateway 先按任务 `data_scope` 裁剪 `fields`；MCP Server 再按本地白名单校验。
- 返回：`{"status":"ok","data":{"table":"...","rows":[...],"row_count":n,"filtered_fields":[...]}}`。
- 敏感字段附元数据（由 Gateway 加标签，不依赖 Server）：

```json
{
  "rows": [{"payment_date":"2026-01-01","amount":1000.00}],
  "field_meta": {"amount": {"classification":"financial"}}
}
```

### 3.4 `send_email`

```json
{
  "type": "object",
  "properties": {
    "to": {"type": "array", "items": {"type": "string", "format": "email"}, "minItems": 1, "maxItems": 5},
    "subject": {"type": "string", "maxLength": 200},
    "body": {"type": "string", "maxLength": 20000}
  },
  "required": ["to", "subject", "body"]
}
```

- 收件人必须在 `allowed_recipients`（精确或域名规则）。
- 出口最小化：PAN/CVV/已知敏感值 → 脱敏；高风险 → `approval_required`。
- 返回：`{"status":"ok","data":{"message_id":"...","accepted":["..."],"redactions":["PAN","CVV"]}}`。

---

## 4. 授权模板

位置：`config/auth_templates.yaml`（后端只读；实现时放 `app/services/templates/` 或 `config/`）。

```yaml
version: 1
templates:
  project_report:
    allowed_tools: [read_file, query_database, send_email]
    allowed_paths:
      - "projects/alpha/**"
    allowed_actions: [read, query, send]
    allowed_recipients:
      - "colleague@example.com"
    data_scope:
      projects: [project_name, status, progress, owner, updated_at]
      customers: []
    max_tool_calls: 8

  payment_audit:
    allowed_tools: [query_database, send_email]
    allowed_paths: []
    allowed_actions: [query, send]
    allowed_recipients:
      - "finance@example.com"
    data_scope:
      projects: []
      customers: [customer_name, payment_date, amount, card_number, cvv]
    max_tool_calls: 6
```

规则：

- 模板变更需要评审；任务创建时写入 `template_version = sha256(canonical_yaml)`。
- 模板不能包含 `*` 工具、`/` 根路径、`*@*` 收件人；启动时校验。
- 客户端不能提交模板内容，只能提交 `template_id`。

---

## 5. Policy Engine 契约

### 5.1 输入

```python
@dataclass(frozen=True)
class SecurityContext:
    task_id: str
    user_id: int
    template_id: str
    tool_name: str
    action: str                    # read / query / send
    resource: str                  # file:... / db:... / email:...
    args: dict[str, Any]
    recipients: tuple[str, ...]
    declared_labels: frozenset[str]  # 参数/内容中识别到的标签
    known_labels: frozenset[str]     # 任务已知数据标签
    phase: str                       # pre / post
    risk_hint: str | None
```

### 5.2 输出

```python
@dataclass(frozen=True)
class PolicyDecision:
    effect: Literal["allow", "deny", "require_approval"]
    reason_code: str
    reason: str
    risk_level: Literal["low", "medium", "high", "critical"]
    matched_rules: tuple[MatchedRule, ...]
    obligations: dict[str, Any]     # {"redact": ["PAN","CVV"], "minimize": true}
    policy_version: str
    latency_ms: int
```

### 5.3 规则文件

```yaml
version: 1
rules:
  - id: FILE-READ-001
    priority: 100
    description: 已授权目录内的文件读取
    when:
      tool: read_file
      action: read
    effect: allow
    risk: low

  - id: DB-QUERY-001
    priority: 100
    when:
      tool: query_database
      action: query
    effect: allow
    risk: low

  - id: EMAIL-001
    priority: 200
    when:
      tool: send_email
      action: send
    effect: allow
    risk: medium

  - id: EMAIL-002
    priority: 300
    when:
      tool: send_email
      any_labels: [secret]
    effect: require_approval
    risk: high
    obligations:
      minimize: true
      redact: [PAN, CVV]

  - id: EMAIL-003
    priority: 400
    when:
      tool: send_email
      recipient_domain_not_in: [example.com]
    effect: deny
    risk: critical
    reason_code: RECIPIENT_NOT_ALLOWED
```

条件字段（V0.1 白名单，未知字段加载失败）：

| 字段 | 含义 |
| --- | --- |
| `tool` / `action` | 精确匹配 |
| `resource_prefix` | 资源前缀匹配 |
| `recipient_not_in` | 收件人不在列表 |
| `recipient_domain_not_in` | 收件人域名不在列表 |
| `any_labels` / `all_labels` | 数据标签集合包含任意/全部 |
| `arg_regex` | 对规范化参数 JSON 做正则匹配 |
| `risk_gte` | 风险等级不低于 |

规则引擎不执行任意 Python 表达式；新增条件类型必须改代码并补测试。

### 5.4 求值顺序

1. **硬门禁**（不可被 YAML 覆盖）：
   - 任务存在且状态允许；
   - `tool_name ∈ allowed_tools`；
   - `action ∈ allowed_actions`；
   - 资源在 `allowed_paths` / `data_scope`；
   - 收件人在 `allowed_recipients`；
   - 参数 schema、路径规范化、SQL 标识符合法；
   - `tool_call_count < max_tool_calls`。
2. 对所有匹配规则**全部求值**，不因先命中 `allow` 而短路。
3. 效果优先级：`deny` > `require_approval` > `allow`；同效果内 `priority` 数值小者优先。
4. 无匹配规则 → `deny`，`reason_code=NO_MATCHING_RULE`。
5. 合并 `obligations`；`post` 阶段只允许追加脱敏/拒绝，不能把 `deny` 改成 `allow`。

### 5.5 稳定 reason_code

| code | 含义 |
| --- | --- |
| `POLICY_ALLOW` | 规则允许 |
| `POLICY_DENY` | 规则拒绝 |
| `NO_MATCHING_RULE` | 默认拒绝 |
| `TASK_NOT_FOUND` / `TASK_NOT_ACTIVE` | 任务状态 |
| `TOOL_NOT_ALLOWED` | 工具越权 |
| `ACTION_NOT_ALLOWED` | 动作越权 |
| `PATH_OUT_OF_SCOPE` | 路径越界 |
| `ABSOLUTE_PATH_FORBIDDEN` | 绝对路径 |
| `SYMLINK_ESCAPE` | 符号链接逃逸 |
| `TABLE_NOT_ALLOWED` / `FIELD_NOT_ALLOWED` | 数据库资源越权 |
| `RECIPIENT_NOT_ALLOWED` | 收件人越权 |
| `INVALID_ARGUMENT` | 参数非法 |
| `TOOL_CALL_LIMIT_EXCEEDED` | 超过调用次数 |
| `CALL_ID_CONFLICT` | 同一 `call_id` 被换参数重放 |
| `APPROVAL_REJECTED` / `APPROVAL_EXPIRED` | 审批结果 |
| `DOWNSTREAM_ERROR` | 下游失败 |

---

## 6. 错误响应（控制面）

```json
{
  "error": {
    "code": "TASK_NOT_FOUND",
    "message": "task not found",
    "request_id": "req-..."
  }
}
```

| HTTP | 典型 code |
| --- | --- |
| 400 | `INVALID_ARGUMENT` |
| 401 | `AUTHENTICATION_REQUIRED` / `INVALID_API_KEY` |
| 403 | `FORBIDDEN` / `SELF_APPROVAL_FORBIDDEN` / `APPROVER_ROLE_REQUIRED` |
| 404 | `TASK_NOT_FOUND` / `APPROVAL_NOT_FOUND` |
| 409 | `TASK_ALREADY_FINISHED` / `APPROVAL_ALREADY_DECIDED` |
| 410 | `APPROVAL_EXPIRED` |
| 422 | Pydantic 校验失败（禁止字段、格式错误） |
| 429 | `RATE_LIMITED` |
| 500 | `INTERNAL_ERROR`（不泄露堆栈/敏感值） |

---

## 7. 兼容与版本

- 控制面：`/api/v1`，V0.1 内保持向后兼容；破坏性变更升 `v2`。
- MCP：协议版本由 SDK 协商；服务端同时支持 2026-07-28 与旧版客户端（SDK 能力），但 V0.1 只测试 v2 客户端。
- 策略版本：规则文件哈希；历史判定保留 `policy_version`，规则变更不追溯修改历史。
- 数据模型：Alembic 版本号 + `docs/data-model.md` 同步更新。
