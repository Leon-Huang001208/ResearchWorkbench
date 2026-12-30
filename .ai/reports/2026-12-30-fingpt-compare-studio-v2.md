# 2026-12-30 FinGPT `/compare` Studio V2 跨资产深度对比与交互升级

- 宿主平台：macOS（Mac mini），任务类型：功能开发
- 本平台验收范围：macOS 本地 UI 构建/Token/文档/架构门禁、Python 与 JS 自动化测试、`18088` Chrome 实时双主题实测，以及适用 GitHub CI（`check` / `checks` / `Clean Web install (macos-15)`）；Windows / Linux 原生及对应平台 CI 保持 `NOT_RUN`。

## 变更摘要

1. **五大后端量化与跨资产支柱（`app/research_web/fingpt_harness/compare_prefetch.py`、`routes.py`、`prompt_builder.py`）**
   - 跨资产自适应分流：识别 `stock`/`etf`/`fund`/`index`/`commodity`/`futures`/`fx`（含 `XAUUSD` 等全球商品 `<=620d` 分段 `get_commodity_spot` 与客户端 PIT 裁剪、国内期货 `get_futures_kline`、ETF `get_fund_kline(period="day")` + NAV 回退及 `get_fund_detail(dataset="profile")` 概况解析、外汇仅取实时快照不编造曲线），输出 `asset_class`/`currency`/`unit` 与顶层 `compare_profile`（`stock`/`etf`/`commodity`/`mixed`）。
   - 财务质量与股东回报：补充 `ocf_yi`、`ocf_to_net_profit`、`debt_to_asset_pct`，不可得字段（如缺源 `dividend_yield_pct`）严格返回 `None`。
   - 估值深度与一致预期：修正天软 `close`/万元市值换算并保留无密钥 `pb`/`ps_ttm` 回退，接入 A 股 `get_stock_consensus(view="expect")` 派生 `forward_pe`/`consensus_growth_pct`/`peg`，`pe_percentile_3y`/`pb_percentile_3y` 严格返回 `None`。
   - 流动性与风险调整收益：新增 `avg_daily_amount_yi`、`period_turnover_pct`、年化 `sharpe_ratio`（`Rf=2%`）、`calmar_ratio`、`win_rate_pct` 与 `<60d` 守卫下的 A 股 `net_inflow_yi`/`margin_balance_yi`。
   - 区间深度与多资产交互：输出分年度收益 `annual_returns`、对称 `N×N` `correlation_matrix`、可切换 `base_symbol` 与大盘基准叠加 `benchmark_symbol`（支持 `000300.SH`/`SPX`→`SP500`/`HSTECH` 等，附带虚线 `is_benchmark: true` 序列与短窗缺口披露）；`CompareOptionsPayload` / `ComparePreviewRequest` 透传新参数，`prompt_builder.py` 指示模型精炼引用 V2 实证维度。
2. **分层瑞士极简前端看板与免模型交互（`FinGPTCompareCard.tsx`、`FinGPTCompareBar.tsx`、`FinGPTInteractiveChart.tsx`、`FinGPTMessageRow.tsx`、`FinGPTTerminal.tsx`、`fingpt-harness-client.mjs`、`fingpt-terminal.mjs`、`fingpt-m2-types.ts`、`compare-card.css`）**
   - `FinGPTCompareCard` 采用四层无框下划线标签（`走势对比 | 核心矩阵 | 分年度 | 相关性`，按数据自动显隐），`走势对比` 集成大盘基准虚线叠加与 `相对强弱` 点击切换基准标的，`核心矩阵` 按资产类型分组并在混合对比下展示币种/单位及可折叠类目专属行。
   - 看板顶栏支持无框 `+ 标的` 内联检索追加与悬停 `×` 移除（最少 2 只，纯走 `/compare-preview` 零消耗 LLM Token），CSV 导出同步包含核心矩阵、分年度收益、相关性矩阵与净值/基准序列；全站 Light/Dark 主题一致性与 0 新增裸 `px`/色值违规。

## 独立评审记录

### UI 独立评审（`ui`）
- 规范对齐：`compare-card.css` 全量复用 `--fg-*`/`--color-*`/`--space-*` 令牌，0 裸 `px > 3px`、0 裸 `#hex`，严守无框、无灰雾、无胶囊与 `--` 缺口规范；嵌入式活图暗色主题选择器特异性与虚线基准曲线已核对无冲突。
- 交互与可读性：看板内 `+ 标的` 复用 `FinGPTInlineTickerSearch` 与现有 `@` 检索源；矩阵表保留首列粘性固定与 `2px` 行内最优竖标，相关性热图仅用令牌透明度与行列十字悬停。

### FinGPT / AlphaDesk QA 独立评审（`alphadesk-qa`）
- 边界与口径核验：已覆盖 5 大支柱与跨资产分流单元测试（XAUUSD + ETF、3 股 3 年分年度收益、3×3 相关性、`base_symbol` 切换、`000300.SH`/`SPX`→`SP500` 基准叠加、天软万元市值、无密钥回退、期货/外汇与严格 `None` 守卫）；`compare_prefetch.py` 拆分为 Phase 1（主 K 线与基准经 `cn_market_sem` 串行优先）与 Phase 2（单标的 CN `get_stock_quote`、`indicators`、`baostock` 与 `get_stock_flow_margin` 严格串行），彻底消除并发冲击下的 `tinysoft_provider_busy` 与 `datahub_akshare_incomplete`。

### DataHub 独立评审（`datahub`）
- 选源与本地湖直读边界核验：(1) `app/research_web/datahub/broker.py` 仅在 `source="auto"` 下收紧两处等价性守卫（`market_bars` 指数跳过 `tinysoft` 并启用 `reviewed_cn_index_bars` 故障切换至 `akshare`；`financials` 非 `submissions`/`companyfacts` 报表跳过 `ext_sec_edgar`），显式 `source` 语义保持不变；(2) `providers_baostock.py` 仅在纯本地读 `storage_read=True` 时豁免 `>1464d` 联网跨度上限并放行国内指数血缘，联网查询仍 100% 严格；(3) `datahub/__init__.py` 允许来自多源血缘的本地命中执行 `_stitch_local_gaps` 并完整保留复核所有贡献 `local_source_digests`；(4) `local_store/reader.py` 仅以只读方式接入 WorkDisk `financial_records_pit`（严格 `available_at <= as_of` / `business_date <= as_of` PIT 过滤，缺失字段返回 `None`），不新增 Provider、路由、表结构或外部依赖。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 FinGPT React 对比组件（FinGPTCompareCard、FinGPTCompareBar、FinGPTInteractiveChart、FinGPTMessageRow、FinGPTTerminal）与 compare-card.css 中扩展 V2 分层视图、基准叠加与看板内增删标的交互，复用既有 fingpt-harness-client.mjs 桥接与设计令牌，不新增路由、独立服务或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"在既有 app/research_web/fingpt_harness/compare_prefetch.py、routes.py 与 prompt_builder.py 内扩展 Compare Studio V2 跨资产路由与量化矩阵，仅在既有 CompareOptionsPayload/ComparePreviewRequest 增加可选 benchmark_symbol 与 base_symbol 字段，严格经由既有 DataHub execute_tool 执行，不改变执行器边界、存储结构或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在既有 app/research_web/datahub/{broker.py,providers_baostock.py,__init__.py} 与 app/research_web/local_store/reader.py 内优化 auto 选源等价性守卫、本地只读 storage_read 血缘放行、多源缺口拼接与 WorkDisk financial_records_pit 只读穿透，保持既有注册表、公开路由、写路径、契约和外部依赖完全不变。","diagrams":[]} -->
