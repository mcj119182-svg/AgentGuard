# M0 鎶€鏈獙璇佹姤鍛?
> 鏃ユ湡锛?026-12-08
> 鐜锛歐indows 11 / Python 3.13.5 / MySQL 8.4.11锛堟湰鏈洪殧绂诲疄渚嬶紝绔彛 3307锛?> 鐩爣锛氶獙璇?MCP SDK v2銆丩angGraph interrupt/resume銆丮ySQL 闃熷垪锛屽苟鏇挎崲 PostgreSQL/Redis 鏃у熀绾裤€?> 璇存槑锛歁0 鍙氦浠樺彲鎵ц楠岃瘉锛屼笉鍖呭惈 M1 鐨勪换鍔?鎺堟潈/绛栫暐涓氬姟瀹炵幇銆?
---

## 1. 缁撹

M0 鐨勬牳蹇冩妧鏈亣璁?*鍏ㄩ儴閫氳繃鐪熷疄杩愯楠岃瘉**锛?
| 楠岃瘉椤?| 缁撴灉 | 璇佹嵁 |
| --- | --- | --- |
| MCP SDK v2 Server 鍚姩 | 閫氳繃 | `MCPServer` + `streamable_http_app()` 鍦ㄧ湡瀹?127.0.0.1 绔彛鍚姩 |
| MCP 璁よ瘉 | 閫氳繃 | 鏃?token / 杩囨湡 token / 閿欒 audience / 缂?task claim 鍧?401 |
| Gateway 杩炴帴涓嬫父 MCP | 閫氳繃 | Gateway 浣滀负 MCP Client 璋冪敤 downstream 鐨?`echo` |
| 浠诲姟韬唤閫忎紶 | 閫氳繃 | 涓嬫父缁撴灉鍖呭惈 `task_id=m0-task-001` |
| 涓嬫父鍐呴儴 token 闅旂 | 閫氳繃 | 鏃犲唴閮?token 401锛涙湁鍐呴儴 token 鍙皟鐢?|
| LangGraph interrupt | 閫氳繃 | 棣栨 `ainvoke` 杩斿洖 `__interrupt__`锛岀姸鎬佸仠鍦?`waiting_approval` |
| LangGraph resume | 閫氳繃 | 鏂板浘瀹炰緥 + MySQL checkpoint锛宍Command(resume=...)` 瀹屾垚鎵ц |
| MySQL 闃熷垪 | 閫氳繃 | 鍒涘缓/棰嗗彇/瀹屾垚/澶辫触閲嶈瘯/绉熺害杩囨湡鎭㈠ |
| Mock LLM | 閫氳繃 | 榛樿 `llm_provider=mock`锛屾棤 API Key锛岀‘瀹氭€ц緭鍑?|
| 鏃у熀绾挎竻鐞?| 閫氳繃 | `requirements.txt`/compose 鏃?PostgreSQL/Redis锛孧ySQL 8 + asyncmy |

**娴嬭瘯缁撴灉锛?0 passed锛岃€楁椂 3.22s锛岃鐩栫巼 88%銆?*

---

## 2. 瀹為檯鎵ц璁板綍

### 2.1 渚濊禆瑙ｆ瀽锛堝疄闄呭畨瑁呯増鏈級

```text
mcp                        2.3.0
langgraph                  1.2.25
langgraph-checkpoint-mysql 3.0.0
httpx2                     2.18.1
asyncmy                    0.2.18
sqlalchemy                 2.1.10
pydantic                   2.14.4
```

瀹夎鍛戒护锛?
```bash
.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

### 2.2 MySQL 8

鏈満 Docker Hub 鎷夊彇 `mysql:8.0` 澶辫触锛坄registry-1.docker.io` EOF锛岀綉缁滅幆澧冮棶棰橈級锛屽洜姝?M0 浣跨敤鏈満 MySQL 8.4.11 鐨?*鐙珛鏁版嵁鐩綍 + 鐙珛绔彛 3307**锛屼笉瑙︾绯荤粺鐜版湁 3306 瀹炰緥锛?
```text
mysqld --initialize-insecure --datadir=D:\agentguard\.runtime\mysql-data
mysqld --no-defaults --port=3307 --bind-address=127.0.0.1 ...
SHOW VERSION -> 8.4.11 / port 3307
```

宸插垱寤猴細

- `agentguard`
- `agentguard_test`
- `projectdb`锛堟紨绀轰笟鍔″簱锛?- 搴旂敤璐﹀彿 `agentguard`锛堜粎涓婅堪搴撴潈闄愶級

`docker-compose.yml` 宸叉敼涓?`mysql:8.0`锛堝涓?3307锛夛紝骞剁Щ闄?PostgreSQL/Redis銆侱ocker 闀滃儚瀹為檯鍚姩楠岃瘉鏈畬鎴愶紝鍘熷洜瑙?搂5銆?
### 2.3 MCP v2 鐪熷疄 HTTP 楠岃瘉

娴嬭瘯浣跨敤涓や釜鐪熷疄 uvicorn 鏈嶅姟锛堜笉鍚岀鍙ｏ級锛?
```text
downstream: http://127.0.0.1:<port>/mcp  (StaticTokenVerifier: internal token)
gateway:    http://127.0.0.1:<port>/mcp  (TaskTokenVerifier: task JWT)
```

閫氳繃鐨勬祴璇曪細

```text
tests/m0/test_mcp_gateway.py::test_gateway_without_token_is_401
tests/m0/test_mcp_gateway.py::test_downstream_without_internal_token_is_401
tests/m0/test_mcp_gateway.py::test_gateway_lists_tools_with_task_token
tests/m0/test_mcp_gateway.py::test_gateway_proxies_to_downstream_with_task_identity
tests/m0/test_mcp_gateway.py::test_downstream_accepts_only_internal_gateway_token
tests/m0/test_mcp_gateway.py::test_token_for_other_resource_is_rejected
tests/m0/test_mcp_gateway.py::test_token_without_task_claim_is_rejected
tests/m0/test_mcp_gateway.py::test_expired_token_is_rejected
```

鍏抽敭浜嬪疄锛?
- MCP SDK v2 鐨?HTTP 瀹㈡埛绔熀浜?`httpx2`锛岃嚜瀹氫箟 `Authorization` header 蹇呴』鏀惧湪 `httpx2.AsyncClient` 涓娿€?- 鏈嶅姟绔娇鐢?`TokenVerifier + AuthSettings`锛屽湪宸ュ叿鎵ц鍓嶅畬鎴?401锛沗get_access_token()` 鍙湪宸ュ叿澶勭悊鍣ㄥ唴鎷垮埌 claims銆?- `streamable_http_app()` 榛樿鍙俊浠?localhost Host锛涙祴璇曟樉寮忎紶鍏?`TransportSecuritySettings(allowed_hosts=...)`锛屽惁鍒欎細鍏堣 421 鎷掔粷銆?
### 2.4 LangGraph + MySQL checkpoint

娴嬭瘯鏂囦欢锛歚tests/m0/test_langgraph_interrupt.py`

```text
棣栨璋冪敤 -> __interrupt__锛宻tatus=waiting_approval锛宔xecuted=0
Command(resume={"approved": true}) -> status=completed锛宔xecuted=1
Command(resume={"approved": false}) -> status=rejected锛宔xecuted=0
```

`AsyncMySaver.from_conn_string()` + `await saver.setup()` 鍦?`agentguard_test` 涓垱寤轰簡锛?
```text
checkpoints
checkpoint_blobs
checkpoint_writes
checkpoint_migrations
```

瀹為檯琛屾暟锛堟祴璇曞悗锛夛細

```text
checkpoints 21
checkpoint_blobs 12
checkpoint_writes 63
checkpoint_migrations 22
```

鎭㈠鏃堕噸鏂?`build_graph(saver)`锛屾病鏈夊鐢ㄥ唴瀛樹腑鐨勫浘瀹炰緥锛岃瘉鏄庣姸鎬佹潵鑷?MySQL銆?
### 2.5 MySQL 闃熷垪

瀹炵幇锛歚m0/mysql_queue.py`锛岄獙璇佽〃 `m0_tasks`锛圡0 鎺㈤拡琛紝涓嶆槸 M1 姝ｅ紡妯″瀷锛夈€?
閫氳繃鐨勬祴璇曪細

```text
test_create_claim_complete
test_two_workers_do_not_claim_the_same_task
test_failure_retries_then_exhausts
test_expired_lease_is_recovered
test_lease_expiry_after_max_attempts_marks_failed
```

楠岃瘉鐐癸細

- `SELECT ... FOR UPDATE SKIP LOCKED` 棰嗗彇锛?- 涓や釜 worker 骞跺彂棰嗗彇鍚屼竴浠诲姟鍙垚鍔熶竴涓紱
- 澶辫触鍚?`attempts < max_attempts` 鍥炲埌 `queued`锛屽惁鍒?`failed`锛?- 绉熺害杩囨湡鍚?`recover_expired()` 鎭㈠涓?`queued`锛涜揪鍒版渶澶у皾璇曟鏁板垯 `failed`銆?
### 2.6 Mock LLM

`m0/mock_llm.py` 涓虹‘瀹氭€ц剼鏈瓥鐣ワ紝涓嶈闂綉缁滐細

```text
llm_provider 榛樿 mock
llm_api_key 榛樿绌?鍚屼竴 goal 鐨?decision 瀹屽叏涓€鑷?```

鐪熷疄 LLM锛圖eepSeek/Qwen锛夋湭鍦?M0 璋冪敤锛岀鍚堚€滈粯璁や笉渚濊禆鐪熷疄 API Key鈥濈殑瑕佹眰銆?
---

## 3. 鏃ц剼鎵嬫灦鍐茬獊涓庢浛鎹?
鍙戠幇骞跺鐞嗭細

| 鍐茬獊 | 澶勭悊 |
| --- | --- |
| `postgresql+asyncpg`銆丳ostgreSQL compose/service | 鏀逛负 `mysql+asyncmy`銆丮ySQL 8 |
| `redis` 渚濊禆涓?Redis 瀹瑰櫒 | 绉婚櫎锛沄0.1 鐢?MySQL 闃熷垪 |
| Python 3.13 鏈€浣庣増鏈?| 璋冩暣涓?`>=3.12`锛屾湰鍦?3.13.5 楠岃瘉 |
| 椤跺眰 `mcp/` 鍖?| **閲嶅懡鍚嶄负 `agentguard_mcp/`**锛歚mcp/` 浼氶伄钄?PyPI 瀹樻柟 `mcp` SDK锛屽鑷?`import mcp` 瑙ｆ瀽鍒伴」鐩洰褰?|
| 绌?`migrations/env.py` | 鎺ュ叆 MySQL async engine 涓?`Base.metadata`锛宍alembic upgrade head` 鍙墽琛?|
| 鏃?CI锛圥ostgres/Redis + mypy continue-on-error锛?| 鏀逛负 MySQL 8 service + pytest锛涚Щ闄や吉閫犻€氳繃椤?|

`alembic upgrade head` 瀹為檯杈撳嚭锛?
```text
INFO  [alembic.runtime.migration] Context impl MySQLImpl.
INFO  [alembic.runtime.migration] Will assume non-transactional DDL.
exit=0
```

---

## 4. 娴嬭瘯鍛戒护涓庣粨鏋?
```bash
.venv\Scripts\python.exe -m pytest tests -v --cov --cov-report=term-missing
.venv\Scripts\ruff.exe check .
.venv\Scripts\ruff.exe format --check .
```

瀹為檯缁撴灉锛?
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

Ruff锛歚All checks passed!`锛屾牸寮忔鏌ラ€氳繃銆?
---

## 5. 鏈В鍐?/ 鐜闄愬埗

1. **Docker Hub 鎷夊彇澶辫触**锛歚docker pull mysql:8.0` 杩斿洖 `registry-1.docker.io ... EOF`锛屽洜姝?`docker compose up` 鐨?MySQL 瀹瑰櫒鏈兘鍦ㄦ湰鏈哄疄闄呭惎鍔ㄩ獙璇侊紱M0 鐨?MySQL 楠岃瘉浣跨敤鏈満 MySQL 8.4.11 鐙珛瀹炰緥瀹屾垚銆侰I 涓娇鐢?`mysql:8.0` service锛岄渶鍦?GitHub Actions 鐜纭鍙媺鍙栥€?2. **Python 3.12 鏈畨瑁?*锛氭湰鏈哄彧鏈?3.13.5锛沗requires-python>=3.12`锛孋I 鍥哄畾 3.12锛岄渶鍦?CI 棣栨杩愯纭銆?3. **M0 涓嶆槸 M1**锛氭病鏈夊疄鐜颁换鍔¤〃銆佹巿鏉冨揩鐓с€丳olicy Engine銆佸鎵逛笟鍔°€佷笁涓寮忓伐鍏凤紱`m0_tasks`/`m0` 鍖呮槸楠岃瘉鎺㈤拡锛孧1 浼氭浛鎹?鎻愬崌銆?4. **绉佹湁浠诲姟 JWT 涓嶆槸 OAuth 2.1 鎺堟潈鏈嶅姟鍣?*锛歁0 鍙獙璇?`TokenVerifier` 鎸傝浇涓?claims 閫忎紶锛汷Auth 鍙戠幇/绛惧彂涓嶅湪 V0.1 鑼冨洿銆?5. **Dockerfile 灏氭湭鏋勫缓楠岃瘉**锛氬綋鍓嶄负 Python 3.12-slim 鐨勫崟闀滃儚楠ㄦ灦锛孧9 鍐嶆媶澶氬叆鍙ｃ€?6. **GitHub 鎺ㄩ€?*锛氳繙绔粨搴撳垵濮嬪彧鏈?README锛涙湰鍦版彁浜ゅ悗鎺ㄩ€?main锛屾渶缁?commit 瑙佷氦浠樿鏄庛€?
