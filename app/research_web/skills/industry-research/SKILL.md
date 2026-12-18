---
name: industry-research
description: 分析产业链、供需、竞争格局与关键指标并生成可下载研究文件。Use when 用户要求行业研究、主题研究或产业链分析。
---

# 行业研究

硬依赖已探测的公开快讯search_news/telegram；financials/financials且CNY是可选增强。未满足可选依赖时，必须省略“专业财务量化章节”，只整合有来源的公开资料；不填财务数值、公司排名或行业规模。不得改用未获准的MCP或脚本联网绕过该省略范围。

1. 明确产业边界、地域、时间和供需口径，先说明哪些数据真实可用。
2. 使用原生 subagent 分工供需与竞争格局；给任务截止要求，不额外建立 Agent 编排系统。
   需补充资料时，父 Agent 可调用 `get_financial_news`；只有可选增强通过时再调用 `get_stock_financials`，但每个工具都必须已在当前 Runtime 暴露。DataHub 业务工具常驻 Runtime，每次调用由后端按当前声明、权限和语义准入；已配置且可用的公开、账户或付费来源自动执行，不逐次确认。未暴露的工具不调用、不重试。读取返回的 `manifest_json` 及 `inputs/datasets/<dataset_id>/manifest.json`，核对 `dataset_id`、`manifest_sha256`、status、期间、行数、missing 和 limitations，再分配两个子 Agent 读取同一 CSV/JSON；原生委派 approval=never，子 Agent 不重复取数。只基于已获得口径计算。
3. 关键指标附日期、单位和来源链接；推断与事实分开表述，不虚构规模、增速或公司排名。
4. Python 计算只在 research_run_script 内执行，图表写 outputs；标签注明实际来源和数据截止日。
5. 按 templates/report.md 整合报告，使用 resources/research_helpers.py 生成可打开的 DOCX/HTML/XLSX底稿。
   XLSX必须包含数据集原始解析记录、公式或计算说明、`dataset_id`/`manifest_sha256`；DOCX/HTML引用同一 `dataset_id`、`manifest_sha256` 和日期。inputs/datasets只读材料不能充当报告。CSV公式文本已转义、JSON保留原值，写Excel时外部文本不作为公式执行。
6. 返回实际文件名、主要结论、数据缺口与下一步验证问题；文件未生成时明确未完成原因。

## 规范数据工具（DataHub）
优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `get_index_profile`：获取东财行业/概念板块列表及成分股（board_id）
- `get_index_profile`：获取东财行业/概念板块资金流向
- `get_industry_classification`：获取采用新浪分类的沪深行业分组原生列表
- `get_industry_chain_metrics`：免密钥获取 AI 与半导体七层供应链及行业景气度中观指标
- `get_stock_financials`：获取 A 股、港股和美股财务报表与多期指标。港美股每次限一张表，periods 用 1–20 的整数。东财主要财务指标分页限沪深 A 股。本技能的财务增强仍须满足前述 CNY 条件
- `search_research_reports`：按沪深 A 股与北京时间发布日查询岗底斯内资研报列表
- `read_research_report`：按研报编号读取国内研报全文 Markdown 或外资研报长摘要（通过 GJ-Research MCP）。
- `get_financial_news`：获取最近 1–100 条财经电报快讯快照（支持可选关键词与 top_k）
- `get_economic_series`：获取中国 CPI/GDP/PMI/M2、美国 FRED/SOFR/TGA 或世界银行全球 CPI 序列
