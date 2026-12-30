# Research Workbench 前端 UI 工程规范（UI_STANDARDS.md）

> **适用范围**：Research Workbench Web 端全部现役工作区（Market / Assets / Intel / Frameworks & Dossiers / Simulation / Reports / Skills & Connectors / Settings / Account）及壳层组件的开发、迭代与重构。  
> **执行铁律（改 UI 前必读）**：新增或修改任何前端 TSX / CSS 前，**必须先通读本文档与「常用组件视觉与排版硬标准」**，严格消费全局 Token、标准组件与 122 枚标准图标；修改后必须通过 `node scripts/check_ui_tokens.mjs`、`python scripts/dev_preview.py build-ui` 与真机视觉核对。  
> **活体标本页（实时交互对照）**：`app/research_web/ui/ui-standards-specimen.html`（开发预览地址 `/static/ui-standards-specimen.html`），直接加载仓库真实 CSS，提供全部 10 大模块 + 122 枚图标的实时明暗、6 套主题色、3 档材质、连续对比度/透明度滑块、CN/Intl 涨跌色与中英双语切换验证。  
> **权威性说明**：本文档完全基于仓库真实源码与用户封板设计体系编写。`docs/design/DESIGN.md` 与 `docs/frontend/FRONTEND_WORKFLOW.md` 中提及的 Next.js / TailwindCSS / shadcn/ui / Framer Motion 属早期草稿，**非当前技术栈**；所有开发与重构一律以本文档及源码为准。

---

## 技术栈基线与架构演进原则

- **React 壳层与新 UI 唯一栈（React-only）**：`app/research_web/ui_frontend/` — `react@19.2.0`、`react-dom@19.2.0`、`typescript@5.9.3`、`vite@7.2.4`（零第三方 CSS 框架、零第三方组件库、零第三方动画库）。构建输出 ESM 产物至 `app/research_web/ui/shell-dist/`，经 `app/research_web/shell_assets.py` 校验提供。
  - **架构铁律**：**所有新增页面、新弹窗与新通用组件一律使用 React（`app/research_web/ui_frontend/src/`）实现**；`app/research_web/ui/` 下的存量原生 `.mjs` 视图在迭代时按需渐进迁入 React，不再新增重型原生拼 HTML 视图。
- **全局样式与主题引擎**：`app/research_web/ui/index.html` 按顺序加载 `app/research_web/ui/theme.js` → `app/research_web/ui/tokens.css` → `app/research_web/ui/styles.css` → `app/research_web/ui/appearance.css` → 模块样式；React 壳层样式位于 `app/research_web/ui_frontend/src/styles/shell.css`、`app/research_web/ui_frontend/src/styles/settings-panel.css` 与 `app/research_web/ui_frontend/src/styles/workspace-polish.css`。
- **全局渐进增强与图表底座**：`app/research_web/ui/app.mjs` 统一挂载 `tooltip.mjs`、`toast.mjs`、`confirm-dialog.mjs`、`table-enhance.mjs`、`search-enhance.mjs`、`multi-select.mjs`、`global-quick-search.mjs`、`chart-theme-sync.mjs`；图表依赖严格锁定于 `app/research_web/ui/vendor/asset-vendor-lock.json`（`echarts@5.5.0`、`chart.js@4.4.7`）。

---

# 第一部分：设计底座（模块 1–5）

## 模块 1 · 色彩与主题系统

### 1.1 「90% 纯明暗 + 10% 主题色点睛」铁律

- **90% 纯净中性层**：画布、表面、边框、文字、分段控件、表格行、中性标签全部使用中性明暗阶梯（`--canvas`、`--surface`、`--sidebar`、`--text`、`--muted`、`--line`、`--hover`），营造克制冷静的机构研投氛围。
- **10% `--accent` 精准点睛（持续态专属，瞬时动作不染色）**：
  - 主题色 `--accent`（配前景色 `--on-accent`）**仅用于持续存在的选中/激活锚点**——主侧栏与设置侧栏当前激活图标（S-B）、水平页签滑行下划线（T2）、开关开启轨（SW-1）、单/复选框几何内核、滑块已滑段与空心环（SL-3）、当前选中主题/模式预览卡、键盘焦点光环（`--focus`）与文本选区（`::selection` 20% 柔雾）。
  - **瞬时点击动作绝不切主题色**：`+ 新建`、`↻ 刷新`、`保存`、`取消`、`关闭`、`?` 提示、`复制` 等点完即走的动作按钮与图标，在 Hover、Active 与短加载态均保持纯明暗（`--muted` / `--text` + `--hover` 微雾），不借瞬时点击闪烁 `--accent`。
- **色系严格隔离（Color Isolation）**：为防止用户选 `Grove`（绿）、`Rose`（红）或 `Ember`（橙）时与系统语义状态混淆：
  - 状态标签（`已就绪`/`待配置`/`连接异常`）、状态横幅与 Toast 图标只消费语义色 `--color-success` / `--color-warning` / `--color-danger`；
  - `info` 提示类图标与中性属性标签（如「管理员」「因子」「快讯」）强制使用中性 `--text` / `--muted`，**严禁吞吃 `--accent`**；
  - 全站彻底去除装饰性状态圆点，绝不用圆点表达在线或状态。

### 1.2 核心表面、文本与交互 Tokens（`app/research_web/ui/appearance.css`）

| Token | 浅色默认 (`light`) | 深色 (`[data-theme='dark']`) | 语义用途 |
| --- | --- | --- | --- |
| `--canvas` / `--color-sunken` | `#fafafa` | `#0a0a0c` | 页面底层通透画布（L0） |
| `--surface` / `--color-elevated` | `#ffffff` | `#141418` | 卡片、菜单与浮层表面（L2） |
| `--sidebar` | `#f3f3f5` | `#0e0e11` | 侧栏与次级导航背景 |
| `--text` | `#111114` | `#f4f4f5` | 主标题与正文主色 |
| `--muted` | `#6c6c78` | `#8f8f9b` | 辅助元数据、表头、次级说明 |
| `--placeholder` | `#9c9ca8` | `#686874` | 输入框占位文本 |
| `--line` | `#e6e6eb` | `#232329` | 结构分割线（1px 发丝线） |
| `--control-line` | `#d4d4dc` | `#34343d` | 交互控件显式边框（按需） |
| `--hover` / `--color-hover-wash` | `#ededf1` / `#0002` | `#1b1b21` / `rgba(255,255,255,0.07)` | 悬停微雾底色 |
| `--selected` / `--color-selected-wash` | `#ffffff` / `#e4e4e7` | `#23232b` / 混合底纹 | 选中态底色 |
| `--action` / `--on-action` | `#111114` / `#ffffff` | `#f4f4f5` / `#09090b` | 主行动按钮背景与前景（高对比反转） |
| `--action-hover` / `--action-pressed` | `#27272a` / `#09090b` | `#ffffff` / `#d4d4d8` | 主按钮 Hover / Active 态 |
| `--accent` / `--on-accent` | Zinc 默认 `#111114` / `#ffffff` | Zinc 默认 `#f4f4f5` / `#09090b` | 交互点睛主题色及其反色前景 |
| `--focus` / `--color-focus-ring` | 跟随 `--accent` | 跟随 `--accent` | 键盘 `:focus-visible` 柔光环（Zinc 零蓝光） |
| `--disabled` / `--disabled-text` | `#f4f4f5` / `#a1a1aa` | `#1f1f23` / `#71717a` | 禁用态弱化色（文字低透明） |
| `--color-well` / `--color-well-border` | 柔槽浅灰 | 柔槽深灰 | 凹陷输入槽 / 摘要底纹（L1） |
| `--color-wash` / `--color-wash-strong` | 中性微雾 | 中性微雾 | 轻量状态底纹 |

### 1.3 6 套主题预设（`data-theme-preset`）

| 预设名 | 定位 | `--accent`（Light / Dark） | 配套策略 |
| --- | --- | --- | --- |
| `zinc`（默认） | **纯黑白极简** | `#111114` / `#f4f4f5` | `--on-accent` 自动反色（`#ffffff` / `#09090b`），焦点环零蓝光，100% 纯粹明暗美学。 |
| `iris` | 研投鸢尾紫 | `#6d28d9` / `#a78bfa` | 柔和冷紫点睛，图表首色避让冲突。 |
| `ocean` | 深海科技蓝 | `#0369a1` / `#38bdf8` | 机构蓝调点睛，高对比可读。 |
| `grove` | 沉静林木绿 | `#047857` / `#34d399` | 语义状态严格隔离，不与 `已就绪` 混用同控件。 |
| `rose` | 绯红玫瑰 | `#be123c` / `#fb7185` | 语义危险按钮仅用纯 `--color-danger` 区分。 |
| `ember` | 琥珀暖橙 | `#c2410c` / `#fb923c` | 暖色调克制点睛，焦点环柔光不过曝。 |

### 1.4 语义状态色、金融涨跌色与 6 色图表序列

- **语义状态色（`app/research_web/ui/tokens.css`）**：
  - 成功：`--color-success`（`--green`） / `--color-success-bg`（`--success-bg`） / `--color-success-line`（`--success-line`）
  - 警告：`--color-warning`（`--warning`） / `--color-warning-bg`（`--warning-bg`） / `--color-warning-line`（`--warning-line`）
  - 危险/错误：`--color-danger`（`--danger`） / `--color-danger-bg`（`--danger-bg`） / `--color-danger-line`（`--danger-line`）
  - 信息：`--color-info`（`--blue`） / `--color-info-bg`（`--blue-soft`）
- **金融市场涨跌色（暗色模式提亮 + CN / Intl 切换）**：
  - **中国口径（默认 `data-market-color="cn"`）**：红涨绿跌——浅色 `--color-up: #dc2626` / `--color-down: #059669`，深色提亮 `--color-up: #f87171` / `--color-down: #34d399`（同步 `--market-up` / `--market-down` 与 12% 柔底 `--color-up-soft` / `--color-down-soft`）。
  - **国际口径（`data-market-color="intl"`）**：自动互换为绿涨红跌。
  - **强制规则**：行情涨跌、热力图、K 线、`.tone-up`/`.tone-down` 必须消费 `--color-up` / `--color-down`，严禁写死红绿色值或直接拿 `--color-danger` 代替上涨色。
- **6 色图表序列 Tokens（按主题预设自动避让色相碰撞）**：
  - `--chart-s1`、`--chart-s2`、`--chart-s3`、`--chart-s4`、`--chart-s5`、`--chart-s6`，统一供多序列折线/柱状/饼图消费。

---

## 模块 2 · 排版、数字与双语规范

### 2.1 双轨字体体系（界面字体 × 独立数字行情字体 × 等宽代码字体）

1. **界面字体（3 档精选，`theme.js` + `SettingsWorkbench.tsx`）**：
   - `系统默认（推荐）`：`-apple-system, BlinkMacSystemFont, 'SF Pro Text', 'PingFang SC', 'Segoe UI', 'Microsoft YaHei', sans-serif`
   - `冬青黑体`：`'Hiragino Sans GB', 'PingFang SC', -apple-system, sans-serif`
   - `衬线研报`：`'Songti SC', 'Noto Serif SC', Georgia, serif`
2. **数字与行情字体 `--font-num`（4 档精选，默认 F-1）**：
   - `sans`（**F-1 默认推荐**）：系统无衬线 `SF Pro / PingFang SC` + 强制 `font-variant-numeric: tabular-nums`（参考 Wind 终端高密度行情表，兼顾清晰呼吸感与零跳动对齐）；
   - `din`：`DIN Alternate`（窄体高密度行情表）；
   - `sf-mono`：`SF Mono`（经典等宽终端感）；
   - `menlo`：`Menlo`（清晰等宽备用）。
3. **代码等宽字体 `--font-mono`**：专用于代码片段、CLI 命令、Token/密钥、快捷键 `<kbd>` 与终端日志，不再强绑普通金融表格数字。

### 2.2 黄金 6 档字阶、行高与排版细则

- **字号阶梯（随 `--glass-font-scale` 联动，默认 `1` / 紧凑 `0.9375` / 舒适 `1.0625`）**：
  `--text-3xs` (`9px`) · `--text-2xs` (`10px`) · `--text-xs` (`11px`) · `--text-sm` (`12px`) · `--text-md` (`13px`) · `--text-base` (`14px`) · `--text-lg` (`16px`) · `--text-xl` (`18px`) · `--text-2xl` (`20px`) · `--text-3xl` (`24px`) · `--text-4xl` (`28px`) · `--text-5xl` (`32px`)。
- **字重与行高**：`--weight-normal: 400`、`--weight-medium: 500`、`--weight-semibold: 600`、`--weight-bold: 650`；`--leading-tight: 1.2`、`--leading-snug: 1.35`、`--leading-normal: 1.5`、`--leading-relaxed: 1.65`。
  - 标题默认克制轻中粗（`500–600`）并自动开启 `text-wrap: balance` 防孤字；
  - 高密度行情表格数字默认 `font-weight: 400`（净锐不糊），KPI 大数字按需 `500–600`。
- **金融数字对齐与空值规范**：
  - 全局默认开启等宽数字对齐（`:root:not([data-tabular-nums='off'])`）；行情价格、涨跌幅、成交量、估值、财务指标、KPI 与表格 `.is-num` 列强制右对齐 + `font-family: var(--font-num)` + `font-variant-numeric: tabular-nums`。
  - 变动值正数显式带 `+`（如 `+3.42%`），零值中性色（`0.00%`），缺失/未公布统一渲染 `--`（或 `—`，禁止用 `0.00%` / `null` / `NaN` 冒充）。
  - 中英混排带计数（如 `地区 2`、`待审 12`）内层必须使用 `align-items: baseline` 锁平文字与数字底线，严禁数字上飘。
- **长文本截断 + Tooltip 铁律**：
  - Flex/Grid 子项必设 `min-width: 0`；单行截断 `overflow: hidden; text-overflow: ellipsis; white-space: nowrap;`；多行摘要 `-webkit-line-clamp: 2`；URL/堆栈 `overflow-wrap: anywhere;`。
  - **非交互元素（`<span>` / `<h3>` / `<td>` / `<p>`）截断时必须挂载 `data-tooltip={fullText}`**（不可只写原生 `title`），确保由 `app/research_web/ui/tooltip.mjs` 统一接管为液态玻璃气泡。

### 2.3 中英双语 UI 排版规范（方案 A 现役标准 + 方案 B 待办）

- **布局弹性预留**：英文文案平均比中文长 **30%–50%**。按钮、页签、侧栏条目、设置行标签严禁写死固定宽度（如 `width: 72px`），必须使用 `min-width` + 水平内边距，必要时配合单行截断 + `data-tooltip`。
- **英文大小写约定**：导航、按钮、页签、表头统一使用 **Sentence case**（首字母大写，如 `Save changes`、`Refresh quotes`，专有名词如 `DataHub` / `Wind` / `API` 除外）；微标/分组小标题仅在必要时使用极轻字距，严禁滥用刺眼全大写装饰。
- **双语混排与数字格式**：数字、百分比、货币、证券代码（`600519.SH`）及涨跌符号在双语下保持统一格式；中英混排之间保留自然留白，日期推荐 ISO / 简洁数字格式（`2026-12-12` / `14:32:08`）。
- **待办登记（方案 B · 全站运行时 i18n）**：当前已完成规范层与活体标本页中英双语切换；全站 React 壳层、设置页与各工作区运行时 `data-lang="zh|en"` 文案词典及设置页语言切换器已登记为后续独立迭代项（方案 B）。

---

## 模块 3 · 材质、形状与空间体系

### 3.1 3 档表面材质（默认 `Liquid` 液态玻璃）

| 材质模式 (`data-glass`) | 视觉定位与核心 Token | 适用对象与降级规则 |
| --- | --- | --- |
| **`liquid`（默认）** | **液态玻璃（Liquid Glass）**：默认透明度 `100%`（对应 `--rwb-glass-opacity: 12%` + `--rwb-glass-blur: 16px` + `saturate(220%)` + `brightness(1.06)`）+ 零外边框 + 环境投影 `--glass-shadow`（仍保留 `--glass-rim` 令牌供需要内描边的局部组件按需使用）。 | 浮层面板、弹窗/抽屉、Cmd+K、Tooltip、Toast、下拉菜单与毛玻璃侧栏；兼容旧值 `clear` 自动映射为 `liquid`。 |
| **`frosted`** | **轻磨砂玻璃**：柔和半透明雾面（`blur(16px) saturate(140%)`）+ 常规细边 `--glass-edge` / `--glass-highlight`。 | 偏好更稳重低折射观感的用户可选。 |
| **`solid`** | **纯粹实色**：完全关闭 `backdrop-filter`，纯不透明 `--surface` / `--sidebar`，零合成开销。 | 低功耗、极高对比或不支持 `backdrop-filter` 环境自动降级。 |

- **三层深度模型**：**L0 通透画布**（`--canvas`，主列表与表格直接平铺，默认无外框）→ **L1 柔槽微层**（4.8% `--color-well`，输入框、折叠摘要、统计微块）→ **L2 液态浮层**（`--glass-overlay` / `--glass-card` / `--glass-panel` / `--glass-rail`，弹窗、抽屉、菜单、Toast、Tooltip）。

### 3.2 同心圆角、4px 间距与 Z-Index 层级

- **6 档同心圆角（`outer = inner + padding`）**：
  - `--radius-xs`: `4px`（微小 `<kbd>`、内嵌角标）
  - `--radius-sm`: `6px`（Tooltip、紧凑按钮、下拉选项项、骨架条）
  - `--radius-md`: `8px`（常规按钮、输入框、分段控制、Toast、状态条）
  - `--radius-menu`: `10px`（下拉菜单同心容器，`6px + 4px = 10px`）
  - `--radius-lg`: `12px`（卡片、确认框、GlassSurface）
  - `--radius-xl`: `16px`（标准 `GlassModal` 弹窗、GlassCard）
  - `--radius-pill`: `999px`（`ToggleSwitch`、胶囊控件）
- **4px 间距阶梯**：`--space-0` (`0`) · `--space-px` (`1px`) · `--space-0-5` (`2px`) · `--space-1` (`4px`) · `--space-1-5` (`6px`) · `--space-2` (`8px`) · `--space-2-5` (`10px`) · `--space-3` (`12px`) · `--space-3-5` (`14px`) · `--space-4` (`16px`) · `--space-5` (`20px`) · `--space-6` (`24px`) · `--space-7` (`28px`) · `--space-8` (`32px`) · `--space-9` (`40px`) · `--space-10` (`48px`) · `--space-12` (`64px`)。
- **页面自适应密度（设置页不设密度开关）**：不同页面按信息使命自带最佳密度——行情/数据表天生紧凑（36px 行高）、研报/资讯舒适阅读、设置页单栏呼吸感（`46rem`），不把冗余密度开关暴露给用户。
- **阴影与 Z-Index**：`--shadow-sm` / `--shadow-md` / `--shadow-lg`；层级严守 `--z-base: 0` → `--z-raised: 10` → `--z-sticky: 100` → `--z-overlay: 500` → `--z-modal: 800` → `--z-toast: 900`（`<dialog>` 与 `popover="manual"` 自动运行于浏览器 Top Layer，严禁写 `z-index: 9999`）。

---

## 模块 4 · 动效、焦点、对比度与响应式

### 4.1 3 档时长、2 条缓动与 GPU 白名单

| 层级 | Token / 时长 | 缓动曲线 | 适用场景 |
| --- | --- | --- | --- |
| **瞬时微反馈** | `--duration-fast` / `--glass-motion-fast`（`120–140ms`） | `var(--glass-ease)` (`cubic-bezier(0.22, 1, 0.36, 1)`) | 按钮 Hover/Active `scale(0.96)`、页签切态、列表行高亮、Icon Dock 弹出 |
| **标准交互** | `--duration-base` / `--glass-motion`（`150–200ms`） | `var(--glass-ease)` 或 `var(--ease-standard)` | 搜索框展开、Tooltip、Toast 滑入、下划线/滑块滑行 |
| **浮层进退场** | `--glass-motion-slow`（`280ms` 入场 / `165–200ms` 退场） | 入场 `var(--glass-ease)` / 退场加速 | `GlassModal` 弹窗与右侧抽屉（`@starting-style` + `data-closing="true"`）、Cmd+K |
| **极小物理弹性** | `160–200ms` | `var(--glass-spring)` / `var(--glass-glider-ease)` | **仅限** `ToggleSwitch` 滑块、`H-1a` 光刃折弯与下拉磁吸阻尼滑块（`cubic-bezier(.22, 1.12, .36, 1)`） |

- **GPU 合成白名单**：位移、缩放、显隐只允许过渡 `transform`、`opacity`、`clip-path`（颜色类允许 `color`、`background-color`、`border-color`、`box-shadow`）。**严禁**对 `width`、`height`、`top`、`left`、`margin`、`padding` 做动画。页面入场动画必须设置 `animation-fill-mode: backwards` 防 `position: fixed/sticky` 偏移。
- **双轨减弱动效（强制）**：所有 CSS 过渡/关键帧与 JS 退场定时器必须同时响应 `@media (prefers-reduced-motion: reduce)` 与 `:root[data-motion='reduced']`（`tokens.css` 自动清零时长，自定义 `@keyframes` 须显式 `animation: none !important`）。

### 4.2 焦点可见、连续对比度/不透明度调节与响应式

- **键盘焦点（`:focus-visible`）**：全站统一 `2px solid color-mix(in srgb, var(--focus) 55%, transparent)` 柔和光环 + `outline-offset: 2px`（Zinc 下零蓝光）；`<dialog>` 内置 Focus Trap 与关闭后焦点恢复；严禁写 `outline: none` 不留替代焦点态。
- **T3 Code 风格连续 1% 精细调节（`app/research_web/ui/theme.js` + `SettingsWorkbench.tsx`）**：
  - **对比度**：`0% – 100%` 连续 1% 步进（默认 `0%` 标准基准），通过 `--rwb-line-mix`、`--rwb-control-line-mix`、`--rwb-muted-mix` 与 `data-contrast-custom="on"` 从基准单调增强分割线与次级文字对比度（不覆盖液态玻璃透明度，保留 `data-contrast="high"` 兼容高对比开关）；
  - **透明度**：`0% – 100%` 连续 1% 步进（默认 `100%` 满透液态玻璃，`0%` 为完全实色），单调平滑驱动 `--rwb-glass-opacity`（`100%–12%`）、`--rwb-glass-blur`（`0–16px`）、`--rwb-glass-sat`（`100%–220%`）与 `--rwb-glass-bright`（遮罩零预模糊、浮层零外边框）。
  - 滑块采用 **SL-3 规范**（4px 柔轨 + `--accent` 已滑段 + 14px 空心 `--canvas` 圆芯配 2px `--accent` 描边 + 无框等宽百分比读数 + 双击或点击 `↺` 一键复位）。
- **4 档标准响应式断点与触控降级**：
  - **宽屏桌面** `@media (min-width: 87.5rem)`（`>= 1400px`）：网格最多 4 列，长文与详情区限制行宽 `<= 48rem` / `66ch`；
  - **常规桌面** `65.625rem – 87.5rem`（`1050–1400px`）：双栏/三栏工作区；
  - **平板 / 窄桌面** `@media (max-width: 65.625rem)` / `48rem`（`<= 1050px` / `<= 768px`）：侧栏折为抽屉，内边距收紧为 `--rwb-page-pad-top` / `--rwb-page-pad-x`；
  - **移动端** `@media (max-width: 37.5rem)`（`<= 600px`）：单列堆叠，弹窗铺满视口；
  - **触控与无悬停设备**：`@media (pointer: coarse)` 交互目标高度 `>= 44px`（`var(--space-10)`）；`@media (hover: none)` 下所有“悬停显形”的行操作与复制按钮必须自动常驻可见。

---

## 模块 5 · 可用图标集（122 枚标准图标）

> **铁律**：全站图标唯一真源为 `app/research_web/ui_frontend/src/icons.tsx`（`ShellIcon` / `hasShellIcon`）。全部图标统一 `viewBox="0 0 24 24"`、`strokeWidth="1.65"`、`stroke="currentColor"`、`strokeLinecap="round"`、`strokeLinejoin="round"`。新增图标必须先登记进 `icons.tsx`，**严禁在业务 JSX 中散落手写 `<svg>`**。

| 分类 | 已注册图标名（全量 122 枚，按业务即查即用） | 关键封板说明 |
| --- | --- | --- |
| **主导航与模块（15）** | `navMarket`, `navAssets`, `navIntel`, `navLogic`, `navStrategy`, `navReports`, `navCapability`, `grid`, `layers`, `sidebar`, `panel`, `settings`, `home` 替代见 `grid`, `briefcase`, `book`, `folder` | 市场 `navMarket` 使用大陆轮廓地球，资产 `navAssets` 保留 K 线。主侧栏图标统一 `18×18px`（S-B 仅激活态亮 `--accent`）。 |
| **方向与导航箭头（12）** | `arrowLeft`, `arrowRight`, `arrowUp`, `arrowDown`, `arrow`, `chevronLeft`, `chevronRight`, `chevronUp`, `chevronDown`, `chevron`, `chevronsUpDown`, `arrowUpDown` | 四向严格对称补全；表格排序与下拉指示首选 `chevronUp`/`chevronDown`/`chevronsUpDown`。 |
| **核心操作与编辑（23）** | `plus`, `minus`, `close`, `check`, `save`, `edit`, `pencil`, `rename`, `compose`, `trash`, `restore`, `copy`, `share`, `shareUp`, `download`, `upload`, `externalLink`, `refresh`, `undo`, `redo`, `filter`, `search`, `more` | **`save` 采用 S-6 极简软盘（无底部内方框）**；**`edit` 采用 E2 `SquarePen`**；**`share`（双链环）兼任「测试连接 / 测试生成」图标**；`copy` 悬停显形后转绿色 `check`。 |
| **状态、反馈与安全（15）** | `checkCircle`, `completedCircle`, `info`, `warning`, `errorCircle`, `question`, `spinner`, `eye`, `eyeOff`, `shield`, `lock`, `unlock`, `key`, `bell`, `logout` | **`checkCircle` 专职「完成/已就绪」**；`eye`/`eyeOff` 严格对应可见/隐藏真实状态；`spinner` 为 16px 极细圆环。 |
| **行情、投研与数据（19）** | `candles`, `chart`, `pieChart`, `trendingUp`, `trendingDown`, `radar`, `globe`, `newspaper`, `document`, `company`, `industry`, `database`, `table`, `network`, `flask`, `milestones`, `listChecks`, `calendar`, `calendarClock` | 覆盖行情K线、研报、公告、日历、产业链、财务与回测全场景。 |
| **系统、AI 与运行监控（15）** | `activity`, `spark`, `zap`, `cpu`, `terminal`, `code`, `robot`, `chat`, `send`, `plug`, `gauge`, `flame`, `sliders`, `slidersHorizontal`, `palette` | **`activity` 采用 P-1（macOS 活动监视器方框脉冲）**；**`spark` 采用 K-1（单颗极简四角星）**；`zap` 表极速/触发。 |
| **音频、信号与多媒体（10）** | `signal`, `voiceWave`, `mic`, `micOff`, `paperclip`, `image`, `play`, `pause`, `stop`, `maximize`, `minimize`（共 11 含全屏） | 完整支持语音输入、连接信号强度、附件与媒体播放控制。 |
| **社交、主题与时间（12）** | `user`, `pin`, `star`, `bookmark`, `bookmarkFilled`, `thumbUp`, `thumbDown`, `archive`, `history`, `clock`, `sun`, `moon` | 用于收藏、置顶、反馈、历史记录与明暗主题切换。 |

---

# 第二部分：标准组件库（模块 6–10）

> **复用铁律**：业务模块严禁自造基础组件。React 公共组件唯一源为 `app/research_web/ui_frontend/src/components.tsx`（数据工具在 `app/research_web/ui_frontend/src/workspace-utils.tsx`，壳层导出在 `app/research_web/ui_frontend/src/entry.tsx`）。

## 模块 6 · 动作触发（Actions）

- **`Button`（`.rwb-button`）**：`variant`: `'primary' | 'secondary' | 'ghost' | 'danger'`、`size`: `'sm' | 'md' | 'lg'`、`pending`、`pressed`。
  - **全系透明无框 + Hover 微雾 + `scale(0.96)`（彻底弃用深色刺眼实心反色块）**：
    - `primary`：透明底无框 + 高亮 `--text` 加粗（`600`），创建类可配 `14px` `plus` 图标，Hover 显 `--hover` 微雾；
    - `secondary` / `ghost`：透明底无框 + `--muted`（次级中性字色），Hover 显 `--hover` 微雾并点亮 `--text`；
    - `danger`：常态纯 `--color-danger` 无框文字，Hover 浮现 `12%` 红雾；按钮文案坚持 **2 字核心动词**（`保存` / `删除` / `取消`，严禁冗余「确认」前缀）；
    - **图标化边界与右对齐约定**：列表行内与设置展开操作栏优先使用 `26–28px` 紧凑纯图标按钮（`save` / `share` / `close` / `edit` / `trash`，`gap: 2px`，必挂 `aria-label` + `data-tooltip`），并统一右对齐（破坏性按钮置内侧、主动作 `save` 贴右缘，左侧仅留辅助说明或外链）；弹窗底栏与表单提交保留 2 字清晰动词防误点。
  - `pending` 自动锁定 `disabled` + `aria-busy="true"`。
- **`RefreshButton`（`.rwb-refresh-btn`）**：内置 `ShellIcon("refresh")`，Hover 轻旋 `35deg`，`loading` 持续顺时针旋转，与同行控件严格等高（`32px`）。
- **`CopyableCode` / `.rwb-copy-id-btn`**：常态隐藏复制图标，Hover 卡片或代码行时丝滑浮现 `copy`，点击后切换绿色 `check`（`1400ms` 还原），移动端 `@media (hover: none)` 常驻可见。

## 模块 7 · 输入与表单（Inputs & Forms）

- **`SearchBox`（B-1 无放大镜极简展开 + `app/research_web/ui/search-enhance.mjs`）**：工具栏紧凑搜索采用无冗余放大镜设计，展开/收起使用 GPU `clip-path` 向左滑出；自动维护 `.has-value`、注入清空 `×` 并支持 `Esc` 先清空再失焦。
- **`Input` / `Textarea`（方案 A 无框柔槽）**：常态 `4.8%` 中性柔槽底色、无描边、`--radius-md`（`8px`），单行高度 `32px`（`var(--space-8)`）；Focus 时呈现克制高亮与柔光环。
- **`SecretInput`（`.rwb-secret-input`）**：默认 `autoComplete="off"`、`spellCheck={false}`，内置**真实状态匹配 SVG 眼图标**（密码隐藏显示 `eyeOff`，明文可见显示 `eye`）。
- **`Select` / `MultiSelect`（下方 4px 轻浮精雕展开 · Linear / T3 Code 风格 + `app/research_web/ui/multi-select.mjs`）**：
  - **触发器常驻 + 微滚字确认**：触发器始终常驻可见不隐藏（表单行采用方案 A 无框柔槽，工具栏内联采用透明无框），按下与展开态**禁止 `:active` 整体缩放**以保持锚点文字稳定，展开态显 `--hover` 微雾、右侧圆头 `chevronDown` 平滑旋转 `180deg`；切换选值瞬间触发器文字以 `170ms` 轻雾上滚（`translate3d(0, 4px, 0)` + `blur(2px)` → `0`）给出干脆的确认反馈；
  - **光学折射边 + 同心浮层**：浮层位于触发器正下方 **`4px`（`var(--space-1)`）** 处（底部空间不足时自动上翻至上方 `4px`），采用 `padding: var(--space-1)`（`4px`）+ `--radius-menu`（`10px`，与 `6px` 内选项严格同心）、`96%` 表面混合液态玻璃与 **`--glass-menu-shadow`**（`0.5px` 顶部镜面内高光 + 空气轮廓 + 接触/环境双层影），菜单最小宽度与触发器齐平；
  - **双向雾化聚焦入场**：`opacity: 0` + `transform: translate3d(0, -6px, 0) scale(0.955)` + `filter: blur(3.5px)` → `opacity: 1` + `scale(1)` + `blur(0)`（`190/220ms` 入场、`130/155ms` 退场，`var(--glass-ease)`，双向可打断，禁止 `display: none` 0ms 硬闪收起），双轨减弱动效下清零过渡与滤镜；
  - **磁吸阻尼滑块 + 纯明暗零装饰**：严格**零圆点、零对勾、零色针**（`option::checkmark { display: none }`），当前选中项仅靠 `--text` + `600` 字重与单层磁吸滑块（`200ms var(--glass-glider-ease)`，点击轻压 `scale(0.975)`）区分；超过 10 项自动开启行内无框搜索过滤；短数字/周期选项支持 2 列紧凑矩阵；`MultiSelect` 保持纯明暗风格与基线对齐选中计数。
- **`Checkbox` / `Radio`**：无边框柔槽圆角方块/圆槽，选中时仅点亮居中 `7px` `--accent` 几何内核（零打勾图标、零外描边）。
- **`Slider`（SL-3 精细滑块）**：`4px` 柔灰轨道 + `--accent` 已滑段 + `14px` 空心 `--canvas` 居中圆芯与 `2px` `--accent` 光环 + 无框等宽百分比读数，支持双击或 `↺` 复位默认值。
- **`Field`（`.rwb-field`）**：统一绑定 `htmlFor`、`aria-describedby`、`aria-invalid`、`aria-required` 与 `role="alert"` 报错文本。

## 模块 8 · 导航与切换（Navigation & Toggles）

- **`SegmentedControl` & `aria-pressed`（无框无雾纯明暗）**：**静态零外框、零雾底、零阴影**；未选中低明度 `--muted`，选中态高明度 `--text` + `600` 字重（绝不套雾底块或主题色框），仅鼠标 Hover 时浮现极轻微雾 `--hover`；工具栏与设置行**必传 `hideLegend`** 保持 `32px` 单行齐平。
- **`Tabs`（`.rwb-tabs`）**：
  - **水平页签（T2）**：底部 `1px solid var(--line)` 发丝基准线，激活项高亮 `--text` + `1.5px` `--accent` 底部滑行指示线，不加前缀图标，可配低噪基线对齐计数；
  - **垂直页签（V1）**：纯明暗微雾选中态，**严禁左侧彩色竖条**；完整支持键盘方向键与 `Home` / `End`。
- **`PrimaryRail` & `SecondarySidebar`（S-B 侧栏规范）**：主侧栏（`app/research_web/ui_frontend/src/PrimaryRail.tsx`）仅将当前激活项图标点亮为 `--accent`，背景保持克制纯明暗微雾，绝不出现左侧彩色竖条；次级侧栏（`app/research_web/ui_frontend/src/SecondarySidebar.tsx`）无多余框线。
- **`ToggleSwitch`（SW-1 精巧开关）**：尺寸锁定 `32×18px`，开启轨跟随 `--accent`，滑块为 `--on-accent`（Zinc 深色下白轨黑球、浅色下黑轨白球，全预设高对比），采用 `--glass-spring` 轻弹性滑动；设置行内严格遵守**左文右控**（`.rwb-sp-row`）。

## 模块 9 · 状态与反馈（Feedback & Status）

> **全站零圆点铁律**：Badge、StatusBanner、Toast、StateView 与下拉菜单一律**禁止使用实心/脉冲圆点**。

- **`Badge`（BG-3 纯字无框无雾）**：`tone`: `'neutral' | 'info' | 'success' | 'warning' | 'danger'`。透明底、无边框、无圆点，直接以 `11–12px` 精炼字重表达状态（`已就绪` 绿、`待配置` 琥珀、`连接异常` 红、`管理员`/`因子` 中性灰），天然隔离主题色冲突。
- **`StatusBanner`（SB-3 无框无雾发丝通栏）**：仅保留上下 `1px solid var(--line)` 通栏发丝线（零底色染色、零左侧彩边），左侧配 `15px` 语义 SVG 图标（`info` 保持中性 `--muted`），右侧放轻量文字动作与 `close` 图标按钮；`danger` 自动映射 `role="alert"`。
- **`Tooltip`（`app/research_web/ui/tooltip.mjs`）**：顶层 `popover="manual"` 液态玻璃轻胶囊（无笨重箭头），`showDelay: 160ms`、`hideDelay: 110ms`，可选内嵌极简 `<kbd>` 快捷键，满足 WCAG 1.4.13。
- **`Toast`（`app/research_web/ui/toast.mjs`）**：**固定底部居中**，液态玻璃容器 + `14px` 清晰语义 SVG 图标（零圆点）；`info` / `success` / `warning` 默认自动消失且**隐藏冗余关闭 `×`**，`error` 持久停留并显示 `×` 按钮，最多同屏 4 条。
- **`ConfirmDialog`（`app/research_web/ui/confirm-dialog.mjs`）**：替代 `window.confirm()`，液态玻璃紧凑 `<dialog role="alertdialog">`，自动识别破坏性动词切换红字危险动作并默认聚焦「取消」。
- **`StateView`（`.rwb-state` / `.rwb-skel-*`）**：直接平铺于画布（无外框），首次加载优先匹配 5 种布局骨架屏（`feed | cards | table | split | detail`），内联/等待加载使用 `16px` 极细 SVG 旋转环 `.rwb-state-spinner`（双轨减动效下静止）。

## 模块 10 · 布局、数据与浮层（Layout, Data & Overlays）

- **通透扁平画布 & KPI 指标带**：主列表、表格与 KPI 概览带直接平铺在 `--canvas` 上，仅靠 `1px solid var(--line)` 水平发丝线与留白分区，**KPI 之间严禁加纵向分割竖线**，严禁层层套卡片外框与左侧彩色竖条。
- **`DataTable`（`app/research_web/ui_frontend/src/workspace-utils.tsx` + `app/research_web/ui/table-enhance.mjs`）**：
  - 无外框、`sticky` 表头、`1px solid var(--line)` 水平行分割、宽表必包 `.market-table-scroll`；
  - 数值列右对齐 + `--font-num` + `tabular-nums`，**右对齐数值表头的排序 SVG 箭头置左**避免挤压数字右缘；
  - 行操作（收藏、复制、编辑、删除）默认**悬停显形**，`@media (hover: none)` 常驻可见。
- **折叠面板 `<details>`**：极简上下发丝线通栏结构，点击平滑展开，不套厚重卡片框。
- **`SafeMarkdown`（`app/research_web/ui_frontend/src/workspace-utils.tsx`）**：阅读行宽约束 `max-width: 66ch`（或 `48rem`），引用块采用 `2px` 中性灰竖线（绝不用彩色边），代码块配悬停显形复制按钮，严格 `sanitizeHref` 拦截危险协议，严禁 `dangerouslySetInnerHTML`。
- **`GlassModal`（弹窗 / 右侧抽屉）**：原生 `<dialog>` + `showModal()` 液态玻璃容器，三档宽度 `sm`（`24rem`）/ `md`（`32rem`）/ `lg`（`44rem`）；**紧凑确认/表单弹窗底部操作区无分割横线**，长滚动右侧抽屉（`drawer={true}`）保留底部 `1px` 顶部分割线；强制不可关闭弹窗不得显示误导性关闭按钮。
  - **无框创作台弹窗（`GlassModal className="rwb-composer-dialog"`，全站新建/撰写/投稿类弹窗唯一标准范式）**：定义于 `app/research_web/ui_frontend/src/styles/shell.css`。适用于「新建报告 / 规则 / 模板 / 主线 / 档案 / 方法论 / 投稿 / 决策记录」等创作入口——顶眉用 `--text-xs` / `--muted` 轻标题，正文直出 `18px` 纯无框大标题（`.rwb-composer-title`，打开自动聚焦、零描边、零标签、零红星 `*`）与纯无框多行正文（`.rwb-composer-body`），已挂文件/模板/周期以紧凑柔槽芯片（`.rwb-composer-pill`）贴底展示；可选扩展面板（`.rwb-composer-panel`）按需以 `1px solid var(--line)` 上发丝线原地展开，严禁套娃卡片框；底部收束为**单行统一工具栏**（`.rwb-composer-foot`，左置无框属性下拉与附加入口，右置 2 字核心动词并支持 `⌘/Ctrl + Enter` 快捷提交，绝不堆叠双层底栏）。
- **`Cmd+K` Spotlight（`app/research_web/ui/global-quick-search.mjs`）**：居中液态玻璃命令面板，选项滑行高亮，键盘上下巡航。
- **`Icon Dock` 悬停弹出**：主侧栏收起态悬停图标后延迟 `120ms` 弹出液态玻璃二级菜单，支持平滑移入不闪烁与滑行高亮。
- **辅助侧栏边缘折叠柄（H-1a 无接缝光刃 `.rwb-edge-handle`）**：贴合分栏线居中悬浮 `2×22px` 垂直极细光刃（父层统一透明避免中间叠加亮点），Hover 提亮并以 `--glass-spring` 弹性折弯为 `<` 或 `>` 指示展开/收起方向。
- **设置页单栏流（`app/research_web/ui_frontend/src/SettingsWorkbench.tsx`）**：全设置子页统一居中单栏 **`max-width: 46rem`**（`.rwb-settings-stack` → `.rwb-sp-group` → `.rwb-sp-card` → `.rwb-sp-row`），严禁任何子页私自放宽导致偏左失衡；
  - **设置页遵循零横线纯留白分层铁律（Linear / Raycast 风格）**：`.rwb-sp-card` **严禁加四周圆角卡片边框、独立实底或任何悬空横线（`border-top` / `border-bottom` 与行间横线全清零）**，分组标题使用克制次级色 `--muted`（`12px` / `500`）与行标题亮色 `--text`（`13px` / `600`）拉开层级，纯靠组间距（`--space-7`）与行间距（`--space-2-5`）自然成组，左右 `0px` 与分组标题齐平；
  - **视觉预览选卡（配色模式、主题预设）**：常态无边框（`4.2%` 柔槽），仅选中态（`.is-active`）点亮统一的 `1.5px solid var(--accent)` 主题色选中框。

---

### 常用组件视觉与排版硬标准（第 1.4 节速查入口）

| 常用组件 / 场景 | 尺寸与圆角 | 配色与视觉形态 | 对齐与交互铁律 | 严禁反模式 |
| --- | --- | --- | --- | --- |
| **按钮 `Button`** | `32px` 高（`var(--space-8)`），紧凑 `sm` `24–28px`，`--radius-md`（`8px`） | **全系透明无框 + Hover 微雾**：`primary` 高亮 `--text`（`600`）；`secondary/ghost` `--muted`；`danger` 纯红字 + Hover `12%` 红雾 | 同行控件严格等高、右缘齐平；2 字动词 | 禁用刺眼实心反色块、禁用厚描边按钮、禁用“确认删除”前缀 |
| **输入框 / 密钥框** | `32px` 高，`--radius-md`（`8px`） | 方案 A `4.8%` 无框柔槽；密钥眼匹配真实状态（`eyeOff`/`eye`） | `Field` 统一绑定错误与无障碍标签 | 禁双层重边框、禁把闭眼/睁眼状态做反 |
| **下拉 `Select` / 多选** | `32px` 触发器（工具栏 `26–28px`），正下方 `4px` 浮层，`padding: 4px`、`--radius-menu`（`10px` 同心） | 触发器常驻微雾 + 箭头旋转 `180°` + 切值微滚字；`--glass-menu-shadow` 光学折射边 + 双向雾化聚焦 + 磁吸阻尼滑块，**纯明暗零圆点零对勾零光针** | `>10` 项行内过滤；底部空间不足自动上翻；选项按压 `scale(0.975)` | 禁原地遮挡触发器、禁 0ms 硬闪收起、禁原生蓝高亮、禁加圆点/对勾/彩针 |
| **分段 / 页签** | `32px` 高；T2 下划线 `1.5px` `--accent` | `SegmentedControl` & 切换项**静态无框无雾纯明暗**（仅 Hover 显微雾）；T2 底部滑行线 | 工具栏必传 `hideLegend`；支持方向键 | 禁静态雾底块、禁主题色内套框、禁左侧彩色竖条 |
| **开关 / 滑块** | SW-1 `32×18px`；SL-3 `4px` 轨 + `14px` 空心环 | 轨/环消费 `--accent`，滑块 `--on-accent` | 设置行左文右控；滑块支持双击/`↺` 复位 | 禁把开关放左侧灰框内、禁分档粗糙跳变 |
| **标签 / 横幅 / Toast** | BG-3 纯字无框；SB-3 上下 `1px` 发丝；Toast 底部居中 | **全站零圆点**；语义色与 `--accent` 严格隔离 | 非错误 Toast 自动消失无 `×`；错误持久带 `×` | 禁实心圆点、禁给 `info` 上 `--accent` |
| **创作台弹窗（`.rwb-composer-dialog`）** | `md`（`32rem`），`18px` 无框大标题 + `13px` 无框正文，单行 `28px` 底栏 | 顶眉 `--muted` 轻标题；标题与正文透明零描边；底栏动作透明无框 + Hover 微雾 + `scale(0.96)`；扩展面板 `1px` 发丝线直出 | 打开自动聚焦大标题；支持 `⌘↵` 提交；2 字主动词 | 禁表单标签与红星 `*`、禁输入框黑框/描边、禁双层底栏、禁套娃卡片框 |
| **画布 / 设置 / 表格 / 抽屉** | 主列表与设置分组均无外框；表头 `sticky`；设置页 `46rem` | 数值列 `--font-num` 右对齐 + 净锐 `400`；设置页 `.rwb-sp-card` 零外框零横线（纯靠组间留白与次级分组标题分层）；预览选卡仅选中态亮 `1.5px` `--accent` | 行操作悬停显形（触控常驻）；数值表头排序箭头置左；设置行左右 `0px` 齐平 | 禁 KPI 加竖线、禁层层套卡片外框、禁设置页加圆角大边框或悬空行横线、禁左侧彩边 |

---

# 第三部分：工程护栏、图表与验证附录

## 1. 全状态覆盖与静默刷新铁律

- **首次加载 / 切入尚无缓存的新视图或周期（`loading && items.length === 0`）**：使用 `<StateView variant="loading" layout="feed|cards|table|split|detail" />` 或 `.rwb-skel-bar` / `.rwb-inline-skel-rows` / `.rwb-inline-skel-chart` 光影扫光骨架屏（双轨减动效下自动静默），严禁孤立裸文字“加载中…”。
  - **骨架与内容严格互斥（禁止硬盖遮罩）**：普通列表/卡片/表格必须与真实内容条件互斥渲染；**需保持挂载尺寸的图表容器（如 ECharts）进入骨架态时，必须同步将画布、顶部指标读数、副图标题与交互热区置为 `visibility: hidden` 并调用 `chart.clear()` 清空上一周期画面**，骨架容器 `inset: 0`、`background: transparent`，**严禁用带内边距的 `position: absolute` 实底遮罩直接盖在仍可见的旧内容或旧画布上**（避免边缘漏线或顶栏叠字）。
- **静默刷新（同视图/同周期已有数据重载或轮询）**：**严禁清空现有内容闪回骨架屏**！保持当前视图稳定，仅通过 `RefreshButton` `loading` 或按钮 `pending` 表达刷新中。
- **空态与错误降级**：空态给出原因与恢复动作（如“重置筛选”）；接口异常必须如实展示 `<StateView variant="error" />` 或 `<StatusBanner tone="warning|danger" />`，严禁吞错伪装无数据，无凭据数据源必须如实显示“依赖已安装但待配置”。

## 2. 全局快捷键规范

| 快捷键 | 作用域 | 真实实现位置 | 规范行为 |
| --- | --- | --- | --- |
| `/` | 全局（非输入态） | `app/research_web/ui/global-quick-search.mjs` | 聚焦全局搜索并全选；输入元素内自动忽略。 |
| `?` | 全局（非输入态） | `app/research_web/ui_frontend/src/Topbar.tsx`、`app/research_web/ui_frontend/src/page-guide-catalog.ts` | 开关当前页面导览弹窗（顶栏 `ⓘ` 按钮）。 |
| `Cmd + ,` / `Ctrl + ,` | 全局 | `app/research_web/ui/app.mjs` | 打开或关闭设置弹窗（有已开 `<dialog>` 时让位）。 |
| `Esc` | 分层递进关闭 | `search-enhance.mjs`、`tooltip.mjs`、`multi-select.mjs`、`components.tsx`、`confirm-dialog.mjs`、`app/research_web/ui_frontend/src/OverlaysHost.tsx` | 搜索先清空再失焦 → Tooltip → 下拉菜单 → 最顶层 `<dialog>` → 移动侧栏，关闭后恢复焦点。 |
| `Enter` / `Space` / 方向键 | 控件与列表 | `components.tsx`、`table-enhance.mjs`、`app.mjs` | 键盘巡航与提交（聊天输入必检 `!event.isComposing` 兼容中文输入法）。 |

## 3. 图表与可视化规范（ECharts / Chart.js）

- 严格锁定 `app/research_web/ui/vendor/asset-vendor-lock.json`（`echarts@5.5.0`、`chart.js@4.4.7`），严禁私引其他图表库。
- 统一经由 `app/research_web/ui/chart-theme-sync.mjs` 的 `readChartThemeTokens()` 读取 `text` / `muted` / `line` / `surface` / `accent` / `up` / `down` 及 `--chart-s1`..`--chart-s6`，背景透明，网格线弱化为 `--line`，主题/涨跌口径切换时由 `MutationObserver` 原地同步，**严禁重载接口或销毁重建 DOM**。

## 4. 重构防破坏红线与 Token 预算门禁

1. **契约保护**：不得破坏既有 `/api/research/*` 请求、`AbortController` 竞态保护、`app.mjs` ↔ `*-bridge.mjs` 桥接及自动化测试依赖的 `data-*` 属性与核心 `id`（先查 `app/research_web/ui_frontend/src/workspace-types.ts` 与 `tests/javascript/`）。
2. **依赖红线**：`app/research_web/ui_frontend/package.json` 保持极简运行时，禁止引入 `framer-motion`、`gsap`、`tailwindcss`、`antd`、`@mui/*`、`@radix-ui/*`、`lucide-react`、`lodash` 等重型第三方包。
3. **Token 预算门禁**：`node scripts/check_ui_tokens.mjs` 强制校验 `app/research_web/ui/.token-debt.json`；仅 `0px`、`1px`、`2px`、`3px` 允许作为发丝结构像素例外，**任何新建 CSS 裸 `px` 与裸 `#hex` 预算均为 `0`**，存量文件只减不增。
4. **文档防漂移**：本文档登记于 `docs/documentation-governance.json` 与 `AGENTS.md`，`tests/javascript/research_web_tokens.test.mjs` 持续校验文内全部仓库路径与 `--*` Token 的真实存在性。

## 5. 高频改造 Do / Don't 速查

```tsx
// ✅ DO: 首次无数据才显示骨架，已有数据刷新只转 RefreshButton；非交互截断文本必挂 data-tooltip
<RefreshButton loading={refreshing} onClick={handleRefresh} />
<h3 className="rwb-ellipsis" data-tooltip={item.title}>{item.title}</h3>
{loading && items.length === 0 ? <StateView variant="loading" layout="feed" /> : <FeedList items={items} />}

// ✅ DO: 数值列右对齐 + --font-num + tabular-nums + 显式 + 号 + 缺失统一 --
const pctText = typeof row.pct === 'number' ? `${row.pct > 0 ? '+' : ''}${row.pct.toFixed(2)}%` : '--';

// ✅ DO: 设置页严格居中 46rem（.rwb-settings-stack → .rwb-sp-group → .rwb-sp-card → .rwb-sp-row，左文右控）
<div className="rwb-sp-row">
  <div className="rwb-sp-row-copy"><div className="rwb-sp-row-title">自动静默刷新</div></div>
  <div className="rwb-sp-row-control"><ToggleSwitch label="" aria-label="自动静默刷新" checked={on} onChange={setOn} /></div>
</div>

// ❌ DON'T: 同周期刷新闪骨架、用绝对定位骨架硬盖可见旧画布/旧文字、写原生 alert/confirm、塞状态圆点、给卡片加左侧彩边、或用 dangerouslySetInnerHTML
```

## 附录：CI 与本地验证命令

```bash
# 1. Design Token 预算门禁检查（确认无新增裸 px / 裸色值违规）
node scripts/check_ui_tokens.mjs

# 2. 重建 React 壳层产物 shell-dist（修改 ui_frontend/src 后必跑）
python scripts/dev_preview.py build-ui

# 3. 运行令牌、UI_STANDARDS 防漂移、壳层组件与外观契约测试
node --test \
  tests/javascript/research_web_tokens.test.mjs \
  tests/javascript/research_web_shell_components.test.mjs \
  tests/javascript/research_web_appearance.test.mjs \
  tests/javascript/research_web_select_standard.test.mjs

# 4. 文档治理分类与权威链接核查
node scripts/check_documentation_governance.mjs --project .
```
