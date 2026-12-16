# 2026-12-16 修复设置页「插件与沙箱」分组空态大号居中字号与 StateView 裸文本包裹

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"将 PluginsSettingsTab.tsx 中三处分组内空态（未找到匹配、尚未导入扩展包、暂无待审快照）由全页级 StateView 改回设置页统一标准左对齐紧凑行（.rwb-sp-plugin-empty-state.is-borderless + .rwb-sp-row-title / .rwb-sp-row-desc），并在 components.tsx 的 StateView 中将字符串/数字 children 自动包裹 <p> 以确保全站空态/错误态说明稳定命中 .rwb-state p 样式，不改动后端路由、依赖或工作流。","diagrams":[]} -->

Product-Progress: not-required — 针对 PR #475 迁移后的「插件与沙箱」设置页空态排版缺陷与 `StateView` 文本包裹的局部修复，无新增功能或接口变更。

- **宿主平台与任务类型**：macOS（Mac mini）Web 前端最小修复；验收范围为本机 macOS 构建、UI Token 预算门禁、路由完整性检查、文档治理、项目约束检查、相关 JS 单测（含无 `shell-dist/` 跳过守卫）及真实无头 Chrome 深浅色视觉验证；Windows / Linux 保持 `NOT_RUN`。
- **核心改动**：
  - `app/research_web/ui_frontend/src/PluginsSettingsTab.tsx`：三处分组空态改回 `.rwb-sp-plugin-empty-state.is-borderless` + `.rwb-sp-row-copy`（`.rwb-sp-row-title` 13px + `.rwb-sp-row-desc` 12px 静音色左对齐），与其余 15 个设置页完全一致。
  - `app/research_web/ui_frontend/src/components.tsx`：`StateView` 对 `string`/`number` 子节点自动包裹 `<p>`，修复裸文本未命中 `.rwb-state p` 规则的隐患。
  - `tests/javascript/research_web_settings_plugins_react.test.mjs`：新增空态不使用全页 `.rwb-state[data-variant="empty"]` 而使用 `.rwb-sp-plugin-empty-state.is-borderless` 的回归断言。
- **未验证项**：Windows / Linux 原生及 Docker 产品验收保持 `NOT_RUN`。
