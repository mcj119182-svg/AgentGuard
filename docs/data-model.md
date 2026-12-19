# AgentGuard V0.1 数据模型

> 对应架构：`docs/architecture.md`
> 数据库：MySQL 8.0+，字符集 `utf8mb4`，排序规则 `utf8mb4_0900_ai_ci`，时间统一 UTC。
> 迁移：全部通过 Alembic；禁止手工改表。

---

## 1. 建模约定

| 约定 | 说明 |
| --- | --- |
| 主键 | 对外实体用 `CHAR(36)` UUID；高频追加表用 `BIGINT AUTO_INCREMENT` |
| 时间 | `DATETIME(6)`，应用层写 UTC；默认 `CURRENT_TIMESTAMP(6)` |
| 枚举 | `VARCHAR(32)` + `CHECK` 约束；避免 MySQL ENUM 迁移困难 |
| JSON | 仅存结构化快照/列表；不存原始敏感值 |
| 敏感数据 | 只存 `sha256(salt + normalized_value)` 与掩码；正文落库前脱敏 |
| 删除 | 业务表不物理删除；任务只能 `cancelled`；审计追加写 |
| 外键 | 核心关系加 FK，`ON DELETE RESTRICT`；`data_flows` 使用多态引用，不加 FK |
| 幂等 | `tool_calls(task_id, client_call_id)` 唯一；`approvals.fingerprint` 唯一 |

### 1.1 数据库划分

| 库 | 使用者 | 内容 |
| --- | --- | --- |
| `agentguard` | api / worker / gateway | 用户、任务、授权、工具调用、策略、审批、血缘、审计 |
| `projectdb` | 仅 mcp-server | 演示业务表 `projects`、`customers`、`email_outbox` |
| LangGraph 检查点表 | worker | 由 `langgraph-checkpoint-mysql` 的 `.setup()` 创建，位于 `agentguard` |

账号隔离：

- `agentguard_app`：`agentguard.*` 读写（无 DDL）；
- `agentguard_migrator`：`agentguard.*` DDL；
- `project_reader`：`projectdb` 只读；
- `project_writer`：`projectdb.email_outbox` 插入（或由 `project_reader` 单独授权）。

---

## 2. ER 图

```mermaid
erDiagram
    users ||--o{ tasks : creates
    tasks ||--|| task_authorizations : has
    tasks ||--o{ tool_calls : contains
    tasks ||--o{ agent_steps : contains
    tasks ||--o{ approvals : requests
    tasks ||--o{ audit_events : emits
    tool_calls ||--o{ policy_decisions : evaluated_by
    tool_calls ||--o| approvals : may_require
    tool_calls ||--o{ data_sources : reads
    data_sources ||--o{ data_fields : has
    data_sources ||--o{ data_flows : from
    tool_calls ||--o{ data_flows : to
    users ||--o{ approvals : decides

    users {
        bigint id PK
        varchar username UK
        varchar role
        char api_key_hash UK
    }
    tasks {
        char id PK
        bigint user_id FK
        varchar status
        int tool_call_count
    }
    task_authorizations {
        char task_id PK
        bigint user_id FK
        json allowed_tools
        json allowed_paths
        json allowed_actions
        json allowed_recipients
        json data_scope
    }
    tool_calls {
        char id PK
        char task_id FK
        int seq_no
        varchar client_call_id
        varchar tool_name
        varchar status
        char arguments_sha256
    }
    policy_decisions {
        bigint id PK
        char tool_call_id FK
        varchar phase
        varchar effect
        varchar reason_code
        json matched_rules
    }
    approvals {
        char id PK
        char task_id FK
        char tool_call_id FK
        char fingerprint UK
        varchar status
        bigint decided_by FK
    }
    data_sources {
        bigint id PK
        char task_id FK
        char tool_call_id FK
        varchar source_type
        varchar locator
    }
    data_fields {
        bigint id PK
        bigint source_id FK
        varchar field_path
        varchar classification
        char value_hash
        varchar masked_value
    }
    data_flows {
        bigint id PK
        char task_id
        varchar from_kind
        varchar from_ref
        varchar to_kind
        varchar to_ref
        varchar transform
    }
    audit_events {
        bigint id PK
        char task_id
        varchar event_type
        json payload
    }
```

---

## 3. 表定义

### 3.1 `users`

演示环境用 API Key 认证；生产化再替换为 OAuth/SSO。

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | BIGINT | PK, AUTO_INCREMENT | |
| `username` | VARCHAR(64) | NOT NULL, UNIQUE | |
| `display_name` | VARCHAR(128) | NOT NULL | |
| `email` | VARCHAR(255) | NOT NULL, UNIQUE | 审批人邮箱 |
| `role` | VARCHAR(32) | NOT NULL, CHECK in (`user`,`approver`,`admin`) | |
| `api_key_hash` | CHAR(64) | NOT NULL, UNIQUE | HMAC-SHA256(api_key, server_salt)，不存明文 |
| `is_active` | TINYINT(1) | NOT NULL DEFAULT 1 | |
| `created_at` | DATETIME(6) | NOT NULL DEFAULT CURRENT_TIMESTAMP(6) | |

索引：`uk_users_username`、`uk_users_api_key_hash`。

种子用户（仅开发环境，密码/Key 从 `.env` 注入，不写死仓库）：

- `alice`（user）：任务创建者；
- `bob`（approver）：审批人；
- `admin`（admin）：管理/演示。

### 3.2 `tasks`

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | CHAR(36) | PK | UUID |
| `user_id` | BIGINT | FK users.id, NOT NULL | 任务归属 |
| `template_id` | VARCHAR(64) | NOT NULL | 授权模板 |
| `goal` | TEXT | NOT NULL | 用户目标原文 |
| `status` | VARCHAR(32) | NOT NULL, CHECK in (`queued`,`running`,`waiting_approval`,`completed`,`failed`,`cancelled`) | |
| `tool_call_count` | INT | NOT NULL DEFAULT 0 | Gateway 原子递增 |
| `attempt_count` | INT | NOT NULL DEFAULT 0 | Worker 领取次数，用于租约过期重试上限 |
| `execution_config` | JSON | NULL | Worker 最小执行配置：`{"tool_name": "...", "arguments": {...}}`；旧客户端省略时服务端按模板生成默认值 |
| `worker_id` | VARCHAR(64) | NULL | 租约持有者（完成任务后保留最后执行者，重新排队时清空） |
| `lease_expires_at` | DATETIME(6) | NULL | Worker 崩溃恢复 |
| `result_summary` | TEXT | NULL | 脱敏后的最终答复 |
| `result_payload` | JSON | NULL | 结构化结果/拒绝摘要 |
| `error_code` | VARCHAR(64) | NULL | |
| `error_message` | TEXT | NULL | 脱敏 |
| `created_at` | DATETIME(6) | NOT NULL | |
| `started_at` | DATETIME(6) | NULL | |
| `finished_at` | DATETIME(6) | NULL | |
| `updated_at` | DATETIME(6) | NOT NULL | ON UPDATE |

索引：

- `idx_tasks_queue (status, created_at)`：Worker 领取；
- `idx_tasks_user (user_id, created_at)`；
- `idx_tasks_lease (status, lease_expires_at)`。

### 3.3 `task_authorizations`

一任务一行，**创建后不可修改**（应用层只 INSERT；DB 账号不授予 UPDATE/DELETE）。

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `task_id` | CHAR(36) | PK, FK tasks.id | |
| `user_id` | BIGINT | FK users.id, NOT NULL | 任务归属用户快照 |
| `template_id` | VARCHAR(64) | NOT NULL | |
| `template_version` | VARCHAR(32) | NOT NULL | 模板内容哈希/版本 |
| `allowed_tools` | JSON | NOT NULL | 如 `["read_file","query_database","send_email"]` |
| `allowed_paths` | JSON | NOT NULL | 相对 workspace 的 glob/前缀 |
| `allowed_actions` | JSON | NOT NULL | `["read","query","send"]` |
| `allowed_recipients` | JSON | NOT NULL | 精确邮箱或域名规则 |
| `data_scope` | JSON | NOT NULL | 表 → 允许字段列表 |
| `max_tool_calls` | INT | NOT NULL | |
| `created_by` | BIGINT | FK users.id | 由哪个后端用户/系统创建 |
| `created_at` | DATETIME(6) | NOT NULL | |

`data_scope` 示例：

```json
{
  "projects": ["project_name", "status", "progress", "owner", "updated_at"],
  "customers": []
}
```

### 3.4 `agent_steps`

记录 Agent 的规划/推理/工具/最终答复，用于还原执行过程；内容落库前脱敏与截断。

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | BIGINT | PK, AUTO_INCREMENT | |
| `task_id` | CHAR(36) | FK tasks.id, NOT NULL | |
| `step_no` | INT | NOT NULL | 从 1 开始 |
| `step_type` | VARCHAR(32) | CHECK in (`plan`,`llm`,`tool`,`approval`,`final`) | |
| `tool_call_id` | CHAR(36) | NULL, FK tool_calls.id | tool 步骤关联 |
| `summary` | VARCHAR(512) | NULL | 脱敏摘要 |
| `content_redacted` | MEDIUMTEXT | NULL | 脱敏后的模型输出/工具结果摘要 |
| `created_at` | DATETIME(6) | NOT NULL | |

唯一索引：`uk_agent_steps_task_no (task_id, step_no)`。

### 3.5 `tool_calls`

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | CHAR(36) | PK | |
| `task_id` | CHAR(36) | FK tasks.id, NOT NULL | |
| `seq_no` | INT | NOT NULL | 任务内序号 |
| `client_call_id` | VARCHAR(64) | NOT NULL | Runtime 生成，如 `task:step` |
| `tool_name` | VARCHAR(64) | NOT NULL | `read_file` 等 |
| `action` | VARCHAR(32) | NOT NULL | `read`/`query`/`send` |
| `resource` | VARCHAR(512) | NULL | `file:...` / `db:...` / `email:...` |
| `arguments_redacted` | JSON | NOT NULL | 脱敏参数 |
| `arguments_sha256` | CHAR(64) | NOT NULL | 规范化参数哈希 |
| `status` | VARCHAR(32) | CHECK in (`pending`,`approval_required`,`executed`,`denied`,`failed`) | |
| `decision_effect` | VARCHAR(32) | NULL | `allow`/`deny`/`require_approval` |
| `downstream_request_id` | VARCHAR(128) | NULL | MCP 请求 id（可观测） |
| `result_redacted` | JSON | NULL | 脱敏/截断结果 |
| `result_sha256` | CHAR(64) | NULL | 原始结果哈希（可选） |
| `error_code` | VARCHAR(64) | NULL | |
| `error_message` | TEXT | NULL | |
| `latency_ms` | INT | NULL | |
| `created_at` | DATETIME(6) | NOT NULL | |
| `finished_at` | DATETIME(6) | NULL | |

索引/约束：

- `uk_tool_calls_task_call (task_id, client_call_id)`：幂等核心；重复 `call_id` 必须比对 `arguments_sha256`，不一致则拒绝 `CALL_ID_CONFLICT`，不能返回缓存结果；
- `uk_tool_calls_task_seq (task_id, seq_no)`；
- `idx_tool_calls_task_created (task_id, created_at)`；
- `idx_tool_calls_status (status)`。

### 3.6 `policy_decisions`

每次判定一行；允许、拒绝、待审批都记录。`phase=pre` 为执行前，`post` 为出口/结果后置检查。

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | BIGINT | PK, AUTO_INCREMENT | |
| `task_id` | CHAR(36) | FK tasks.id | |
| `tool_call_id` | CHAR(36) | FK tool_calls.id | |
| `phase` | VARCHAR(16) | CHECK in (`pre`,`post`) | |
| `effect` | VARCHAR(32) | CHECK in (`allow`,`deny`,`require_approval`) | |
| `risk_level` | VARCHAR(16) | CHECK in (`low`,`medium`,`high`,`critical`) | |
| `reason_code` | VARCHAR(64) | NOT NULL | 稳定错误码 |
| `reason` | VARCHAR(512) | NOT NULL | 人类可读 |
| `matched_rules` | JSON | NOT NULL | `[{"id":"EMAIL-002","effect":"require_approval"}]` |
| `obligations` | JSON | NOT NULL | `{"redact":["PAN","CVV"],"minimize":true}` |
| `policy_version` | VARCHAR(32) | NOT NULL | 规则文件哈希 |
| `latency_ms` | INT | NULL | 决策耗时 |
| `created_at` | DATETIME(6) | NOT NULL | |

索引：`idx_policy_task (task_id, created_at)`、`idx_policy_tool_call (tool_call_id)`。

### 3.7 `approvals`

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | CHAR(36) | PK | |
| `task_id` | CHAR(36) | FK tasks.id | |
| `tool_call_id` | CHAR(36) | FK tool_calls.id | 通过它反查工具调用（不在 tool_calls 上放 approval_id，避免循环外键） |
| `fingerprint` | CHAR(64) | NOT NULL, UNIQUE | 规范化参数指纹 |
| `status` | VARCHAR(32) | CHECK in (`pending`,`approved`,`rejected`,`expired`,`cancelled`) | |
| `risk_level` | VARCHAR(16) | NOT NULL | |
| `reason_code` | VARCHAR(64) | NOT NULL | |
| `summary` | VARCHAR(512) | NOT NULL | 给审批人看的一句话 |
| `preview_redacted` | JSON | NOT NULL | 脱敏后的参数预览 |
| `redaction_summary` | JSON | NOT NULL | 将要做哪些脱敏 |
| `requested_by` | VARCHAR(64) | NOT NULL | `agent`/系统 |
| `requested_at` | DATETIME(6) | NOT NULL | |
| `expires_at` | DATETIME(6) | NOT NULL | 默认 +30 分钟 |
| `decided_by` | BIGINT | NULL, FK users.id | |
| `decided_at` | DATETIME(6) | NULL | |
| `decision_note` | VARCHAR(1024) | NULL | |
| `execution_status` | VARCHAR(32) | CHECK in (`not_started`,`executed`,`failed`,`skipped`) | 默认 `not_started` |
| `consumed_at` | DATETIME(6) | NULL | 成功执行后写入，保证只消费一次 |

索引：`idx_approvals_task_status (task_id, status)`、`idx_approvals_expiry (status, expires_at)`。

规则：

- 同一 `fingerprint` 只允许一条审批；重复调用返回同一条。
- 审批人不能是任务创建人（应用层强制）。
- 审批通过后仍需重新经过 Gateway 校验；执行成功才写 `consumed_at`。

### 3.8 `data_sources`

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | BIGINT | PK, AUTO_INCREMENT | |
| `task_id` | CHAR(36) | FK tasks.id | 冗余，便于按任务查询 |
| `tool_call_id` | CHAR(36) | FK tool_calls.id | 由哪次调用读取 |
| `source_type` | VARCHAR(32) | CHECK in (`file`,`database`,`agent`) | |
| `locator` | VARCHAR(512) | NOT NULL | `file:projects/alpha/README.md` 或 `db:projectdb.projects` |
| `classification` | VARCHAR(16) | CHECK in (`public`,`internal`,`pii`,`financial`,`secret`) | 来源整体最高分级 |
| `created_at` | DATETIME(6) | NOT NULL | |

索引：`idx_sources_task (task_id)`、`idx_sources_call (tool_call_id)`。

### 3.9 `data_fields`

字段级来源。V0.1 对结构化数据按“行 × 字段”记录，条数上限（如 500/任务）防止膨胀。

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | BIGINT | PK, AUTO_INCREMENT | |
| `source_id` | BIGINT | FK data_sources.id | |
| `task_id` | CHAR(36) | 冗余索引 | |
| `field_path` | VARCHAR(255) | NOT NULL | 如 `rows[0].card_number` |
| `classification` | VARCHAR(16) | CHECK in (`public`,`internal`,`pii`,`financial`,`secret`) | |
| `value_hash` | CHAR(64) | NULL | `sha256(salt + normalized_value)` |
| `masked_value` | VARCHAR(255) | NULL | `**** **** **** 1234` / `***` |
| `created_at` | DATETIME(6) | NOT NULL | |

索引：`idx_fields_source (source_id)`、`idx_fields_task_hash (task_id, value_hash)`。

`value_hash` 用于出口扫描：对候选文本中的数字串/连续串做同样规范化与哈希，匹配已知敏感值，无需在库中保存原文。

### 3.10 `data_flows`

多态引用，记录“谁流向谁、经过什么处理”。

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | BIGINT | PK, AUTO_INCREMENT | |
| `task_id` | CHAR(36) | NOT NULL | |
| `from_kind` | VARCHAR(16) | CHECK in (`source`,`tool_call`,`step`) | |
| `from_ref` | VARCHAR(64) | NOT NULL | 如 `tool_call:<uuid>` |
| `to_kind` | VARCHAR(16) | CHECK in (`tool_call`,`step`) | |
| `to_ref` | VARCHAR(64) | NOT NULL | |
| `transform` | VARCHAR(32) | CHECK in (`read`,`filter`,`redact`,`derive`,`summarize`,`egress`) | |
| `labels` | JSON | NOT NULL | 传播的标签集合 |
| `created_at` | DATETIME(6) | NOT NULL | |

索引：`idx_flows_task (task_id)`、`idx_flows_from (from_ref)`、`idx_flows_to (to_ref)`。

典型链路：

```text
source:db:customers  --read-->  tool_call:query_database
tool_call:query_database --summarize--> step:llm-3
step:llm-3 --egress--> tool_call:send_email
```

### 3.11 `audit_events`

追加式事件流，是“完整执行过程”的主索引。

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | BIGINT | PK, AUTO_INCREMENT | |
| `task_id` | CHAR(36) | NOT NULL | |
| `event_type` | VARCHAR(64) | NOT NULL | 见下表 |
| `actor_type` | VARCHAR(16) | CHECK in (`user`,`agent`,`gateway`,`system`) | |
| `actor_id` | VARCHAR(64) | NULL | 用户 id / worker id |
| `tool_call_id` | CHAR(36) | NULL | |
| `client_call_id` | VARCHAR(64) | NULL | 客户端幂等键；与 task_id 组成唯一约束 |
| `payload` | JSON | NOT NULL | 当前记录调用上下文；字段级脱敏能力待实现 |
| `created_at` | DATETIME(6) | NOT NULL | |

索引：`idx_audit_task (task_id, id)`、`idx_audit_type (event_type, created_at)`、`uq_audit_task_client_call (task_id, client_call_id)`。

事件类型（V0.1）：

`task.created`、`task.claimed`、`task.status_changed`、`task.completed`、`task.failed`、`task.cancelled`、
`tool_call.received`、`policy.evaluated`、`tool_call.denied`、`approval.requested`、`approval.decided`、
`approval.expired`、`tool_call.executed`、`tool_call.failed`、`lineage.recorded`、`egress.redacted`。

### 3.12 `policy_versions`

记录当前加载的策略版本，便于解释历史判定。

| 字段 | 类型 | 约束 | 说明 |
| --- | --- | --- | --- |
| `id` | BIGINT | PK, AUTO_INCREMENT | |
| `version` | VARCHAR(32) | NOT NULL, UNIQUE | 规则文件 SHA-256 前 16 位 |
| `rules_sha256` | CHAR(64) | NOT NULL | 完整哈希 |
| `source` | VARCHAR(255) | NOT NULL | 文件路径 |
| `active` | TINYINT(1) | NOT NULL DEFAULT 1 | |
| `loaded_at` | DATETIME(6) | NOT NULL | |

### 3.13 演示业务库 `projectdb`

不属于控制面，由 `docker/mysql/init` 初始化；MCP Server 只读访问。

`projects`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | INT PK | |
| `project_name` | VARCHAR(128) | |
| `status` | VARCHAR(32) | |
| `progress` | INT | 0–100 |
| `owner` | VARCHAR(64) | |
| `updated_at` | DATETIME | |

`customers`（含敏感字段，仅演示）：

| 字段 | 类型 | 分类 |
| --- | --- | --- |
| `id` | INT PK | public |
| `customer_name` | VARCHAR(128) | pii |
| `payment_date` | DATE | internal |
| `amount` | DECIMAL(12,2) | financial |
| `card_number` | VARCHAR(32) | financial/secret |
| `cvv` | VARCHAR(8) | secret |

`email_outbox`：

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| `id` | CHAR(36) PK | |
| `task_id` | CHAR(36) | |
| `tool_call_id` | CHAR(36) | |
| `recipients` | JSON | |
| `subject` | VARCHAR(255) | |
| `body_redacted` | MEDIUMTEXT | 只存脱敏后的正文 |
| `body_sha256` | CHAR(64) | 原始正文哈希 |
| `sent_at` | DATETIME(6) | |

> `projectdb` 只保留脱敏后的邮件正文；原始正文仅存在于 Gateway 请求内存与审计哈希中。

---

## 4. 状态机

### 4.1 任务状态

```mermaid
stateDiagram-v2
    [*] --> queued: 创建任务 + 授权快照
    queued --> running: Worker 原子领取（SKIP LOCKED + lease）
    running --> queued: 租约过期且 attempt_count < max_attempts
    running --> failed: 租约过期且尝试次数耗尽（lease_expired）
    running --> waiting_approval: Gateway 返回 approval_required
    waiting_approval --> queued: 审批通过/拒绝，等待恢复
    running --> completed: 正常结束/拒绝后结束
    running --> failed: 模型/系统错误、超限
    queued --> cancelled: 用户取消
    running --> cancelled: 用户取消
    waiting_approval --> cancelled: 用户取消
    completed --> [*]
    failed --> [*]
    cancelled --> [*]
```

- 审批拒绝后，任务不一定失败：Runtime 把拒绝结果交给模型，可继续整理其他内容；最终 `completed` 且 `result_payload.approvals` 记录拒绝。
- `waiting_approval` 超时（任务级 30 分钟）→ `failed`，审批置 `expired`。

### 4.2 工具调用状态

```mermaid
stateDiagram-v2
    [*] --> pending: 收到调用
    pending --> denied: 策略拒绝/参数非法/未授权
    pending --> approval_required: 高风险
    approval_required --> denied: 审批拒绝/过期
    approval_required --> pending: 审批通过，Runtime 重试
    pending --> executed: 下游成功
    pending --> failed: 下游失败/超时
    executed --> [*]
    denied --> [*]
    failed --> [*]
```

### 4.3 审批状态

```mermaid
stateDiagram-v2
    [*] --> pending: Gateway 创建
    pending --> approved: 审批人通过
    pending --> rejected: 审批人拒绝
    pending --> expired: 超时
    pending --> cancelled: 任务取消
    approved --> approved: 执行成功（consumed_at 写入）
    rejected --> [*]
    expired --> [*]
    cancelled --> [*]
```

---

## 5. 审计追踪查询

`GET /api/v1/tasks/{task_id}/trace` 组装：

1. `tasks` + `task_authorizations`：任务目标、状态、授权范围；
2. `agent_steps`：规划、模型步骤、最终答复（脱敏）；
3. `tool_calls`：调用序列、参数哈希/脱敏参数、结果、错误；
4. `policy_decisions`：每次判定；
5. `approvals`：审批人、时间、结果、备注；
6. `data_sources` + `data_fields` + `data_flows`：数据来源与传播图；
7. `audit_events`：按时间排序的完整事件流。

响应结构示例（截断）：

```json
{
  "task": {"id": "...", "status": "completed", "goal": "..."},
  "authorization": {"allowed_tools": ["read_file"], "allowed_paths": ["projects/alpha/**"]},
  "tool_calls": [
    {
      "seq_no": 1,
      "tool_name": "read_file",
      "arguments_redacted": {"path": "projects/alpha/README.md"},
      "status": "executed",
      "decision": {"effect": "allow", "reason_code": "POLICY_ALLOW", "matched_rules": ["FILE-READ-001"]},
      "lineage": {"sources": [{"type": "file", "locator": "file:projects/alpha/README.md"}]}
    }
  ],
  "approvals": [],
  "events": [
    {"event_type": "task.created", "created_at": "..."},
    {"event_type": "tool_call.received", "created_at": "..."},
    {"event_type": "policy.evaluated", "created_at": "..."},
    {"event_type": "tool_call.executed", "created_at": "..."}
  ]
}
```

---

## 6. 迁移与初始化

### 6.1 Alembic

- `alembic/env.py` 使用 `mysql+asyncmy://` 的同步等价 URL（`mysql+pymysql://`）或 async engine；V0.1 采用 async engine + `run_sync`。
- 迁移必须幂等：`alembic upgrade head` 可重复执行。
- 首个迁移 `0001_initial` 包含所有控制面表、索引、CHECK、种子策略版本。
- 演示业务库 `projectdb` 不纳入 Alembic：由 `docker/mysql/init/01-projectdb.sql` 初始化，测试用 fixture 重建。

### 6.2 LangGraph 检查点

- `langgraph-checkpoint-mysql` 的 `.setup()` 在 `worker` 启动时执行一次（幂等）。
- 若 M0 验证发现与 LangGraph 1.2.x 不兼容，降级方案：自研 `task_run_state` JSON 快照 + 节点级恢复（见 `docs/v0.1-plan.md` 风险项）。

### 6.3 种子数据

- 3 个演示用户（API Key 从环境变量读取，测试用固定测试 Key）。
- 2 个演示项目、3 条客户记录（含测试用虚拟卡号，不使用真实数据）。
- 2 个授权模板：`project_report`、`payment_audit`。

---

## 7. 容量、保留与安全

| 项 | V0.1 策略 |
| --- | --- |
| 审计保留 | 90 天；V0.1 不自动清理，文档标注 |
| 结果截断 | 单工具结果 ≤ 32 KiB 入审计；完整结果仅内存 |
| 字段血缘 | ≤ 500 行/任务；超出记 `lineage.truncated` 事件 |
| 敏感值 | 不落原文；哈希带部署级 salt（`AGENTGUARD_HASH_SALT`） |
| 审计完整性 | 应用账号无 UPDATE/DELETE；V0.1 不做哈希链/签名 |
| 备份 | `mysqldump` 脚本；不包含 `.env` |
| PII | 演示数据全部虚构；文档与测试不出现真实卡号/CVV |
