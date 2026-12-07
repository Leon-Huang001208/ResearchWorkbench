---
name: fund-evaluation
description: 基于公开未复权净值进行声明范围内的有限评价与底稿交付。Use when 用户要求基金分析、基金比较或基金经理评价。
---

# 基金评价

本版本声明的执行范围仅为公开基金未复权净值的有限期间研究；硬依赖fund_data/fund_nav日频和currency/share单位。只能调用dataset=nav，币种、总回报、基准及历史时点持仓未核实，不扩展成完整基金评级。其他资料章节需要另行声明并通过准入，不能自动调用或用网页/模型知识补齐。

1. 核实基金代码、份额类别、币种、净值类型、期间和对比基准。缺少复权/分红数据时不得把未复权净值收益当总回报。
2. 读取用户上传数据或明确可用的公开来源；检查日期排序、重复、缺失与异常，不补造净值。
   父 Agent 只在当前 Runtime 已暴露 `get_fund_detail` 时直接准备资料；DataHub 业务工具常驻 Runtime，每次调用由后端按当前声明、权限和语义准入，已配置且可用的公开、账户或付费来源自动执行，不逐次确认。工具未暴露时不调用、不重试。先读取返回的 `manifest_json` 及 `inputs/datasets/<dataset_id>/manifest.json`，核对 `dataset_id`、`manifest_sha256`、status、请求/实际期间、行数、分页完成、missing 和 limitations，再分配两个原生子 Agent 分别做净值计算与资料风险分析；二者复用父 Agent 已取得的同一 CSV/JSON，不重复取数，approval=never。
   明确期间的净值使用 dataset=nav 与成对 start_date/end_date；无日期的 limit 仅表示最近快照，不能凭 20 条宣称三年表现。本版本不请求profile/distributions/holdings；这些资料及相应指标须列为未验证或未完成。取消后停止；工具不可用时不调用、不重试，也不用脚本联网。
3. 能计算的才计算：区间收益、回撤、波动、相对基准。注明频率、年化假设、样本数；基准/无风险利率不足则省略依赖指标。
   首末观测区间净值变动不自动等于完整日历年度收益：未取得期初前一估值日及分红复权口径时，不称年度收益/总回报。累计净值不等于总回报；业绩比较基准文本不是基准序列；fund_profile当前资料不是历史时点，持仓报告期不是披露日期。缺少基准序列、合同/报告下载能力要明确未取得。
4. 本版本不评价规模、持仓集中度、风格稳定性、费率或经理排名；这些章节列为未验证，不以净值推断。
5. 使用 resources/research_helpers.py 的 write_deliverables，必须生成 DOCX、HTML、XLSX分析底稿；图表单独写 outputs。确认Office文件可重开。
   XLSX必须另含本次数据集全部原始解析记录（从rows.json/CSV读取）、可复核公式或计算说明、`dataset_id`/`manifest_sha256`及数据日期；不能只有结论指标。CSV对公式文本转义、JSON保留原值，写入Excel的外部文本同样作为文本防止公式注入。DOCX/HTML引用相同 `dataset_id`、`manifest_sha256` 及期间；inputs/datasets是只读材料，不充当报告产物。
6. 缺少数据仍可交付“受限评价”，单列未完成指标和原因，不能以模型猜测替代。

模板见 templates/report.md；计算与生成示例见 scripts/workflow.py。仅做研究分析，不执行交易或承诺收益。

## 规范数据工具（DataHub）
优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `search_funds`：基金筛选（qa_only，当前仅支持 question 走 ext_finance_mcp 问答）
- `get_fund_detail`：获取单只公募基金净值、档案、分红或已披露持仓（eastmoney_fund）
- `get_fund_info`：获取基金基本档案、管理人/托管人与费率结构（eastmoney_fund 或 question 问答）
- `get_fund_kline`：获取基金日线或历史净值走势（eastmoney_fund，支持 6 位基金代码）
- `get_fund_quote`：获取基金最新净值快照（eastmoney_fund，支持 6 位基金代码）
- `get_fund_financials`：获取基金单位净值、累计净值与分红拆分记录（eastmoney_fund 或 question 问答）
- `get_fund_holdings`：获取基金定期披露的重仓股票与持仓明细（eastmoney_fund 或 question 问答）
- `get_fund_performance`：基金业绩与排名（qa_only，当前仅支持 question 走 ext_finance_mcp 问答）
- `get_fund_holders`：基金持有人户数与份额结构（qa_only，当前仅支持 question 走 ext_finance_mcp 问答）
- `get_fund_company_info`：基金管理公司档案与管理规模（qa_only，当前仅支持 question 走 ext_finance_mcp 问答）
