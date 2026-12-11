# 市场全景、资产图表 F9 与全局外观/壳层同步交付报告（2026-12-11）

- **范围**：
  1. **市场全景与盘前兜底（`MarketWorkspace.tsx`、`market-hub.mjs`、`market-dashboard.css`、`datahub/__init__.py`、`providers_*.py`）**：
     - 升级原生 React 市场模块（市场全景 / 综合排名 / 板块与情绪 / 宏观与择时 / 财经日历 5 视图）及盘前空行情最近有效交易日兜底策略，并保留历史静态资产以满足安装与架构契约。
  2. **资产图表、F9 与自选工具（`AssetWorkspace.tsx`、`StockResonancePanel.tsx`、`asset-wind-rail.mjs`、`asset-chart.mjs`、`asset-f9-view.mjs`、`asset-layout.css`、`watchlist-tools.mjs`）**：
     - 增强 K 线叠加层、Wind 侧栏、F9 视图与自选矩阵工具。
  3. **全局外观、壳层与设置/运营/推演打磨（`shell-loader.mjs`、`page-guide-catalog.ts`、`appearance.css`、`shell.css`、`settings-panel.css`、`Topbar.tsx`、`OperationsWorkspace.tsx`、`SettingsWorkbench.tsx`、`SimulationWorkspace.tsx`）**：
     - 抽离浏览器壳层恢复加载器 `shell-loader.mjs`（兼容 `__RWB_BASE_PATH__` 子路径挂载）以保持 `app.mjs <= 256 KiB`，同步页面指引与全局样式打磨，完整保留 `#428`–`#438` 能力。
- **架构影响核查**：复用既有前端 React 壳层、DataHub 与静态资产服务边界，未新增进程、端口、数据库表或外部依赖。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Synced Market Hub React views, Assets/F9 chart controls, page guide catalog, shell-loader extraction with __RWB_BASE_PATH__ support, and global appearance/settings/operations/simulation CSS polish within the existing frontend shell boundary without adding processes or dependencies.","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"Added pre-open empty-market last-valid-session fallback in datahub/__init__.py and provider resilience refinements in providers_external/global_indices/public_phase2 within existing DataHub snapshot/provider contracts.","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"Updated asset-page-bridge, watchlist boards/columns/preview/tools, and asset/simulation workbench UI views without changing workbench API routes, storage schemas, or process topology.","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"Registered new tests/research_web/test_datahub_preopen_fallback.py into scripts/select_ci_pytest_shard.py (301 -> 302) and updated selector count assertions without adding workflows, jobs, runners, or timeouts.","diagrams":[]} -->
