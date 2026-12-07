# Research Web 壳层重构、账号安全管理与技能画廊升级报告（2026-12-07）

- **范围**：
  1. **前端壳层与交互升级**：一级侧栏收拢为 60px 纯图标 Dock + 悬停纯文字毛玻璃菜单；顶栏新增应用内历史导航栈 `< >` 与居中 `⌘K` 命令面板；右下角升级为可拖拽黑曜石光环「研究 Agent」球与分组角色菜单；新增 `workspace-polish.css` 统一六大核心模块视觉与浅色模式对比度；修复刷新首屏 FOUC 与设置弹窗关闭返回原页行为。
  2. **技能中心通高分栏与插件隔离**：`SkillsWorkspace.tsx` 消费 `institute_group` 实现全宽通高左栏研究所目录 + 右侧 Hero 标题与 3 列雕塑质感卡片画廊；修复插件/技能切换串屏与预览弹窗居中定位；`scripts/dev_preview.py` 补齐开发预览下 `/api/server/*` 与 `/api/server/plugins/*` 路由代理。
  3. **多用户账号自助安全管理**：`AccountStore` 与 `gateway.py` 将密码最小长度调整为 8 字符，新增 `POST /api/server/me/password`（校验当前密码并撤销其他会话）与 `POST /api/server/me/sessions/revoke-others`，`GET /api/server/me` 返回 `active_sessions`；设置中心内嵌个人账号与安全面板。
- **架构影响核查**：`ui` 与 `automations` 的核心数据流、能力注册表、Automation 调度与权限边界均未改变，仅升级前端壳层/工作区呈现与补齐同源多用户自助安全端点，已有架构图无需重画。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Upgraded primary dock, in-app topbar history, centered command palette, draggable agent bridge, settings account panel, and full-bleed split skills gallery within the existing React shell without changing module ownership or shell mount topology.","diagrams":[]} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"Updated SkillsWorkspace presentation and plugin host lifecycle isolation alongside self-service account security endpoints without changing capability catalog registration, automation scheduling, or approval contracts.","diagrams":[]} -->
