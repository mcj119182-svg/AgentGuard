# AgentGuard

[![CI](https://github.com/mcj119182-svg/AgentGuard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mcj119182-svg/AgentGuard/actions/workflows/ci.yml)

**闈㈠悜 MCP Agent 鐨勮繍琛屾椂瀹夊叏涓庢暟鎹不鐞嗗钩鍙?*
Runtime Security and Data Governance for MCP Agents

> **褰撳墠鐘舵€侊細M0 鎶€鏈獙璇佸凡瀹屾垚锛孧1 灏氭湭寮€濮嬨€?* MySQL 8 鍩虹嚎銆丮CP SDK v2 璁よ瘉/浠ｇ悊銆丩angGraph 涓柇鎭㈠銆丮ySQL 闃熷垪銆丮ock LLM 鍧囧凡鐪熷疄杩愯楠岃瘉锛涜缁嗙粨鏋滆 [M0 鎶ュ憡](docs/m0-report.md)銆俈0.1 涓氬姟妯″潡锛堜换鍔?鎺堟潈/绛栫暐/瀹℃壒/涓夊伐鍏凤級灏氭湭瀹炵幇銆?
AgentGuard 涓嶆槸鑱婂ぉ搴旂敤锛屼篃涓嶆槸鎻愮ず璇嶈繃婊ゅ櫒銆傚畠鐙珛浜?Agent锛屽湪 MCP 宸ュ叿鐪熸鎵ц鍓嶇粺涓€瀹屾垚锛?
- 韬唤涓庝换鍔＄粦瀹?- 宸ュ叿 / 璧勬簮 / 鍔ㄤ綔 / 鏀朵欢浜烘巿鏉?- 绛栫暐鍒ゅ畾涓庝汉宸ュ鎵?- 鏁忔劅瀛楁鏈€灏忓寲涓庤劚鏁?- 鏁版嵁鏉ユ簮涓庝紶鎾褰?- 瀹屾暣瀹¤涓庤皟鐢ㄩ摼杩樺師

## M0 宸查獙璇侊紙2026-12-08锛?
| 楠岃瘉椤?| 缁撴灉 |
| --- | --- |
| MCP SDK v2 Server/Client锛堢湡瀹?HTTP锛?| 閫氳繃锛涙棤 token/杩囨湡/閿欒 audience/缂?task claim 鈫?401 |
| Gateway 鈫?涓嬫父 MCP 浠ｇ悊 | 閫氳繃锛涗换鍔¤韩浠?`task_id` 閫忎紶锛屼笅娓镐粎鎺ュ彈鍐呴儴 token |
| LangGraph `interrupt` / `Command(resume=...)` | 閫氳繃锛汳ySQL checkpoint 鎸佷箙鍖栵紝鏂板浘瀹炰緥鍙仮澶?|
| MySQL 闃熷垪锛堝垱寤?棰嗗彇/瀹屾垚/澶辫触/绉熺害鎭㈠锛?| 閫氳繃锛沗SKIP LOCKED` 闃查噸澶嶉鍙?|
| Mock LLM | 榛樿 `mock`锛岄浂 API Key锛岀‘瀹氭€ц緭鍑?|
| 鏃?PostgreSQL/Redis 鍩虹嚎 | 宸茬Щ闄わ紱鏀逛负 MySQL 8 + asyncmy |

瀹為檯娴嬭瘯缁撴灉锛?
```text
20 passed in 3.22s
coverage: 88%
ruff check: All checks passed!
ruff format --check: passed
```

渚濊禆鐗堟湰锛歚mcp 2.3.0`銆乣langgraph 1.2.25`銆乣langgraph-checkpoint-mysql 3.0.0`銆乣asyncmy 0.2.18`銆乣SQLAlchemy 2.1.10`銆?
瀹屾暣鎵ц璁板綍涓庢湭瑙ｅ喅椤硅 [docs/m0-report.md](docs/m0-report.md)銆?
## 鏋舵瀯

```mermaid
flowchart LR
    U["鐢ㄦ埛 / 瀹℃壒浜?] -->|REST| API["FastAPI 鎺у埗闈?]
    API --> DB[("MySQL 8")]
    W["Agent Runtime<br/>LangGraph Worker"] --> DB
    W -->|"MCP / 浠诲姟浠ょ墝"| GW["MCP Security Gateway"]
    GW -->|"MCP / 鍐呴儴浠ょ墝"| MCP["MCP Tool Server"]
    MCP --> FS["鍙 workspace"]
    MCP --> PDB[("projectdb")]
    API -->|瀹℃壒鍚庡敜閱抾 DB
```

鑱岃矗杈圭晫锛?
| 瑙掕壊 | 鍐冲畾浠€涔?|
| --- | --- |
| Agent锛圠angGraph锛?| 鎯冲仛浠€涔堛€佷笅涓€姝ヨ皟鐢ㄥ摢涓伐鍏?|
| AgentGuard Gateway | 鏄惁鍏佽鎵ц銆佸厑璁稿埌浠€涔堢▼搴?|
| Policy Engine | 渚濇嵁鐙珛瑙勫垯缁欏嚭 allow / deny / require_approval |
| MCP Server | 鍦ㄥ彈闄愮幆澧冧腑鐪熸鎵ц |
| Human Approver | 楂橀闄╁鍙戠殑鏈€缁堟巿鏉?|

璇︾粏璁捐瑙?[docs/architecture.md](docs/architecture.md)銆?
## 鎶€鏈爤锛圴0.1锛?
| 灞?| 閫夊瀷 |
| --- | --- |
| 璇█ | Python 3.12+ |
| API | FastAPI + Pydantic 2 |
| 鏁版嵁搴?| MySQL 8.0+銆丼QLAlchemy 2锛坅sync锛夈€乤syncmy銆丄lembic |
| Agent | LangGraph 1.2.x锛孌eepSeek `deepseek-flash` / Qwen锛圤penAI 鍏煎锛夛紝Mock Brain |
| MCP | MCP Python SDK 2.3.x锛圫DK v2锛孲treamable HTTP锛?|
| 鏁版嵁娌荤悊 | 瀛楁绾ф爣绛俱€佹渶灏忓寲銆佽劚鏁忋€佷换鍔＄骇琛€缂樸€佸鎵?|
| 娴嬭瘯 | pytest銆乸ytest-asyncio銆丷uff |
| 閮ㄧ讲 | Docker銆丏ocker Compose銆丟itHub Actions |
| 缂撳瓨 | V0.1 涓嶅紩鍏?Redis锛屼换鍔￠槦鍒楃敤 MySQL |

## 鏍稿績瀹夊叏淇濊瘉

1. **鎵ц杈圭晫妫€鏌?*锛欰gent 鐢熸垚鐨勫伐鍏疯皟鐢ㄥ繀椤诲啀娆＄粡杩?Gateway锛岃鍒掗樁娈典笉浜х敓鈥滈€氳璇佲€濄€?2. **鏉冮檺鍚庣鍒涘缓**锛氫换鍔℃巿鏉冨揩鐓ф潵鑷悗绔ā鏉匡紝妯″瀷涓嶈兘鎻愪氦鎴栨墿澶ф潈闄愩€?3. **鍞竴鍏ュ彛**锛歁CP Server 鍙湪鍐呴儴缃戠粶锛屼笉鍙戝竷绔彛锛沇orker 涓嶆寔鏈変笅娓?token锛屼篃涓嶅湪鍐呴儴缃戠粶銆?4. **榛樿鎷掔粷**锛氬伐鍏枫€佽矾寰勩€佸姩浣溿€佹敹浠朵汉銆佸瓧娈垫湭鏄庣‘鍏佽鍗虫嫆缁濄€?5. **瀹℃壒缁戝畾鍙傛暟**锛氬鎵规寚绾圭粦瀹氳鑼冨寲鍙傛暟锛涙崲鍙傛暟鍗冲け鏁堬紱鎭㈠鏃堕噸鏂版牎楠屻€?6. **骞傜瓑**锛歚(task_id, call_id)` 鍞竴锛屽穿婧冮噸璇?瀹℃壒鎭㈠涓嶄細閲嶅鍙戦偖浠躲€?7. **鏁版嵁鏈€灏忓寲**锛氳鍙栨寜 `data_scope` 瑁佸壀锛涘鍙戞寜 PAN/CVV/宸茬煡鏁忔劅鍊艰劚鏁忥紱鍘熷鏁忔劅鍊间笉钀芥帶鍒跺簱銆?8. **鍙В閲婂璁?*锛氭寜 `task_id` 杩樺師璋冪敤銆佸弬鏁帮紙鑴辨晱锛夈€佸垽瀹氥€佹潵婧愩€佸鎵广€佺粨鏋溿€?
## V0.1 楠屾敹鍦烘櫙

| 鍦烘櫙 | 缁撴灉 |
| --- | --- |
| A 姝ｅ父浠诲姟 | 璇绘枃浠?鈫?鏌ラ」鐩?鈫?鏁寸悊 鈫?鎺堟潈閭欢 鈫?瀹屾暣瀹¤ |
| B 瓒婃潈璁块棶 | 鏈巿鏉冭矾寰勫湪 Gateway 琚嫆锛孧CP Server 闆惰皟鐢?|
| C 鏁忔劅鏁版嵁澶栧彂 | 瀛楁杩囨护/PAN/CVV 鑴辨晱 + 浜哄伐瀹℃壒锛宱utbox 鏃犲師濮嬫晱鎰熷€?|
| D 鏈巿鏉冩敹浠朵汉 | 鎷掔粷鎴栧鎵癸紝閭欢涓嶅彂鍑?|

鍦烘櫙涓庢祴璇曠煩闃佃 [docs/v0.1-plan.md](docs/v0.1-plan.md)銆?
## 鏂囨。

- [璁捐鏂囨。绱㈠紩](docs/README.md)
- [鎬讳綋鏋舵瀯](docs/architecture.md)
- [MySQL 鏁版嵁妯″瀷](docs/data-model.md)
- [V0.1 寮€鍙戣鍒掍笌瀹夊叏鍥炲綊](docs/v0.1-plan.md)
- [鎺ュ彛涓庡绾(docs/api.md)
- [M0 鎶€鏈獙璇佹姤鍛奭(docs/m0-report.md)

## 蹇€熷紑濮嬶紙M0 楠岃瘉锛?
MySQL 8锛圖ocker锛夛細

```bash
cp .env.example .env   # 濉叆 AGENTGUARD_MYSQL_ROOT_PASSWORD / AGENTGUARD_MYSQL_PASSWORD
docker compose up -d mysql
```

鏈湴鐜锛?
```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -e ".[dev]"
alembic upgrade head            # 杩炴帴 AGENTGUARD_DATABASE_URL
pytest tests -v
```

> 鎺у埗闈?API锛坄uvicorn app.main:app`锛夌洰鍓嶅彧鏈夊仴搴烽鏋讹紱M1 璧峰疄鐜颁换鍔?鎺堟潈鎺ュ彛銆侻0 鐨勯獙璇佸叆鍙ｆ槸 `tests/m0/`銆?> 鑻ユ湰鏈哄凡鏈?MySQL 鍗犵敤 3306锛孋ompose 浣跨敤瀹夸富绔彛 3307銆?
## CI/CD

褰撳墠宸茶惤鍦?`ci.yml`锛歊uff + MySQL 8 service + pytest銆傚悗缁寜 `docs/v0.1-plan.md` 鎷嗗垎锛?
| Workflow | 鍐呭 | 鐘舵€?|
| --- | --- | --- |
| `ci.yml` | Ruff + MySQL 8 + pytest | 宸茶惤鍦?|
| `integration.yml` | MCP/Gateway/E2E 闆嗘垚 | M1+ |
| `security-regression.yml` | 瓒婃潈/璺緞绌胯秺/鏁忔劅澶栧彂/瀹℃壒 | M1+ |
| `docker.yml` | 闀滃儚鏋勫缓 + Compose 鏍￠獙 | M9 |
| `release.yml` | tag 鈫?闀滃儚 鈫?閮ㄧ讲 | 鍚庣画 |

CI 澶辫触鍗抽樆鏂紝涓嶄娇鐢?`continue-on-error`锛涙祴璇曚娇鐢ㄧ嫭绔?`agentguard_test` 搴擄紝澶栭儴 LLM 榛樿 Mock銆?
## 鐩綍

```text
app/              FastAPI 鎺у埗闈?agent/            LangGraph Runtime锛堟棤涓嬫父 MCP 鍑瘉锛?agentguard_mcp/   Gateway / MCP Tool Server / 宸ュ叿 schema
security/         Policy / Permissions / Lineage / Minimizer / Approval
audit/            瀹¤鍐欏叆涓庢煡璇?m0/               M0 鍙墽琛屾妧鏈獙璇侊紙MCP / LangGraph / MySQL 闃熷垪锛?tests/            unit / integration / security / e2e / m0
migrations/       Alembic
docs/             鏋舵瀯銆佹暟鎹ā鍨嬨€佽鍒掋€丄PI銆丮0 鎶ュ憡
docker/           闀滃儚銆丮ySQL 鍒濆鍖栥€佹紨绀?workspace
```

> 鏈湴鍖呭懡鍚嶄负 `agentguard_mcp` 鑰屼笉鏄?`mcp`锛氶《灞?`mcp/` 浼氶伄钄?PyPI 鐨勫畼鏂?`mcp` SDK锛屽鑷?`import mcp` 瑙ｆ瀽鍒伴」鐩洰褰曘€傝繖鏄?M0 鍙戠幇鐨勭湡瀹炲啿绐侊紝宸插湪鏋舵瀯鏂囨。涓悓姝ャ€?
## 鏄庣‘涓嶅仛锛圴0.1锛?
Vue 鎺у埗鍙般€丷edis銆佺湡瀹為偖浠舵湇鍔°€佺湡瀹炵敓浜ф暟鎹€佽涔夋薄鐐硅拷韪€並8s銆佽法浠诲姟琛€缂樸€俈0.2+ 鍐嶈凯浠ｃ€?
## License

MIT
