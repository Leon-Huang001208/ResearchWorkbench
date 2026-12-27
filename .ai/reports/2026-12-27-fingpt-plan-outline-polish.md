# FinGPT Plan 提纲确认卡重构、冗余报告头清除与有序列表编号修复

macOS 前端交互与视觉迭代（分支 `codex/fingpt-plan-outline-polish`，基线同步最新 `origin/master` `b0de7f084`）。详情见[前端文档](../../docs/research-web-ui.md)。

## 改动要点

- **清除冗余旧版报告头（`app/research_web/ui_frontend/src/FinGPTTerminal.tsx`）**：
  - 完整移除 `answerBody` 中包裹正文顶部的 `<section className="fg-report"><header>...</header></section>`（避免每轮重复提问标题及误导性的「最终报告 / 全屏 / Markdown / 导出」条）；
  - 仅在回答未完成/中断时保留一行轻量 `.fg-draft-status` 提示；「全屏阅读」入口统一收归回答底栏 `···` 菜单。
- **Plan 提纲确认卡解析与视觉重构（`app/research_web/ui_frontend/src/FinGPTPlanOutlineCard.tsx`、`styles/fingpt-terminal.css`）**：
  - 新增分段语义解析 `parsePlanOutline`，识别 Markdown 标题、加粗标题与纯文本分段标题，仅提取 `研究提纲` 章节，过滤 `轻量核查`、`数据来源/取数方案`（含多工具调用名）、`关键口径与边界约束` 与 `1.1` 子段落，并独立提取 `待您确认的问题`；
  - 视觉按 `UI_STANDARDS.md` 升级为无框发丝线分层、定制圆角勾选框（`--surface` 反差对勾）、自然换行点击原地编辑、悬停显示 `×`、可折叠「+ 添加章节」、Scheme-A 柔槽补充回复框（提交时随确认提纲合并发送）、SW-1 `深度研究` 开关、高反差实心「开始研究」按钮及提交后一行回执（0 新增裸 `px` / 裸色值）。
- **Markdown 有序列表 `start` 修复（`app/research_web/ui_frontend/src/workspace-utils.tsx`）**：
  - `SafeMarkdown` 解析 `<ol>` 时透传起始序号 `start={startNum !== 1 ? startNum : undefined}`，修复章节间穿插 `1.1` 段落后序号被重置回 `1.` 的问题。
- **活动面板按轮次统计失败数（`app/research_web/ui_frontend/src/FinGPTResearchPanel.tsx`）**：
  - 失败筛选角标计数改为跟随当前所选轮次动态计算，并在切换至无失败轮次时自动退出「仅看失败」筛选。
- **MCP 跨市场参数归一化与报错详情透传（`app/research_web/fingpt_harness/{mcp_bridge,events}.py`）**：
  - 新增 `_normalize_harness_business_args` 消除 `get_intel_feed.code` 后缀冲突、港美股 `adjustment`、跨时区当日 `end_date`、冗余 `begin_date`/`count` 与裸 6 位受支持沪深指数后缀摩擦，补全全部 DataHub 参数错误码的中文修正提示；
  - 修复 `unwrap_mcp_error_message` 不再吞掉 `invalid_tool_arguments` 的具体字段校验信息。
- **回归测试（`tests/javascript/research_web_fingpt_v3_m4.test.mjs`、`tests/research_web/test_fingpt_v2_m1_timeline.py`）**：
  - 补齐提纲确认卡边界交互、`<ol start>` 边界、MCP 参数归一化与报错详情解包测试。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在既有 FinGPT React 终端与研究空间组件、Markdown 渲染工具与样式表内重构 /plan 提纲确认卡、移除冗余报告头并修正活动失败计数口径，不新增路由、持久化表或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"仅在既有 fingpt_harness/mcp_bridge.py 与 events.py 内增加 Harness 侧参数预归一化、错误码中文提示与错误消息透传，不改动底层 DataHub 契约、服务边界、持久化或外部依赖。","diagrams":[]} -->
