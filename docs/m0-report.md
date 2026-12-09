# M0 技术验证报告

> 日期：2026-12-08
> 环境：Windows 11 / Python 3.13.5 / MySQL 8.4.11（本机隔离实例，端口 3307）
> 目标：验证 MCP SDK v2、LangGraph interrupt/resume、MySQL 队列，并替换 PostgreSQL/Redis 旧基线。
> 范围：M0 只交付可执行验证，不包含 M1 的任务/授权/策略/审批业务。

---

## 1. 结论

M0 的核心技术假设全部通过真实运行验证：

| 验证项 | 结果 | 证据 |
| --- | --- | --- |
| MCP SDK v2 Server 启动 | 通过 | `MCPServer` + `streamable_http_app()` 在真实 127.0.0.1 端口启动 |
| MCP 认证 | 通过 | 无 token / 过期 token / 错误 audience / 缺 task claim 均 401 |
| Gateway 连接下游 MCP | 通过 | Gateway 作为 MCP Client 调用 downstream 的 `echo` |
| 任务身份透传 | 通过 | 下游结果包含 `task_id=m0-task-001` |
| 下游内部 token 隔离 | 通过 | 无内部 token 401；有内部 token 可调用 |
| LangGraph interrupt | 通过 | 首次 `ainvoke` 返回 `__interrupt__`，状态停在 `waiting_approval` |
| LangGraph resume | 通过 | 新图实例 + MySQL checkpoint，`Command(resume=...)` 完成执行 |
| MySQL 队列 | 通过 | 创建/领取/完成/失败重试/租约过期恢复 |
| Mock LLM | 通过 | 默认 `llm_provider=mock`，无 API Key，确定性输出 |
| 旧基线清理 | 通过 | `requirements.txt` / compose 无 PostgreSQL/Redis，MySQL 8 + asyncmy |

测试结果：**20 passed，耗时 3.22s，覆盖率 88%**（本地 Python 3.13.5）。

---

## 2. 实际执行记录

### 2.1 依赖解析

```text
mcp                        2.3.0
langgraph                  1.2.25
langgraph-checkpoint-mysql 3.0.0
httpx2                     2.18.1
asyncmy                    0.2.18
sqlalchemy                 2.1.10
pydantic                   2.14.4
```

安装命令：

```bash
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

### 2.2 MySQL 8

本机 Docker Hub 拉取 `mysql:8.0` 失败（`registry-1.docker.io` EOF），M0 使用本机 MySQL 8.4.11 的独立数据目录 + 端口 3307，不触碰系统现有 3306 实例：

```text
mysqld --initialize-insecure --datadir=D:\agentguard\.runtime\mysql-data
mysqld --no-defaults --port=3307 --bind-address=127.0.0.1 ...
SHOW VERSION -> 8.4.11 / port 3307
```

已创建 `agentguard`、`agentguard_test`、`projectdb` 与应用账号。

`alembic upgrade head` 实际输出：

```text
INFO  [alembic.runtime.migration] Context impl MySQLImpl.
INFO  [alembic.runtime.migration] Will assume non-transactional DDL.
exit=0
```

### 2.3 MCP v2 真实 HTTP 验证

两个真实 uvicorn 服务：

```text
downstream: http://127.0.0.1:<port>/mcp  (StaticTokenVerifier: internal token)
gateway:    http://127.0.0.1:<port>/mcp  (TaskTokenVerifier: task JWT)
```

通过 8 个测试，覆盖：

- 无 token 401；
- 下游无内部 token 401；
- 带 task token 列出工具；
- Gateway 代理调用 downstream，结果含 `task_id`；
- 下游只接受内部 gateway token；
- 错误 audience、缺少 task claim、过期 token 均 401。

关键事实：

- MCP SDK v2 的 HTTP 客户端基于 `httpx2`，自定义 `Authorization` header 放在 `httpx2.AsyncClient` 上。
- 服务端使用 `TokenVerifier + AuthSettings`，在工具执行前完成 401；`get_access_token()` 可在工具处理器内拿到 claims。
- `streamable_http_app()` 默认只信任 localhost Host；测试显式传入 `TransportSecuritySettings(allowed_hosts=...)`，否则会先被 421 拒绝。

### 2.4 LangGraph + MySQL checkpoint

`AsyncMySaver.from_conn_string()` + `await saver.setup()` 在 `agentguard_test` 中创建：

```text
checkpoints
checkpoint_blobs
checkpoint_writes
checkpoint_migrations
```

测试结果：

```text
首次调用 -> __interrupt__，status=waiting_approval，executed=0
Command(resume={"approved": true}) -> status=completed，executed=1
Command(resume={"approved": false}) -> status=rejected，executed=0
```

恢复时重新 `build_graph(saver)`，未复用内存图实例，证明状态来自 MySQL。

### 2.5 MySQL 队列

实现：`m0/mysql_queue.py`，验证表 `m0_tasks`（M0 探针表，不是 M1 正式模型）。

通过 5 个测试：

```text
test_create_claim_complete
test_two_workers_do_not_claim_the_same_task
test_failure_retries_then_exhausts
test_expired_lease_is_recovered
test_lease_expiry_after_max_attempts_marks_failed
```

验证点：

- `SELECT ... FOR UPDATE SKIP LOCKED` 领取；
- 两个 worker 并发领取同一任务只成功一个；
- 失败后 `attempts < max_attempts` 回到 `queued`，否则 `failed`；
- 租约过期后 `recover_expired()` 恢复为 `queued`；达到最大尝试次数则 `failed`。

### 2.6 Mock LLM

`m0/mock_llm.py` 为确定性脚本策略，不访问网络：

```text
llm_provider 默认 mock
llm_api_key 默认空
同一 goal 的 decision 完全一致
```

真实 LLM（DeepSeek/Qwen）未在 M0 调用，符合“默认不依赖真实 API Key”的要求。

---

## 3. 旧脚手架冲突与替换

| 冲突 | 处理 |
| --- | --- |
| `postgresql+asyncpg`、PostgreSQL compose/service | 改为 `mysql+asyncmy`、MySQL 8 |
| `redis` 依赖与 Redis 容器 | 移除；V0.1 用 MySQL 队列 |
| Python 3.13 最低版本 | 调整为 `>=3.12`，本地 3.13.5 验证 |
| 顶层 `mcp/` 包 | 重命名为 `agentguard_mcp/`：`mcp/` 会遮蔽 PyPI 官方 `mcp` SDK |
| 空 `migrations/env.py` | 接入 MySQL async engine 与 `Base.metadata` |
| 旧 CI（Postgres/Redis + mypy continue-on-error） | 改为 MySQL 8 service + pytest |

---

## 4. 测试命令与结果

```bash
.venv\Scripts\python.exe -m pytest tests -v --cov --cov-report=term-missing
.venv\Scripts\ruff.exe check .
.venv\Scripts\ruff.exe format --check .
```

实际结果：

```text
collected 20 items
tests/m0/test_config_and_mock.py ....
tests/m0/test_langgraph_interrupt.py ..
tests/m0/test_mcp_gateway.py ........
tests/m0/test_mysql_queue.py .....
tests/unit/test_smoke.py .
20 passed in 3.22s
TOTAL 88%
```

Ruff：`All checks passed!`，格式检查通过。

---

## 5. CI 首跑失败与修复

GitHub Actions run `48084776788`：

- `Lint & Format`：通过；
- `Tests (MySQL 8)`：失败，`Run tests` 退出码 1；
- 原因：测试用 `Settings(_env_file=None)` 读取默认值，但 CI 注入了 `AGENTGUARD_DATABASE_URL` 等环境变量，导致 `database_url` 非空、缺少密钥校验未触发；
- 修复：测试显式传入空值覆盖环境变量，并断言 `Settings.model_fields["database_url"].default == ""`；本地复跑通过；
- 修复后 CI run `48230955463` 通过（success）。

---

## 6. 未解决 / 环境限制

1. **Docker Hub 拉取失败**：本机 `docker pull mysql:8.0` 返回 EOF，Compose 的 MySQL 容器未实际启动；M0 使用本机 MySQL 8.4.11 验证。CI 中的 `mysql:8.0` service 已能启动（日志显示 8.0.46）。
2. **Python 3.12 未安装**：本机 3.13.5；CI 固定 3.12，需复跑确认。
3. **M0 不是 M1**：没有实现任务表、授权快照、Policy Engine、审批业务、三个正式工具；`m0_tasks` / `m0` 包是验证探针，M1 会替换/提升。
4. **私有任务 JWT 不是 OAuth 2.1 授权服务器**：M0 只验证 `TokenVerifier` 挂载与 claims 透传。
5. **Dockerfile 尚未构建验证**：当前为 Python 3.12-slim 单镜像骨架，M9 再拆多入口。
