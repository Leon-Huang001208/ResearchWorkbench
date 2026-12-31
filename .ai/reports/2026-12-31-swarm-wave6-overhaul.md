# Swarm Wave 6 九轨 18 维全面深化与收官集成报告（2026-12-31）

## 交付范围与平台声明

- **宿主平台**：macOS（Mac mini 24GB），任务类型：全栈架构拆解 / 前端全量 UX 接线与零循环分包 / 平台引擎与私网安全实时路由挂载 / DataHub 与数据湖提速 / 运维编排与废弃安全守卫，以及 macOS 本平台联合验收（Windows/Linux 原生实机与跨平台 CI 保持 `NOT_RUN`，由对应设备通过 `scripts/platform_handoff_verify.py` 接手）。
- **分支与合并基线**：`codex/swarm-wave6-overhaul`（基于 Wave 5 集成提交 `d9495bd35`，含 PR #697 `origin/master` 改动）。
- **九轨 18 维零冲突合流（Tracks A–I，187 个唯一源码/测试文件，0 跨轨重叠）**：
  1. **Track A（`w6-fe-ux-wire`）**：全量接线 `CommandPaletteModal`/`OnboardingGuideCard`/`UndoToastHost`/`CollaborationPanels`、`WorkspaceErrorBoundary`、`routePrefetch.ts` hover/focus 路由预取及 390px 移动端/打印样式打磨；与 PR #697 的 `shell.css` 改动无损合流并保持 `barePx=0/0`、`bareColor=0/0`。
  2. **Track B（`w6-fe-splits-market`）**：拆分 4 个行情/单标的/ETF 巨石 TSX 至 `<1,000L`（0 反向导入），引入 `VirtualMarketTable`、visibility+rAF 节流与单标的 BFF 客户端，彻底消除 Vite `ws-rsi <-> ws-rsi-core` 循环分包警告并预路由 Track C 拆分目录（`ws-assets` 降至 127 KiB）。
  3. **Track C（`w6-fe-splits-rsi-news`）**：拆分 5 个 RSI/研报库/资讯/FinGPT 计划巨石 TSX 至 `<1,000L` 与 `phase3-intel.css`（450L + 10 个 `intel_parts/*.css`，0 裸 px/色值，0 反向导入）。
  4. **Track D（`w6-be-live-routes`）**：将 `main.py` 拆入 `main_parts/`（降至 864L），实时挂载 11 项 `/api/research/platform/*` 平台引擎路由（`wave6_platform_routes.py`），新增进程 RSS/FD/事件循环延迟采集器并补齐全部 OpenAPI 业务参数文档。
  5. **Track E（`w6-multiuser-collab-sec`）**：私网网关实时接线 14 项协作与安全路由（SSO OAuth2 PKCE、离职交接与审计日志、限时水印分享链接、SSRF 防护团队通知 `webhook_notify.py`），落地 `idor_guard.py` IDOR/409 并发守卫与严格 CSP。
  6. **Track F（`w6-be-splits-fingpt-rep`）**：拆分 4 个 FinGPT 与报告工作流巨石模块至 `<1,000L`（`mentions_parts/` 171L、`mcp_bridge_parts/` 349L、`draft_handoff_parts/` 820L、`external_harness_parts/` 407L，0 反向导入）并批量消除 N+1 查找，保留 `@tftx` 等全量 GB2312 二级字拼音首字母检索。
  7. **Track G（`w6-datahub-lake-speed`）**：拆分 `providers_akshare.py`（471L → `akshare_parts/`）与 `providers_zhiqiu.py`（248L → `zhiqiu_parts/`），新增 `datahub/cache_guard.py` singleflight 防雪崩守卫、`local_store/quality_and_slowlog.py`（零 pydantic 直接加载通过）与 `static_delivery.py` 预压缩静态交付。
  8. **Track H（`w6-be-insights-ops`）**：拆分 4 个洞察/运行时巨石模块至 `<1,000L`（`calendar_insights_parts/`、`hot_insights_parts/`、`docker_runtime_parts/`、`hot_manager_parts/`），保持 `research_workbench_entrypoint/resident/*.py` 扁平（33 文件/0 子目录），加固 `Dockerfile`，新增零 pydantic `scripts/deploy_prod.py` 与 `deploy/launchd/com.rwb.lake-hot-backup.plist.example`。
  9. **Track I（`w6-legacy-sunset-audit`）**：新增 `app/research_web/deprecation_sunset.py`（RFC 8594 废弃注册表）、零 pydantic 守卫脚本 `scripts/check_legacy_sunset_guard.py` 与 `scripts/check_dep_security_and_drift.py`，升级 Playwright 性能/兼容冒烟并坚守 0 不安全 `.mjs` 删除。

## 治理、契约与索引同步

- 扩展 `scripts/check_research_architecture.mjs` 识别 `main.py` 委托的 `main_parts/{routers,resident}.py` 与 `mcp_bridge.py` 委托的 `mcp_bridge_parts/local_router.py`；在 `docs/architecture/research-web/architecture-map.json` 登记全部 Wave 6 新增子包/模块/脚本及 25 项新增路由（11 项 `/api/research/platform/*` + 14 项私网网关路由，4 项迁址路由同步更新）。
- 通过 `python scripts/sync_all_contracts.py --sync` 同步 `docs/manual/*`、`outputs/research-web-architecture/*`、API Atlas 与 `docs/generated/py_file_index.md`（主 FastAPI OpenAPI 操作数 `875 → 886`，业务参数 `970`，未登记命名 2xx 响应 `877`）；同步更新 `tests/research_web/test_documentation_center.py`、`docs/architecture/research-web/readme-review.json`、`scripts/select_ci_pytest_shard.py`（`383 → 389`）、`scripts/ci_pytest_weights.json`、`scripts/ci_scope.py`、`scripts/README.md`、`docs/modules/scripts.md` 与各受影响模块文档。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"将 fingpt_harness/mentions.py 与 mcp_bridge.py 拆入 mentions_parts/ 与 mcp_bridge_parts/ 并批量优化查找，保持既有 /mcp/harness 本地令牌校验、拼音检索与安全边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"将 docker_runtime.py 与 hot_manager.py 拆入 docker_runtime_parts/ 与 hot_manager_parts/（resident 保持 33 文件扁平结构），加固 Dockerfile 并新增 scripts/deploy_prod.py 与 lake-hot-backup launchd 模板，不改变 8088 单进程入口、一键安装与容器安全边界。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"全量接线 Wave 5/6 协作 UX 组件与 ErrorBoundary/路由预取，拆分 9 大超长 TSX 与 phase3-intel.css 至 <1,000L 且消除循环分包警告，保持 23/23 样式表 0/0 令牌合规、零 TSX innerHTML 与壳层静态交付架构不变。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"将 main.py 瘦身拆入 main_parts/，挂载 wave6_platform_routes.py 11 项 /api/research/platform/* 平台引擎路由，并新增 deprecation_sunset.py 与 static_delivery.py，保持既有单进程 FastAPI 拓扑与鉴权边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"将 providers_akshare.py 与 providers_zhiqiu.py 拆入 akshare_parts/ 与 zhiqiu_parts/，新增 cache_guard.py 单飞守卫与 local_store/quality_and_slowlog.py 质量/慢查询审计，保持既有 DataHub 拓扑与凭据隔离边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"将 draft_handoff.py 与 external_harness.py 拆入 draft_handoff_parts/ 与 external_harness_parts/ 并批量消除 N+1 查询，保留原有公开门面、路由与报告安全边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"hot","structure":"unchanged","reason":"将 hot_insights.py 拆入 hot_insights_parts/ 子模块并保留既有公开入口与聚类评分口径，不改变热点服务拓扑、数据流或安全边界。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"在既有独立私网网关 gateway_parts/{auth_admin_routes,team_routes,middleware}.py 接线 14 项 SSO PKCE、离职审计、分享链接与 SSRF 防护通知路由及 idor_guard.py/严格 CSP，沿用既有独立私网网关、会话与租户隔离架构。","diagrams":[]} -->
<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"将 calendar_insights.py 拆入 calendar_insights_parts/ 子模块并保留既有对外抓取、归一化与富化接口，不改变事件研究与日历数据流架构边界。","diagrams":[]} -->
<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"扩展 scripts/check_research_architecture.mjs 识别 main_parts/{routers,resident}.py 与 mcp_bridge_parts/local_router.py 显式委托挂载，并同步文档中心与 API Atlas，不改变固定页面白名单或离线 CSP 边界。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"新增零 pydantic 守卫脚本 check_legacy_sunset_guard.py 与 check_dep_security_and_drift.py，扩展 ci_scope.py、select_ci_pytest_shard.py（383→389）与 ci_pytest_weights.json 覆盖 Wave 6 模块与测试，保持四路分片、Project Constraints 与跨平台交接边界不变。","diagrams":[]} -->
