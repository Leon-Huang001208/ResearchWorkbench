# Research Web UI 精修、设置交互升级与多用户主管理员模型策略细化报告（2026-12-09）

- **范围**：
  1. **全站 UI 与布局精修**：
     - 全站统一刷新按钮为共享 `<RefreshButton>`（`.rwb-refresh-btn` + 居中 Lucide `RotateCw` 图标），覆盖 9 个 React 工作区及底栏、资产 F9 / 分时、插件与沙箱模块；移除情报中心「实时资讯」顶栏冗余「重置」按钮。
     - 固定全部子页面顶栏吸顶（情报 4 子页、热点详情、资产、技能/报告与市场页头），同步调整粘性侧栏偏移。
     - 将设置（`⚙`）与多用户账号菜单宿主 `.navigation-footer` 从左侧窄栏底部迁至 Topbar 右上角，并适配上半视口向下右对齐展开；抬升设置与历史模态遮罩至 `var(--z-modal, 800)` 避免被底部双行停靠栏遮挡。
     - 修复资产搜索胶囊下拉面板定位偏移，使其左右与外层搜索框严格等宽对齐；新增前端体验增强模块（表头排序/搜索/选择/悬浮提示/确认框/自选分组管理与外观同步）。
  2. **设置中心视觉与交互升级**：
     - `.rwb-sp-status-pill` 升级为极简无框指示点（`已验证` 翡翠绿柔光、`已配置` 克制主题点、`未配置` 去点降噪）。
     - 修复外发通知渠道与模型快捷栏中 SVG 图标在深色模式下白线叠白底不可见问题。
     - 「模型服务」重构为与「数据源」统一的单一分组清单（激活项置顶、无左侧彩边、整行展开配置），「添加服务商」升级为设置内子页切换（支持顶部 `< 模型服务 / 新增服务商` 面包屑返回与 `Esc` 逐级退回）。
     - 「插件与沙箱」统一刷新按钮与主题主按钮配色、修复分段开关高权重残留描边、升级空态与语义状态条，并通过分区局部更新消除「管理员共享 ↔ 个人」切换闪烁。
  3. **多用户主管理员自定义模型服务商策略细化**：
     - `multiuser/runtime.py` 仅为通过 `primary_storage` 租约核验的主管理员进程注入 `RWB_TENANT_PRIMARY=1`（非主管理员显式清除）。
     - `tenant_policy.py` 与 `model_profiles.py` 引入 `custom_model_providers_restricted()`，继续对非主管理员多用户租户强制执行 `official-only` 403 拦截；前端 `session.mjs`、`profile.css`、`SettingsWorkbench.tsx` 与 `model-settings.mjs` 同步按 `primary` 身份区分显示，非主管理员保留 fail-closed 保护。
- **架构影响核查**：未新增进程、未新增依赖、未更改 API 路由契约或存储格式；多用户普通租户隔离边界与网关鉴权要求保持不变。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Unified RefreshButton across workspaces, made sub-page topbars sticky, moved settings/account trigger to top-right Topbar, fixed modal z-index and asset search alignment, upgraded settings status dots, model service subpage flow, and smooth plugin scope switching without changing shell routing or token budgets.","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"Scoped official-only custom model provider restriction in tenant_policy.py and model_profiles.py to non-primary multiuser tenants via operator-owned RWB_TENANT_PRIMARY=1 without altering DSH runtime topology, credential storage, or sandbox boundaries.","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"Polished asset search alignment, watchlist boards/columns UX helpers, and F9/intraday refresh controls while preserving workbench query isolation and frozen-read contracts.","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"Exempted only primary_storage-verified primary admin processes (RWB_TENANT_PRIMARY=1) from official-only model policy in multiuser/runtime.py, session.mjs, and profile.css while keeping strict fail-closed 403 enforcement and UI hiding for all non-primary tenants.","diagrams":[]} -->
