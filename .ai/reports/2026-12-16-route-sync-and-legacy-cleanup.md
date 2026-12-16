# 2026-12-16 全站路由同步、旧财经日历死栈清理与路由完整性守门

Product-Progress: not-required — 修复站内路由断链/权限守卫与导航口径漂移、移除已退役的旧财经日历死栈与设置加载期 HTML 回退并新增静态防回流检查，不新增面向用户的独立产品里程碑。

- **宿主平台与任务类型**：macOS 功能维护与前端路由一致性清理（分支 `fix/route-sync-and-legacy-cleanup`，基线 `origin/master`）。
- **核心改动**：
  1. **高优路由、权限守卫与导航口径对齐**：
     - 修复 `app/research_web/ui_frontend/src/IntelWorkspace.tsx` 断链（`#/settings/connections` → `#/settings/knowledge`）。
     - 修复 `app/research_web/ui/settings.mjs` `resolveSettingsSection`，改为按 `navigation-catalog.mjs` 的 `adminOnly: true` 动态拦截非管理员访问（`users` 与 `security` 一致受保护）。
     - 从 `app/research_web/ui_frontend/src/SettingsWorkbench.tsx` `#/settings/legacy` 归档列表中移除已回归主导航的 `#/reports`，并将 `#/settings/account` 直接指向 `#/account`。
     - 在 `app/research_web/ui/core.mjs` 退役 `#/settings/docs` 与 `#/market?view=calendar` 白名单项，并在 `legacyRouteTarget` 统一重定向至 `#/settings/general` 与 `#/intel/timeline`。
     - 修复 `app/research_web/ui_frontend/src/PrimaryRail.tsx` 对 `#/assets/indexes|funds|bonds` 的模块归类（高亮 `assets` 而非 `market`）。
     - 对齐 `app/research_web/ui_frontend/src/Topbar.tsx`（`QUICK_COMMANDS`）与 `PrimaryRail.tsx`（补齐 6 个缺失活跃子页：`#/market?view=cockpit`、`#/assets/search`、`#/simulation/strategies`、`#/simulation/events`、`#/simulation/scores`、`#/skills?kind=connector`，修正 `#/assets`「自选终端」vs `#/assets/search`「全市场看盘」命名，移除已下线 `#/aihot/daily`）。
     - 对齐 `app/research_web/ui_frontend/src/page-guide-catalog.ts`（新增 `market-cockpit`、`simulation-strategies`、`simulation-events`、`simulation-scores`，修正资产命名，删除退役 `market-calendar`）。
     - 对齐 `app/research_web/ui/module-navigation.mjs`（仅在直接访问 `#/intel/signals` 时展示 `signals` 条目并移除不可达的 `aihot` 死分支，同时保持 `marketTabs` 与 `cockpitMarketTab` 既有合同测试）。
  2. **彻底退役旧财经日历死栈**：
     - 将 `app/research_web/ui/market-calendar.mjs` 收缩为 5 行退役占位 stub（仅导出 `RETIRED_MARKET_CALENDAR_REDIRECT = '#/intel/timeline'`，零 `innerHTML`、零运行时导入，同时兼容现有 Bootstrap 静态资产校验契约）。
     - 清理 `app/research_web/ui/app.mjs`（移除 `market-calendar.mjs` 导入与 `marketController`，`app.mjs` 降至 261,641 B 严格低于 256 KiB 预算）、`market-hub.mjs`、`shell-bridge.mjs`、`market-dashboard.mjs`、`MarketWorkspace.tsx`（移除 `CalendarHostView`）、`workspace-types.ts` 与 `SecondarySidebar.tsx` 死分支。
     - 更新 `tests/javascript/research_web_market_calendar.test.mjs` 及相关市场/壳层单测以验证重定向与死栈清理，并同步 `docs/research-web-ui.md`。
  3. **低风险遗留挂槽清理**：
     - 在 `SettingsWorkbench.tsx` 中删除 `HtmlIslandHost` 与 `ReplaceWithIslandHost`，将 `data`/`local`/`hot` 加载期回退统一替换为 `<StateView variant="loading" layout="cards" />`，并在 `KnowledgeAndStorageTab` 的原生分组标记 `data-research-knowledge-root="native"` / `data-research-warehouse-root="native"`（同步在 `app.mjs` 与 `knowledge-settings.mjs` 跳过 `="native"`，保持既有 `research_web_settings*.test.mjs` 合同零破坏）。
     - 在 `AccountHistoryWorkspace.tsx` 中移除无消费者且无测试引用的空 `data-account-native-slot`，修复 `#/settings/account` → `#/account`；保留 `AccountSection`（`research_web_phase3_pages/ops` 与 `research_web_ops_shell_polish` 单测显式覆盖）、导出的 `LocalDataBridgeSection`/`TenantLocalDataSourcesPanel` 及 `AssetWorkspace.tsx` 的 `data-asset-news-slot`（`research_web_shell_components.test.mjs` 与 E2E 显式断言）。
  4. **静态防回流守门**：
     - 新增 `scripts/check_ui_route_integrity.mjs` 与 `tests/javascript/research_web_route_integrity.test.mjs`，零浏览器依赖验证跨清单一致性、全站内部 `#/...` 链接有效性与遗留 `innerHTML`/`LegacyMarkup`/`HtmlIslandHost`/`ReplaceWithIslandHost` 只降不升棘轮。
- **未改动边界**：
  - 未触碰 `#/settings/plugins`、`SkillsWorkspace.tsx` `[data-plugin-workspace]`（由并行 PR 负责）与 `.github/workflows/`；不涉及后端 API、常驻服务、依赖锁或桌面端。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"本次仅对齐现有前端路由/导航元数据、移除已退役旧财经日历死栈与设置加载期 HTML 回退并增加静态路由完整性检查，不改变前后端进程拓扑、API 契约、认证边界或持久化结构。","diagrams":[]} -->
