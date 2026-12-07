---
name: company-research
description: 基于已获取材料开展公司业务、财务、竞争力与风险研究并交付报告。Use when 用户要求公司研究、财报点评或公司对比。
---

# 公司研究

1. 确认公司/证券身份、研究期间、问题和现有资料，避免同名实体混淆。
2. 区分上传材料与受控检索获得的来源；每个数值保留口径、币种、期间和来源。没有可用数据就列缺失，不生成假实时数据。
3. 复杂任务使用 DSH 原生 subagent 至少分业务竞争、财务风险两方向；各自仅写唯一前缀文件，主代理整合。不能虚构子任务已执行。
   需补充资料时，父 Agent 可调用 `get_financial_news`、`get_stock_financials` 和 `search_announcements`，但每个工具都必须已在当前 Runtime 暴露。Runtime 仅在启动时注册已声明的 DataHub 业务工具；已配置且可用的公开、账户或付费来源自动执行，不逐次确认。未暴露的工具不调用、不重试。读取返回的 `manifest_json` 及 `inputs/datasets/<dataset_id>/manifest.json`，核对 `dataset_id`、`manifest_sha256`、status、实际期间、行数、missing 和 limitations，再分配两个子 Agent 读取同一 CSV/JSON；原生委派 approval=never，子 Agent 不重复取数。仅使用已经取得的口径计算。
4. 提供结论、业务、财务、对比、风险、待核查问题。估值仅在输入与假设充分时计算，列明假设；不做自动交易。
5. 使用 resources/research_helpers.py 的 write_deliverables 生成用户要求的 DOCX、HTML、XLSX底稿及Markdown；输出路径为 outputs。必须实际重开Office文件验证。
   使用数据集时，XLSX包含原始解析记录、公式或计算说明及 `dataset_id`/`manifest_sha256`；DOCX/HTML引用相同 `dataset_id`、`manifest_sha256` 和日期。inputs/datasets只读材料不算报告交付。CSV公式文本已转义，JSON保留原值，写Excel仍须防外部文本公式注入；不足数据在所有文件一致注明。

模板：templates/report.md。脚本调用示例见 scripts/workflow.py（会话 resources 下可用同名公共辅助脚本）。

## 规范数据工具（DataHub）
优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `search_assets`：按代码或中文简称检索沪深 A 股证券身份
- `get_stock_basicinfo`：获取东财 F10 基本档案/经营要点，或经自然语言 question 走金融 MCP 问答
- `get_stock_company_profile`：获取东财 F10 公司概况或经营要点
- `get_stock_quote`：获取 1–20 只沪深 A 股快照、交易所/板块分页快照、分钟线或新浪报价原文
- `get_stock_kline`：获取单只沪深 A 股（不复权/分钟 K/近端样本）或美股（.US）K 线
- `get_stock_financials`：获取 A 股财务摘要/利润表/比率/东财主要指标，或美股 .US 报表与比率
- `get_stock_fundamentals`：获取股票多期财务基本面与业绩指标，支持结构化参数或自然语言提问
- `get_stock_equity_holders`：获取股东户数、最新前十名股东或历史前十大流通股东（支持自然语言）
- `get_stock_disclosure`：分页读取东财公告列表或按公告编号读取正文首页 HTML
- `get_stock_news`：按沪深 A 股代码读取 Golddata 当前关联资讯快照
- `search_research_reports`：按沪深 A 股与北京时间发布日查询岗底斯内资研报列表
- `read_research_report`：按研报编号读取国内研报全文 Markdown 或外资研报长摘要（通过 GJ-Research MCP）。
- `get_earnings_transcript`：免密钥检索美股或港股上市公司业绩电话会纪要公开内容。
- `get_financial_news`：获取最近 1–100 条财经电报快讯快照（支持可选关键词与 top_k）
