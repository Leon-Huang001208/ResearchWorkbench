# 2026-12-16 设置页「插件与沙箱」（`#/settings/plugins`）原生 React 迁移

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"将设置页「插件与沙箱」（#/settings/plugins）及能力中心插件子页（#/skills?kind=plugin）统一从原生 innerHTML 挂槽迁移为原生 React 组件 PluginsSettingsTab.tsx（修复 SkillsWorkspace.tsx 中指向 #/settings/operations 的陈旧链接为 #/settings/plugins，消除双份 [data-plugin-workspace] 冲突），严格复用既有 /api/research/plugins、/api/server/plugins/*、/api/research/sessions 契约与标准组件库，plugins-workspace.mjs 保留导出供既有契约单测兼容且自动跳过 [data-rwb-react-plugins]，不改动后端路由、拓扑、权限边界或依赖。","diagrams":[]} -->

Product-Progress: not-required — 设置页既有「插件与沙箱」及能力中心插件子页原生 React 统一迁移与 UI_STANDARDS 对齐，无新增产品模块、后端接口或用户权限变更。

- **宿主平台与任务类型**：macOS（Mac mini）Web 前端原生 React 迁移（功能开发 / UI 重构）；验收范围为本机 macOS 构建、UI Token 预算门禁、文档治理、项目约束检查、全量相关前端单测与无头 Chrome 明暗实机验收；Windows / Linux 保持 `NOT_RUN`。
- **核心改动**：
  - 新增 `app/research_web/ui_frontend/src/PluginsSettingsTab.tsx` 并经 `entry.tsx` 导出，实现 `#/settings/plugins` 与 `#/skills?kind=plugin` 共用的完整原生 React 状态机与 UI（零 `dangerouslySetInnerHTML`、零内联 `<svg>`、零状态圆点、统一 `46rem` 单栏零外框/零横线 `.rwb-sp-card`、`TightSelect` 下拉、`GlassModal` 卸载确认、`StateView` 互斥首次骨架与静默刷新、`SecretInput` 提交前同步清空、过滤选中同步防误删隐藏项、切换范围/组件/插件/导入/卸载竞态取消）。
  - 更新 `app/research_web/ui_frontend/src/SettingsWorkbench.tsx`、`app/research_web/ui_frontend/src/SkillsWorkspace.tsx`、`app/research_web/ui/app.mjs`、`app/research_web/ui/plugins-workspace.mjs`、`app/research_web/ui_frontend/src/styles/settings-panel.css` 与 `app/research_web/ui_frontend/src/styles/phase3-skills-reports.css`：将两处插件入口统一交由 React 独占渲染，修复 `SkillsWorkspace.tsx` 指向 `#/settings/operations` 的旧链接为 `#/settings/plugins`，隔离旧版 `plugins-workspace.mjs`（保留导出供既有契约单测兼容）。
  - 新增 `tests/javascript/research_web_settings_plugins_react.test.mjs` 并同步更新 `research_web_phase3_skills_reports.test.mjs` 与 `research_web_phase3_pages.test.mjs`，覆盖全生命周期、XSS 逃逸、权限默认未勾选、非管理员权限边界、本地 MCP 沙箱阻断、密钥同步清空、过滤选中一致性、待审调用审批与跨范围过时响应取消。
- **未验证项**：Windows / Linux 原生及 Docker 产品验收保持 `NOT_RUN`。
