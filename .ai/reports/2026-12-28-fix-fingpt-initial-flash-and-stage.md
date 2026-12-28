# FinGPT 首屏防闪现、深度研究紧凑进度视图与工作区输入资料边界修复

macOS 功能与交互缺陷修复（分支 `fix/fingpt-initial-flash-and-stage`，基线 `origin/master` `eb2672604`）。详情见 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

- **消除首屏「本地检索」闪现（`fingpt-harness-client.mjs`、`shell-bridge.mjs`、`workspace-types.ts`、`FinGPTTerminal.tsx`）**：
  - 为 `emptyHarnessesCatalog(loaded = false)` 增加 `loaded` 状态位并导出 `harnessesCatalogLoading(catalog)`；目录未就绪前渲染同样式禁用占位（新研究显示 `加载模型…`，已有会话直接显示会话模型），仅在加载完成且确无外部 Harness 权限时回退至原生 `<Select>` 与「本地检索」。
- **移除回答启动期内部术语（`fingpt-harness-client.mjs`）**：
  - 移除 `projectHarnessSession` 硬编码的 `stage: '外置 Harness 执行中'`，统一由 `FinGPTTerminal.tsx` 友好兜底文案 `正在理解研究需求并准备工具…` 承接。
- **深度研究无框纯单色 `任务 X/Y` 清单、Swarm 风格协作与会话概览子智能体编队分层（`FinGPTTerminal.tsx`、`ContextPanel.tsx`、`workbench.tsx`、`workspace-types.ts`、`fingpt-terminal.css`、`orchestrator.py`）**：
  - 将中栏 `TodoTreeStreamCard` 与 `CollaborationTimelineTrack` 全面去框、去雾、去横条进度条，并做互斥展示与视觉统一：当存在子智能体/协同分支时，中栏以与 `任务 X/Y` 同源的纯单色 Swarm 清单展示（`✓ / ◉ / ○` 三态图标 + 任务名 + 运行中实时动作，移走步数/耗时/Token/并发数/绿胶囊噪音，点击任意行仍直钻右侧「活动」），将并发数、单行子智能体编队与耗时/状态（含悬停步数/Token 详情、超过 6 路 `+ 再显示 N 个` 及点击跳活动轨迹）收敛到右上角「会话概览」；纯单 Agent 深度研究时中栏以无框纯单色 `任务 X/Y · 当前项` 极简清单呈现，任务完成后随 `ResearchTrail` 自动收起；强化深度研究提示词要求每完成子项或专题笔记立即勾选 `artifacts/todo.md` 的 `- [x]`。
- **隔离 Agent 误写 `references/` 文件不冒充用户输入资料（`workspace.py`、`orchestrator.py`）**：
  - `SessionWorkspace.list_partitioned_files` 仅将 `uploads/` 与已登记在 `fingpt_inputs.json` 中的 `references/` 归为 `input_files`；`references/skills/` 保持内部只读参考资产不进入用户附件列表；Agent 自行写入 `references/` 的未登记文件归入 `artifact_files`（工作区产出），避免误标「知识库」并自动塞进输入框；同步在系统提示词明确 `uploads/` 与 `references/` 为只读用户输入目录。
- **正文工作区文件链接去雾 + 基线精确对齐 + 39 种专业文件图标 + 居中弹窗预览与一键停靠右侧面板（`FileTypeIcon.tsx`、`components.tsx`、`FinGPTResearchPanel.tsx`、`FinGPTTerminal.tsx`、`fingpt-terminal.css`）**：
  - 彻底去掉正文 `.fg-inline-file-link` 的浅蓝背景药丸雾，改为 `display: inline` 文本流（文件图标 `vertical-align: -0.15em`）实现与中文正文基线 0.0px 对齐；声明式扩展 `FileTypeIcon.tsx` 至 39 种常见文件类型（含带 `X` 折角绿色 Excel 文档、`.csv`、`.ipynb`、`.parquet`/`.sqlite`、`.toml`、`.xml`、`.svg`、`.env`、`Dockerfile`、`*.lock`、`.rs`/`.go`/`.java`/`.cpp` 等，100% 走 `--fti-*` CSS 变量零新增裸色值）；
  - `GlassModal` 新增可选 `headerActions` 插槽，点击正文文件链接先居中弹出 `FinGPTFilePreviewModal`（面包屑路径 + 极简复制/下载图标 + 完整 `.xlsx`/`.csv`/`.chart.json`/Markdown/代码预览），右上角紧挨关闭按钮提供「在面板中打开」，点击后立刻关闭弹窗并停靠进右侧研究空间「文件」多标签区。
- **「普通提问 / Plan / 深度研究」三档互斥阶梯 + 旗舰蓝图提纲卡（`FinGPTTerminal.tsx`、`FinGPTPlanOutlineCard.tsx`、`fingpt-harness-client.mjs`、`fingpt-m2-types.ts`、`routes.py`、`subagents.py`、`orchestrator.py`、`fingpt-terminal.css`）**：
  - 输入栏 `/deep` 与 `/plan` 改为互斥模式（不再叠加两个芯片）；「深度研究」升级为 Plan 模式的旗舰形态——新会话首轮自动开启 `plan_first: true`（后端提示词引导拆解 3–5 个适合并行派发的独立专题），客户端 `projectTurnMeta` 透传 `planFirst` 与 `deepResearch`，同会话后续追问直接执行不重复弹卡；
  - 升级 `FinGPTPlanOutlineCard` 为机构研报蓝图卡（全程无胶囊、无灰雾、纯白发丝线排版）：正文重复提纲自动收进「查看原始提纲全文」无框轻折叠（上方仅保留开头预检结论）、双层主副标题目录排版、任意条目点击或悬停铅笔原地编辑、拖拽/`↑`/`↓` 排序与脏状态一键重置、待确认问题直嵌并一键引用回复（已答轻显 `✓`）、单章配置必出交付物（`Excel 底表` / `交互活图` / `专题笔记`）与专属投研视角（经 `confirmed_outline.chapter_specs` 直透后端单轮及 5 路并行子智能体）、内置/自定义模板收藏与套用、`单轮执行 / 深度并行` 下划线切换及「再改一版」迭代提纲入口；左侧研究记录同步切换为 T3 Code 同款相对时间（`FinGPTHistorySidebar.tsx`：`刚刚`/`N 分钟`/`N 小时`/`N 天` + 悬停精确时间戳）。
- **全底座统一关闭 CLI 私有子代理、强制走工作台 MCP 子智能体（`adapters/codex.py`、`adapters/claude_code.py`、`orchestrator.py`）**：
  - `CodexAdapter.build_command`（`exec` 与 `exec resume`）新增 `--disable multi_agent -c features.multi_agent=false`，`ClaudeCodeAdapter.build_command` 新增 `--disallowedTools Agent,Task`，并同步在系统提示词约束所有外部底座统一使用工作台 MCP `spawn_research_subagent` / `wait_research_subagents`，确保跨底座体验一致且每个子智能体执行轨迹与来源完整可见。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在既有 FinGPT 终端组件、样式表与壳层客户端脚本内优化首屏模型加载态、运行中默认文案与精致卡片式研究进度视图，全部复用既有设计令牌与图标，无新增路由或依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"仅收紧 SessionWorkspace.list_partitioned_files 对 references/ 归类的清单校验，并在 Codex/Claude 适配器命令行禁用 CLI 私有子代理以统一收敛至既有工作台 MCP 子智能体协议，不改变会话存储格式、API 端点或隔离边界。","diagrams":[]} -->
