# AgentGuard Worker 最终验收报告

> 本轮日期：2026-12-19。本报告全部结论来自本轮亲自核查与验证，不采信上一轮的口头报告。
> 本轮只做本地修改与验证，**未推送 GitHub、未创建提交**。

---

## 0. 接手时的真实状态（与上一轮报告的差异）

上一轮报告称"Docker Compose 构建和启动未完成，卡在拉取 `docker/dockerfile:1`"。本轮核查发现实际情况已不同：

| 项目 | 上一轮报告 | 本轮实测 |
| --- | --- | --- |
| Dockerfile syntax 指令 | 准备移除 | **已移除**（首行直接 `FROM python:3.12-slim`） |
| `agentguard:local` 镜像 | 未构建 | **已构建成功**（487MB，2026-12-19 11:58） |
| 4 个容器 | 未启动 | **均已运行且健康**（mysql/gateway/mcp-server healthy） |
| Alembic 迁移 | 0003 待执行 | **已到 0003 (head)** |
| 未提交改动 | 存在 | **确实存在**（22 个 M + 6 个新增路径），本轮未覆盖 |

镜像内代码与本地工作区哈希完全一致（runner.py / servers.py / task_service.py / execution_config.py 逐文件 md5 相同），确认镜像是最新代码，现存栈可信。

---

## 1. 本轮实际修改的文件

| 文件 | 修改内容 | 原因 |
| --- | --- | --- |
| `start-dev.bat` | 增加 Gateway/MCP Server/Worker 容器启动步骤 + Alembic 迁移步骤 + 失败处理标签；步骤编号 4→6 | **真实缺陷**：原脚本只启动 MySQL/API/Vite，不启动 Worker。用户按脚本启动后创建任务会永远停在 `queued`，无法演示完整链路 |
| `README.md` | 新增"0. 一键启动脚本"小节，说明 `start-dev.bat` 会拉起完整执行链 | 文档与真实实现保持一致；此前 README 未提及该脚本 |

其余大量 `M`/`??` 文件均为上一轮遗留的未提交改动，本轮**未改动、未提交、未推送**。

---

## 2. 每个问题的原因和修复方案

### 问题 A：一键启动脚本无法跑通完整业务链路（已修复）
- **现象**：`start-dev.bat` 执行后只有 MySQL(3307)、API(8000)、Vite(5173)，没有 Gateway/MCP Server/Worker。
- **原因**：脚本第 2 步只 `docker compose up -d mysql`，从未拉起执行面容器。README 里手动步骤（终端 B）才有 `docker compose up -d --build gateway mcp-server worker`，但脚本用户不会执行它。
- **修复**：脚本在 MySQL 之后增加 `docker compose up -d --build gateway mcp-server worker`，随后 `docker compose exec -T worker alembic upgrade head` 初始化库结构，再启动 API/Vite。已实测迁移命令可用（exit=0，current=0003）。

### 问题 B：端到端首次验证失败 `execution_config_missing`（环境问题，非代码缺陷）
- **现象**：首次通过 API 创建 `mcp_demo` 任务失败，库里 `execution_config=NULL`。
- **原因**：宿主机 8000 端口跑的是上一位 AI 在 **11:35** 启动的旧 uvicorn 进程，而 `execution_config.py` 等代码在 **11:47–11:51** 才修改/新增。旧进程 loaded 的是旧代码，创建任务时不会生成默认执行配置。
- **处置**：停止陈旧进程（PID 440），用当前代码在 8000 重启 API。**重启后端到端立即通过**。代码本身无缺陷（本地直接调用 `default_execution_config('mcp_demo',...)` 返回正确的 `call_echo` 配置）。

### 修正一个接手时的判断
接手报告曾建议"给 compose 补 API 服务"。核查 README 第 194 行后确认：**API 在宿主机、Compose 只跑执行面是有意设计**，并非缺陷。补 API 服务属于重新设计架构（本轮禁止），故未执行。

---

## 3. Docker 镜像是否真正构建成功

**是。** 本轮执行 `docker compose build --progress=plain gateway mcp-server worker`：

```
#20 [gateway] exporting to image ... DONE 12.9s
#21 [worker]  exporting to image ... DONE 12.9s
#19 [mcp-server] exporting to image ... DONE 13.0s
 Image agentguard:local Built  (×3)
```

构建耗时约 15s（命中缓存），**无 `docker/dockerfile:1` 拉取、无 syntax 解析问题**。基础镜像 `python:3.12-slim` 本地已存在。

## 4. Compose 服务是否真正启动成功

**是。** `docker compose ps` 与 `docker inspect` 实测：

| 服务 | 镜像 | 状态 |
| --- | --- | --- |
| agentguard-mysql | mysql:8.0 | Up (healthy)，127.0.0.1:3307→3306 |
| agentguard-mcp-server | agentguard:local | Up (healthy) |
| agentguard-gateway | agentguard:local | Up (healthy)，日志 `Uvicorn running on 8081` |
| agentguard-worker | agentguard:local | Up，日志持续 `claimed task` |

- 服务间连接：Worker 通过 `http://gateway:8081/mcp`，Gateway 通过 `http://mcp-server:8082/mcp`，Gateway 通过 `mysql:3306` 连库。
- JWT/令牌配置：`.env` 中 4 个密钥均已填为非 `CHANGE_ME` 的随机值；`validate_runtime()` 通过（否则服务无法启动）。
- Worker 容器已确认能连 MySQL 与 Gateway（下方端到端结果即为证据）。

---

## 5. 前端创建任务的完整验收结果

从前端入口验证（Vite 5173 → `/api` 代理 → 8000 API → MySQL → Worker → Gateway → MCP Server → 回写 MySQL → 前端轮询展示）：

- 前端首页正常返回 `<title>AgentGuard 控制台</title>`；`/api/v1/tasks/{id}` 经 Vite 代理返回 **200**。
- 通过前端实际调用的 API 创建任务（`POST /api/v1/tasks`，`X-API-Key` 认证），观测到完整状态迁移：
  ```
  poll1: status=queued  attempt=0  tool_calls=0
  poll2: status=running attempt=1  tool_calls=1
  poll3: status=completed attempt=1 tool_calls=1
  ```
- 前端详情页 / 列表页均实现轮询（详情 1.5s、列表 2s，仅 `queued/running` 时轮询），展示执行工具、调用次数、结构化结果、错误码、审计时间线。

> 说明：本环境未提供浏览器自动化能力，故用前端真实代理链路 + API 入口完成业务验收，并在预览面板打开前端页面确认可见；未做浏览器内的点击录制。

## 6. 正常执行和权限拒绝的真实结果

**正常执行**（task `2383c7df…`，mcp_demo → call_echo）：
- `status=completed`，`tool_call_count=1`，`attempt_count=1`
- `result_payload` 含 `task_id=2383c7df…`、`subject=4`、`claims_task_id`、`downstream.echo="hello from e2e verification v2"`
- 审计事件：`task.created` → `task.running` → `tool.call.allowed`（decision=allow, reason_code=allowed）→ `task.completed`

**权限拒绝**（task `3fb3096b…`，mcp_demo 模板但显式配置 `read_file`）：
- `status=failed`，`error_code=tool_not_allowed`，`error_message="Gateway policy denied tool call: tool_not_allowed"`
- `tool_call_count=0`（Gateway 在转发前拒绝，下游未执行，未绕过 Gateway）
- 审计事件：`task.created` → `task.running` → `tool.call.denied`（decision=deny, reason_code=tool_not_allowed）→ `task.failed`
- Worker 日志：`claimed task=… tool=read_file` → `failed task=… error_code=tool_not_allowed`

## 7. Worker 异常恢复测试结果

本轮亲自运行 `pytest tests/worker -vv`，18 项全部 PASSED（13 项真实 MySQL + 真实 Gateway/MCP 集成 + 5 项单元），无 skip。覆盖：

- Gateway 不可用 → `gateway_*` 失败码，无下游调用
- 租约过期重新排队 / 尝试次数耗尽 → `lease_expired`
- 双 Worker 不重复领取 / 排空队列无重复执行
- 工具已执行但结果未保存时崩溃 → 恢复 worker 因 `duplicate_call_id` 失败，**下游不重复执行**
- JWT 过期被拒 → `gateway_auth_failed`
- 优雅关闭完成在途任务

**exactly-once 边界（如实说明，不夸大）**：任务领取锁 ≠ 外部工具 exactly-once。`call_id = worker:{task_id}` 在任务各次尝试中稳定，Gateway 用 `(task_id, client_call_id)` 唯一约束兜底，使同一调用至多到达下游一次。代价是：若 Worker 在 Gateway 已 allow/下游已执行之后、结果写库之前崩溃，恢复后会被 `duplicate_call_id` 拒绝并列为 `failed`，**原成功结果无法自动找回，需人工对账**。这不是通用分布式 exactly-once 保证。

## 8. pytest / Ruff / 前端构建结果

| 检查 | 命令 | 结果 |
| --- | --- | --- |
| pytest | `python -m pytest` | **93 passed, 1 skipped**（22.6s）。skip 为 Windows 账户无符号链接权限的既有测试，Linux CI 会真正执行 |
| Ruff lint | `ruff check .` | **All checks passed** |
| Ruff format | `ruff format --check .` | **94 files already formatted** |
| 前端类型检查+构建 | `npm run build`（含 vue-tsc --noEmit） | **成功**，1697 模块转换，仅 chunk >500kB 警告 |

## 9. CI 是否通过

`.github/workflows/ci.yml` 覆盖：lint（ruff check + format --check）、test（真实 MySQL 8 service 上跑全部 pytest）、frontend（npm ci + type-check + build）。本地已逐项跑通等价命令，**CI 配置覆盖后端与前端构建检查**。本轮未触发 GitHub Actions（未推送），故"CI 通过"指本地等价命令全绿 + 配置完整，非远端实跑。

## 10. README 是否更新

**是**。新增 `start-dev.bat` 一键启动说明，明确它会拉起完整执行链（接手时 README 未提及该脚本）。README 其余内容与本轮实测一致：架构、Worker 流程、领取/Lease、Gateway 安全边界、JWT/Policy、工具审计、Compose 启动、前端演示、已完成/未完成能力均已包含，且没有把未实现的 LLM 规划/审批写成已完成。

## 11. 当前仍然存在的限制

1. 前端任务列表依赖浏览器 localStorage，只显示"当前浏览器创建过的任务"；后端无任务列表 API（`GET /tasks`），换浏览器/清缓存后列表为空（但任务本身在 MySQL 中，可用 API 按 ID 查询）。
2. 无真实大模型规划、LangGraph Worker、人工审批、字段脱敏、数据血缘、任务取消接口。
3. 仅 2 个工具（`call_echo`、`read_file`）；`payment_audit` 模板无可执行工具，会以 `execution_config_missing` 失败。
4. 外部工具不保证 exactly-once（见第 7 条边界）。
5. `start-dev.bat` 中 API/Vite 用 `cmd /k` 新窗口启动，需保持两个黑窗口打开；迁移步骤失败时给出手动命令而非中止。
6. 前端构建有 chunk >500kB 警告（非错误）。
7. 本轮未推送 GitHub、未创建提交；所有修改留在本地工作区。

---

## 最终结论

**已完成且真实验证的功能**
- Docker 三个服务镜像真实构建成功；四个 Compose 服务真实启动并健康运行；Alembic 0003 已应用。
- 前端入口 → API → MySQL → Worker → Gateway → MCP Server → 回写 → 前端展示的完整链路真实跑通（正常 + 权限拒绝）。
- Gateway 策略拒绝正确透传 reason_code 并写入审计；error_code/error_message 正确保存；无绕过 Gateway。
- Worker 异常恢复（Gateway 不可用、租约过期、多 Worker、崩溃后崩溃窗口）由本轮亲自运行的 13 项真实集成测试验证通过。
- pytest 93/1、Ruff、前端构建全绿；CI 配置覆盖完整。

**已实现但尚未完成真实环境验证的功能**
- GitHub Actions 远端实跑（本轮未推送，仅本地等价命令通过）。
- 浏览器内点击级 UI 交互录制（本环境无浏览器自动化，用代理链路 + API 入口 + 预览面板替代）。
- `read_file` 的浏览器前端演示（未单独在 UI 点击，但其集成测试与 API 链路已真实通过）。

**尚未实现的功能**
- 真实大模型自主规划、LangGraph 接入 Worker、人工审批、字段脱敏、数据血缘、任务列表/取消 API、更多 MCP 工具、外部工具 exactly-once。
