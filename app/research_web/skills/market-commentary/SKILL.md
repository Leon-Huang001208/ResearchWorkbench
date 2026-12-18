---
name: market-commentary
description: 基于实际市场资讯与数据快照筛选重要事件、解释可能影响并生成可下载文件。Use when 用户要求市场复盘、盘前梳理、重要事件筛选或市场解读。
---

# 市场解读

1. 明确市场、观察区间、截止时间与输出口径。先检查当前会话已有 DataHub 数据集；不足且 Runtime 已暴露 `get_financial_news` 时，由父 Agent 直接调用。Runtime 仅在启动时注册已声明的 DataHub 业务工具；已配置且可用的来源自动执行，不逐次确认。工具未暴露时不调用、不重试，并明确数据缺口；子 Agent 复用父 Agent 已取得的数据集，不重复取数。
2. 读取 `inputs/datasets` 下的 manifest 和结构化数据，核对 `dataset_id`、`manifest_sha256`、来源、`retrieved_at`、实际覆盖、分页状态、缺失与限制。数据不足时明确缩小结论范围，不补造行情或事件。
3. 如需筛选大量资讯，可使用 `research_run_script` 运行随包脚本：按发布时间、来源、可核对性和市场影响关键词进行透明排序。排序只是研究辅助，不等同于投资结论。
4. 将事实、来源原文摘要和分析判断分开。每个数字注明日期、单位及来源；无法从快照核对的内容标为待验证。
5. 需要文件时，使用 `templates/report.md` 和 `scripts/workflow.py` 生成 DOCX、HTML、XLSX。三种文件必须引用同一数据集编号、哈希和截止时间；文件未生成则说明未完成原因。
6. 返回实际文件名、主要市场事件、可能影响、反向证据、数据缺口与下一步核对项。不提供个性化交易指令。

## 规范数据工具（DataHub）
本能力已整合「每日市场简报」结构化复盘职责，覆盖大盘指数、全市场涨跌、涨停池、龙虎榜、资金流、两融与财经快讯。

优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `get_index_quote`：获取沪深或全球指数快照（含香港恒生指数 HSI），分时仅限沪深。看板用 core-v1、terminal-v2 或 global-v1。目录代码 .HI/.GI 逐个查询，以实际映射和授权为准
- `get_index_kline`：获取单个沪深或全球指数（含香港恒生指数 HSI）不复权历史日线。目录代码 .HI/.GI 逐个查询，以实际映射和授权为准
- `get_index_profile`：获取东财行业/概念板块资金流向
- `get_stock_quote`：分页获取新浪沪深 A 股全市场行情快照原生字段
- `get_stock_board`：获取指定交易日的东财沪深 A 股涨停池
- `get_stock_board`：按证券分页获取东财个股龙虎榜上榜日期、原因与净买入
- `get_stock_flow_margin`：获取沪深个股资金流（区间少于 60 天）
- `get_stock_flow_margin`：获取沪深个股融资融券
- `get_financial_news`：获取最近 1–100 条财经电报快讯快照（支持可选关键词与 top_k）
- `get_intel_feed`：读取 Golddata 情报雷达、精选事件、报告、雷达及财经快讯流
- `get_trading_calendar`：查询 CN 权威已发布开闭市交易日历
