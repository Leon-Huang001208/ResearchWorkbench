# Research Workbench 前端 UI 工程规范（UI_STANDARDS.md）

> **适用范围**：Research Workbench Web 端全部工作区（Market / Assets / Intel / FinGPT / Simulation / Skills & Capabilities / Reports / Operations / Settings / Account）及壳层组件的开发与重构。  
> **执行铁律（改 UI 前必读）**：任何新增或修改前端 TSX / CSS 前，**必须先通读第 1.4 节「常用组件视觉与排版硬标准」**，严格使用统一组件尺寸、圆角、边框、对齐与设置页骨架；修改后必须通过 `check_ui_tokens.mjs`、`dev_preview.py build-ui` 与实际页面截屏核对。  
> **权威性说明**：本文档完全基于仓库当前真实代码提炼。`docs/design/DESIGN.md` 与 `docs/frontend/FRONTEND_WORKFLOW.md` 中提及的 Next.js / TailwindCSS / shadcn/ui / Framer Motion 属于早期概念草稿，**非当前技术栈**；所有后续重构一律以本文档及源码现状为准。

---

## 技术栈基线（真实代码现状）

- **React 壳层与工作区**：`app/research_web/ui_frontend/` — `react@19.2.0`、`react-dom@19.2.0`、`typescript@5.9.3`、`vite@7.2.4`（零 CSS 框架、零第三方组件库、零第三方动画库）。构建输出 ESM 产物至 `app/research_web/ui/shell-dist/`（`shell.js`、`shell.css`、`THIRD_PARTY_LICENSES.md`），经 `app/research_web/shell_assets.py` 校验提供。
- **全局样式与主题引擎**：`app/research_web/ui/index.html` 按顺序加载 `theme.js` → `tokens.css` → `styles.css` → `appearance.css` → 模块样式；React 壳层样式位于 `app/research_web/ui_frontend/src/styles/shell.css` 与 `workspace-polish.css`。
- **渐进增强与图表底座**：`app/research_web/ui/` 提供全局原生 ESM 控制器（Tooltip、Toast、确认弹窗、表格增强、搜索增强、多选下拉、全局快捷搜索、图表主题同步）；图表依赖严格锁定于 `app/research_web/ui/vendor/asset-vendor-lock.json`（`echarts@5.5.0`、`chart.js@4.4.7`）。

---

## 一、全局组件复用清单

> **强制铁律**：**业务模块严禁自造基础组件**（按钮、标签、弹窗/抽屉、卡片、表格、输入框封装、Tooltip、Toast、确认框、骨架屏、图标等）。若现有变体无法满足业务场景，必须先向 `app/research_web/ui_frontend/src/components.tsx`（或对应全局增强模块）沉淀标准 Props/Variant，补齐 `shell.css` 样式并同步导出，再由业务模块消费。

### 1.1 React 基础组件（`app/research_web/ui_frontend/src/components.tsx`）

所有 React 工作区优先从 `./components`（外部壳层入口为 `app/research_web/ui_frontend/src/entry.tsx`）引入以下标准组件：

| 类别 | 组件名 | CSS 类名（`shell.css`） | 标准 Props / Variants | 规范要点 |
| --- | --- | --- | --- | --- |
| **按钮** | `Button` | `.rwb-button` | `variant`: `'primary' \| 'secondary' \| 'ghost' \| 'danger'`（默认 `'secondary'`）<br>`size`: `'sm' \| 'md' \| 'lg'`（默认 `'md'`）<br>`pending?: boolean`、`pressed?: boolean` | `pending` 自动触发 `disabled` + `aria-busy="true"`；切换类按钮使用 `pressed`（`aria-pressed`），严禁自造开关按钮样式。 |
| **刷新按钮** | `RefreshButton` | `.rwb-refresh-btn` | `size`: `'sm' \| 'md'`（默认 `'sm'`）<br>`iconOnly?: boolean`、`loading?: boolean`<br>`label`（默认 `'刷新'`）、`loadingLabel`（默认 `'刷新中…'`） | 内置 `ShellIcon("refresh")`、悬停 35° 微旋与 `loading` 旋转态；`iconOnly` 自动补齐 `aria-label` 与 `title`。*（若供壳层外包消费须同步补充 `entry.tsx` 导出）* |
| **标签** | `Badge` | `.rwb-badge` | `tone`: `'neutral' \| 'info' \| 'success' \| 'warning' \| 'danger'`（默认 `'neutral'`）<br>`size`: `'sm' \| 'md'`（默认 `'md'`） | 胶囊圆角 `--radius-pill`，承载状态/来源/属性标签；严禁业务自定义彩色散乱 pill。 |
| **状态横幅** | `StatusBanner` | `.rwb-status` | `tone`: `'neutral' \| 'info' \| 'success' \| 'warning' \| 'danger'`（默认 `'info'`）<br>`title`、`actions`、`onDismiss`、`dismissLabel` | `danger` 自动映射 `role="alert"` + `aria-live="assertive"`；其余映射 `role="status"` + `aria-live="polite"`。 |
| **磨砂表面** | `GlassSurface` | `.rwb-shell-surface` | `elevation`: `'base' \| 'raised' \| 'overlay'`（默认 `'base'`）<br>`solid?: boolean`、`interactive?: boolean` | 统一承载毛玻璃面板、层级阴影与 `data-glass='solid'` 降级。 |
| **卡片** | `GlassCard` | `.rwb-card` | `title`、`subtitle`、`actions`、`footer`<br>`glass?: boolean`、`elevated?: boolean`、`compact?: boolean` | 自动生成 `aria-labelledby` 关联 `<h2>`；分区信息块优先使用 `GlassCard` 而非手写 `<section>` 卡片。 |
| **弹窗 / 抽屉** | `GlassModal` | `.rwb-dialog` | `open`、`onClose`、`title`、`footer`<br>`drawer?: boolean`（右侧全高抽屉）<br>`size`: `'sm' \| 'md' \| 'lg'`（`24rem` / `32rem` / `44rem`）<br>`closeOnBackdrop`、`closeOnEscape`、`returnFocusSelector`、`fallbackFocusSelector` | 基于原生 `<dialog>` + `showModal()`，内置 Focus Trap、关闭后焦点恢复、`Esc` 与遮罩关闭、165ms 退场态（`data-closing="true"`）。**禁止自建 `position: fixed` 手写弹窗替代**。 |
| **表单字段** | `Field` | `.rwb-field` | `id`、`label`、`description`、`error`、`required`（render prop 注入无障碍属性） | 统一绑定 `htmlFor`、`aria-describedby`、`aria-invalid`、`aria-required` 与 `role="alert"` 错误提示。 |
| **下拉选择** | `Select` | `.rwb-select` | 原生 `<select>` 属性 + `invalid?: boolean` | 单选 `<select>` 自动继承 `appearance.css` 的 `@supports (appearance: base-select)` 统一下拉样式。 |
| **密钥输入** | `SecretInput` | `.rwb-secret-input` | 原生 `<input>` 属性 + `invalid`、`showLabel`、`hideLabel` | 默认 `autoComplete="off"`、`spellCheck={false}`，内置显隐切换按钮。 |
| **开关** | `ToggleSwitch` | `.rwb-toggle` | `label`、`description`、`checked` / `defaultChecked`、`disabled` | `role="switch"` + `aria-checked`，兼容 `Enter` / `Space` 切换，滑块内置物理微动效。 |
| **分段控制器** | `SegmentedControl` | `.rwb-segments` | `label`、`options`（支持单选项 `disabled`）、`value`、`onChange`<br>`size`: `'sm' \| 'md'`（默认 `'md'`）、`hideLegend?: boolean`、`gliding?: boolean`（默认 `true`） | 语义 `<fieldset>` + `role="radiogroup"`，完整支持方向键与 `Home` / `End`；全站统一 Linear / macOS 极简键帽滑块（无内边框浮起键帽，工具栏必传 `hideLegend`）。 |
| **页签** | `Tabs` | `.rwb-tabs` | `label`、`items`（`value`/`label`/`panel`/`disabled`）、`value`、`onChange`<br>`orientation`: `'horizontal' \| 'vertical'` | 完整 WAI-ARIA `tablist`/`tab`/`tabpanel` 与键盘 roving tabindex。 |
| **状态视图 / 骨架屏** | `StateView` | `.rwb-state` / `.rwb-skel-*` | `variant`: `'empty' \| 'loading' \| 'error'`（默认 `'empty'`）<br>`layout`: `'feed' \| 'cards' \| 'table' \| 'split' \| 'detail'`（默认 `'feed'`）<br>`title`、`icon`、`action`、`busy` | `variant="loading"` 内置 `StateLoadingSkeleton` 5 种标准布局骨架屏；局部内联加载可复用 `shell.css` 的 `.rwb-skel-bar`、`.rwb-inline-skel-rows`、`.rwb-inline-skel-chart`。 |

### 1.2 React 数据展示与公共工具组件

| 类别 | 组件 / 工具 | 真实文件路径 | 标准 Props / 能力 |
| --- | --- | --- | --- |
| **数据表格** | `DataTable` | `app/research_web/ui_frontend/src/workspace-utils.tsx` | `columns`（`key`, `label`, `align?: 'left' \| 'right'`, `sortable`, `hidden`）、`rows`（`id`, `cells`, `sortValues`, `toneMap?: Record<string, 'up' \| 'down' \| 'flat' \| 'warn'>`, `href`）、`dense`（默认 `true`）；内置本地/受控排序、`StateView` 空态、`.is-num` 等宽右对齐与安全链接校验。 |
| **安全 Markdown** | `SafeMarkdown` / `sanitizeHref` | `app/research_web/ui_frontend/src/workspace-utils.tsx` | 纯 React 节点渲染标题/列表/引用/代码块/表格，严格拦截 `javascript:`、`data:`、`vbscript:` 与协议相对路径 `//`。严禁对用户输入或外部资讯使用 `dangerouslySetInnerHTML`。 |
| **图标系统** | `ShellIcon` / `hasShellIcon` | `app/research_web/ui_frontend/src/icons.tsx` | 统一 `24×24` viewBox、`strokeWidth="1.65"`、`stroke="currentColor"` 图标注册表（内置 50+ 业务与导航图标）。新图标必须先登记进 `ICON_ELEMENTS`，禁止在业务 JSX 中散落手写 `<svg>`。 |
| **壳层与全局浮层** | `PrimaryRail`、`SecondarySidebar`、`Topbar`、`ContextPanel`、`OverlaysHost`、`HarnessBridgeWidget` | `app/research_web/ui_frontend/src/` | 统一由 `workbench.tsx` 挂载；业务模块不直接操作全局侧栏/顶部栏 DOM，也不重复造全局文档编辑/项目编辑弹窗。 |

### 1.3 全局渐进增强基础设施（`app/research_web/ui/`）

以下能力已由 `app/research_web/ui/app.mjs` 在根级统一挂载或托管，业务模块只需按约定输出语义 DOM / `data-*` 属性即可自动获得：

| 能力 | 真实文件路径 | 样式载体 | 接入约定与行为标准 |
| --- | --- | --- | --- |
| **统一 Tooltip** | `app/research_web/ui/tooltip.mjs` | `appearance.css` (`.rwb-tooltip`) | 全局接管 `button, a, select, input, summary, [role="button"], [tabindex], [data-tooltip]` 上的 `data-tooltip` 或原生 `title`。采用顶层 `popover="manual"`、`showDelay: 160ms`、`hideDelay: 110ms`，满足 WCAG 1.4.13（`Esc` 可关闭、鼠标可悬停气泡、聚焦可见触发）。特殊排除用 `data-native-tooltip="true"`。 |
| **全局 Toast** | `app/research_web/ui/toast.mjs` | `appearance.css` (`.rwb-toast*`) | 通过 `window.__RWB_TOAST__.show(msg, { tone, duration, dedupeKey })` 调用。`tone`: `'info' \| 'success' \| 'warning' \| 'error'`；`info`/`success` 默认 `3200ms` 自动关闭，`warning`/`error` 默认 `0`（持久停留至手动关闭）；最多同屏 4 条，支持悬停/聚焦暂停与焦点恢复。 |
| **统一确认弹窗** | `app/research_web/ui/confirm-dialog.mjs` | `appearance.css` (`dialog.rwb-confirm-dialog`) | 替代 `window.confirm()`。基于 `<dialog role="alertdialog">`，自动匹配破坏性动词（`移除\|清除\|删除\|停用\|停止\|重置\|撤销`）切换 `tone="danger"` 并**默认聚焦“取消”按钮**，串行队列防并发覆盖。 |
| **表格增强** | `app/research_web/ui/table-enhance.mjs` | `appearance.css` + `workspace-polish.css` | 自动增强 `table.market-table`、`table.rwb-f9-table`、`table.financial-calendar-table`、`table.rwb-cal-table`、`table.rwb-hot-table`、`table.asset-table`、`table.asset-wl-table` 等：提供金融数值排序（识别 `%`、`万亿`/`亿`/`万`/`千`、`T/B/M/K`、货币符号、日期，空值 `—` 恒置底）及一键“复制表格（TSV）”按钮；若表头已有自定义 `button`/`[data-sort]` 或表格标有 `data-no-sort="true"` / `data-no-enhance="true"` 自动避让。 |
| **搜索框增强** | `app/research_web/ui/search-enhance.mjs` | `phase3-ops-overlays.css` (`.rwb-search-clear-btn`) | 为标准搜索容器（`.rwb-search-box`、`.rwb-toolbar-search`、`.rwb-news-search`、`.rwb-cal-search` 等）与 `input[type="search"]` 自动维护 `.has-value` 态、注入清空 `×` 按钮并绑定 `Esc` 先清空再失焦。 |
| **多选下拉增强** | `app/research_web/ui/multi-select.mjs` | `appearance.css` (`.rwb-ms-*`) | 自动将可见 `<select multiple>` 渐进增强为胶囊触发器 + 毛玻璃勾选浮层，保持原生 `FormData` 与 `change` 事件兼容。 |
| **图表主题同步** | `app/research_web/ui/chart-theme-sync.mjs` | — | `MutationObserver` 监听 `data-theme` / `data-theme-preset` / `data-market-color` 变化后，原地同步已挂载 ECharts / Chart.js 实例的坐标轴、网格、Tooltip 与 K 线涨跌色，无需重载数据。 |

> **历史原生 CSS 类名说明**：`styles.css` / `appearance.css` 中保留的 `.button` / `.badge` / `.notice` 仅用于兼容未迁移的原生 `.mjs` 视图；**React 业务模块必须使用 `components.tsx` 组件**，不得退回拼接裸 HTML 类名。

### 1.4 常用组件视觉与排版硬标准（改 UI 前必查）

为避免同页或跨页出现“圆角不齐、高度参差、左右错位、开关反向、蓝黑混搭、控件堆砌”等问题，所有常用组件一律执行以下硬标准：

| 常用组件 / 场景 | 尺寸与圆角 | 边框与配色 | 布局与对齐铁律 | 禁止反模式 |
| --- | --- | --- | --- | --- |
| **按钮 `Button`** | 常规/页头/工具栏/设置行统一 `min-height: var(--space-8)`（32px）；紧凑表内行操作可用 `size="sm"`（`var(--space-7)` 28px），**同一水平行内所有控件必须严格等高**；圆角统一 `--radius-md`（8px）。 | `primary` 用 `--action` / `--on-action`（每视图/每弹窗至多 1 个）；`secondary` 用 `--surface` + `1px solid var(--line)`；`ghost` 透明底；`danger` 用 `--color-danger` 系；列表行内破坏性操作（吊销/删除）常态低噪中性文字、仅 Hover/Focus 显危险色。 | 顶栏右侧动作区与下方卡片/列表右边缘 **0px 齐平**；弹窗/抽屉 `footer` 固定「取消（`ghost`）+ 唯一主动作（`primary`）」。 | 严禁业务自造平行主按钮样式（如自定义实心/药丸按钮）；严禁同视图并列多个 `primary` 按钮。 |
| **刷新按钮 `RefreshButton`** | 与同行按钮严格等高（`var(--space-8)` 32px，`iconOnly` 为 `32×32` 正方形）；圆角统一 `--radius-md`（8px）。 | `1px solid var(--line)`、`--surface` 底色、`--muted` / `--text` 图标；悬停微旋、加载旋转。 | 固定放在分组或页面顶栏右侧、主按钮左侧（无主按钮则居最右）；设置页与紧凑栏优先 `iconOnly` 去文字噪音。 | 严禁把刷新按钮单独放到卡片底部一行；严禁与同行按钮高度或圆角不一致。 |
| **分段控制器 `SegmentedControl`** | **Linear / macOS 极简键帽滑块（全站唯一标准）**：外槽 `padding: 2px`（`0.125rem`），`size="sm"`（工具栏/设置行标准）外高严格 **`32px`**（内项 `26px` / `1.625rem`）、`size="md"` 外高 `36px`（内项 `30px` / `1.875rem`）；外圆角 `--radius-md`（`8px`）、内滑块同心圆角 `--radius-sm`（`6px`）。 | 外槽 `1px solid color-mix(in srgb, var(--control-line, var(--line)) 78%, transparent)` + 轻度下沉槽底 `color-mix(in srgb, var(--text) 5%, var(--canvas))`；**激活滑块/选中项严禁描边（`border: 0`）**，仅以无边框实体浮起键帽承载（浅色 `--surface`、深色 `color-mix(in srgb, var(--text) 12%, var(--surface))`）+ 顶部微高光与轻量投影；选中文字高对比 `--text` + `--weight-semibold`，未选 `--muted`。 | 默认开启水平滑动键帽（`gliding = true`，仅过渡 `transform` / `opacity`，禁对 `width` 做 transition）；工具栏、搜索栏与设置行内**必传 `hideLegend`** 保持 `32px` 单行齐平且保留无障碍 `<legend>`；与同行搜索框/按钮顶底对齐，右边界 0px 齐平。 | **严禁给选中项加主题色/紫色内边框（双层套框）**；严禁在工具栏外露 `<legend>` 破坏单行基线；严禁各模块私自覆盖 `.rwb-segments` 配色或尺寸；严禁同栏混用自定义筛选按钮。 |
| **页签 `Tabs`** | 单行高度 `var(--space-8)`（32px），水平排列，支持键盘方向键与 `Home`/`End`。 | 未选中 `--muted`，选中 `--text` + 柔和指示态，整体克制低噪。 | 用于主工作区内部二级视图切换（如个人/团队视图），与顶栏右侧动作区保持同一基线。 | 严禁手写无 ARIA 的 `<div>` 页签或为每个页签加独立粗边框方块。 |
| **搜索框 `.rwb-search-box`** | 高度 `var(--space-8)`（32px）；圆角 `--radius-md`（8px）；水平内边距 `var(--space-2-5)`。 | 常态 `1px solid var(--line)`、`--surface` 底色；聚焦 `var(--focus)`；自动继承 `search-enhance.mjs` 清空按钮与 `Esc` 行为。 | 与右侧 `SegmentedControl` / 动作按钮单行两端对齐（左搜索、右筛选），不得折行，左右边界 0px 对齐下方内容区。 | 严禁自写异色深边框或与同行筛选条错开高度。 |
| **输入框 / 密钥框 / 下拉框** | 单行输入框、`SecretInput`、`Select` 统一高度 `var(--space-8)`（32px）；圆角 `--radius-md`（8px）；多行 `textarea` 同圆角与边框。 | `1px solid var(--line)`、`--surface`、聚焦 `var(--focus)`；密码、令牌、API Key 必须使用 `SecretInput`。 | 表单字段用 `Field` 统一标签与报错绑定；设置卡片/抽屉优先「左标题、右紧凑控件」单行排布或 `var(--space-3)` 紧凑纵向排布。 | 严禁混用无边框与双层边框输入槽；严禁为单个输入框堆砌多行教学说明或冗余快捷预设按钮。 |
| **开关 `ToggleSwitch`** | 标准 `role="switch"` 胶囊滑块，开启态跟随全站外观主题色 `--accent`。 | 滑轨、滑块与焦点环全量消费全局 Token。 | **设置页、配置卡片、抽屉内一律采用 `.rwb-sp-row` 范式：左侧 `.rwb-sp-row-copy`（精炼标题 + 确有必要时的短说明），右侧 `.rwb-sp-row-control` 内放 `<ToggleSwitch label="" aria-label="..." />`**。 | 严禁把开关放左侧再套灰底框（与设置页反向）；严禁给直白开关硬加废话副标题。 |
| **标签 `Badge` 与状态圆点** | `Badge` 统一 `size="sm"`、圆角 `--radius-pill`；状态圆点为 `6px` 实心圆点 + 紧凑文字（如 `● 运行中` / `● 已连接`）。 | `Badge`：`管理员`/重点用 `info`，`用户`/常规用 `neutral`，待处理用 `warning`，异常用 `danger`；**在线/运行中/已连接圆点全站统一跟随主题色 `--accent`**，离线/停用用中性 `--muted`。 | 每行至多 1–2 个徽章；常态正常项不额外挂大号彩色边框胶囊。 | 严禁使用独立写死绿色圆点破坏主题色统一；严禁用厚边框彩色大胶囊包裹普通在线状态。 |
| **设置页全局骨架** | 全设置子页统一居中单栏 **`max-width: 46rem`**（继承 `.rwb-settings-modal .rwb-sp-settings-content`）。 | 卡片统一 `.rwb-sp-card`（`1px solid var(--line)`、`--radius-lg`、`--surface`），行间 `1px solid var(--line)` 发丝线分隔；成员头像统一 `.rwb-sp-account-avatar`。 | 统一层级：`.rwb-settings-stack` → `.rwb-sp-group` → `.rwb-sp-group-header`（左右 `padding: 0` 与卡片齐平）+ `.rwb-sp-card` → `.rwb-sp-row`。 | **严禁任何设置子页私自覆盖 `max-width`（如放宽到 `64rem`）导致偏左失衡**；严禁在设置弹窗塞重型 6–7 列宽表与一排平铺行内按钮。 |
| **主工作区页头与通透画布** | 紧凑单行页头，左侧主标题 `h1`，右侧操作控件统一 `32px` 等高、`8px` 圆角。 | 主列表、表格、分栏直接铺在 `--canvas` / `--surface` 上，用 `1px solid var(--line)` 分割线表达结构。 | 可收起次级侧栏使用贴合分割线的边缘折叠柄（`»`/`«`），不额外占页头按钮位；宽屏正文/详情区约束行宽（`<= 48rem`）。 | 严禁给普通列表、表格层层套外框卡片；严禁使用左侧彩色粗竖条（`border-left` / `::before` 彩边）；严禁堆砌英文装饰 eyebrow 或废话副标题。 |
| **数据表 `DataTable` 与列表** | 紧凑行高，表头 `sticky`，外层宽表必包 `.market-table-scroll` 防止撑破主视口。 | 细线分割 `1px solid var(--line)`，悬停微底纹 `--hover`，涨跌色只消费 `--color-up` / `--color-down`。 | 数值列右对齐 + `--font-mono` + `tabular-nums`，正数显式 `+`，缺失统一渲染 `—`；设置页内列表优先 `.rwb-sp-card` + `.rwb-sp-row` + 单一 `管理` 抽屉。 | 严禁数值列左对齐、用 `0.00%` 冒充缺失、或在窄容器里硬塞超宽无滚动表格。 |
| **弹窗与右侧抽屉 `GlassModal`** | 标准三档：`sm`（`24rem`）/ `md`（`32rem`）/ `lg`（`44rem`）；单屏优先，避免长滚动。 | 原生 `<dialog>` 毛玻璃容器，底栏 `1px solid var(--line)` 分隔，165ms 退场过渡。 | 核心信息浓缩至 1 张主卡；低频动作（如重置密码）默认收起为单行触发；空子列表（如 0 条记录）默认隐藏；**强制不可关闭弹窗（`closeOnBackdrop={false}` 且 `closeOnEscape={false}`）不得显示误导性关闭按钮**。 | 严禁手写 `position: fixed` 遮罩；严禁弹窗套弹窗；严禁同一抽屉内出现两套并列「保存」按钮。 |
| **状态反馈与兜底** | `Toast` 轻量反馈、`StatusBanner` 行内持久告警、`StateView` 骨架/空/错误态、`confirmDialog` 危险确认。 | 仅警告/错误使用语义色 `--color-warning` / `--color-danger`；骨架统一光影扫光 `.rwb-skel-*`。 | 首次无数据用骨架屏，**已有数据刷新严禁清空闪白**；破坏性操作必须走 `confirmDialog` 或抽屉原地二次确认。 | 严禁使用原生 `alert()`/`confirm()`；严禁纯文字“加载中…”替代骨架屏；严禁吞错伪装成“暂无数据”。 |

**极简与克制铁律（每次改 UI 必验清单）**：
1. **先做减法**：不做用户未要求的分组、配额、有效期、批量导入、冗余统计卡片或教学副标题；能一屏放下的绝不拉长滚动。
2. **改前必读、改后必检**：改任何 UI 前先核对本表；改完后在预览环境实际截屏核对：**① 同行等高（32px） ② 同圆角（8px） ③ 右缘 0px 齐平 ④ 主题色 `--accent` 统一 ⑤ 开关左文右控 ⑥ 设置页居中 `46rem` ⑦ 无冗余废话与未要求字段**。

---

## 二、Design Tokens 与排版规范

### 2.1 令牌真源与 CI 预算门禁

1. **尺度与语义令牌真源**：`app/research_web/ui/tokens.css`（在 `index.html` 中强制先于 `styles.css` 加载）。
2. **主题色板与外观控制器**：`app/research_web/ui/appearance.css` + `app/research_web/ui/theme.js`。
3. **强制 Token 门禁**：`node scripts/check_ui_tokens.mjs`（基线登记于 `app/research_web/ui/.token-debt.json`）。
   - 仅 `0px`、`1px`、`2px`、`3px` 允许作为结构性像素例外（如边框/发丝线）。
   - **任何新建 CSS 文件的裸 `px` 预算与裸十六进制颜色（`#...`）预算均为 `0`**；存量文件只能削减债务，严禁突破 `.token-debt.json` 上限。
   - React 侧 `app/research_web/ui_frontend/src/styles/*.css` 同样必须严格消费 `tokens.css` / `appearance.css` 变量（允许合理使用 `rem` 与 `color-mix(in srgb, var(...) ...)`，严禁裸写业务色值）。

### 2.2 色彩与材质 Tokens

#### 核心表面、文本与交互色（`appearance.css`）

| Token | 浅色默认 (`light`) | 深色 (`[data-theme='dark']`) | 语义用途 |
| --- | --- | --- | --- |
| `--canvas` / `--color-sunken` | `#fafafa` | `#0a0a0c` | 页面底层画布 |
| `--surface` / `--color-elevated` | `#ffffff` | `#141418` | 卡片、输入框、内容容器表面 |
| `--sidebar` | `#f3f3f5` | `#0e0e11` | 侧栏与次级导航背景 |
| `--text` | `#111114` | `#f4f4f5` | 主标题与正文主色 |
| `--muted` | `#6c6c78` | `#8f8f9b` | 辅助元数据、次级说明 |
| `--placeholder` | `#9c9ca8` | `#686874` | 输入框占位文本 |
| `--line` | `#e6e6eb` | `#232329` | 结构分割线、卡片默认边框 |
| `--control-line` | `#d4d4dc` | `#34343d` | 输入框、按钮等交互控件边框 |
| `--hover` / `--color-hover-wash` | `#ededf1` / `#0002` | `#1b1b21` / `rgba(255,255,255,0.07)` | 悬停底色 |
| `--selected` / `--color-selected-wash` | `#ffffff` / `#e4e4e7` | `#23232b` / `color-mix(in srgb, var(--blue) 16%, var(--surface))` | 选中态底色 |
| `--action` / `--on-action` | `#111114` / `#ffffff` | `#f4f4f5` / `#09090b` | 主按钮背景与前景（高对比反转） |
| `--action-hover` / `--action-pressed` | `#27272a` / `#09090b` | `#ffffff` / `#d4d4d8` | 主按钮 Hover / Active 态 |
| `--accent` / `--blue` / `--blue-soft` | `#2563eb` / `#eff6ff` | `#60a5fa` / `#1e293b` | 品牌强调色、链接、当前激活胶囊 |
| `--focus` / `--color-focus-ring` | `#3b82f6` / `#73a2ff` | `#60a5fa` / `#73a2ff` | 键盘焦点环 |
| `--disabled` / `--disabled-text` | `#f4f4f5` / `#a1a1aa` | `#1f1f23` / `#71717a` | 禁用控件背景与文字 |
| `--color-well` / `--color-well-border` | `#f4f4f5` / `#d4d4d8` | `color-mix(in srgb, var(--surface) 88%, var(--canvas))` / `rgba(255,255,255,0.14)` | 凹陷输入槽 / 次级区块底色 |
| `--color-wash` / `--color-wash-strong` | `#f4f4f5` / `#e4e4e7` | `rgba(255,255,255,0.06)` / `rgba(255,255,255,0.12)` | 轻度中性底纹 |

#### 语义状态色（`tokens.css` + `appearance.css`）

| 角色 | 前景色 Token | 背景色 Token | 边框色 Token | Light / Dark 主值 |
| --- | --- | --- | --- | --- |
| 成功 | `--color-success` (`--green`) | `--color-success-bg` (`--success-bg`) | `--color-success-line` (`--success-line`) | `#067647` / `#6ce9a6` |
| 警告 | `--color-warning` (`--warning`) | `--color-warning-bg` (`--warning-bg`) | `--color-warning-line` (`--warning-line`) | `#934f06` / `#fec84b` |
| 危险 / 错误 | `--color-danger` (`--danger`) | `--color-danger-bg` (`--danger-bg`) | `--color-danger-line` (`--danger-line`) | `#b42318` / `#fda29b` |
| 信息 | `--color-info` (`--blue`) | `--color-info-bg` (`--blue-soft`) | `var(--glass-edge, var(--line))` | `#2563eb` / `#60a5fa` |

#### 金融市场涨跌色（支持 CN / Intl 实时切换）

- **默认（中国市场红涨绿跌，`data-market-color="cn"`）**：`--color-up` / `--market-up` = `var(--danger)`；`--color-down` / `--market-down` = `var(--green)`；柔和底色 `--color-up-soft` / `--color-down-soft` = `color-mix(in srgb, var(--color-up|down) 12%, transparent)`。
- **国际市场模式（`data-market-color="intl"`）**：`appearance.css` 自动将 `--color-up`/`--market-up` 切换为 `var(--green)`，`--color-down`/`--market-down` 切换为 `var(--danger)`。
- **强制规则**：所有涨跌数值、箭头、热力图、表格 `.tone-up`/`.tone-down` 必须消费 `--color-up` / `--color-down`（或 `--color-up-soft` / `--color-down-soft`），**严禁硬编码红绿色值或直接用 `--color-danger`/`--color-success` 替代行情方向**。

#### 主题预设与全局外观维度（`theme.js` 挂载于 `:root` `dataset`）

- 主题模式：`data-theme="light|dark"`
- 色彩预设：`data-theme-preset` 默认 `zinc`（无属性），另支持 `rose`、`grove`、`ocean`、`ember`、`iris`（均含 Light/Dark 双套映射）
- **全站外观主题色统一铁律**：头像底色/强调文字、主行动按钮（`--action` / `--on-action`）、焦点环（`--focus`）、选中胶囊以及在线/已连接状态圆点（`.tiny-dot.active` 等常规在线指示器）**全站统一跟随当前外观主题色 `--accent`**（而非混入割裂的散乱绿/蓝标签色）；仅警告（`--color-warning`）与错误/破坏性悬停（`--color-danger`）保留语义告警色，且破坏性行内操作（如「吊销」「删除」）常态保持低噪中性文字、仅在 Hover/Focus 时显现危险色。
- 磨砂材质：`data-glass="frosted|clear|solid"`（配合 `--glass-panel`、`--glass-rail`、`--glass-card`、`--glass-overlay`、`--glass-edge`、`--glass-highlight`、`--glass-filter` 与 `--rwb-glass-opacity`；`solid` 下必须完全关闭 `backdrop-filter`）
- 密度与对比度：`data-density="comfortable|compact"`、`data-contrast="standard|high"`、`data-contrast-level="low|medium|high"`
- 字体缩放与动效：`data-font-scale="default|compact|large"`（`--glass-font-scale`: `1` / `0.9375` / `1.0625`）、`data-tabular-nums="on|off"`、`data-motion="system|reduced"`

### 2.3 间距、圆角、阴影与层级 Tokens（`tokens.css`）

- **间距阶梯（4px 基准）**：
  `--space-0` (`0`) · `--space-px` (`1px`) · `--space-0-5` (`2px`) · `--space-1` (`4px`) · `--space-1-5` (`6px`) · `--space-2` (`8px`) · `--space-2-5` (`10px`) · `--space-3` (`12px`) · `--space-3-5` (`14px`) · `--space-4` (`16px`) · `--space-5` (`20px`) · `--space-6` (`24px`) · `--space-7` (`28px`) · `--space-8` (`32px`) · `--space-9` (`40px`) · `--space-10` (`48px`) · `--space-12` (`64px`)。
- **圆角阶梯**：
  - `--radius-xs`: `4px`（微小代码标签、内嵌角标）
  - `--radius-sm`: `6px`（Tooltip、SegmentedControl 内滑块、紧凑子标签、骨架条）
  - `--radius-md`: `8px`（标准按钮、输入框、下拉框、SegmentedControl 外槽、Toast、StatusBanner）
  - `--radius-lg`: `12px`（紧凑卡片、GlassSurface、确认弹窗、Tabs 容器）
  - `--radius-xl`: `16px`（标准 GlassCard、GlassModal 弹窗）
  - `--radius-pill`: `999px`（Badge、ToggleSwitch、状态圆点、筛选胶囊）
- **阴影阶梯**：
  - `--shadow-sm`: `0 1px 2px #0000000d`
  - `--shadow-md`: `0 3px 12px #00000014`
  - `--shadow-lg`: `0 8px 28px #00000026`
  - `--glass-highlight` / `--glass-shadow`：用于磨砂卡片与浮层的顶边高光与环境阴影（自动随 `data-theme="dark"` 加深）。
- **Z-Index 层级（禁止随意写 `z-index: 9999`）**：
  `--z-base: 0` → `--z-raised: 10` → `--z-sticky: 100` → `--z-overlay: 500` → `--z-modal: 800` → `--z-toast: 900`（原生态 `<dialog>` 与 `popover="manual"` 自动运行于浏览器 Top Layer）。

### 2.4 排版系统、截断 Tooltip 与金融等宽数字规范

#### 字号、行高与字重（随 `--glass-font-scale` 联动）

- **字号**：`--text-3xs` (`9px`)、`--text-2xs` (`10px`，表头/微小元数据)、`--text-xs` (`11px`，按钮/输入框/次级标签)、`--text-sm` (`12px`，正文紧凑列表/表格/副标题)、`--text-md` (`13px`，面包屑/常规正文)、`--text-base` (`14px`，大按钮/阅读正文)、`--text-lg` (`16px`，页面主标题 `h1` / 卡片标题)、`--text-xl` (`18px`)、`--text-2xl` (`20px`)、`--text-3xl` (`24px`)、`--text-4xl` (`28px`)、`--text-5xl` (`32px`)。
- **行高**：`--leading-tight: 1.2`、`--leading-snug: 1.35`、`--leading-normal: 1.5`、`--leading-relaxed: 1.65`。
- **字重**：`--weight-normal: 400`、`--weight-medium: 500`、`--weight-semibold: 600`、`--weight-bold: 650`。
- **字体族**：UI 正文由 `theme.js` 控制（默认 `-apple-system, BlinkMacSystemFont, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif`）；数据等宽由 `--font-mono` 控制（默认 `'SF Mono', ui-monospace, SFMono-Regular, Menlo, monospace`）。

#### 长文本截断 + Tooltip 强制规则

1. **防撑破前置**：任何处于 Flex / Grid 轨道内、可能出现长文本的子项必须设置 `min-width: 0`。
2. **单行截断**（列表标题、表格单元格、数据源名称、面包屑）：
   ```css
   overflow: hidden;
   text-overflow: ellipsis;
   white-space: nowrap;
   ```
3. **多行截断**（卡片摘要、资讯预览，默认 2 行，最多 3 行）：
   ```css
   display: -webkit-box;
   -webkit-box-orient: vertical;
   -webkit-line-clamp: 2;
   overflow: hidden;
   ```
4. **允许断行区**（长 URL、哈希值、报错堆栈、正文段落）：使用 `overflow-wrap: anywhere;`。
5. **Tooltip 补全铁律**：凡被截断且完整语义对研判有意义的文本（公司全称、长指标名、研报标题、截断单元格、图标按钮），**必须挂载 `data-tooltip={fullText}`**。
   - **重要实现细节**：`app/research_web/ui/tooltip.mjs` 的接管选择器为 `button, a, select, input, summary, [role="button"], [tabindex], [data-tooltip]`。因此**非交互元素（`<span>`、`<h3>`、`<td>`、`<p>`）必须写 `data-tooltip`** 而不能只写原生 `title`，否则无法触发全局统一的毛玻璃 Tooltip；交互元素（`<button>`、`<a>`）写 `data-tooltip` 或 `title` 均可被接管（优先推荐 `data-tooltip`）。

#### 金融 / 市场 / 资产类数字强制等宽规范（防跳动）

- **强制覆盖范围**：所有行情价格、涨跌幅、百分比、成交量/成交额、换手率、市值、估值倍数（PE/PB/PS/ROE）、财报数值、宏观预测/前值/公布值、持仓/权重/收益率、证券代码、时间戳与倒计时、指标卡 KPI 数值、表格数值列。
- **强制样式声明**：
  ```css
  font-family: var(--font-mono);
  font-variant-numeric: tabular-nums;
  ```
- **对齐与空值约定**：
  - 表格数值列必须右对齐（`DataTable` 传入 `align: 'right'` 自动添加 `.is-num`，`appearance.css` 与 `workspace-polish.css` 已统一绑定 `text-align: right; font-family: var(--font-mono); font-variant-numeric: tabular-nums;`）。
  - 涨跌幅与变动值正数显式带 `+` 号（如 `+1.42%`），缺失或未公布数值统一渲染为 `—`（不得混用 `null`、`NaN`、`undefined`、`0.00%` 冒充缺失）。
  - 全局 `body` 默认激活 `:root[data-tabular-nums='on']`，但金融指标与表格单元格**仍须在自身规则显式声明 `font-variant-numeric: tabular-nums`**，防止局部样式重置导致数字列抖动。

---

## 三、流畅交互与动效标准

### 3.1 缓动曲线与分级时长

基于当前纯 CSS + 原生 Top Layer 技术栈，统一采用以下物理减速与分级时长规范（数值对齐 `tokens.css`、`shell.css`、`workspace-polish.css`）：

| 动效层级 | 推荐时长 | 缓动曲线 Token / 值 | 典型场景 |
| --- | --- | --- | --- |
| **微交互** | **`150ms–220ms`**<br>（快速反馈允许 `120ms–140ms`，对应 `--duration-fast` / `--glass-motion-fast`；标准对应 `--duration-base: 150ms`、`--glass-motion: 200ms`） | `var(--glass-ease)` (`cubic-bezier(0.22, 1, 0.36, 1)`) 或 `var(--ease-standard)` (`cubic-bezier(0.2, 0.8, 0.2, 1)`) | 按钮 Hover/Active、Tab 切换、列表行高亮、Tooltip 显隐（150ms/180ms）、刷新图标轻旋（220ms）、搜索清空按钮显隐、Toast 滑入 |
| **面板 / 抽屉 / 弹窗** | **`250ms–350ms`**（入场基准 `--glass-motion-slow: 280ms`；退场宜略快，约 `165ms–220ms`） | 入场 `var(--glass-ease)` (`cubic-bezier(0.22, 1, 0.36, 1)`)；退场 `cubic-bezier(0.4, 0, 1, 1)` | `GlassModal` 弹窗/右侧抽屉（含 `@starting-style` 与 `data-closing="true"`）、命令面板（`Topbar` cmdk）、设置浮层、页面主区入场 `rwb-page-enter` |
| **微小物理开关** | `140ms–180ms` | `var(--glass-spring)` (`cubic-bezier(0.34, 1.45, 0.64, 1)`) | **仅限** `ToggleSwitch` 滑块等极小控件，严禁扩大至卡片或抽屉 |

- **严禁动效**：禁止弹跳（bounce）、卡片持续漂浮（floating）、视差滚动（parallax）和装饰性霓虹呼吸；循环动画仅允许用于加载骨架 `rwbGlobalShimmer`、加载状态点 `rwbStatePulse` 与 `RefreshButton` 加载旋转 `rwb-refresh-spin`。

### 3.2 GPU 合成层性能原则（零布局抖动）

1. **属性白名单**：位移、缩放、显隐动效**仅允许驱动 `transform` 与 `opacity`**（颜色过渡允许 `color`、`background-color`、`border-color`、`box-shadow`）。
2. **禁止动画的属性**：严禁对 `width`、`height`、`top`、`right`、`bottom`、`left`、`margin`、`padding`、`font-size`、`border-width` 做 transition/keyframe 动画，避免触发主线程回流（Reflow）与 CLS 抖动。
3. **防止 Containing Block 污染**：页面容器入场动画必须使用 `animation-fill-mode: backwards`（参见 `workspace-polish.css` 的 `rwb-page-enter`），确保动画结束后元素不残留 `transform`，避免破坏内部 `position: fixed` / `sticky` 定位。
4. **Top Layer 流畅进退场**：`<dialog>` 弹窗/抽屉遵循 `workspace-polish.css` 模式，使用 `@starting-style` 驱动入场，配合 `data-closing="true"` 驱动退场；严禁在无过渡保护下瞬间销毁 DOM 导致闪断。

### 3.3 完整交互状态闭环

每个可交互元素必须完整实现以下状态（不可缺省其一）：

- **Default**：清晰可辨的边界与语义层级，不依赖 Hover 才能发现核心入口。
- **Hover**：轻微底色/边框提亮（卡片不位移或最多微弱边框提亮；`RefreshButton` 图标顺时针轻旋 `35deg`）。
- **Active**：明确按压反馈（`Button` / `Tabs` 使用 `transform: scale(0.985)`，`RefreshButton` 使用 `scale(0.96)`，主按钮切换 `--action-pressed`）。
- **Focus-Visible**：保留全局柔和焦点环（`workspace-polish.css` 与 `shell.css` 统一定义），**严禁写 `outline: none` 而不提供替代焦点指示**。
- **Loading / Pending**：触发异步操作时必须立刻进入加载态（`Button` 设 `pending`、`RefreshButton` 设 `loading`、`aria-busy="true"`），锁定重复提交并给出明确文案或图标反馈。
- **Disabled**：明确 `cursor: not-allowed` 与 `--disabled` / `--disabled-text` 弱化态，不可与正常态混淆。
- **触控友好**：在 `@media (pointer: coarse)` 下保持交互控件最小点击高度 `var(--space-10)`（`48px`）或 `44px+`。

### 3.4 `prefers-reduced-motion` 双轨兼容（强制）

任何新增动画、过渡或 JS 退场延迟定时器**必须同时兼容以下两种减弱动效信号**：
1. 操作系统偏好：`@media (prefers-reduced-motion: reduce)`
2. 应用内外观设置：`:root[data-motion='reduced']`

- CSS 侧：`tokens.css` 已在双轨下自动将 `--duration-*` 与 `--glass-motion*` 置为 `0ms`；**所有自定义 `@keyframes` 动画（如骨架流光、图标旋转、入场动画）必须额外在双轨选择器下显式声明 `animation: none !important; transition: none !important;`**。
- JS 侧：凡为退场动画设置的 `setTimeout`（参考 `components.tsx` 的 `GlassModal` 与 `toast.mjs`），必须先检测 `window.matchMedia('(prefers-reduced-motion: reduce)').matches || document.documentElement?.dataset?.motion === 'reduced'`，命中时直接同步完成状态切换，不等待定时器。

---

## 四、信息精炼与边界兜底原则

### 4.1 高信噪比减法原则

1. **一问定去留**：每个按钮、标签、标题和说明都必须回答——*“它是否直接提升投研扫描或决策速度？”* 否则删除或收纳。
2. **页头单行化与去噪**：
   - 各业务中心页头遵循 `workspace-polish.css` 的紧凑单行结构（左侧核心标题 `h1`，右侧高频操作控件）。
   - **禁止**在页头或区块顶部堆砌无信息增量的全大写英文装饰 eyebrow、与 Topbar 重复的面包屑、以及“这里可以查看……”类教学副标题。
3. **正文与列表减噪**：
   - 列表项禁止填充“点击查看详情/正文摘要”等模板占位废话；有真实摘要则展示截断摘要，无摘要则直接展示真实元数据（来源、行业、时间、代码标签）。
   - 清洗上游重复前缀（如快讯正文开头重复的【来源】前缀），同条卡片内的重复股票/主题标签必须去重。
4. **按钮层级收敛与低频收纳**：
   - 每个独立视图或卡片至多 **1 个** `variant="primary"` 主行动按钮；其余并列操作使用 `secondary` 或 `ghost`。
   - 同一工具栏内的筛选器统一使用 `SegmentedControl` 或同一套胶囊样式，禁止混用三套不同高度/圆角/边框风格的按钮。
   - 低频操作（高级配置、导出设置、调试诊断、批量管理）收纳进次级菜单、折叠面板或右侧抽屉，不挤占首屏数据密度。
5. **容器克制、默认无卡片边框与禁用左侧彩边（强制审美红线）**：
   - **默认无卡片边框（通透扁平画布）**：工作台主列表、数据表格、周/月历概览带与页内分栏侧区默认直接铺在画布上，仅通过 `1px` 细分割线（`--line`）、轻度悬停/选中底纹（`--hover` / `--color-selected-wash`）与排版留白表达层级，**严禁**为普通列表行、数据表或分栏区域层层套圆角外框卡片；仅浮层、弹窗、抽屉、工具提示或确需独立凸显的摘要/KPI 模块按需使用容器表面。
   - **辅助侧栏边缘折叠柄**：可收起/展开的页内次级侧栏使用贴合分栏竖线的边缘折叠柄（矢量箭头 `»` / `«`），不额外占用顶部工具栏按钮位；窄屏断点自动流式堆叠。
   - **严禁**在卡片、摘要框（callout / summary box）、逻辑框或列表行（含悬停/选中态）使用左侧彩色粗竖条或装饰彩边（如 `border-left` / `border-inline-start` 2px–4px 彩色边，或 `::before` 左侧彩色强调竖条）。
   - 摘要框、重点区块与选中态统一通过柔和底色层次（`--color-well`、`--color-selected-wash`）、四周一致的 `1px` 细边框（`--line` 或低饱和度语义细边）、完整统一圆角（`--radius-md` / `--radius-lg`）以及排版权重表达层级。

### 4.2 全状态覆盖与静默刷新铁律

| 状态场景 | 强制实现规范 | 禁止反模式 |
| --- | --- | --- |
| **首次加载（整区尚无数据）** | 使用 `<StateView variant="loading" layout="feed\|cards\|table\|split\|detail" />` 匹配目标内容骨架形态。 | 整页白屏、孤立无文案 Spinner、高度塌陷导致加载后大幅跳动。 |
| **局部 / 原生增强面板 / 图表与微图加载态** | **全模块所有首次无数据的加载区块（含表格、侧边目录、右侧预览、矩阵卡片微图、分时/K 线图、行内资讯与资金流）必须统一采用光影扫光骨架屏**，复用 `shell.css` 的 `.rwb-skel-bar`、`.rwb-inline-skel-rows`、`.rwb-inline-skel-chart`、`.rwb-skel-table`（统一 `rwbGlobalShimmer` 光影背景，并在双轨减动效下自动静默为柔和占位块）；加载说明写入 `role="status"` + `aria-label`，尺寸对齐真实内容高度防 CLS。 | 在内容容器内只放一行裸文字（如 `正在加载…`、`加载走势…`、`正在读取…`）或无光影的死灰静态块，导致同一页面内骨架与纯文字混杂割裂。 |
| **静默刷新（已有数据重载 / 轮询 / 切参）** | **严禁清空现有内容或切回整页骨架屏！** 保持当前列表/图表稳定可读，仅通过 `RefreshButton` `loading={true}`、按钮 `pending` 或局部轻态指示表达刷新中（守卫条件：`loading && items.length === 0` 才显示骨架）。 | 每次点击刷新或切换排序都先清空数组闪一下骨架屏。 |
| **空状态** | 使用 `<StateView variant="empty" title="..." action={...} />`，采用专业操作化文案（说明原因 + 下一步动作，如“当前筛选条件下暂无记录” + “重置筛选”按钮）。 | 空白区域无提示、娱乐化卖萌文案、不提供恢复路径。 |
| **错误与部分降级** | 整区不可用使用 `<StateView variant="error" action={<Button ...>重试</Button>} />`；已有缓存/部分源可用时用 `<StatusBanner tone="warning\|danger" />` 保留可读内容并提供重试。 | 吞掉异常静默失败、把接口报错伪装成“暂无数据”、把未配置凭据的数据源伪报可用。 |
| **操作结果反馈** | 轻量成功/复制提示调用 `window.__RWB_TOAST__.show(msg, { tone: 'success' })`；错误告警用 `tone: 'error'`（持久展示）或行内 `StatusBanner`；危险操作前调用 `confirmDialog.confirm(...)`。 | 使用原生 `alert()` / `confirm()` / `prompt()`。 |

### 4.3 常用快捷键规范（基于项目真实绑定）

| 快捷键 | 作用域 | 真实实现位置 | 规范行为 |
| --- | --- | --- | --- |
| `/` | 全局（非输入态） | `app/research_web/ui/global-quick-search.mjs` | 聚焦全局快捷搜索框并全选；当焦点位于 `input` / `textarea` / `select` / `contentEditable` 内时自动忽略。 |
| `?` | 全局（非输入态） | `app/research_web/ui_frontend/src/Topbar.tsx`、`app/research_web/ui_frontend/src/page-guide-catalog.ts` | 打开或关闭当前页面的功能导览弹窗（入口固定在顶栏面包屑当前页标题右侧的 `ⓘ` 按钮；新增业务页面时须在 `page-guide-catalog.ts` 同步登记模块说明与使用步骤）。 |
| `Cmd + ,` / `Ctrl + ,` | 全局 | `app/research_web/ui/app.mjs` | 打开或关闭设置浮层（存在已打开 `<dialog>` 时自动让位）。 |
| `Esc` | 分层递进关闭 | `search-enhance.mjs`、`tooltip.mjs`、`multi-select.mjs`、`components.tsx` (`GlassModal`)、`confirm-dialog.mjs`、`OverlaysHost.tsx`、`app.mjs` | **严格按顶层优先逐层收起**：搜索框非空时先清空文本，空时失焦 → 关闭 Tooltip → 关闭下拉/多选浮层 → 关闭最顶层弹窗/确认框/抽屉 → 关闭全局搜索与移动侧栏；**关闭浮层后必须将焦点恢复到触发元素**。 |
| `ArrowUp` / `ArrowDown` / `ArrowLeft` / `ArrowRight`、`Home` / `End` | 组件与搜索结果 | `components.tsx` (`Tabs` / `SegmentedControl`)、`app.mjs`、`global-quick-search.mjs` | 列表/页签/分段项键盘巡航。 |
| `Enter` / `Space` | 交互控件与表头 | `table-enhance.mjs`、`components.tsx`、`app.mjs` | 触发按钮、排序表头、切换开关；聊天输入框 `Enter` 提交、`Shift + Enter` 换行（**必须检查 `!event.isComposing`** 兼容中文输入法）。 |
| `j` / `k`（或 `ArrowDown` / `ArrowUp`） | 详情阅读抽屉 | `IntelWorkspace.tsx` 等研读视图 | 切换上/下一条资讯或研报（同样必须排除可编辑焦点与修饰键）。 |

- **新增快捷键守则**：禁止拦截浏览器系统快捷键；所有单键快捷键必须校验 `!isEditableTarget(event.target)`、`!event.metaKey && !event.ctrlKey && !event.altKey` 及 `!event.isComposing`；若需在页面展示快捷键提示，使用低噪 `<kbd>` 样式并与实际绑定保持一致。

---

## 五、重构防破坏红线

1. **严禁删除或破坏现有接口调用与核心业务状态绑定**
   - 不得擅自删除、降级或改写既有 `/api/research/*` 请求、轮询与 `AbortController` 竞态保护，不得打断 `app.mjs` ↔ `*-bridge.mjs` ↔ React Workspace 的 props、事件回调与 URL Hash 路由状态。
   - 保留自动化测试及原生桥接依赖的 DOM 契约（如 `data-toggle-search`、`data-session-menu`、`data-asset-tab`、`data-settings-close`、`data-document-*`、`data-sort`、`data-workbench-*` 与核心 `id`）。重构任何模板或组件结构前，必须先检索 `app/research_web/ui/*-bridge.mjs` 与 `tests/javascript/` 中的引用。
2. **严禁引入重型第三方动画库、UI 框架或未授权依赖**
   - `app/research_web/ui_frontend/package.json` 保持极简运行时（仅 `react`、`react-dom`），`app/research_web/ui/vendor/asset-vendor-lock.json` 仅锁定 `echarts@5.5.0` 与 `chart.js@4.4.7`。
   - **明确禁止引入**：`framer-motion`、`gsap`、`animejs`、`lottie-web`、`tailwindcss`、`antd`、`@mui/*`、`@radix-ui/*`、`lucide-react`、`lodash` 等重型或冗余第三方包。任何新增包依赖须经用户明确授权并同步锁文件与安装 CI。
3. **严禁捏造不存在的后端字段、指标或状态**
   - 前端渲染的每一个字段必须与后端实际返回 Schema 及 `app/research_web/ui_frontend/src/workspace-types.ts` 类型定义严格一致。
   - 严禁为“让界面显得饱满”而硬编码假数值、假评级、假趋势或虚假时间戳；后端未返回时统一回退 `—` 或隐藏该可选字段。无凭据数据源必须如实显示“依赖已安装但待配置”，不得伪报可用。
4. **严禁跳过 Token 预算检查与 `shell-dist` 重建**
   - 改动 `app/research_web/ui/*.css` 后必须通过 `node scripts/check_ui_tokens.mjs`（不突破 `.token-debt.json` 预算）。
   - 改动 `app/research_web/ui_frontend/src/` 后必须执行 `python scripts/dev_preview.py build-ui`（或 `cd app/research_web/ui_frontend && npm run build`）刷新 `app/research_web/ui/shell-dist/`，并运行对应 `tests/javascript/*.test.mjs` 验证，避免源码与静态构建产物脱节。
5. **严禁破坏多主题与无障碍底线**
   - 所有新增/重构 UI 必须在 `light` / `dark`、`data-glass="frosted|solid"`、`data-contrast="high"`、`data-market-color="cn|intl"` 及 `prefers-reduced-motion: reduce` 下均保持可读、可操作、无错位。
   - 严禁用无键盘语义的 `<div>` / `<span>` 替代 `<button>` / `<a>`，严禁裸写 `dangerouslySetInnerHTML`，严禁在日志中打印用户凭据或密钥。

---

## 六、响应式断点与阅读区宽度标准

仓库既有样式中历史遗留了多套 `px`/`rem` 断点，后续所有新增与重构页面统一收敛为以下 **4 档标准断点**（优先使用 `rem`，随根字号稳定适配）：

| 断点档位 | 媒体查询条件 | 对应等效宽度（16px 基准） | 布局行为约束 |
| --- | --- | --- | --- |
| **宽屏桌面** | `@media (min-width: 87.5rem)` | `>= 1400px` | 卡片网格最多 4 列；正文阅读区、表单与详情抽屉正文必须约束行宽，禁止文字拉通铺满全屏。 |
| **常规桌面** | `65.625rem` – `87.5rem` | `1050px – 1400px` | 默认双栏/三栏工作区；卡片网格 2–3 列；右侧 `ContextPanel` / 详情抽屉保持独立滚动。 |
| **平板 / 窄桌面** | `@media (max-width: 65.625rem)` / `@media (max-width: 48rem)` | `<= 1050px` / `<= 768px` | `<= 65.625rem` 侧栏折叠为抽屉（对齐 `shell.css` 壳层断点）；`<= 48rem` 主区画布内边距收紧为 `--rwb-page-pad-top: 0.75rem; --rwb-page-pad-x: 0.875rem`（对齐 `workspace-polish.css`），分栏布局退化为单列。 |
| **移动端** | `@media (max-width: 37.5rem)` | `<= 600px` | 单列堆叠；模态框/抽屉铺满视口宽度；交互控件最小点击高度 `44px+`（配合 `@media (pointer: coarse)` 最小 `var(--space-10)`）。 |

- **阅读区与弹窗行宽约束**：
  - 资讯正文、研报摘要、会议纪要等长文阅读容器必须设置 `max-width: 48rem`（与 `shell.css` `.rwb-skel-detail` 对齐）或 `max-width: 72ch`，提升扫读效率。
  - `GlassModal` 遵循标准三档宽度：`sm`（`24rem`）、`md`（`32rem`）、`lg`（`44rem`）；长文研读右侧抽屉（`drawer={true}`）在大屏下建议限制在 `min(46rem, 92vw)` 内。
  - 宽表容器必须包裹 `.market-table-scroll`（`overflow-x: auto; tabIndex={0}; role="region"`），表头 `sticky`，禁止表格撑破外层主视口产生整页横向滚动条。

---

## 七、图表与可视化规范（ECharts / Chart.js）

1. **依赖锁定**：严禁引入第三方新图表库，所有可视化统一基于 `app/research_web/ui/vendor/asset-vendor-lock.json` 锁定的 `echarts@5.5.0` 与 `chart.js@4.4.7`。
2. **主题与涨跌色唯一取数入口**：
   - 初始化或更新图表配置时，必须通过 `app/research_web/ui/chart-theme-sync.mjs` 的 `readChartThemeTokens()` 读取当前 `text` / `muted` / `line` / `surface` / `accent` / `up` / `down`，禁止在业务代码中硬编码深浅色或红绿十六进制。
   - K 线、涨跌柱状图必须消费 `tokens.up` 与 `tokens.down`，确保切换 `data-market-color="cn|intl"` 时实时反转。
3. **原地主题同步（不重载接口）**：
   - ECharts 容器标注 `[data-md-chart]`、`[data-market-chart]` 或 `[data-chart-id]`（个股专属 K 线使用 `[data-asset-echarts]` / `[data-asset-chip-chart]` 由 `assetBridge.refreshTheme` 管理）；Chart.js 画布标注 `canvas[data-capital-flow-canvas]` 或 `canvas[data-chart-ready="true"]`。
   - `app.mjs` 的 `MutationObserver` 会自动调用 `refreshWorkspaceCharts()` 原地应用 `buildEChartsThemePatch()` 或 `instance.update('none')`，**切换主题或涨跌口径时严禁重新请求后端接口或销毁重建 DOM**。
4. **图表容器边界与状态兜底**：
   - 图表必须有明确的最小高度（避免加载前后高度塌陷引发 CLS），首次加载使用 `.rwb-inline-skel-chart` 或 `<StateView variant="loading" layout="split" />`，无数据或异常时回退 `<StateView variant="empty|error" />`。
   - 图表背景保持 `backgroundColor: 'transparent'`，网格线弱化为 `tokens.line`，Tooltip 同步 `tokens.surface` / `tokens.line` / `tokens.text`，保持克制专业的机构终端风格（禁止彩虹渐变、装饰阴影）。

---

## 八、高频改造 Do / Don't 代码范式速查

### 1. 静默刷新（禁止刷新时闪白/闪骨架）

```tsx
// ✅ DO: 仅在首次无数据时渲染骨架，已有数据时保持列表稳定并用 RefreshButton 表达刷新中
<RefreshButton loading={refreshing} onClick={handleRefresh} />
{loading && items.length === 0 ? (
  <StateView variant="loading" layout="feed" title="正在加载机构观点…" />
) : error && items.length === 0 ? (
  <StateView
    variant="error"
    title="加载失败"
    action={<Button variant="secondary" size="sm" onClick={handleRefresh}>重试</Button>}
  >
    <p>{error}</p>
  </StateView>
) : items.length === 0 ? (
  <StateView variant="empty" title="当前筛选条件下暂无记录" />
) : (
  <FeedList items={items} />
)}

// ❌ DON'T: 每次刷新都切回 StateView(loading) 导致页面闪烁、丢失滚动位置
{loading ? <StateView variant="loading" title="加载中…" /> : <FeedList items={items} />}
```

### 2. 长文本截断 + 统一毛玻璃 Tooltip

```tsx
// ✅ DO: 非交互文本节点必须用 data-tooltip（tooltip.mjs 才会接管为毛玻璃气泡），父容器保证 min-width: 0
<h3 className="rwb-ellipsis" data-tooltip={item.title}>{item.title}</h3>

// ❌ DON'T: 非交互元素只写原生 title（会被浏览器延迟原生气泡接管或风格割裂），或不加提示直接截断
<h3 className="rwb-ellipsis" title={item.title}>{item.title}</h3>
```

### 3. 金融数字与表格列规范

```tsx
// ✅ DO: 数值列右对齐 + 等宽防跳动 + 显式涨跌符号 + 缺失回退全角破折号
const columns = [
  { key: 'name', label: '标的' },
  { key: 'pct', label: '涨跌幅', align: 'right' as const, sortable: true },
];
const pctText = typeof row.pct === 'number' ? `${row.pct > 0 ? '+' : ''}${row.pct.toFixed(2)}%` : '—';

// ❌ DON'T: 数值列左对齐、用普通比例字体、用 0.00% 冒充缺失、或直接写 color: #ff4d4f
```

### 4. 工具栏与按钮层级收敛

```tsx
// ✅ DO: 同组筛选用 SegmentedControl，主操作至多 1 个 primary，次级操作 secondary/ghost
<SegmentedControl label="视图切换" size="sm" value={tab} options={TAB_OPTIONS} onChange={setTab} />
<RefreshButton size="sm" loading={refreshing} onClick={onRefresh} />
<Button variant="primary" size="sm" pending={submitting} onClick={onSubmit}>提交研判</Button>

// ❌ DON'T: 同栏混写自定义 <button className="my-pill-btn"> 与多个 primary 实心按钮
```

### 5. 抽屉 / 弹窗与 GPU 动效

```tsx
// ✅ DO: 复用 GlassModal(drawer) 自动获得原生 <dialog> Top Layer、Focus Trap、Esc 恢复焦点与 reduced-motion 退场
<GlassModal title={detail.title} open={Boolean(detail)} drawer size="lg" onClose={closeDetail}>
  <SafeMarkdown content={detail.markdown} />
</GlassModal>

// ❌ DON'T: 手写 position: fixed 遮罩、给 width/height/margin 加 transition、或用 dangerouslySetInnerHTML
```

### 6. 设置页标准骨架（居中 46rem、右控开关、8px 分段条）

```tsx
// ✅ DO: 设置页统一 .rwb-settings-stack → .rwb-sp-group → .rwb-sp-card → .rwb-sp-row
// SegmentedControl 必须包在 .rwb-sp-row-control 中；ToggleSwitch 保持左文右控
<div className="rwb-settings-stack">
  <section className="rwb-sp-group">
    <div className="rwb-sp-group-header">
      <div className="rwb-sp-group-title">模块标题</div>
      <div className="rwb-sp-row-control">
        <RefreshButton iconOnly loading={loading} onClick={onRefresh} />
        <Button variant="primary" onClick={onCreate}>新建</Button>
      </div>
    </div>
    <div className="rwb-sp-card">
      <div className="rwb-sp-row">
        <div className="rwb-sp-row-copy">
          <div className="rwb-sp-row-title">状态筛选</div>
        </div>
        <div className="rwb-sp-row-control">
          <SegmentedControl label="状态" size="sm" value={filter} options={OPTIONS} onChange={setFilter} />
        </div>
      </div>
      <div className="rwb-sp-row">
        <div className="rwb-sp-row-copy">
          <div className="rwb-sp-row-title">启用自动同步</div>
        </div>
        <div className="rwb-sp-row-control">
          <ToggleSwitch label="" aria-label="启用自动同步" checked={enabled} onChange={setEnabled} />
        </div>
      </div>
    </div>
  </section>
</div>

// ❌ DON'T: 覆盖 max-width: 64rem、在设置页裸放 SegmentedControl、或把 ToggleSwitch 放在左侧灰框内
```

---

## 九、文档维护与防漂移机制

1. **权威定位**：本文档已作为 `ui-standards` 权威真相源登记于 `docs/documentation-governance.json` 与 `AGENTS.md`，覆盖所有前端页面开发、UI 迭代与跨模块重构。
2. **同 PR 同步更新触发条件**：
   - 新增或修改 `app/research_web/ui_frontend/src/components.tsx`、`workspace-utils.tsx`、`icons.tsx` 或 `app/research_web/ui/*.mjs` 公共增强器时，必须在同一 PR 同步更新第一章清单；
   - 新增/重命名 `tokens.css` / `appearance.css` / `theme.js` 中的 Design Token 或主题维度时，必须同步更新第二章速查表；
   - 重构中发现新的跨模块通用快捷键、断点约束或防破坏红线时，及时沉淀进第四、五章。
3. **CI 机械防漂移守卫**：`tests/javascript/research_web_tokens.test.mjs` 内置自动化用例，持续校验本文档中引用的全部仓库路径与 `--*` Design Token 在真实源码中存在；一旦源码删改导致文档失真，测试立即失败阻断合并。

---

## 附录：重构自查与验证命令

```bash
# 1. Design Token 预算门禁检查（确认无新增裸 px / 裸色值违规）
node scripts/check_ui_tokens.mjs

# 2. 重建 React 壳层产物 shell-dist（修改 ui_frontend/src 后必跑）
python scripts/dev_preview.py build-ui

# 3. 运行令牌、UI_STANDARDS 防漂移、壳层组件与外观契约测试
node --test \
  tests/javascript/research_web_tokens.test.mjs \
  tests/javascript/research_web_shell_components.test.mjs \
  tests/javascript/research_web_appearance.test.mjs

# 4. 文档治理分类与权威链接核查
node scripts/check_documentation_governance.mjs --project .
```
