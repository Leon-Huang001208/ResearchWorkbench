# 正式接入 Tushare Pro、Tavily 与博查搜索（Bocha）并清理规划中数据源

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"新增纯 HTTP Provider 模块 providers_tushare.py 与 providers_web_search.py，并登记于既有 catalog/connections/connection_center/broker/providers 体系，零新增第三方依赖与外部存储边界。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在 SettingsWorkbench.tsx 注册博查搜索（bocha.svg 图标）与联网搜索文案标注，隐藏已停服的 bing 与重复占位的旧 ifind（保留已配置历史凭据清理入口），不改变前端路由或样式令牌体系。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"在 scripts/rwb_data_bridge.py 扩展 bocha 凭据配置及 tushare/tavily/bocha 纯 HTTP 本机探活与执行，完全沿用既有零服务器密钥与轮询桥接架构。","diagrams":[]} -->

## 宿主平台与验收范围

- **宿主平台**：Mac mini（macOS）
- **任务类型**：功能开发（DataHub 纯 HTTP 金融/搜索数据源接入 + 前端设置页清理）
- **本平台验收范围**：macOS 本地 Python/JS 离线单元测试、`UI_STANDARDS.md` 令牌门禁、文档治理与项目约束门禁、`18088` 开发预览及 GitHub CI 必需检查。真实 Tushare / Tavily / Bocha 线上调用需用户配置个人 Token/API Key 后实测，不在无凭据 CI 中伪造实盘结果。

## 变更摘要

1. **纯 HTTP `Tushare Pro` Provider（`app/research_web/datahub/providers_tushare.py`）**：
   - 无需安装第三方 `tushare` SDK，通过受控 `httpx` POST `https://api.tushare.pro`（禁止重定向、响应体积上限、无密钥日志）实现 `search_assets`（`stock_basic`）、`trading_calendar`（`trade_cal`）、`market_bars`（`daily`，手→股 `×100`、千元→元 `×1000` 单位归一化）与 `financials`（`fina_indicator`）及轻量 `probe()`。
2. **纯 HTTP 联网搜索 Provider（`app/research_web/datahub/providers_web_search.py`）**：
   - 同时支持 **`bocha`（博查搜索）**（`https://api.bochaai.com/v1/web-search`）与 **`tavily`（Tavily）**（`https://api.tavily.com/search`）接入 DataHub `search_web` 能力及 `probe()`，严格校验结果链接仅限 `http/https`。
3. **全链路注册与多用户本机桥接**：
   - 接入 `connections.py`、`catalog.py`（总源数 `84→85`，三项均 `integration_completed=True`）、`connection_center.py`、`broker.py`、`providers.py` 与 `scripts/rwb_data_bridge.py`（本机独立探测、探活与查询执行）。
4. **前端「设置 / 数据源」清零「规划中数据源」**：
   - `SettingsWorkbench.tsx` 与 `app/research_web/ui/static/icons/sources/bocha.svg`：新增博查搜索配置项，明确标注 Tavily 与博查为「联网搜索」；隐藏微软已停服的 `bing` 与和已正式接入 `ext_ths` 重复占位的旧 `ifind`（已配置的历史凭据仍保留删除入口）。

## 验证证据

- `ruff check` / `black --check` / `isort --check-only`：通过
- `pytest tests/unit/test_tushare_and_web_search_providers.py tests/research_web/test_datahub_catalog.py tests/research_web/test_connection_center.py tests/unit/test_rwb_unified_cli_bridge.py -q`：**122 passed**
- `python scripts/dev_preview.py build-ui`：成功构建 `shell-dist`
- `node scripts/check_ui_tokens.mjs --project .`：**PASS**（0 新增裸 `px` / 裸颜色）
- `RWB_REQUIRE_SHELL_DIST=1 node --test tests/javascript/research_web_settings_*.test.mjs tests/javascript/research_web_shell_components.test.mjs tests/javascript/research_web_connections_ui.test.mjs tests/javascript/research_web_tokens.test.mjs`：**77/77 passed**
- `python scripts/generate_py_file_index.py`、`python scripts/check_doc_sync.py`、`node .agents/project-constraints.mjs --project . --base origin/master`：随本次提交验证通过
