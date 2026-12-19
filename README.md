# AgentGuard

[![CI](https://github.com/mcj119182-svg/AgentGuard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mcj119182-svg/AgentGuard/actions/workflows/ci.yml)

**面向 MCP Agent 的运行时权限控制原型**  
Runtime Security Gateway for MCP Agents

AgentGuard 是一个独立于 Agent 的后端安全网关原型：任务创建时由服务端生成授权快照；后台 Worker 使用任务级 JWT 调用 MCP Gateway；Gateway 在调用下游 MCP 工具前执行策略检查、额度控制和 allow / deny / failed 审计，Worker 再把执行结果或失败原因写入 MySQL。

> **当前版本边界：** 已实现任务控制面、任务授权快照、MCP 双层认证、两个可运行的 MCP 工具（`call_echo` 演示工具和带目录沙箱的 `read_file`）、Gateway 策略拦截、调用额度和审计、后台 Worker 执行闭环和 Vue3 任务控制台。尚未实现真实大模型规划、LangGraph Worker、真实数据库/邮件工具、人工审批工作流、字段脱敏和数据血缘。Worker 每次只执行任务中明确配置的一个工具，不做 Agent 自主规划。

## 已实现的调用闭环

```mermaid
sequenceDiagram
    participant U as Vue3 / API Client
    participant API as FastAPI Control Plane
    participant DB as MySQL 8
    participant W as Background Worker
    participant GW as MCP Gateway
    participant MCP as Downstream MCP Server

    U->>API: POST /api/v1/tasks (goal, template_id, execution_config?)
    API->>DB: 保存 Task + Authorization Snapshot + task.created
    API-->>U: task_id / status=queued
    loop Worker 轮询
        W->>DB: recover_expired_leases()
        W->>DB: SELECT queued FOR UPDATE SKIP LOCKED
        W->>DB: mark_running + worker_id + lease_expires_at + attempt_count
    end
    W->>DB: 读取任务和授权快照，使用任务 owner 调用 issue_task_token()
    W->>GW: tools/call call_echo/read_file (任务 JWT + call_id)
    GW->>DB: 校验任务快照 / 策略 / 原子额度更新 / 审计
    alt allow
        GW->>MCP: tools/call (internal service token)
        MCP-->>GW: structured result
        GW-->>W: MCP CallToolResult
        W->>DB: mark_completed(result_summary, result_payload)
    else deny / failure
        GW-->>W: 工具错误（含稳定 reason_code）
        W->>DB: mark_failed(error_code, error_message)
    end
    U->>API: GET /api/v1/tasks/{id} 轮询
    API-->>U: status / tool_call_count / result_payload / error_message
```

### 当前功能清单

| 模块 | 已实现内容 | 边界 |
| --- | --- | --- |
| Control Plane | FastAPI、带服务端 salt 的 API Key HMAC-SHA256、启动密钥校验、创建/查询任务、任务审计 | 无用户注册页面；通过 CLI 创建 API 用户 |
| Authorization | 服务端 YAML 模板、任务授权快照、模板版本哈希、短期任务 JWT 签发 | JWT `aud=gateway`、默认 TTL 900 秒；没有审批修改权限的流程 |
| Task Execution Config | 任务保存 `execution_config`（工具名 + 参数）；支持 `call_echo`、`read_file`；旧客户端可省略 | 每次仅一个工具调用；不接真实 LLM，不做自主规划 |
| Worker | MySQL 轮询、原子领取、`mark_running`、租约心跳、通过现有 MCP Gateway 调用工具、结果/失败持久化、优雅关闭、租约过期恢复 | 单进程串行处理；仅故障恢复重试，显式业务失败不自动重试 |
| MCP Gateway | MCP Streamable HTTP、任务 JWT 验证、下游内部 Token、策略拒绝原因透传 | `call_echo` 和 `read_file` 要求客户端 `call_id`；文件读取有 Gateway 授权与下游路径沙箱 |
| Policy Engine | 默认拒绝；工具/动作/路径/收件人/资源字段范围判定 | 路径范围已接入真实 `read_file`；收件人/数据库字段目前仍是策略单元测试 |
| Enforcement | Gateway 在下游请求前调用数据库授权器；拒绝时不转发 | `read_file` 与 `call_echo` |
| Quota | 允许调用时使用带额度条件的原子 SQL 更新 | 拒绝调用会审计，但不消耗成功调用额度 |
| Audit | 任务创建、running/completed/failed/requeued、工具 allow/deny/failed 事件；`GET /tasks/{id}/audit` 按时间升序查询 | 不是完整的调用链/血缘审计平台；审计仍只由现有 Gateway/任务服务写入 |
| Vue3 Console | 创建任务、后端状态轮询、任务详情、授权快照、审计时间线、执行配置、失败原因、工具调用次数和结构化结果展示 | 仅展示当前浏览器创建并保存在本地的任务记录；本轮没有新增前端测试框架 |
| MCP 部署入口 | `m0.gateway_service` / `m0.downstream_service` 复用现有安全工厂；Compose 可独立启动 gateway / mcp-server / worker | 原仓库 Compose 只有 MySQL；入口只装配现有工厂，不重写安全逻辑 |

## 后台 Worker

### 执行流程

1. `app.worker` 独立进程启动后循环执行 `process_next()`；每轮先调用任务服务层的 `recover_expired_leases()`，再尝试领取任务。
2. `claim_next_task()` 在 MySQL 事务里用 `SELECT ... FOR UPDATE SKIP LOCKED` 锁定最早的 `queued` 任务，并调用现有 `mark_running()` 写入 `running` 和 `task.running` 审计；同一事务设置 `worker_id`、`lease_expires_at` 并递增 `attempt_count`，提交后才开始执行。
3. Worker 读取任务的 `execution_config`，加载任务 owner，通过现有 `issue_task_token()` 为该任务签发新的短期 JWT（`aud=gateway`、`task_id` 为该任务 ID），不伪造 token，也不复用其他任务的 token。
4. Worker 使用现有 `m0.client.open_client()` 连接 `AGENTGUARD_GATEWAY_URL`，调用 `call_echo` 或 `read_file`，参数中附带稳定的 `call_id = worker:{task_id}`；Gateway 继续独立执行 JWT 校验、Policy 权限校验、额度原子扣减和审计。
5. 执行期间后台心跳任务每隔 `AGENTGUARD_WORKER_HEARTBEAT_INTERVAL_SECONDS` 调用 `renew_lease()` 续租；心跳只有在任务仍是 `running`、`worker_id` 匹配且租约尚未过期时才成功。
6. 成功时调用现有 `mark_completed()` 保存 `result_summary`（截断后的 JSON 文本）和 `result_payload`（完整结构化工具结果）；失败时调用 `mark_failed()` 保存稳定 `error_code` 和 `error_message`。两个迁移函数都接收 `worker_id` 做围栏校验：worker 身份不匹配或租约已过期时拒绝写入，旧 Worker 不能覆盖新持有者的状态。
7. `tool_call_count` 由现有 Gateway 授权逻辑原子递增；Worker 不重复计数，也不复制 Policy Engine。

### 执行配置

`Task` 原先没有工具名或参数。本次新增最小配置 `execution_config`：

```json
{
  "tool_name": "call_echo",
  "arguments": {"text": "hello"}
}
```

或：

```json
{
  "tool_name": "read_file",
  "arguments": {"path": "projects/alpha/README.md"}
}
```

`POST /api/v1/tasks` 的 `execution_config` 为可选字段；出现未知工具、缺失/多余参数（包括客户端自行传 `call_id`）时返回 422。为保持旧 API 客户端兼容，省略该字段时服务端按模板生成确定性的默认配置：

- `mcp_demo` → `call_echo`，`text` 为任务 `goal` 原文（最长 4000 字符）；
- `project_report` → `read_file`，`path` 为 `projects/alpha/README.md`；
- `payment_audit` → 当前没有已接入 Worker 的工具，Worker 会以 `execution_config_missing` 失败，不伪造成功结果。

Vue3 新建任务页面复用原有 goal + 模板表单；选择模板后页面会显示该模板的默认执行说明，Worker 会自动执行对应工具。API 调用方仍可显式传入 `execution_config`。

### 异常处理与恢复

- **Worker 异常退出 / 租约过期**：领取时 `attempt_count` 已递增。任意 Worker 每轮调用 `recover_expired_leases()` 锁定 `running` 且 `lease_expires_at < now` 的任务：未达到 `AGENTGUARD_WORKER_MAX_ATTEMPTS` 时通过任务服务层重新排队（`task.requeued` 审计，清空 `worker_id` 和租约），否则经 `mark_failed()` 置为 `failed`，`error_code=lease_expired`。
- **Gateway 暂时不可用 / 超时**：Worker 将任务置为 `failed`，`error_code` 为 `gateway_unavailable` / `gateway_timeout`，不自动重试（避免故障期间忙循环）；用户可重新创建任务。
- **MCP Server 调用失败 / 策略拒绝**：Gateway 仍写入原有 `tool.call.failed` 或 `tool.call.denied` 审计并把稳定原因码作为工具错误返回；Worker 保存对应 `error_code`（例如 `tool_not_allowed`、`invalid_path`、`downstream_failed`、`tool_call_limit_exceeded`、`duplicate_call_id`）和失败说明，任务为 `failed`。
- **JWT 过期**：每次执行尝试都重新签发任务 JWT；若签发后仍因 TTL 配置等原因被 Gateway 拒绝，Worker 记录 `gateway_auth_failed`（或传输层 `gateway_error`），任务 `failed`，不调用下游。
- **优雅关闭**：SIGINT/SIGTERM 只设置停止事件，不再领取新任务，但等待当前已领取任务完成并持久化；Compose 为 Worker 设置 `stop_grace_period: 60s`（大于默认执行超时 45s）。强制 kill -9 或超过宽限期会走租约过期恢复。
- **配置并发**：心跳间隔必须小于租约时长；默认租约 60s、心跳 15s、执行超时 45s、最大尝试次数 3，均可由环境变量调整。

### exactly-once 边界（必须明确）

任务领取锁和租约只解决“谁有权领取/写回任务状态”，**不等于外部操作 exactly-once**。Gateway 现有的 `(task_id, client_call_id)` 唯一约束与重复检查让同一个 Worker `call_id` 的下游调用至多执行一次：如果 Worker 在 Gateway 已记录 allow（或下游已执行）之后、保存任务结果之前崩溃，租约恢复后的新 Worker 仍使用同一 `call_id`，Gateway 会拒绝为 `duplicate_call_id`，下游不会被再次调用；此时任务会被标记为 `failed`，原始成功结果无法找回，需要人工核对/补偿。反过来，如果 Worker 在 Gateway allow 审计提交前崩溃，重试可以正常执行一次。心跳长时间失效导致租约被其他 Worker 回收时，也可能出现两个 Worker 重叠的窗口，稳定 `call_id` 仍由 Gateway 唯一约束兜底防止同一调用重复到达下游，但这不是通用的分布式 exactly-once 保证；对真实有副作用的外部工具仍需要下游自身的幂等键与对账机制。

## 技术栈

- Python 3.12+
- FastAPI、Pydantic 2
- SQLAlchemy 2 Async、MySQL 8、asyncmy、Alembic
- MCP Python SDK 2.x、Streamable HTTP
- PyJWT、YAML policy templates
- Vue3、TypeScript、Vite、Element Plus、Pinia
- LangGraph（仍只保留 M0 独立技术验证，不接入 Worker）
- pytest、pytest-asyncio、pytest-cov、Ruff
- Docker Compose、GitHub Actions

## 本地启动与验收（Windows PowerShell）

### 0. 一键启动脚本（Windows）

项目根目录的 `start-dev.bat` 会依次拉起完整演示所需的全部组件：MySQL 容器 → Gateway / MCP Server / Worker 容器 → Alembic 迁移 → 宿主机 FastAPI（8000）→ 宿主机 Vite（5173），最后打开前端页面。首次运行前仍需按下面的步骤 1 先创建并填好 `.env` 与 API 用户。

```bat
start-dev.bat
```

脚本会检查 MySQL 与容器健康状态；若 Gateway / MCP Server / Worker 启动失败会给出手动排查命令。Worker 的执行日志用 `docker compose logs -f worker` 查看。下面的手动步骤说明每个组件的职责，便于排查问题。

### 1. 准备环境

需要 Python 3.12+、Git、Node.js 20.19+ 和 Docker Desktop。克隆仓库后进入项目目录：

```powershell
Copy-Item .env.example .env
```

编辑 `.env`：设置 MySQL 用户密码，并把以下密钥替换为互不相同的随机值：

- `AGENTGUARD_TASK_TOKEN_SECRET`
- `AGENTGUARD_INTERNAL_API_TOKEN`
- `AGENTGUARD_MCP_INTERNAL_TOKEN`
- `AGENTGUARD_HASH_SALT`

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

### 2. 启动 MySQL、安装依赖并迁移

```powershell
docker compose up -d mysql
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
pip install -e ".[dev]"
alembic upgrade head
python -m scripts.create_user --username demo --display-name "Demo User" --email demo@example.com
```

记下命令输出的一次性 API Key。Alembic 0003 会为 `tasks` 增加 `execution_config`、`result_payload`、`attempt_count` 和租约索引；旧版本任务在 `execution_config` 为空时会明确失败为 `execution_config_missing`。

### 3. 启动 API、Compose 中的 Gateway / MCP Server / Worker 和前端

在三个终端分别运行：

```powershell
# 终端 A：FastAPI 控制面（本地 8000，供 Vite 代理访问）
uvicorn app.main:app --reload --port 8000
```

```powershell
# 终端 B：Compose 内构建并启动 gateway、mcp-server、worker；worker 会等待 mysql/gateway 健康
docker compose up -d --build gateway mcp-server worker
docker compose ps
docker compose logs -f worker
```

`docker compose up -d --build worker` 也会自动启动其 `depends_on` 的 mysql、mcp-server 和 gateway；单独停止/启动 Worker 用：

```powershell
docker compose stop worker
docker compose start worker
docker compose restart worker
```

```powershell
# 终端 C：Vue3 开发服务器
cd frontend
npm ci
npm run dev
```

打开 `http://localhost:5173/login`，输入刚才创建的 API Key。说明：Compose 中 Worker/Gateway 使用 `mysql:3306` 与 `http://gateway:8081/mcp`，通过 Compose 环境变量覆盖 `.env` 里的宿主机地址；宿主机上的 FastAPI 与 Vite 继续使用 `.env` 的 `127.0.0.1:3307` 和 `127.0.0.1:8000`。Worker 不在 FastAPI 进程内。

### 4. 在 Vue 页面创建任务并观察结果

1. 打开“我的任务”，点击“新建任务”。
2. 选择“MCP 演示（`mcp_demo`）”，任务目标填 `hello AgentGuard`，创建后列表先显示 `queued`（排队中）。
3. Worker 领取后列表自动轮询为 `running`（运行中），完成后为 `completed`（已完成）；点击“查看详情”。
4. 详情页“任务概览”显示执行工具 `call_echo`、执行尝试次数、调用次数 `tool_call_count / max_tool_calls`；“工具执行结果”显示 Worker 通过 Gateway 获取并持久化的结构化结果（包含 `task_id`、`subject`、`downstream.echo`）；“审计时间线”包含 `task.created`、`task.running`、`tool.call.allowed`、`task.completed`。
5. 选择“项目报告（`project_report`）”，目标任意，Worker 默认通过 Gateway 调用 `read_file` 读取 `projects/alpha/README.md`，详情页“工具执行结果”显示文件内容，调用次数仍为 1。
6. 失败验证：选择“支付审计（`payment_audit`）”会以 `execution_config_missing` 失败；或者通过 API 用 `mcp_demo` 模板显式提交不允许的 `read_file` 配置，任务会显示 `failed`、错误码 `tool_not_allowed` 和失败原因，且下游没有收到读取调用。开启浏览器开发者工具可看到列表/详情只在 `queued/running` 时自动轮询。

### 5. 显式 API 执行配置示例

请求头 `X-API-Key: <API Key>`：

```json
{
  "goal": "Run the protected MCP echo demo",
  "template_id": "mcp_demo",
  "execution_config": {
    "tool_name": "call_echo",
    "arguments": {"text": "hello from AgentGuard"}
  }
}
```

```http
GET /api/v1/tasks/{task_id}
X-API-Key: <API Key>
```

任务详情响应新增 `attempt_count`、`execution_config`、`result_payload`、`error_message`；原有字段与 `/token`、`/audit` 接口保持兼容。`GET /api/v1/tasks/{task_id}/token` 仍可供人工调试，Worker 不调用该 HTTP 接口，而是直接复用同一服务层 `issue_task_token()`。

### 6. 独立 MCP 演示脚本（兼容保留）

```powershell
python -m scripts.run_mcp_demo --username demo
```

脚本仍会独立启动下游 MCP Server 和 Gateway，直接使用任务 JWT 读取 `projects/alpha/README.md` 并打印审计事件；它会把该演示任务标记为 `running`（不持有可回收租约），因此即使后台 Worker 同时运行也不会抢走这个由脚本驱动的任务。端口使用 `.env` 中的 `AGENTGUARD_GATEWAY_URL` / `AGENTGUARD_DOWNSTREAM_MCP_URL`（默认 8081/8082）。

## 测试与验证

### 测试分层

- **纯单元测试**（`tests/worker/unit`，无数据库、无 MCP、无网络）：执行配置校验与默认值、稳定 `call_id`、错误分类、结果摘要截断、心跳配置校验。
- **集成测试**（`tests/worker/integration` + `tests/m1`，真实 MySQL 8）：任务创建/查询 API 执行配置契约、Worker 自动领取、`queued → running → completed/failed`、错误持久化已由上述真实链路覆盖；租约过期恢复、多 Worker 并发、Gateway 不可用等。
- **真实 MCP 联调**（带 `real_mcp` 标记，真实 MySQL + 真实 Gateway + 真实下游 MCP Server，使用真实 `mcp` SDK / Streamable HTTP）：`call_echo`、`read_file`、策略拒绝不触发下游、双 Worker 并发、租约恢复、工具成功后崩溃不重复下游、JWT 过期、优雅关闭。它们**不是** Mock 测试。
- 保留原有 `tests/m0`（MCP、Policy、MySQL 队列/LangGraph 探针）、`tests/m1`（API）、`tests/security` 策略/任务迁移测试。

```powershell
pytest -q
pytest -m unit -q
pytest -m "integration and real_mcp" -q
pytest -m "integration and not real_mcp" -q
ruff check .
ruff format --check .
cd frontend
npm run type-check
npm run build
```

GitHub Actions 的 `test` job 在真实 MySQL 8 service 上运行全部 pytest；`frontend` job 执行 `npm ci`、`npm run type-check`、`npm run build`。Windows 本机若当前账户缺少创建符号链接的权限，`tests/security/test_workspace.py::test_rejects_symlink_escape` 会以明确原因跳过，Linux CI 会真正执行该安全回归。

## 目录结构

```text
app/                  FastAPI 控制面、认证、任务 API、数据库模型、任务服务
app/worker/           独立后台 Worker：轮询、领取、租约心跳、Gateway 调用、结果持久化
app/services/         execution_config、task_service、token_service、template_service
security/policy/      强类型策略判定、稳定错误码与数据库授权服务
m0/                   MCP Gateway / 下游 Server、JWT、MCP Client、独立服务入口
migrations/           Alembic 数据库迁移（0003 为 Worker 任务执行字段）
scripts/              API 用户初始化与端到端 MCP 演示
frontend/             Vue3 + TypeScript + Vite + Element Plus 控制台
tests/                unit / security / integration / m0 / m1 / worker(unit|integration)
docs/                 架构、数据模型、接口与开发计划
```

## 尚未解决与当前边界

1. 不接入 DeepSeek、OpenAI 等真实大模型，不实现 Agent 自主规划；Worker 只执行一个明确的工具调用。
2. 不新增 `query_database`、`send_email` 等工具；`payment_audit` 模板当前没有可执行工具。
3. 不引入 Kafka/RabbitMQ；队列仍是 MySQL 任务表 + 行锁 + 租约。
4. 不对显式执行失败自动重试；只有 Worker 租约过期的任务会按 `attempt_count` 重新排队，达到上限后失败。
5. 外部操作不保证 exactly-once，详见上文“exactly-once 边界”；需要真实副作用工具时必须在工具侧增加幂等与人工对账。
6. 无审批工作流、字段脱敏、数据血缘、完整 trace/取消接口；这些仍属于后续规划。
7. Worker 结果保存为 JSON 原始结构化工具结果；`result_summary` 仅保存最多 4000 字符的摘要。文件读取最多 1 MiB，超大结果需要后续单独的存储/脱敏策略。

## License

MIT
