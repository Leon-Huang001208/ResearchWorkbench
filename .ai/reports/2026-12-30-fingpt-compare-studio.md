# 2026-12-30 FinGPT `/compare` 同口径对比工作台（路线 A）

- 宿主平台：macOS（Mac mini），任务类型：功能开发
- 本平台验收范围：macOS 本地 UI 构建/Token/文档/架构门禁、Python 与 JS 自动化测试、`18088` Chrome 实时双主题实测，以及适用 GitHub CI（`check` / `checks` / `Clean Web install (macos-15)`）；Windows / Linux 原生及对应平台 CI 保持 `NOT_RUN`。

## 变更摘要

1. **后端确定性对比预取引擎与免模型切窗预览（`app/research_web/fingpt_harness/compare_prefetch.py`、`routes.py`）**
   - 经 `research_service.datahub.execute_tool` 与 `contract_policy` 规范化并行拉取 2–6 只标的的同区间 K 线（自动分流股票/ETF/指数与 A 股/港美股口径，A 股 `akshare` 与 `baostock` 施加单飞信号量避免并发繁忙）、实时快照、财报摘要与 `profitability`（补齐毛利率、`epsTTM` 派生 PE(TTM) 与 `totalShare` 派生总市值）；严格遵守 `as_of` PIT 截止日期与分页读取；单标的缺口如实披露于 `gaps`，绝不编造。
   - 纯 Python 确定性计算共同交易日对齐（跨市场稀疏交集使用无前视偏差前值填充）、基期=100 归一化净值曲线、区间涨跌幅、最大回撤、年化波动率、收益/回撤比、日收益皮尔逊相关系数及财报 YoY 增速，落盘 `artifacts/compare_nav.chart.json`（RWB v2 三视图交互活图：归一化走势 / 收益与回撤 / 相对强弱）与 `artifacts/compare_bundle.json`，并提供只读免大模型接口 `POST /sessions/{sid}/compare-preview` 支持前端看板 2 秒原地切窗。
2. **契约与事件透传（`routes.py`、`orchestrator.py`、`turn_dispatch.py`、`events.py`、`prompt_builder.py`、`fingpt-harness-client.mjs`、`fingpt-terminal.mjs`）**
   - `StartTurnRequest` 新增 `compare_options`（`window` / `dimensions`），`turn_meta` 持久化 `compare_options` 与 `compare_bundle`，`FinGPTM2Api` 新增 `previewCompare`，`prompt_builder` 在预取就绪时指示底座免重复拉取相同区间 K 线而聚焦分歧归因与风险排序。
3. **瑞士极简前端对比体验（`FinGPTCompareBar.tsx`、`FinGPTCompareCard.tsx`、`FinGPTInteractiveChart.tsx`、`compare-card.css`、`FinGPTComposer.tsx`、`FinGPTMessageRow.tsx`、`FinGPTTerminal.tsx`）**
   - 输入框顶部内嵌无框无雾 `FinGPTCompareBar`，在 `/compare` 模式下独立托管 2–6 只标的池消除正文区双份红芯片（`标的 A vs 标的 B`、悬停显隐 `×`、`+ 添加标的` 复用 `@` 检索、底线窗口 `近3月|近6月|近1年|近3年`、维度轻开关）。
   - 回答顶部原生呈现 `FinGPTCompareCard`（顶栏原地免模型切窗、竖线 KPI 顶栏含市值/PE/回撤、`走势对比` 嵌入式无框无雾三视图交互活图并修复 X 轴末日期截断、`核心矩阵` 紧凑排版 + 右侧细竖标最优标识 + `--` 缺口 + 一键复制 Markdown + 一键导出 UTF-8 CSV、静默来源/相关系数/缺口底注）；0 新增裸 `px`/色值违规。

## 独立评审记录

### UI 独立评审（`ui`）
- 规范对齐：`compare-card.css` 全量使用语义变量与 `rem`/`var(--space-*)`，`check_ui_tokens.mjs` 实测 `barePx=6119`（新增 0）、`bareColor=143`（新增 0）；严格遵守无框、无灰雾、无胶囊原则，涨跌色走 `--color-up`/`--color-down`，缺失值统一 `--`。
- 交互与可读性：对比条与对比看板在窄容器自动折叠 2 列 KPI 网格，矩阵表支持横向滚动且首列 `min-width: 7rem` 防折行；图表直接复用 `FinGPTInteractiveChart` 保持全站视觉与悬停探针一致。

### FinGPT / AlphaDesk QA 独立评审（`alphadesk-qa`）
- 边界与口径核验：已覆盖 PIT `as_of` 过滤未来行/财报、跨市场稀疏日期前值对齐无前视偏差、单标的财报超时降级与 `gaps` 显式披露、A 股 `akshare` 单飞防繁忙、`datahub.rows` 分页读取与账本持久化重载校验；零越层引入 `pit_lake`/`market_store`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 FinGPT React 工作区与模块化样式表中新增 FinGPTCompareBar、FinGPTCompareCard 与 compare-card.css，复用既有 FinGPTInteractiveChart、@ 标的检索与 fingpt-harness-client.mjs 桥接层，不新增路由、独立服务或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"在既有 app/research_web/fingpt_harness 包内新增 compare_prefetch.py 并扩展 StartTurnRequest/turn_meta 可选 compare_options 与 compare_bundle 字段，严格经由既有 research_service.datahub.execute_tool 与 contract_policy 获取数据并落盘当前会话 artifacts/，不改变执行器边界、存储结构或外部依赖。","diagrams":[]} -->
