# 左侧主导航栏、顶栏、通知抽屉与默认首页收口

macOS 前端收口与真实数据接入（分支 `fix/remove-rail-settings`，基于 `origin/master` `2b1d437daf8c578969eedf2b1e670269899d41a5`）。

## 改动要点

- **`app/research_web/ui_frontend/src/PrimaryRail.tsx`**：移除底部与顶栏右上角重复的 ⚙️「管理中心」按钮、📌「固定常用项」管理器及悬停子菜单内联钉选按钮，左侧栏回归纯净 10 个一级模块图标（保留底层 `device-prefs.ts` 偏好能力）。
- **`app/research_web/ui_frontend/src/Topbar.tsx`**：移除与既有 `account-menu.mjs` 重叠的 `<AvatarPrefsPopover />` 冗余头像按钮，顶栏右上角保留 🔔「通知」及原有 `.navigation-footer` 设置/多用户账号入口；从 `⌘K` 全局搜索移除与通知抽屉重复的「今日总览」入口。
- **`app/research_web/ui_frontend/src/live-inbox-feed.ts`、`GlobalInboxDrawer.tsx`、`OverlaysHost.tsx`、`p2-ia-nav-prefs.css`**：
  - 将「全局待办与提醒」统一更名为「通知」，按 `UI_STANDARDS.md` 重构抽屉为 `24rem` 全高三段式极简布局，底栏仅保留「通知设置（`#/settings/channels`）」（移除重复的「今日总览」入口）；
  - 新增 `live-inbox-feed.ts` 并行安全聚合 5 路现有只读后端接口（`/api/research/report-workflows`、`/api/research/data/catalog`、`/api/research/fingpt-harness/sessions?limit=12`、`/api/research/datahub/onboarding/tasks?limit=20`、`/api/research/asset-notifications`），为顶栏 🔔 角标与「通知」抽屉提供真实待办、待审批、数据源异常与历史完成记录，并持久化本地已读/完成状态与静默刷新。
- **`app/research_web/ui_frontend/src/SettingsWorkbench.tsx`、`device-prefs.ts` 与 `entry.tsx`**：将「设置 / 通用 -> 默认首页」选项同步为当前全部 10 个左侧主导航一级模块（兼容旧值 `#/today`、`#/assets`、`#/simulation/etf`、`#/fingpt`），同步账户启动偏好并在 `entry.tsx` 壳层启动空 hash 时自动落地（`app.mjs` 保持零改动）。
- **`app/research_web/ui_frontend/src/datahub-center/DataHubCenterWorkspace.tsx`、`DataHubTriageBanner.tsx`、`model.ts` 与 `datahub-center.css`**：按方案一极简收口 `设置 / 数据源` 首屏——移除冗余大标题块与顶部多行权限横幅（权限边界收至页脚单行并保留 `data-datahub-nl-permission-disclosure`）、将「数据源」调至第 1 顺位并将 8 个模块精简为短标签一行舒展排布、将四级异常分诊默认折叠为单行摘要条（点击任一分诊筛选或展开即时显示明细），同时在 `buildImpactSummary` 与 `classifyQualityIssues` 中跳过已停用（`disabled`）数据源，消除停用源误报阻断。
- **`tests/javascript/research_web_p2_ia_nav.test.mjs`**：补充导航收口、「通知」命名、隐藏重复「今日总览」前台入口、10 模块默认首页与 `buildLiveWorkspaceFeed` 真实聚合投影测试。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"前端侧复用现有 5 路只读 /api/research/* 接口在 live-inbox-feed.ts 中为通知抽屉做真实数据投影，配合 PrimaryRail/Topbar 极简收口、GlobalInboxDrawer 视觉重构、下线重复的今日总览前台入口及默认首页同步，未新增后端路由、依赖或改变权限边界。","diagrams":[]} -->
