# 技术选型、重复依赖与扩展机制治理（Phase 7 · 4H）

本文件定义 Research Workbench 的现役扩展机制唯一权威入口、技术选型收敛原则，以及经 `scripts/check_dependency_hygiene.py` 实测核验的依赖清理清单。

## 1. 扩展机制权威收敛

| 扩展类别 | 唯一现役入口 | 冻结遗留体系（禁止新增） |
| --- | --- | --- |
| **数据源与行情/基本面 Provider** | `app/research_web/datahub/`（`ProviderBinding`、`providers_*.py`、`external_sources.json`） | `connectors/`、`core/connectors/`、`data_layer/adapters/`、`data_sources/` |
| **Skill / Connector / Plugin 能力** | `app/research_web/capabilities/` 统一目录注册表（纳管 `skills/`、`research_skills/`、`plugins/`） | 独立平行注册表、遗留 `cognitive_agents/` |
| **入站 / 出站 MCP** | `app/research_web/mcp_facade/`（入站只读 OAuth/PAT）与 `app/research_web/mcp_runtime/`（出站） | `research_workbench_mcp_server/`（独立未接线包） |
| **研究运行时适配** | `app/research_web/client.py` + `app/research_web/runtime/` | `runtimes/dsh/`（遗留 AlphaFoundry 桥接，零 Web 引用） |

## 2. 技术选型收敛标准

- **HTTP 客户端**：现役 Python 统一使用 `httpx`；新代码禁止引入 `requests` 或 `urllib3` 直调（`httpx2` 仅限于既有 `mcp_runtime/sdk_host.py` MCP SDK 兼容边界）。
- **数据库与持久化**：Research Web 统一使用标准库 `sqlite3` + 可选 `psycopg`（研究仓）；`sqlalchemy` + `alembic` 仅保留给遗留平台兼容，禁止在 `app/research_web/` 新增依赖。
- **结构化日志**：统一使用 `core.observability` / `logging`（或既有 `structlog`），禁止新增 `python-json-logger` 等重复日志库。
- **金融计算与回测**：Web 与离线引擎共享的纯数学/代码/量纲/PIT 原语统一沉淀在纯标准库 `core/`；`vectorbt` 与 `backtrader` 仅属遗留 `signal_lab/`，禁止在现役研究流引入。

## 3. 待单独授权的依赖清理提案（本批未修改依赖锁）

以下变更涉及修改 `pyproject.toml` / `requirements/web.in` / `requirements/web.lock`（按项目规则需用户明确授权），经 `python3 scripts/check_dependency_hygiene.py --project .` 实测确认：

1. **零直接导入的死依赖（建议移除）**：
   - `python-json-logger`（`pyproject.toml`，全仓 0 导入）
   - `anthropic`（`pyproject.toml`，全仓 0 导入）
   - `urllib3`（`requirements/web.in`，全仓 0 直接导入，仅 `requests` 传递依赖）
2. **仅遗留包使用的重型依赖（建议从 `pyproject.toml` 基础 `dependencies` 迁入 `[project.optional-dependencies].legacy`）**：
   - `vectorbt`、`backtrader`、`langgraph`、`sentence-transformers`、`pgvector`、`sqlalchemy`、`alembic`（在 `app/research_web/` 与 `research_engine/` 均为 0 导入）。
