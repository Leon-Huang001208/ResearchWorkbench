# 能力模块左侧栏收口与顶栏精简（方案 B）交付报告（2026-12-10）

- **范围**：
  1. **状态与来源筛选统一收口至左侧栏顶部**：
     - 技能目录左侧栏顶部采用对称双项入口：「全部技能」（`data-rail-source="all"`）与「我的技能」（`data-rail-source="mine"`，0 项时 `.is-empty` 降噪但仍可点进空态引导导入或复制）；在 `app/research_web/ui/skills-reports-bridge.mjs` 中透传未按来源过滤的 `catalogEntries`（经 `workspace-types.ts` 声明），确保切换「我的技能」时左侧栏「全部技能」与各研究所业务组计数不归零，且点击任一业务组自动切回 `source: 'all'` 避免空交集。
     - 连接器目录左侧栏顶部对称收口：「全部数据接口」（`data-rail-status="all"`）与「待配置接口」（`data-rail-status="pending"`，0 项时 `.is-empty` 降噪）；各业务域计数基于 `queryMatchedDataTools` 计算，切换「待配置接口」时业务域计数稳定且自动渲染「补齐凭据解锁」条或「全部数据接口均已就绪」鼓励空态。
  2. **右上角吸顶顶栏统一精简为「搜索框 + 单一主按钮」**：
     - 移除技能页与连接器页右上角的三段式分段开关（`[全部 | 内置 | 我的]` 与 `[全部 | 可调 | 待配置]`），两页顶部操作栏在深浅色与移动端保持对称轻盈（技能页：`搜索技能…` + `导入技能`；连接器页：`搜索数据接口…` + `+ 添加 MCP`）。
     - 外部 MCP 工具卡片截断标题与描述统一改用 `data-tooltip` 对齐 `UI_STANDARDS.md`。
- **架构影响核查**：未新增进程、未新增依赖、未更改 API 路由或存储格式，未触动桌面端或既有隐藏 `.sr-only` 兼容筛选控件。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Consolidated Capabilities source and readiness shortcuts (我的技能 / 待配置接口) into the left navigation rail with stable counts via catalogEntries and streamlined both right-hand hero headers to Search + Primary CTA without changing routes, APIs, dependencies, or token budgets.","diagrams":[]} -->
