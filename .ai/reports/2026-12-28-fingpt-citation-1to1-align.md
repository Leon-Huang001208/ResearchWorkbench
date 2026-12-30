# FinGPT 1:1 来源编号注入与确定性引用对齐

macOS 功能开发与缺陷修复（分支 `feat/fingpt-citation-1to1-align`，基线 `origin/master` `b1abb5174`）。详情见 [问答说明](../../docs/research-web-ai-qa.md)。

## 改动要点

- **新增 `app/research_web/fingpt_harness/citations.py`**：
  - **提示层权威来源账本注入**：实现 `build_authoritative_source_ledger_block` 与 `build_citation_discipline_rule`，对会话 `sources` 账本去重、按高信号优先级（DataHub 财务/估值/行情/公告、内部研报/文档、高可信网页）及分支多样性裁剪并受字符预算硬上限控制，以升序真实 `[S#]` 编号注入提示词，明确禁止模型自行重编局部 `[S1]..[Sk]` 清单。
  - **后处理层确定性引用对齐与兜底**：实现 `reconcile_report_citations` 与 `align_report_citations`，自动识别报告末尾或章节内的局部 `[S#]` 来源清单（支持无序/有序列表、裸行、Markdown 表格及无标题尾部清单）及其与真实账本的偏离；基于规范 URL、工作区产物路径、证券代码、工具语义域、机构与词法相似度确定性映射至真实 `S<m>`；对指向工作区文件/复算底稿的条目复用或登记干净的 `Workspace` `document` 来源；清理越界悬空 `[S#]`；全程使用线性扫描保护围栏代码块与行内代码，异常输入安全回退并输出结构化日志。
- **接入各执行与投影链路（`subagents.py`、`collaboration.py`、`orchestrator.py`、`cross_review.py`、`events.py`）**：
  - 分章并行汇总（`run_confirmed_outline_turn`）、多底座协同汇总、跨底座交接、交叉复核与多轮追问统一注入权威 `[S#]` 来源账本与防重编规则；
  - 终稿落盘统一调用 `reconcile_report_citations(..., ledger=ledger)` 持久化新增工作区文档来源；`project_session_detail` 以无副作用只读方式对历史会话投影完成 1:1 对齐。
- **回归验证**：新增 `tests/test_fingpt_citation_alignment.py`（9 项用例），并回归既有 FinGPT Harness pytest 套件、`ruff check` 与 `project-constraints.mjs`。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"在既有 app/research_web/fingpt_harness/ 域包内新增纯后处理与提示词构造模块 citations.py 并接入既有编排/汇总/投影入口，不新增进程、HTTP 路由、存储格式或第三方依赖。","diagrams":[]} -->
