# Phase P2 · 第 30 轮前端信息架构、导航收束与个人/共享偏好分层（R30.1C / 30.2B / 30.3C / 30.5C / 30.6B / 30.7C / 30.8C）

macOS 前端壳层迭代（分支 `codex/p2-ia-nav-prefs`），在不破坏既有路由与壳层合同、零新增依赖且不扩张 `app/research_web/ui/app.mjs` 的前提下，落地第 30 轮前端 IA 与交互闭环：

1. **R30.1C 一级导航收束与可固定常用项**：在 `navigation-catalog.mjs` 与 `PrimaryRail.tsx` 保持 `PRIMARY_NAVIGATION` 全部既有路由兼容的同时，提供 6 个核心业务工作区 + 能力 + 统一管理中心入口（`data-rail-management-entry`）与账号同步的可固定常用项（`data-rail-favorites` / `data-rail-pin-toggle`）。
2. **R30.2B 个人偏好与共享配置拆分**：新增 `AvatarPrefsPopover.tsx` 挂载于 `Topbar.tsx`，集中承载「仅当前个人账号生效」的即时可逆偏好（主题外观、图表涨跌色、字号密度、启动视图），团队/系统/渠道配置保留在管理中心规范路由。
3. **R30.3C 启动优先级与可选今日总览（`#/today`）**：新增 `TodayWorkspace.tsx` 并在 `core.mjs`、`navigation-catalog.mjs`、`module-navigation.mjs`、`navigation.py`、`page-guide-catalog.ts`、`workbench.tsx` 完整登记；`resolveStartupRoute` 按「有效深链接 → 复核权限后恢复上次视图 → 个人默认首页/今日页」三级优先级解析。
4. **R30.5C 安全返回原段落**：新增 `safe-return.ts` 及顶栏返回控制，记录 `{ route, documentId, paragraphId, versionHash, hasUnsavedDraft }`；返回前先比对 `versionHash`，版本变更时触发差异确认弹窗，绝不静默覆盖未保存内容。
5. **R30.6B 行动归并全局待办抽屉**：新增 `GlobalInboxDrawer.tsx`（由 `Topbar.tsx` 触发、`OverlaysHost.tsx` 挂载），同根因数据延迟重试归并为单条待办并保留全部重试记录，独立审批保持分项，待处理行动与已读/历史分离，深链接跳转前核权。
6. **R30.7C 共享配置差异预览弹窗**：新增 `SharedConfigDiffModal.tsx` 及 `computeConfigDiffs` / `planConfigApplyPolicy`，展示修改前后差异、影响范围与 `saved` / `pending` / `active` / `failed` 生命周期状态，明确保障不强制重启正在运行的任务。
7. **R30.8C 账号与设备偏好分离及撤权即时清理**：新增 `device-prefs.ts` 分离账号同步收藏/命名视图/启动偏好与本机布局/临时筛选/草稿位置；提供 `purgeRevokedReferences`（前后端双侧实现）即时清理已撤权资源标题、搜索提示、最近访问与收藏引用。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"本批仅在既有 React 壳层（app/research_web/ui_frontend/src/）及前端路由目录内新增 R30 视图与交互组件（AvatarPrefsPopover、TodayWorkspace、GlobalInboxDrawer、SharedConfigDiffModal、device-prefs、safe-return），无新增运行节点、外部连接、持久化数据库或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"app/research_web/navigation.py 仅新增 OPTIONAL_WORKSPACE_ROUTES 常量与纯函数 resolve_startup_route / purge_revoked_references，不新增 HTTP 端点、后台进程或研究引擎。","diagrams":[]} -->
