# AgentGuard

[![CI](https://github.com/mcj119182-svg/AgentGuard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mcj119182-svg/AgentGuard/actions/workflows/ci.yml)

**面向 MCP Agent 的运行时权限控制原型**  
Runtime Security Gateway for MCP Agents

AgentGuard 是一个独立于 Agent 的后端安全网关原型：任务创建时由服务端生成授权快照；Agent 使用任务级 JWT 访问 MCP Gateway；Gateway 在调用下游 MCP 工具前执行策略检查，并把 allow / deny 结果写入 MySQL 审计表。

> **当前版本边界：** 已实现任务控制面、任务授权快照、MCP 双层认证、两个可运行的 MCP 工具：`call_echo` 演示工具和带目录沙箱的 `read_file`、Gateway 策略拦截、调用额度和 allow/deny 审计。尚未实现完整 Agent 自动执行循环、真实数据库/邮件工具、人工审批工作流、字段脱敏和数据血缘。不要把目标架构图中的规划能力理解为当前已交付功能。

## 已实现的调用闭环

```mermaid
sequenceDiagram
    participant U as API Client
    participant API as FastAPI Control Plane
    participant DB as MySQL 8
    participant A as MCP Client / Agent
    participant GW as MCP Gateway
    participant MCP as Downstream MCP Server

    U->>API: POST /api/v1/tasks (template_id)
    API->>DB: 保存 Task + Authorization Snapshot + task.created
    API-->>U: task_id
    A->>GW: tools/call read_file (task JWT)
    GW->>DB: 读取任务快照 / 策略判定 / 原子额度更新 / 审计
    alt allow
        GW->>MCP: tools/call read_file (internal service token)
        MCP-->>GW: sandboxed file content
        GW-->>A: result
    else deny
        GW-->>A: MCP tool error
    end
```

### 当前功能清单

| 模块 | 已实现内容 | 边界 |
| --- | --- | --- |
| Control Plane | FastAPI、带服务端 salt 的 API Key HMAC-SHA256、启动密钥校验、创建/查询任务 | 无用户注册页面；通过 CLI 创建 API 用户 |
| Authorization | 服务端 YAML 模板、任务授权快照、模板版本哈希、短期任务 JWT 签发 | JWT `aud=gateway`、默认 TTL 900 秒；没有审批修改权限的流程 |
| MCP Gateway | MCP Streamable HTTP、任务 JWT 验证、下游内部 Token | `call_echo` 和 `read_file` 要求客户端 `call_id`；文件读取有 Gateway 授权与下游路径沙箱 |
| Policy Engine | 默认拒绝；工具/动作/路径/收件人/资源字段范围判定 | 路径范围已接入真实 `read_file`；收件人/数据库字段目前仍是策略单元测试 |
| Enforcement | Gateway 在下游请求前调用数据库授权器；拒绝时不转发 | `read_file` 与 `call_echo` |
| Quota | 允许调用时使用带额度条件的原子 SQL 更新 | 拒绝调用会审计，但不消耗成功调用额度 |
| Audit | 任务创建、工具 allow/deny/failed 事件；`GET /tasks/{id}/audit` 按时间升序查询 | 不是完整的调用链/血缘审计平台 |
| Task Lifecycle | `queued → running → completed/failed` 服务层迁移函数 | Worker 尚未实现，当前由未来 Worker 调用迁移函数 |
| API Integration | CORS allowlist 中间件、任务 owner/admin 隔离 | 尚无前端页面 |
| M0 probes | LangGraph interrupt/resume、MySQL lease queue、Mock LLM | 独立技术验证，不是完整 Agent Worker |

## 技术栈

- Python 3.12+
- FastAPI、Pydantic 2
- SQLAlchemy 2 Async、MySQL 8、asyncmy、Alembic
- MCP Python SDK 2.x、Streamable HTTP
- PyJWT、YAML policy templates
- LangGraph（当前仅有 interrupt/resume 技术验证）
- pytest、pytest-asyncio、pytest-cov、Ruff
- Docker Compose、GitHub Actions

## 快速启动（Windows PowerShell）

### 1. 准备环境

需要 Python 3.12、Git 和 Docker Desktop。克隆仓库后进入项目目录：

```powershell
git clone https://github.com/mcj119182-svg/AgentGuard.git
cd AgentGuard
Copy-Item .env.example .env
```

编辑 `.env`：设置 MySQL 用户密码，并把以下密钥替换为随机值：

- `AGENTGUARD_TASK_TOKEN_SECRET`
- `AGENTGUARD_INTERNAL_API_TOKEN`
- `AGENTGUARD_MCP_INTERNAL_TOKEN`
- `AGENTGUARD_HASH_SALT`

可用下面命令生成随机值：

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

四项密钥分别生成，不要复用同一个值，也不要把 `.env` 提交到 Git。

### 2. 启动 MySQL 并安装依赖

```powershell
docker compose up -d mysql
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
pip install -e ".[dev]"
```

### 3. 初始化数据库并创建 API 用户

```powershell
alembic upgrade head
python -m scripts.create_user --username demo --display-name "Demo User" --email demo@example.com
```

命令会生成一次性 API Key。**立即复制保存**，数据库只保存由服务端 `AGENTGUARD_HASH_SALT` 派生的 HMAC-SHA256 哈希，之后无法从数据库还原明文 Key。若你从旧版（未加盐 SHA-256）升级，旧 API Key 不再匹配，需要为现有用户轮换一次：

```powershell
python -m scripts.rotate_api_key --username demo
```

### 4. 启动控制面 API

```powershell
uvicorn app.main:app --reload --port 8000
```

- 健康检查：`http://127.0.0.1:8000/healthz`
- API 文档：`http://127.0.0.1:8000/docs`
- 创建任务：`POST http://127.0.0.1:8000/api/v1/tasks`

请求头 `X-API-Key: <刚刚生成的 API Key>`，请求体示例：

```json
{
  "goal": "Run the protected MCP demo",
  "template_id": "mcp_demo"
}
```

客户端只能提交 `goal` 和 `template_id`，不能自行传入 `allowed_tools` 等授权字段。

### 5. 调用任务令牌与审计接口

任务创建后，Agent 先使用控制面 API 获取短期 Gateway JWT：

```http
GET /api/v1/tasks/{task_id}/token
X-API-Key: <user-api-key>
```

任务所有者或 admin 才能签发；响应包含 `access_token`、`token_type` 和 `expires_in`。审计记录通过 `GET /api/v1/tasks/{task_id}/audit` 获取，同样执行 owner/admin 校验，并按 `created_at, id` 升序返回。

### 6. 运行完整 MCP 安全演示

保持 MySQL 运行，在另一个 PowerShell 窗口执行：

```powershell
.\.venv\Scripts\Activate.ps1
python -m scripts.run_mcp_demo --username demo
```

演示脚本会创建 `project_report` 任务，启动下游 MCP Server 和带数据库策略检查的 Gateway，使用任务 JWT 读取授权目录中的 `projects/alpha/README.md`，最后打印文件结果和审计事件。默认使用 Mock/本地工具，不需要真实 LLM API Key。

如果要调整端口，修改 `.env` 中的 `AGENTGUARD_GATEWAY_URL` 和 `AGENTGUARD_DOWNSTREAM_MCP_URL`，二者必须使用不同的 localhost 端口并以 `/mcp` 结尾。

## 测试与验证

安装完整依赖并启动独立 MySQL 测试库后：

```powershell
$env:AGENTGUARD_TEST_DATABASE_URL = "mysql+asyncmy://agentguard:密码@127.0.0.1:3307/agentguard_test"
pytest tests -v --cov --cov-report=term-missing
ruff check .
ruff format --check .
```

测试覆盖包括策略默认拒绝、路径穿越、收件人/字段范围、调用额度、客户端 call_id 幂等拒绝、API Key salt、任务状态迁移和审计记录。MCP 集成测试需要 `httpx2`、MCP SDK 和 MySQL；M1 API 集成测试需要配置 `AGENTGUARD_TEST_DATABASE_URL`。

**本次独立环境验证记录：** `python -m compileall -q .` 通过；`python -m pytest -o addopts='' -q` 为 46 passed、8 skipped。跳过原因为当前环境缺少 `httpx2`（MCP 测试）以及未配置 `AGENTGUARD_TEST_DATABASE_URL`（MySQL API 集成测试）。因此 API + MySQL + MCP 的完整运行时链路仍需在本机环境完成最终验收，不能把这些跳过项计作通过。

## 目录结构

```text
app/                  FastAPI 控制面、认证、任务 API、数据库模型
security/policy/      强类型策略判定、稳定错误码与数据库授权服务
security/permissions/ 路径规范化与权限基础工具
m0/                   MCP Gateway / 下游 Server、JWT、LangGraph 与队列技术验证
config/               后端授权模板
scripts/              API 用户初始化与端到端 MCP 演示
migrations/           Alembic 数据库迁移
tests/                unit / security / integration / m0 / m1
docs/                 架构、数据模型、接口与开发计划
```

## 下一阶段（未实现）

1. 将 `query_database`、`send_email` 等真实工具接入 MCP Server，并把资源/字段/收件人参数完整传入 Gateway Policy Engine。
2. 实现 Agent Runtime 的工具选择、调用、结果回填与任务终止循环。
3. 增加人工审批、参数指纹绑定和恢复后重新校验。
4. 增加字段级数据最小化、敏感数据脱敏和数据血缘。
5. 扩展完整 trace / policy decision 查询、部署隔离和安全回归测试。

## License

MIT
