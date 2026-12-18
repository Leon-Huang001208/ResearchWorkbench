---
name: factor-database-research
description: 基于用户本机配置的只读数据库快照开展可复现因子研究。Use when 用户要求查询因子库、提取单表数据、分组回测或核对数据库结构。
---

# 因子库研究

1. 先调用 `query_database_table`（传入 `database`、`table` 参数），按数据库、表、列三级确认真实标识；不得猜测库表列名，也不得请求原始 SQL。
2. 只用 `query_database_table` 提交显式数据库、表、列、过滤、排序和分页参数。不能用 JOIN、子查询、聚合、表达式、存储过程或写操作绕过 DataHub。
3. 读取工具返回的 `manifest_json` 和 `inputs/datasets/<dataset_id>/manifest.json`，核对 `dataset_id`、`manifest_sha256`、查询参数、行数、状态、字段和 limitations。若出现 `tls_certificate_unverified`，在结论中明确披露。
4. 复杂清洗、分组与统计只对本会话快照调用 `research_run_script`；脚本不得联网或直连数据库。记录数据集哈希、样本筛选、缺失值处理和可复现参数。
5. 数据不足、权限不安全、凭据库不可用或来源未重启物化时停止取数，报告受限原因，不猜测、不更换数据源。

BP 十分位示例见 `examples/bp_decile.md`。

## 规范数据工具（DataHub）
优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `query_database_table`：受严格参数校验约束的只读单表/库表结构查询或已配置外部结构化取数
- `get_stock_kline`：获取单只股票日线。沪深 A 股历史日线支持 none/qfq/hfq，另有新浪、腾讯近端样本。北交所用 920xxx.BJ，按来源核实复权。港股（00700.HK）和美股（AAPL.US）仅支持 history 不复权日线
- `get_stock_financials`：获取 A 股、港股和美股财务报表与多期指标。港美股每次限一张表，periods 用 1–20 的整数。东财主要财务指标分页限沪深 A 股
- `get_stock_quote`：获取指定股票的截面行情与估值指标（支持 windcode+indexes 或 assets+fields）
- `get_stock_risk_metrics`：获取股票波动率、回撤、Beta 等风险度量
- `get_trading_calendar`：查询 CN 权威已发布开闭市交易日历
