---
name: portfolio-overlap
description: 对两个已提供组合的持仓权重归一化后计算确定性重合度与逐资产共同权重。
---
# 组合重合度

运行 `scripts/calculate.py <relative-input.json>`。先统一 percent/decimal，并要求转换后每行 `0 < weight <= 1`、每个组合总权重不超过 1；所有记录必须来自同一持仓快照，只在该快照内按组合和资产聚合重复行，再分别归一化。重合度固定为所有资产 `min(left_weight, right_weight)` 之和，不把杠杆隐式归一化掉。

样本最多 5,000 条，且两个组合都必须有正权重；快照截止日由输入 `as_of` 显式给出，所有记录必须与之相同。provider 必须与每个 dataset ref 一致，mapping/version、披露日期、权重单位与不适用复权口径严格一致，否则返回 `data_not_equivalent`。输入使用安全相对 loader，所有记录参与计算，完整 UTF-8 输出超过 64 KiB 时返回 `workload_too_large`/`reduce_scope`，成功 stdout 无换行。

解释条件：适用于同一资产身份映射和同一完整快照。反例是名称相似但身份不同的资产，不能模糊合并；跨日期持仓也不能聚合。失效条件包括份额日期错位、衍生品名义敞口未展开、空组合、负权重、总权重超过 100% 或资产身份映射变化。重合度仅为 research signal，不是交易建议；只有宿主可信登记器签名的独立对照 receipt 才能启用。

## 规范数据工具（DataHub）
本技能支持 **双模式执行**：
1. **在线拉数 + 确定性计算**：优先通过下方当前 Runtime 已暴露的规范 DataHub 工具获取原始序列/持仓/估值数据，核对日期、币种、复权及口径后整理为符合 `references/input-schema.json` 的输入 JSON（`provider="user_input"`），再运行 `scripts/calculate.py` 输出可复现结果。
2. **本地结构化文件直算**：用户已上传符合契约的 JSON/数据文件时，直接校验口径并执行 `scripts/calculate.py`。

优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `get_fund_detail`：获取基金定期披露的重仓股票与持仓明细（eastmoney_fund）
- `get_fund_detail`：获取单只公募基金净值、档案、分红或已披露持仓（eastmoney_fund）
- `query_database_table`：受严格参数校验约束的只读单表/库表结构查询或已配置外部结构化取数
- `search_assets`：按名称或代码检索沪深京、港股和美股。market 默认 CN，港股用 HK，美股用 US，同时查港股和美股用 ALL。查指数传 asset_type="index"，交易所与板块筛选仅限境内股票池
