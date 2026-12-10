# 能力模块（技能 / 连接器 / 插件）UI/UX 深度精炼与 GPU 动效对齐报告（2026-12-10）

- **范围**：
  1. **全局基础组件沉淀与统一消费**：
     - 在 `app/research_web/ui_frontend/src/components.tsx`、`entry.tsx` 与 `styles/shell.css` 增强 `SegmentedControl`（支持 `badge`、`hideLegend`、纯 GPU 位移 `gliding` 胶囊指示器）与 `Tabs`（支持 `badge`、`dataAttrs`、`gliding` 与外置面板），新增 `CopyableCode`（内置 `ShellIcon` 与全局 `Toast` 反馈）与 `notifyToast` 工具，同步导出 `RefreshButton`。
     - 清理 `SkillsWorkspace.tsx` 内的局部基础组件实现，能力工作区全面复用全局组件库；截断非交互标题/描述统一改用 `data-tooltip` 接入 `tooltip.mjs`。
  2. **减法精炼、视觉分级与深浅色对比度修复**：
     - 移除连接器顶栏重复的 `[数据接口 | MCP]` 切换与冲突的局部 `/` 快捷键提示（保留全局 `/` 给 `global-quick-search.mjs`）。
     - 修复连接器 `+ 添加 MCP` / `浏览 MCP 市场` 与插件页 `.button.primary` 的 `--action` / `--on-action` / `--action-hover` / `--action-pressed` 主题令牌对比度；修复插件页 `选择 ZIP` 与 `安全预览` 换行问题并去除空态图标方框。
     - 统一「全部技能」「常用」「关闭」等精炼文案，补齐内置技能「复制为自定义技能」与版本快照「收起」，映射全部 `ext_*` DataHub 数据源可读名称，消除调试折叠区双箭头。
  3. **细节补全与零布局抖动 GPU 动效**：
     - 补齐卡片单行元数据条与悬浮快速收藏；补齐工具弹窗顶部元信息带、参数必填优先排序与默认值胶囊、数据源路由摘要与可展开字段、在线调试可选参数折叠及结果 JSON 复制/数值列 `.is-num` 等宽右对齐。
     - 严格采用 `var(--glass-ease)` 与纯 `transform`/`opacity` 合成层动画（移除搜索框 `width`/`flex-basis` 与滑块 `width` 过渡，使用 `animation-fill-mode: backwards`、`@starting-style` + `[data-closing='true']` 弹窗进退场，兼容双轨 `prefers-reduced-motion` 与 `@media (pointer: coarse)` 触控热区）。
- **架构影响核查**：未新增进程、未新增依赖、未更改 API 路由或存储格式，未触动桌面端或 `.agents/skills/source-command-verify-task/`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Promoted gliding SegmentedControl, Tabs, and CopyableCode primitives into components.tsx and shell.css, refined Capabilities workspace copy, CTA/plugin contrast, metadata strips, inspector modals, and GPU-only zero-CLS motion aligned with UI_STANDARDS.md without changing routing, APIs, or token budgets.","diagrams":[]} -->
