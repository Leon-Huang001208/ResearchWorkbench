# FinGPT & 工作台架构 V3 迭代需求规格说明书（模式收口、彻底去内置化与新能力对齐）

- **文档版本**：v1.2（已纳入 V3-M4：多视图强活图、多 Sheet 原样 Excel/CSV 预览、可折叠文件树与正文直链联动）
- **日期**：2026-12-25
- **基线版本**：继承自已合入 `master` 并部署上线正式版 `8088`/`8089` 的 **FinGPT V2 全系列**（PR #621 V2-M1+M2 + PR #622 V2-M3，`origin/master` @ `5b209e14c714c9d38ce2338cba020266252ada03`）
- **宿主与交付范围**：macOS（Mac mini 主开发、`18088` 实时验收与适用 GitHub macOS/通用仓库 CI；Windows/Linux 原生适配、实机与同平台 CI 按 `AGENTS.md` 由对应真机接手）
- **后续开发合并与集成通道**：统一走协调窗口 [Datahub 数据源管理机制与接入流程](t3-thread://v2/050cc360-1bcc-47a9-bb0f-f59d1fc38d8d/41627666-d046-4c61-8482-9c943f4d43e2)

---

## 1. 已锁定需求清单

### 1.1 取消三档模式下拉：常态自由对话 + 单键「深度研究」开关（AlphaEngine 两级树状加强版）（议题 1 终版，摆法 1）
1. **彻底移除「快速问答 / 研究模式 / Agent 模式」三档下拉菜单**
   - 左下角改为 **`+`** 旁放置一个极简单键切换胶囊 **`深度研究`**（不是下拉菜单，默认关闭，点一下高亮开启、再点关闭）。
   - **常态（「深度研究」关闭）**：自由智能 Agent —— 查行情、核指标、做快评、小对比或单点 Python 验算，直接按问题复杂度与右侧「模型 + 思考档位」快速直出结果，**严禁为小问题无故强建 `todo.md` 流水线或冗余中间文件**。
   - **点亮「深度研究」开关**：硬触发 **AlphaEngine 加强版长程研报协议**：
     1. **自动两级树状拆解**：第一步自动把研究课题拆解为 **一级主专题（3–6 项：`1.` `2.` `3.` …）× 二级具体小问（每专题 2–5 问：`1.1` `1.2` `1.3` …）** 写入 `artifacts/todo.md`；
     2. **逐小问真数据取证 + 验算 + 过程笔记沉淀**：每个二级小问优先调用工作台 DataHub 精确数据、私有知识库/研报库、Python 量化验算与交互活图表（`.chart.json`），将调研结果与行内来源编号沉淀为对应过程笔记 `.md`，并实时勾选 `artifacts/todo.md` 对应子项（子问全完则一级专题自动勾选）；
     3. **双端进度联动**：
        - **主对话流**：呈现一级主专题的可折叠进度树（已完成 / 进行中 / 待办），展开可查看对应二级子问与检索/验算动作；
        - **右侧研究空间「笔记」栏**：按一级主专题自动分组，点开 `< todo.md` 渲染两级缩进复选框树状清单，点开任意小问 `.md` 笔记原地 `< 返回` 沉浸精读；
     4. **终稿综合与多底座叠加**：最后一步基于全部过程笔记与数据产物综合产出机构级完整研报；若同时在 `+` 菜单显式开启「多底座协同」，可将不同一级专题并行派发给协作者底座同步推进、最后由主底座综合。
   - **轻量先审提纲（不设 UI 开关）**：偶发希望先看提纲再深挖时，直接自然语言说明或使用输入框 `/plan` 快捷指令即可，不增加常驻按钮或额外开关。
   - **后端兼容**：历史会话或旧 API 入参中的 `quick` / `deep` / `agent` 自动平滑映射兼容（`deep` / `agent` 兼容视为开启深度研究语义，旧入参不报错崩溃）。

---

### 1.2 全仓彻底下线并删除内置 AlphaDesk QA 与内置 DSH (`3081`) 运行时（议题 2，选项 2）
> 因工作台已全面跑通外置 Harness Agent（Codex / Claude Code / Antigravity / External DeepSeek Harness 等）+ 受控 `/mcp/harness`，正式告别双轨过渡期，全仓一步到位卸载两套内置聊天引擎，大幅精简架构、依赖、端口与安装链路。

1. **彻底删除清单（两套内置引擎全部下线删码）**
   - **内置 AlphaDesk QA 引擎**：
     - 删除 `app/research_web/qa_worker/`、`app/research_web/qa_frontend/`、`app/research_web/qa_bridge.py`、`app/research_web/qa_execution.py`、`app/research_web/qa_model.py`、`app/research_web/qa_tools.py`、`app/research_web/qa_assets.py`、`app/research_web/ui/qa-mount.mjs`、`app/research_web/ui/qa-navigation.mjs` 及对应测试与文档引用。
     - 将 `app/research_web/discovery/handoff.py`（情报页「去 FinGPT 深度追问」）、`delivery_center.py`、`report_workflows/delivery_plans.py`、`project_tasks.py` 等调用点统一切换/解耦至外置 Harness 体系。
   - **内置 DSH (`3081`) 运行时与打包分发链**：
     - 删除 `vendor/dsh-tabbit/`、`runtimes/dsh/`、`services/hot/`、`docker/stage_dsh.py`、`scripts/dsh/` 及 `app/research_web/` 内内置 DSH `3081` 进程托管、RPC 客户端（`client.py` 内置 DSH 路径）、`service_manager.py` / `launch_runtime.py` / `staged_runtime.py` / `multiuser/` 中对内置 `3081` 的启停与探测依赖。
     - 同步解耦 Claw 模式、场景包（`scenarios/packs/`）与报告工作流中对内置 DSH 的历史残留依赖（统一走外置 Harness 或保留无内置依赖的纯只读/工作流主链路）。
     - **安装合同与 CI 同步更新（强制对齐 `AGENTS.md`）**：同步改造 `./setup-web.sh`、`setup-web.cmd`、`scripts/setup_web.py`、`rwb web doctor --json`、`docs/research-web-installation.md` 与 `.github/workflows/research-web-bootstrap.yml`（移除固定 DSH 构建与 `3081` 端口健康检查，确保干净 checkout 仅围绕 `8088` 与外置 Harness 检测完成一键安装并通过 GitHub `macos-15` 干净安装 CI）。
   - **FinGPT UI 彻底纯外置化**：
     - 删除模型选择器中的「过渡内置（AlphaDesk / 内置 DSH）」分区及 `RWB_FINGPT_LEGACY_ENGINES_ENABLED` 过渡开关代码，FinGPT 100% 纯外置 Harness 驱动；当本机尚未就绪任何外置 Harness 时，给出清晰引导直达 `#/settings/agents`。
2. **明确绝对保留的同名非引擎资产（严禁误删）**
   - `app/research_web/ui_frontend/src/AlphaDeskNewsCenter.tsx`（情报/新闻中心 UI）
   - `app/research_web/datahub/providers_alphadesk.py`、`alphadesk_fallback.py`、`alphadesk_recipes.json`（DataHub 外部取数数据源）
   - `app/research_web/fingpt_harness/adapters/external_dsh.py`（接入用户本机外置 DeepSeek Harness CLI 的适配器）
3. **老内置历史会话清理策略**
   - **不再保留老 AlphaDesk / 内置 DSH 历史会话**；列表查询与数据清理统一删除历史内置引擎会话记录及对应孤立旧会话目录，**仅保留外置 Harness 会话**，且严禁触碰外置 Harness 会话、私有知识库、研报库与系统凭据。

---

### 1.3 左下角 `+` 菜单极致精简为 2 项 & 删除旧「研究设置」弹窗（议题 3 终版）
1. **`+` 菜单只保留 2 项必须靠点选交互的高频动作（去掉全部冗长副标题说明，统一为「图标 + 简短标题 + 右侧轻量开关」）**：
   - **`添加材料`**：本地文件上传 + 知识库/研报库引用；
   - **`多底座协同`**：轻量开关与协作者选择（默认关闭，随时可显式开启，开启后在输入框上方挂可关闭轻芯片，支持与「深度研究」叠加）。
2. **明确移除的冗余项与去重归位**：
   - **彻底删除旧遗留「研究设置」入口与弹窗**（移除 `openPanel('settings')` 及仅服务老内置引擎的「交付格式」预设与重复设置链接；导出格式统一由回答后「导出」弹窗处理）；
   - **移出 `+` 菜单中的 `设定研究时点 (as_of)`**：低频回测/复盘参数保留于右上角「会话概览」与输入框 `/asof` 快捷指令（设定后在输入框上方展示可关闭轻芯片）；
   - **移出 `+` 菜单中的 `选择投研技能`**：技能统一通过输入框 **`$`** 实时补全与 `/skill` 指令挂载；
   - **不设「先出大纲确认」开关**：按需通过自然语言或 `/plan` 指令触发。

---

### 1.4 输入框 T3 Code 三元内联补全体系：`@` / `$` / `/`（议题 4，选 B）
1. **统一占位符文案**
   - 改为简洁对齐 T3 Code 风格的：`想问什么都可以。@ 引用文件，$ 使用技能，/ 输入命令`。
2. **新增 `@` 向上内联补全（文件资料 + 标的锚定，选 B）**
   - 复用与 `$`、`/` 完全一致的向上紧贴、无冗余内嵌搜索框单行弹出样式与 `↑/↓/Enter/Tab/Esc` 全键盘流；单行排版为「左侧图标与加粗名称 + 中间浅灰路径/代码/摘要 + 右侧淡灰分组标签」。
   - 支持实时防抖检索以下 **4 类投研上下文**（按近到远排序）：
     1. **`会话文件`**：当前会话工作区 `artifacts/` 文件及已上传附件；
     2. **`知识库`**：当前账号有权限的私有知识库文档（对接 `knowledge_backend`）；
     3. **`研报库`**：工作台内部研报库与历史报告项目产物（对接 `report_workflows`）；
     4. **`标的`**：证券/ETF/指数精确检索（如 `@茅台`、`@300308` 直接精准锁定标准证券代码，避免简称重名歧义）。
   - **选中与透传机制（彻底取代旧版顶部灰色技能芯片，见 1.5 节）**：选中 `$` 技能或 `@` 资料/标的时，不再在输入框上方堆叠带边框的灰色胶囊（如旧 `[⚡ 资料解读 📌 ×]`），而是直接转为文本流内的**无外框行内原子标签（Inline Atomic Token）**；发问时后端将选中的文件/知识库/研报只读挂载至会话上下文（并按 `source_kind: "document"` 归账至右侧「来源」），将选中的标准标的代码精确注入本轮提示上下文，供外置 Harness 直接带精确代码调用 DataHub 工具。
3. **`$` 技能与 `/` 快捷命令同步对齐 V3**
   - **`$`**：保持现有向上单行实时过滤技能列表（`投资大师` / `投研技能` / `自定义技能`）及附属参考文件只读直通，选中后以行内原子标签嵌入文本流。
   - **`/`**：移除已废弃的 `/mode`，更新为：`/deep`（切换深度研究两级树状工作流）、`/plan`（本轮先出提纲确认再执行）、`/collab`（开启/选择多底座协同）、`/model`（切底座模型）、`/asof`（设研究时点）、`/attach`（打开添加材料弹窗）、`/export`（打开导出弹窗）、`/clear`（新建空白研究）。

---

### 1.5 输入框行内原子标签（T3 Code 风格 Inline Token，取代顶部笨重胶囊）（议题 5）
1. **彻底移除输入框上方笨重的灰色边框技能胶囊栏**（去掉旧版 `[⚡ 资料解读 📌 ×]` 与输入框内的图钉按钮；如需整场固定技能仍可在右上角「会话概览 → 生效技能」里管理）。
2. **自研零依赖富文本行内原子标签输入组件（`FinGPTRichComposer.tsx`）**：
   - **三色行内语义（全部无外框微图标，通过 `tokens.css` 语义变量适配亮/暗双主题，零裸 `#hex`）**：
     - **`$` 技能标签（紫色）**：选中后在光标位置直接转为无边框**紫色立体方块微图标 + 技能名**（对齐 T3 Code `⬡ agent-reach` 质感）；
     - **`@` 金融标的/公司标签（A 股吉庆红，严禁使用绿色/青色）**：统一由 `@` 触发（如 `@茅台`、`@600519`、`@AAPL`，避免普通中文打字误弹），联想弹窗将匹配标的置顶；选中后转为无边框**金融红色行情折线微图标 + 公司名 + 柔和等宽小号标准代码**（如 `📈 贵州茅台 600519.SH`，区分同名跨市场标的如 A/H 股），发问时后端直接注入标准证券代码与市场标识，省去外置 Harness 首步猜代码；
     - **`@` 文件/知识库/研报标签（全量文件类型专属彩色微图标 + 弹层滚动淡出遮罩，完整对齐 T3 Code 视觉质感）**：
       - 新增统一零依赖内联 SVG 图标组件 `FileTypeIcon`（全部走 `tokens.css` 语义色变量，零裸 `#hex`），完整覆盖投研与代码常见扩展名：
         - `.py`：经典蓝色 Python 双蛇图标；
         - `.md`：鲜明绿色 `M↓` Markdown 图标；
         - `.xlsx` / `.xls` / `.csv`：绿色 Excel 表格网格图标；
         - `.json`：琥珀色 `{ }` 花括号图标；`.chart.json`：专属交互活图表微图标；
         - `.yml` / `.yaml`：红色双节点配置图标；
         - `.js` / `.mjs` / `.cjs`：淡黄圆角 `JS` 徽标；`.ts`：淡蓝圆角 `TS` 徽标；`.tsx` / `.jsx`：蓝色 React 原子轨道图标；
         - `.css` / `.scss`：淡紫圆角 `CSS` 徽标；`.html`：淡橙圆角 `#` 徽标；`AGENTS.md` / `CLAUDE.md`：Agent 终端规范灰圆图标；
         - `.pdf`：深红 PDF 文档徽标；`.docx` / `.doc`：蓝色 Word 文档徽标；`.pptx` / `.ppt`：橙红演示文稿徽标；
         - `.png` / `.jpg` / `.svg` / `.webp`：图片图标；`.sql` / `.sh` / `.zip`：对应标准类型图标；
         - 无后缀知识库/研报文档：专属知识库/研报书本图标；
       - 该专属文件图标在 **4 处保持全局一致**：`@` 向上联想列表、输入框内行内原子标签、发送后的用户消息气泡、以及右侧研究空间「文件」与「笔记」列表；
       - `@` / `$` / `/` 向上补全弹层滚动区同步加入上下边缘柔和渐变淡出（`mask-image`），复刻 T3 Code 列表质感。
     - **`/asof` 历史研究时点标签（暖琥珀金 + 日历微图标，带实时日期校验反馈）**：
       - 输入 `/asof` 后支持输入 `YYYY-MM-DD`、`YYYYMMDD`、`YYYY/MM/DD` 或直接点选快捷日期建议（如 `上月末`、`上季末`、`去年底`）；
       - **合法日期即时转色成块**：一旦解析校验为合法真实日期（排除不存在日期如 `2024-02-30`、`2024-13-45` 及未来日期），立即在光标处转为无边框**暖琥珀金日历微图标 + 规范日期**行内原子标签（如 `📅 截至 2024-09-30`），让用户肉眼一眼确认系统已正确识别该时间截止线；退格键整块删除即自动恢复为「实时」，且同步联动右上角「会话概览」与用户消息气泡；
       - **非法日期明确提醒**：格式错误或无效日期**绝不亮色成块、绝不静默回退为实时**，在输入框就近轻提示修正（`请输入有效历史日期 YYYY-MM-DD`）。
     - **`/plan` 前缀指令**：同样可作为轻量行内主题标签嵌于句首，退格一键撤销。
3. **编辑与用户气泡体验硬标准**：
   - 原子块交互：光标左右移动整块跳过，按一次 `Backspace` 整块删除；
   - **中文输入法（IME）兼容**：严格处理 `compositionstart` / `compositionend`，拼音选词绝不吞字或误触发发送；
   - **粘贴与快捷键**：纯文本粘贴自动剥离外部网页样式，图片/文件粘贴与拖拽上传保持完整可用；`Enter` 发送、`Shift+Enter` 换行；
   - **历史气泡一致渲染**：发出去后的用户消息气泡同步还原这些彩色微图标行内标签，阅读与回溯高度清晰；
   - **输入框上方仅保留真正的附件/会话态**：仅在存在已上传本地文件缩略图、已开启「多底座协同」或已设定 `as_of` 研究时点时轻挂于上方，常态完全留白。

---

### 1.6 DeepSeek Harness (`dsh`) 思考档位支持与真实透传（议题 8）
- **根因（已核实本机 `dsh` Schema 与代码）**：本机 `dsh` 的 `agent-default-model` 配置原生支持 `reasoningEffort` 字段，但此前仅对 Codex / Claude Code / Antigravity 解析并透传了思考档位，`discovery.py` 的 `_discover_dsh_models()` 未返回 `model_reasoning_levels` / `model_default_reasoning`，且 `external_dsh.py` 的 `_write_model_patch_file()` 未把 `ctx.reasoning_effort` 写入临时 `--patch` YAML。
- **V3 改造**：
  1. **发现层（`app/research_web/harness_registry/discovery.py`）**：优先读取 `dsh` 配置/插件中模型声明的 `reasoningEfforts` 与默认 `reasoningEffort`；对本机 `dsh` 已支持的官方模型（如 `DeepSeek-V4.1-Flash`、`DeepSeek-V4-Pro`）按实测 `dsh` 合法枚举补齐可选思考档位（如 `off` / `low` / `medium` / `high` 等，实现前先用 `dsh --profile headless --patch ...` 实测校验枚举值，严禁写入非法枚举），让 `FinGPTModelPicker` 右侧栏正常展示档位选择；
  2. **执行层（`app/research_web/fingpt_harness/adapters/external_dsh.py`）**：`_write_model_patch_file()` 在存在有效 `ctx.reasoning_effort` 时同步写入 `reasoningEffort` 至临时 0600 Cordis patch 文件，并在 `18088` 实机验证不同档位真实生效。

---

### 1.7 「滚动到底部」按钮改为 T3 Code 风格平滑滚动（议题 9）
- **现状问题**：当前 `FinGPTTerminal.tsx`（对话流与研究空间）点击「回到底部」直接赋值 `scrollTop = scrollHeight`，瞬间硬切缺乏连续感。
- **V3 改造**：
  1. **视觉与文案对齐 T3 Code**：统一为悬浮于输入框正上方居中的极简圆角胶囊 **`⌄ 滚动到底部`**（柔和细边框 + 轻投影 + 平滑显现/淡出过渡）；
  2. **平滑滚动交互**：改用 `scrollTo({ top: scrollHeight, behavior: 'smooth' })`（兼容 `prefers-reduced-motion` 系统偏好），滚动过程中用户向上滚轮/触控时立即释放自动跟随，绝不和用户抢滚动条。

---

### 1.8 对话流与滚动区上下边缘柔和淡出（消除硬切文字腰斩）（议题 10）
- **现状问题**：对话正文向上滚动至顶部 `FinGPT / <标题>` 栏下方（或向下滚至输入框上方）时，文字被容器边界硬裁剪成“半行腰斩”。
- **V3 改造**：
  - 为主对话滚动区（`.fg-feed`）顶部与底部增加柔和渐变淡出过渡（如 CSS `mask-image` / 跟随主题底色的 `pointer-events: none` 渐变羽化层，顶底仅在存在可滚溢出时生效、贴顶/贴底时不发虚），让文字滚出视口时自然渐隐；
  - 左侧历史列表与右侧研究空间滚动容器同步保持一致的柔和边缘淡出质感，全走 `tokens.css` 语义变量（零裸 `px > 3` / `#hex`）。

---

### 1.9 右上角「会话概览（Session Inspector）」极致瘦身（议题 11）
- **现状问题**：当前浮层塞入 11 行内容，存在大量静态废话（固定 MCP 清单）、跨处重复（当前模型、来源统计、挂载技能、模式名）、文字 `...` 截断及中途已恢复报错的黄色噪音。
- **V3 极致极简重构（从 11 行砍至 2 段精炼布局，零截断、零废话）**：
  1. **第一段（仅保留 2 项无法替代的会话级配置）**：
     - **`研究时点`**：如 `实时` / `2025-12-31`，右侧轻点击 `修改`；
     - **`完成通知`**：长程任务外部交付渠道显式开关（默认关闭；**按需显示**：仅当用户在 `#/settings/channels` 已配置可用外部渠道时展示，未配置时自动隐藏不占行）。
     - *（`归档会话` 与 `所属专题` 回归左侧历史栏会话菜单统一管理，不再占浮层高度；仅当会话存在已固定技能时才动态显露 1 行可移除项，常态隐藏。）*
  2. **第二段（1px 分割线 · `轮次与协作`，对齐 T3 Code「会话关系」）**：
     - 标题行：`轮次与协作` ｜ 右侧紧凑单行汇总真实总耗时与 Token（如 `7m 59s · 3.4M tok`，数字紧凑缩写绝不 `...` 截断）；
     - 列表行：逐轮平铺展示主底座轮次、`独立复核` 轮次与多底座协作者行（官方图标 + 名称/角色 + 真实状态与耗时）。
  3. **彻底删除**：静态 `工作台 MCP` 列表行、`+ 挂载投研技能` 按钮、`来源口径` 统计行、顶部重复的当前底座/模式两行、以及中途已恢复重试的黄色校验报错条。

---

### 1.10 发送 / 停止按钮对齐 T3 Code 高辨识度圆形主按钮（修复暗色模式隐身）（议题 13）
- **现状问题**：暗色模式下输入框右下角发送按钮退化成无明显底圆的暗灰箭头，几乎与深色背景融为一体、缺乏点击召唤感。
- **V3 改造（对齐 T3 Code 圆形品牌主按钮）**：
  - **统一醒目圆形主按钮（`32×32` 圆形，亮/暗双主题均走 `tokens.css` 语义变量）**：
    - **可发送态（有内容/附件）**：饱满品牌蓝实心圆底（`var(--accent)`）+ 锐利纯白向上箭头 `↑`，悬停微微提亮；
    - **空输入态（待输入）**：保留清晰可见的圆底轮廓（亮/暗主题均具备高对比度柔底 + 清晰箭头，绝不退化成隐身裸箭头）；
    - **运行中态**：清晰圆形停止方块（及纠偏/排队发送时的蓝色队列图标，对齐 T3 Code）。

---

### 1.11 机构级产物预览器、可折叠文件树与多视图强活图表（议题 14，纳入 V3-M4）
1. **多视图强活图表（`.chart.json` v2 协议，零新依赖）**
   - 支持单张图表声明 `views` 多视图并在右上角渲染极简切换按钮（如 `[得分 | 目标仓位]`、`[发布后 | 2022 年起 | CPI 影响]`）；
   - 支持图例直接内嵌关键绩效/最新数值（如 `纯宏观 114.28%`）、水平参考阈值虚线（`reference_lines`，如 `-0.05` 退出阈值）、关键点数据标注（`data_labels`）、以及高密度日频净值曲线流畅渲染；
   - 导出 `.docx` / A4 `.pdf` 时后端 `Pillow` 渲染器自动保底输出高清静态 PNG（含参考线与图例指标）。
2. **正文带专属图标文件直链联动 + 表格一键复制**
   - 报告正文中的工作区产物链接（带对应 `FileTypeIcon`）点击直接展开并定位到右侧研究空间对应文件 Tab；
   - 正文 Markdown 数据表支持右对齐数值列与右下角极简一键复制按钮。
3. **右侧研究空间多文件 Tab 栏 + T3 Code 风格可折叠工作区文件树**
   - 右侧「文件」Tab 升级为干净的可折叠目录树（顶部配 `刷新` + `搜索文件` 实时过滤 + `全部展开/折叠`，按 `artifacts/`、`notes/`、`raw/`、`review/`、`collab/` 等目录缩进折叠，全量使用 `FileTypeIcon` 彩色微图标）；
   - 支持同时打开多个文件为顶部 Tab 页签（如 `[文件] [M↓ 研报.md] [📊 summary.csv] [📗 行业权重.xlsx]`）自由对照切换，并保留原文件下载与全屏放大。
4. **专业 `.xlsx` 原样多 Sheet Excel 预览器 & `.csv` 表格阅读器（零新依赖）**
   - **`.xlsx` 预览**：后端复用仓库既有 `openpyxl` 安全解析多工作表结构（Sheet 列表、合并单元格、表头/单元格填色、字体加粗与字色、数字格式、对齐与列宽，带行列上限防 OOM）；前端纯 React 渲染 `A/B/C` 列标 + 行号 + 合并单元格 + 原样配色/KPI 看板 + 底部多 Sheet 切换标签栏；
   - **`.csv` 预览**：升级为固定表头 + 行号 + `N 行 · M 列 · KB` 统计 + `</>` 表格/源码一键切换 + 复制与下载的专业阅读器。

---

## 2. 分期实施路线（控制风险边界与单 PR 体积）

| 阶段 | 核心交付内容 | 里程碑验收重点 |
|---|---|---|
| **V3-M1：全仓彻底去内置化（卸载 AlphaDesk QA + 内置 DSH `3081`）** | 彻底删除 `qa_worker/`、`qa_frontend/`、`qa_bridge.py`、`qa_execution.py`、`qa_model.py`、`qa_tools.py`、`qa_assets.py`、`vendor/dsh-tabbit/`、`runtimes/dsh/`、`services/hot/`、`docker/stage_dsh.py`、`scripts/dsh/` 与 `3081` 进程链；解耦 `discovery/handoff`、`delivery_center`、`report_workflows`、`multiuser/`、Claw/场景包；FinGPT 模型选择器删除「过渡内置」分区与 `RWB_FINGPT_LEGACY_ENGINES_ENABLED`；清理老内置历史会话（仅保留外置 Harness 会话）；同步改造 `./setup-web.sh`、`setup-web.cmd`、`scripts/setup_web.py`、`rwb web doctor --json`、`docs/research-web-installation.md` 与 `.github/workflows/research-web-bootstrap.yml`（移除固定 DSH 构建与 `3081` 健康检查）；严格保留 `AlphaDeskNewsCenter.tsx`、`providers_alphadesk.py`、`external_dsh.py` | 本机 `./setup-web.sh` 与 `rwb web doctor --json` 仅围绕 `8088` 与外置 Harness 一次通过；情报页跳转、报告工作流、DataHub 取数零回归；模型选择器无「过渡内置」且老内置会话清理干净；GitHub `macos-15` 干净安装 CI + `Project Constraints` + `Research Web Checks` 全绿后先合入 `master` |
| **V3-M2：单键「深度研究」两级树状工作流 + T3 Code 行内原子标签与 `@`/`$`/`/` 三元补全** | 取消三档模式下拉，上线 `+` 旁单键切换「深度研究」胶囊（常态自由对话，开启硬触发两级树状 `artifacts/todo.md` 拆解 → 逐小问 DataHub/Python/活图/过程笔记沉淀与实时勾选 → 主对话折叠树 + 右侧按一级专题分组 + 终稿综合，支持与多底座协同叠加）；`+` 菜单瘦身至 2 项（`添加材料` / `多底座协同`），彻底删除旧「研究设置」弹窗；自研零依赖 `FinGPTRichComposer.tsx`（行内无边框原子标签：A 股金融红 `@` 标的 + 紫色 `$` 技能 + 专属彩色 `FileTypeIcon` 文件/知识库/研报 + 暖琥珀 `/asof` 实时校验变色与非法拦截；发出的用户气泡一致还原；中文 IME 零吞字）；`/` 对齐 V3 命令集（`/deep` `/plan` `/collab` `/model` `/asof` `/attach` `/export` `/clear`）；弹层上下边缘渐变淡出；右下角发送/停止按钮升级为 T3 Code 风格高辨识度圆形品牌主按钮（彻底解决暗色隐身） | `18088` 亮/暗双主题实测：常态 10 秒快答不强建 `todo.md`，点亮「深度研究」自动产出两级树状 `todo.md` + 专题过程笔记 + 终稿研报；`@茅台` 呈金融红并透传 `600519.SH`、`$skill` 呈紫色方块、各类文件呈 T3 Code 专属图标、`/asof 20240930` 变琥珀日历块、`/asof 2024-13-45` 明确报错拦截；中文拼音输入与退格整块删除 100% 流畅；暗色与亮色下圆形发送/停止按钮辨识度饱满清晰 |
| **V3-M3：DeepSeek 思考档位透传 + 会话概览极致瘦身 + 平滑滚动与视口淡出** | `discovery.py` + `external_dsh.py` 实测校验并补齐本机 `dsh`（`DeepSeek-V4.1-Flash` / `DeepSeek-V4-Pro`）思考档位发现与 `reasoningEffort` Cordis patch 透传；右上角「会话概览」瘦身至 2 段极致布局（第 1 段仅留 `研究时点` + 按需显示的 `完成通知`，第 2 段 `轮次与协作` + 紧凑总耗时/Token，彻底删除静态 MCP/重复模型来源/技能入口与中途恢复报错噪音）；`归档会话` 与 `所属专题` 回归左侧历史栏菜单；对话流与研究空间升级为平滑 **`⌄ 滚动到底部`** 胶囊（滚动中上划即交权）；主对话、左侧历史与研究空间滚动区加入随溢出状态生效的上下边缘柔和渐变淡出（消除顶部半行字腰斩） | `18088` 亮/暗双主题实测：`DeepSeek Harness` 模型选择器正常可选思考档位并实测透传生效；「会话概览」单轮与多底座协同均零截断、未配渠道时自动隐藏 `完成通知`；长报告点击 `⌄ 滚动到底部` 丝滑滚动；上滑文字在顶栏下沿柔和渐隐、零硬切腰斩 |
| **V3-M4：多视图强活图 + 右侧多文件 Tab & 文件树 + `.xlsx`/`.csv` 专业表格预览** | `.chart.json` v2（右上角多视图切换、参考阈值虚线、拐点标签、图例绩效数值、高频净值曲线 + Pillow 导出同步）；正文带 `FileTypeIcon` 文件直链点击直达右侧打开 + 表格右下角一键复制；右侧升级为多文件 Tab 栏 + T3 Code 风格可折叠工作区文件树（刷新 / 搜索文件 / 全部折叠展开）；后端复用 `openpyxl` 提供安全 `.xlsx` 样式/多 Sheet 预览接口，前端实现 `A/B/C` 列标 + 行号 + 合并单元格 + 原样配色 + 底部多 Sheet 切换栏；`.csv` 升级为固定表头 + 行号 + 行列统计 + `</>` 表格/源码切换 | `18088` 亮/暗双主题实测：多视图 `.chart.json` 切换流畅且 Word/PDF 含清晰静态图；点正文蓝字直链右侧自动开 Tab；文件树搜索/折叠流畅；真实多 Sheet 配色 `.xlsx` 与大宽表 `.csv` 预览清晰无卡顿、0 控制台报错 |

---

## 3. 工程红线与验收标准

1. **零误删与数据保护红线**
   - 绝对保留：`app/research_web/ui_frontend/src/AlphaDeskNewsCenter.tsx`、`app/research_web/datahub/providers_alphadesk.py`、`alphadesk_fallback.py`、`alphadesk_recipes.json`、`app/research_web/fingpt_harness/adapters/external_dsh.py`；
   - 历史会话清理**仅限老 AlphaDesk / 内置 DSH 会话**，严禁触碰任何外置 Harness 会话、私有知识库、内部研报库、业务原件与系统凭据；
   - 外置 Harness 与 `/mcp/harness` 继续严守主账号边界（非主账号 `403 external_harness_forbidden`）。
2. **依赖、前端与 CI 硬门禁**
   - **零未授权新依赖**：`FinGPTRichComposer.tsx` 与 `FileTypeIcon` 全部零外部依赖实现；
   - `app/research_web/ui/app.mjs` 保持 `<= 262,144` 字节（256 KiB）；
   - `ui_frontend/src/styles/*.css` 保持 0 新增裸 `px > 3` 与裸 `#hex`（全部走 `tokens.css` 语义变量，`node scripts/check_ui_tokens.mjs` 与 `check_ui_route_integrity.mjs` PASS）；
   - 新增/修改 JS mounted UI 测试必须带 `fs.existsSync(SHELL_DIST_ENTRY)` + `RWB_REQUIRE_SHELL_DIST` + `pathToFileURL` 跳过保护，保证无预构建 `shell-dist` 的干净 GitHub CI checkout 全绿；
   - 新增 Python 模块无顶层 `fcntl`（`test_windows_fcntl_compat.py` PASS），新增路由参数带完整 OpenAPI `description`（`test_api_parameter_docs.py` PASS），同步 CI 分片、范围与文档中心（`project-constraints.mjs` PASS，`DEVELOPMENT_MAP.md <= 190,000 B`）。
3. **验证与交付通道**
   - 每阶段从最新 `origin/master` 建独立 `codex/*` 工作树，开发完立即构建并切 `18088` 供实时强刷验收（附亮/暗双主题 Playwright 0 报错核图）；
   - 全部 PR 推送、GitHub CI（`Project Constraints`、`Research Web Checks`、`macos-15` Bootstrap）验收、合入 `master`、工作树清理及正式版 `8088`/`8089` 更新统一交接至协调窗口 [Datahub 数据源管理机制与接入流程](t3-thread://v2/050cc360-1bcc-47a9-bb0f-f59d1fc38d8d/41627666-d046-4c61-8482-9c943f4d43e2)；Windows/Linux 原生验收保持 `NOT_RUN` 交由对应真机。

---

## 4. 待增补事项区（预留）

> 后续开发或实测中新增的细节调整直接追加在本节，并同步更新对应章节。
