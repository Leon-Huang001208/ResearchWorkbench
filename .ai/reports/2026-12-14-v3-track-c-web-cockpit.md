# V3 Track C — RWB Web「投研指挥舱」（`#/market?view=cockpit`）阶段交付报告

## 1. 宿主平台与任务归属声明

- **宿主平台**：`macOS`（24GB Mac mini 开发/构建机）
- **任务类型**：功能开发（RWB Web「投研指挥舱」全栈实现）
- **本平台验收范围**：`pit_cockpit_routes.py` 挂载、API 参数文档门禁、`shell-dist` ESM 重建、UI Token 预算门禁、JS 导航与壳层校验、文档中心与进度台账同步
- **他平台状态**：Windows 原生 / CI = `NOT_RUN`；Linux 原生 / Docker = `NOT_RUN`

## 2. 架构复核标记（Architecture Review）

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"新增纯标准库路由模块 app/research_web/pit_cockpit_routes.py（零 research_engine 顶层导入，sqlite3 mode=ro 读 + fcntl.flock/WorkDisk APFS UUID 写锁）并单点挂载至 main.py（/api/research/pit-cockpit/* 共 7 条端点），保留既有 FastAPI 单进程拓扑、X-Research-User-Action 写保护与 Clean Web Wheel 隔离契约，已登记至 architecture-map.json 与 04-api.md。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 MarketWorkspace 与 shell-bridge 边界内新增 PitCockpitWorkspace.tsx 与 100% token 化样式 pit-cockpit.css（0 新增 bare px>3、0 bare #hex），通过 #/market?view=cockpit 接入市场土壤/配置、常胜框架衰减灯与 Kill-Switch 消融、因子货架与 SW1 31 行业周期及个人持仓止损 CRUD，并保留既有 4 项 marketTabs/MARKET_HUB_VIEWS 导航契约与测试。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api-contract","structure":"unchanged","reason":"新增的 7 条 /api/research/pit-cockpit/* 端点均显式声明 Query/Path/Header description 与 Pydantic extra=forbid 请求体，已同步至 docs/manual/api-reference.json 与 API Atlas 产物，未破坏任何既有 API 契约。","diagrams":[]} -->
<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"仅在 scripts/documentation_center.py 与 scripts/build_research_web_api_atlas.mjs 将 /api/research/pit-cockpit 路由归入 frameworks（研究框架）并重新同步 api-reference.json 与 outputs/research-web-architecture/*.html，未改变文档中心页面清单、只读提供器或 CSP 边界。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"Registered Track V3-C offline Python/JS cockpit tests in select_ci_pytest_shard.py (319->320) and ci_scope.py without altering CI workflows or shard topology.","diagrams":[]} -->

## 3. 核心交付摘要

1. **纯标准库后端（`app/research_web/pit_cockpit_routes.py` + `app/research_web/main.py`）**：
   - `GET /api/research/pit-cockpit/overview`（`profile=aggressive|balanced`）
   - `GET /api/research/pit-cockpit/factors`（`category`, `audit_status`, `q`, `sort_by`, `limit`）
   - `GET /api/research/pit-cockpit/industries`（`sort_by`, `limit`）
   - `GET /api/research/pit-cockpit/journal`（`symbol`, `limit`）
   - `POST /api/research/pit-cockpit/journal`（`X-Research-User-Action: ?1` + POSIX `flock` + APFS UUID 核验）
   - `PATCH /api/research/pit-cockpit/journal/{entry_id}`（止损调整 / 平仓结算 / 复盘教训）
   - `DELETE /api/research/pit-cockpit/journal/{entry_id}`
2. **React「投研指挥舱」前端（`#/market?view=cockpit`）**：
   - 新增 `PitCockpitWorkspace.tsx` 与 `pit-cockpit.css`，复用 `GlassCard`、`Badge`（零圆点）、`SegmentedControl`、`DataTable`、`RefreshButton`、`StateView`、`StatusBanner`、`Field`、`Select`、`Button`。
   - 接入 `PrimaryRail.tsx`、`MarketWorkspace.tsx`、`entry.tsx`、`workspace-types.ts`、`ui/core.mjs`、`ui/market-hub.mjs`、`ui/shell-bridge.mjs`、`ui/module-navigation.mjs`、`ui/navigation-catalog.mjs` 并重建 `app/research_web/ui/shell-dist/`。
3. **文档中心与进度同步**：
   - `scripts/documentation_center.py` 与 `scripts/build_research_web_api_atlas.mjs` 将 `/api/research/pit-cockpit` 映射至 `frameworks`（「研究框架」）。
   - 同步 `docs/manual/api-reference.json`、`outputs/research-web-architecture/*.html`、`docs/architecture/research-web/*`、`docs/research-web-ui.md`、`app/research_web/ui/progress-data.json`、`docs/CHANGELOG.md` 与 `docs/generated/py_file_index.md`。

## 4. 验收测试与 CI 登记记录

- **Python 集成/隔离测试（`tests/research_web/test_v3_pit_cockpit_ui.py`）**：单文件 `11/11` 通过（覆盖 Wheel 隔离、7 端点契约、缺失 PIT 湖降级、`X-Research-User-Action: ?1` 403/503/404 门禁、POSIX `flock` 与 CRUD 持久化、真实 `lake/research.sqlite3` 路径与日历/代码/JSON/0.0 排序边界）；连同 `test_api_parameter_docs.py`、`test_documentation.py`、`test_documentation_center.py` 与 `test_shell_assets.py` 合计 **`79 passed`**，以及 `test_select_ci_pytest_shard.py` + `test_ci_scope.py` **`36 passed`**。
- **前端 JS 契约测试（`tests/javascript/research_web_pit_cockpit.test.mjs`）**：单文件 `6/6` 通过（覆盖 `#/market?view=cockpit` 路由解析、`PrimaryRail` 入口、`market-hub` 控制器状态与配置切换竞态防护、4 面板渲染、二次确认删除及样式零令牌违规）；连同导航/令牌/治理/壳层等关联测试文件合计 **`268 passed`**。
- **Gate 1 / Gate 2 终审结论**：最终树已完成 Gate 1（`79 passed` pytest、`36 passed` 单元测试、`268 passed` JS 测试）及 Gate 2（Reviewer + Challenger 均返回 **`PASS`**）。
- **CI 分片与范围登记**：已登记至 `scripts/select_ci_pytest_shard.py`（`319 → 320`）、`scripts/ci_scope.py`、`tests/unit/test_select_ci_pytest_shard.py` 与 `tests/javascript/actions_quota_governance.test.mjs`。
