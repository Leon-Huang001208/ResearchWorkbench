---
name: portfolio-benchmark-deviation
description: 依据已提供组合与基准持仓，计算行业权重差及市值、估值、增速的基准标准差偏离。
---
# 组合基准偏离

运行 `scripts/calculate.py <relative-input.json>`。复写公式口径为：组合/基准分别归一化权重；行业偏离为两者行业权重差；市值、PE TTM、净利润同比增速用加权均值之差除以基准证券的非加权样本标准差。

样本限定每侧最多 50 个证券；parameters 必须显式给出报告截止期、因子截止日期和行业映射版本，每条记录也必须显式携带与顶层完全相同的 `report_period`、`factor_date` 和 `industry_mapping_version`。同一 canonical `asset_id` 在组合与基准中必须映射到完全一致的行业、因子值和上述三个截止口径，任一混合值固定返回 `data_not_equivalent`。全部记录必须属于同一快照且日期等于因子日期。转换后每行 `0 < weight <= 1`、每侧总权重不超过 1，不支持隐式杠杆。基准样本少于 2 或标准差为 0 时失败关闭，不以 0 代替。仅读取安全相对 JSON，不读取或执行 Excel/VBA/公式；完整 UTF-8 输出上限 64 KiB且成功 stdout 无换行。

解释条件：指标必须同日、同报告期与同口径。反例是 PE 为负或极端值造成标准差放大，z-score 低不代表经济偏离小；不同持仓日不能混成一个组合。失效条件包括行业映射版本变化、基准成分滞后、报告期错位、因子缺失/替换、总权重超过 100% 和样本分散度为零。结果仅为 research signal，不构成交易建议。

## 规范数据工具（DataHub）
本技能支持 **双模式执行**：
1. **在线拉数 + 确定性计算**：优先通过下方当前 Runtime 已暴露的规范 DataHub 工具获取原始序列/持仓/估值数据，核对日期、币种、复权及口径后整理为符合 `references/input-schema.json` 的输入 JSON（`provider="user_input"`），再运行 `scripts/calculate.py` 输出可复现结果。
2. **本地结构化文件直算**：用户已上传符合契约的 JSON/数据文件时，直接校验口径并执行 `scripts/calculate.py`。

优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `get_index_constituents` 查询获授权的指数成分。核对成分有效日、分页完整性及权重单位。缺少历史权重时停止相关计算，不以等权、当前成分或板块成员替代。
- `get_index_profile`：获取东财行业/概念板块列表及成分股（board_id）
- `get_stock_quote`：获取指定股票的截面行情与估值指标（支持 windcode+indexes 或 assets+fields）
- `get_stock_financials`：获取 A 股、港股和美股财务报表与多期指标。港美股每次限一张表，periods 用 1–20 的整数。东财主要财务指标分页限沪深 A 股
- `get_industry_classification`：获取采用新浪分类的沪深行业分组原生列表
- `query_database_table`：受严格参数校验约束的只读单表/库表结构查询或已配置外部结构化取数
