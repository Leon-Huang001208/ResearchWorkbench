# FinGPT 研究空间四页签极简重塑、交互收口与 `@ticker` 422 修复

macOS 功能开发与 UI 交互打磨（分支 `codex/fingpt-scroll-bottom-circle`，基线同步最新 `origin/master`）。详情见[前端文档](../../docs/research-web-ui.md)与[FinGPT 文档](../../docs/research-web-ai-qa.md)。

## 改动要点

- **后端 `@ticker` 422 修复与来源元数据补全**（`app/research_web/fingpt_harness/{routes,mcp_bridge,events}.py`、`scripts/dev_preview.py`）：
  - `InlineTokenPayload` 补充可选 `asset_type` 字段，修复输入框挂载 `@标的` 令牌后发送触发 `extra="forbid"` HTTP 422 的回归；
  - `mcp_bridge.py` 与 `events.py` 补齐单行公告 `notice_title` 提取及 `local_lake_hit` 透传；
  - `scripts/dev_preview.py::build_dev_env` 在 WorkDisk 本地研究湖存在且未显式覆盖环境变量时默认开启 `RWB_LOCAL_DATA_READ_ENABLED=1`。
- **全局交互与 `UI_STANDARDS.md` 无框无雾对齐**（`FinGPTTerminal.tsx`、`ContextPanel.tsx`、`FinGPTResearchPanel.tsx`、`icons.tsx`、`fingpt-harness-client.mjs`、`styles/fingpt-terminal.css`）：
  - 新增正圆 `⌄` 回底按钮、用户气泡悬停时间/复制/修改栏、极简左对齐回答底栏、粘贴图片 `64×64` 缩略图卡与点击放大灯箱、内置底座名统一剥离 `CLI` 后缀（保留自定义名称），并修复点击正文文件链接双重切换研究空间的问题；
  - 顶栏 4 页签、来源筛选、活动多轮 `<Select>` 下拉及多文件切换条全面对齐 `UI_STANDARDS.md` 模块 7/8「无框无雾纯明暗」规范。
- **研究空间四页签逐项精磨**（`FinGPTResearchPanel.tsx`、`fingpt-m2-types.ts`、`styles/fingpt-terminal.css`）：
  - **① 来源**：无框列表、论文式 `[1]..[N]` 编号、48+ DataHub/PIT 全量中文化映射、多品类表格智能格式化（市场后缀补全、个股 K 线涨跌派生与红绿涨跌色、公告全文阅读卡、本地研究湖归属、表头排序、单击复制单元格）；
  - **② 活动**：极细单色线性图标（技能全链路统一 `bookOpen`）、静默过滤空壳 `exec`、多轮透明无框 `<Select>` 防横向扩展、思考 `4px` 呼吸分节与整页 `SafeMarkdown` 下钻、主对话 ↔ 活动联动直达；
  - **③ 文件**：空「输入资料 0」不再占顶、目录缩进引导竖线、单行合并预览顶栏、SVG/大图自适应防裁切、代码横向滚动防折断与一键复制；
  - **④ 笔记**：移除与活动重复的裸「推理思考」刷屏并清零顶栏虚标计数、方案 A 无框柔槽编辑器、Markdown 预览/编辑一键切换、去拖角自动撑高与底部静默字数统计。
- **测试同步**：更新并补齐 `tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py` 及 6 套 FinGPT JS 回归测试（`harness_m1`、`m2`、`v2_m1`、`v2_m2`、`v3_m3`、`v3_m4`）。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 FinGPT React 壳层组件与样式表内完成研究空间四页签视觉与交互重构及状态投影增强，无新增页面路由、持久化表、进程边界或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"仅扩展 InlineTokenPayload 可选 asset_type 字段并在既有 mcp_bridge/events 来源投影中透传 notice_title 与 local_lake_hit，同时在 dev_preview.py 复用既有 RWB_LOCAL_DATA_READ_ENABLED 环境变量，未新增服务、端口、持久化或外部依赖。","diagrams":[]} -->
