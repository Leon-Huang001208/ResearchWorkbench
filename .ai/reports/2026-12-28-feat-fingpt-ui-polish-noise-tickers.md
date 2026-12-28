# FinGPT 界面降噪与细节精修（Track 1）

macOS 前端体验打磨与降噪优化（分支 `feat/fingpt-ui-polish-noise-tickers`，基线 `origin/master` `41e12a6e3`）。详情见 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

1. **活动页签降噪（`FinGPTResearchPanel.tsx`、`fingpt-terminal.css`）**：
   - 新增 `classifyActivityFailures`，按同轮次/同分支作用域区分可恢复中间重试或内部探针失败与未解决终态失败；顶部警告徽标仅展示未解决失败数，提供无框 `显示 N 次重试` 切换按需展开核查（行内使用克制 `已重试` 标记）。
   - 将原始内部 `thinking` 轨迹默认收起至无框轻量开关（`展开 N 条思考记录`），主活动列表优先呈现实际研究动作。
2. **快照表格精修（`FinGPTResearchPanel.tsx`、`FinGPTCitationCard.tsx`）**：
   - 导出并复用 `pickSnapshotColumns` 自动隐藏展示行中全为空/`null`/`--` 的列（如 AKShare 空 `名称` 列），覆盖右侧来源详情表、`PanelSourceItem` 表格与 `CitationHoverCard` 迷你表。
   - 在 `formatSnapshotCell` 中新增 `normalizeNearZero`（`|v| < 0.005` 归零），将 `-0.00%` 及负零值统一渲染为中性 `0.00%`（无负号、无 `down` 涨跌色）。
3. **行内独立代码证券代码链接化（`fingpt-ticker-links.ts`、`fingpt-harness-client.mjs`）**：
   - 同步升级 `linkifyTickersInMarkdown`，将行内独立代码中的带市场后缀证券代码（如 `` `300750.SZ` ``、`` `002594.SZ` ``、`` `TSLA.US` ``、`` `00700.HK` ``、`` `920000.BJ` ``）转为与无引号代码一致的资产链接，同时严格跳过围栏代码块、多词代码片段、双反引号代码、既有链接、URL、引用与普通缩写。
4. **左侧历史侧栏低噪分组（`FinGPTHistorySidebar.tsx`、`fingpt-m2-types.ts`、`fingpt-terminal.mjs`、`fingpt-harness-client.mjs`、`fingpt-terminal.css`）**：
   - 透传后端既有 `turn_count` / `deep_research` 字段，新增 `isLightweightQuickSession` 识别系统预置会话（如 `研究台 · market`）与未展开真实多轮/深度研究的空壳占位会话，在列表底部折叠为无框 `快速查询 · N 条` 开关（当前选中轻量会话时自动展开，不吃掉主研究列表分页预算）。
5. **契约与回归测试（`tests/javascript/research_web_fingpt_m3.test.mjs`、`tests/javascript/research_web_fingpt_v3_m4.test.mjs`）**：
   - 覆盖全部 4 项能力的纯函数契约与挂载 DOM 交互验证。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"全部改动限于既有 Research Web 前端 React 组件、客户端投影工具、CSS 样式表与 FinGPT JS 单元测试，不新增服务、路由、后端 Python 修改、持久化、依赖或进程边界。","diagrams":[]} -->
