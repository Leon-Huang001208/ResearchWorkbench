# Swarm Wave 5 九轨 18 维全面工程跃升集成报告（2026-12-31）

## 交付范围与平台声明

- **宿主平台**：macOS（Mac mini 24GB），任务类型：全栈架构拆解 / CSS 零欠账 / 实时可观测性与 BFF 接线 / 数据湖 DuckDB 加速与在线热备 / 协作 UX / AI FinOps & BI / 领域事件总线与安全治理，以及 macOS 本平台联合验收（Windows/Linux 原生实机与跨平台 CI 保持 `NOT_RUN`，由对应设备通过 `scripts/platform_handoff_verify.py` 接手）。
- **分支与合并基线**：`codex/swarm-wave5-overhaul`（基线 `origin/master` `a4bd559c7`，含 Wave 4 PR #693 与 CJK 拼音/FinGPT `@mentions` 热修 PR #695）。
- **九轨 18 维无冲突合流（Tracks A–I，188 个唯一源码/测试文件，仅 1 处 `test_local_store_integration.py` 与 PR #695 文件尾追加冲突并无损合并双方用例）**：
  1. **Track A（`w5-css-zero-assets`）**：23/23 样式表达成 `barePx=0/0`、`bareColor=0/0`（0 欠账），`tsxInnerHtmlTotal=0`、`tsxLegacyHostTotal=0`，`shell.js` ~172 KiB + 35 个按需 chunk（最大 `ws-assets` 190 KiB，0 循环分包警告）。
  2. **Track B（`w5-fe-splits-wire`）**：拆分 6 个前端巨石 TSX 至 `<1,100L`（`AccountHistoryWorkspace`、`FinGPTRichComposer`、`IntelCalendarWorkspace`、`OverlaysHost`、`ReportClaudeSidebar`、`StrategyJournalWorkspace`），接入 `VirtualList`、`useLocalDraft`（含 FakeDOM 定时器护栏）、`GlassModal` 焦点陷阱与 DataHub FinOps 成本状态条。
  3. **Track C（`w5-live-wiring`）**：主路径接线 DataHub 滑动窗口熔断器/命中率并新增 `GET /api/research/data/reliability`；接线 ETag/304、SSE `Last-Event-ID` 重放与遥测 `GET /api/research/runtime/telemetry`；落地分级 429 限流与 `export_parts/charts.py` CSV 公式注入防护。
  4. **Track D（`w5-lake-db-bff`）**：将 `local_store/storage.py`（2,254L → 345L）拆入 `storage_parts/`，落地 6 表零 `SCAN` 复合索引、`duckdb_accel.py` Parquet F9/筛选等价加速（DuckDB 2.0.1，零 pydantic）、`?format=columnar` 列式预览、单标的聚合 BFF `GET /api/research/assets/{symbol}/bootstrap` 与 `scripts/lake_hot_backup.py` 在线热备 CLI。
  5. **Track E（`w5-be-splits-6`）**：拆分 6 个后端巨石（14,471L → 1,798L，全部 `<1,200L`：`calendar_parts/`、`pit_cockpit_parts/`、`report_workflows/{route_parts,office_parts}/`、`local_integrations/verifier_parts/`、`research_engine/ingest/lake_store_parts/`（零 pydantic）），新增 `scripts/sync_all_contracts.py` 一键同步/校验 CLI 并扩展 `scripts/ci_scope.py` 与 `scripts/README.md`。
  6. **Track F（`w5-legacy-mjs-ops`）**：拆分 `capabilities/seeds.py` → `seed_parts/`（388L）与 `fingpt_harness/events.py` → `event_parts/`（685L）；保持 `research_workbench_entrypoint/resident/` 扁平（33 `.py` 文件，0 源码子目录）；`resident/deploy.py` 接入部署后实时冒烟与自动回滚；新增 `deploy/docker-compose.prod.yml` 与 `docs/ghost-env-and-sunset-audit.md`。
  7. **Track G（`w5-collab-ux-ui`）**：新增 `CommandPaletteModal`、`OnboardingGuideCard`、`UndoToastHost`、`CollaborationPanels`、`wave5-collab-ux.css`（0/0 令牌合规）及 `multiuser/{share_links,sso_oauth}.py`（HMAC 限时水印分享链接 + SSO/OAuth2 PKCE 骨架）。
  8. **Track H（`w5-finops-bi-ai`）**：新增 `ai_finops.py`（语义响应缓存 + 模型分级路由）、`product_analytics.py`（无 PII 本地漏斗分析）、`decision_attribution.py`（PIT 1W/1M/3M 零未来偷看决策归因 BI）与 `ai_native_copilot.py`（自然语言自动化草稿解析、多文档矩阵与记忆召回）。
  9. **Track I（`w5-platform-bus-sec`）**：新增 `domain_events.py`（强类型领域事件总线）、`task_backpressure.py`（背压与过载保护）、`llm_privacy_guard.py`（LLM 密钥/PII/账号脱敏）、`scripts/platform_handoff_verify.py`（零 pydantic 跨平台验收 CLI）与 `scripts/ui_perf_and_compat_smoke.mjs`（FCP/LCP/Heap/移动端/打印 Playwright 冒烟）。

## 治理、契约与索引同步

- 在 `docs/architecture/research-web/architecture-map.json` 登记全部 Wave 5 新增子包（`calendar_parts/`、`pit_cockpit_parts/`；其余 `storage_parts/`、`seed_parts/`、`event_parts/`、`route_parts/`、`office_parts/`、`verifier_parts/`、`share_links.py`、`sso_oauth.py` 已归属既有前缀）、7 个新增核心模块及 3 项新增 HTTP 接口（OpenAPI 操作数 `871 → 874`，业务参数 `959 → 962`）。
- 通过 `python scripts/sync_all_contracts.py --sync` 同步 `docs/manual/*`、`outputs/research-web-architecture/*`、API Atlas 与 `docs/generated/py_file_index.md`，并同步更新 `docs/architecture/research-web/readme-review.json`、`scripts/ci_scope.py`、`scripts/README.md`、`tests/research_web/test_documentation_center.py` 与各受影响模块文档。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"将 fingpt_harness/events.py 拆入 event_parts/ 子模块并在 export_parts/charts.py 增加 CSV 公式注入防护，不改变 Harness 编排、路由契约或安全边界。","diagrams":[]} -->
<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"在 resident/deploy.py 增加部署后冒烟与自动回滚（resident 保持 33 文件扁平结构），新增 deploy/docker-compose.prod.yml 与 scripts/platform_handoff_verify.py，不改变 8088 单进程入口、一键安装与容器安全边界。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"达成 23/23 样式表 CSS 令牌 0/0 零欠账、零 TSX innerHTML、6 大 TSX 拆解并新增协作 UX 组件与 wave5-collab-ux.css，保持既有路由、壳层静态交付与 chunk 白名单架构不变。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"拆分 pit_cockpit_parts/ 并新增 runtime/telemetry、ai_finops、product_analytics、decision_attribution、ai_native_copilot、domain_events、task_backpressure 与 llm_privacy_guard 模块，保持既有单进程 FastAPI 拓扑与鉴权边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"将 local_store/storage.py 拆入 storage_parts/、扩展 DuckDB 加速与 ?format=columnar 预览、接线熔断器与 GET /api/research/data/reliability 及 scripts/lake_hot_backup.py，保持 DataHub 拓扑与凭据隔离边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"将 capabilities/seeds.py 拆入 capabilities/seed_parts/ 并保留既有 179 项能力种子与公开门面，不改变能力审批、原生投影或插件沙箱边界。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"将 report_workflow_routes.py 与 office_companion.py 拆入 route_parts/ 与 office_parts/ 并保留原有公开门面与路由签名，不改变报告工作流或安全边界。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"在 asset_routes.py 新增只读聚合接口 GET /api/research/assets/{symbol}/bootstrap 并优化工作台样式令牌与组件拆分，保持既有资产工作台架构与数据契约不变。","diagrams":[]} -->
<!-- architecture-review {"group":"local-integrations","structure":"unchanged","reason":"将 local_integrations/verifiers.py 拆入 verifier_parts/ 并保留原校验接口与公开符号，不改变 Tabbit/Office/Wind 探测与授权边界。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"新增 scripts/sync_all_contracts.py、lake_hot_backup.py、platform_handoff_verify.py 与 ui_perf_and_compat_smoke.mjs，并更新 scripts/ci_scope.py 与 scripts/README.md，保持四路分片、Project Constraints 与跨平台交接边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"在 multiuser/ 新增 share_links.py、sso_oauth.py 并在 gateway_parts/middleware.py 接线分级 429 限流，沿用既有独立私网网关、会话与租户隔离架构。","diagrams":[]} -->
<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"将 calendar_sources.py 拆入 calendar_parts/ 子模块并保留既有对外抓取与缓存接口，不改变事件研究与日历数据流架构边界。","diagrams":[]} -->
