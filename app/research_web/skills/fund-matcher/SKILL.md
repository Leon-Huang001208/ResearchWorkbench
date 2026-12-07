---
name: fund-matcher
description: 按用户明确的基金类别、目标指标与权重，对已提供候选基金做确定性距离排序。
---
# 基金匹配

运行 `scripts/calculate.py <relative-input.json>`。本能力只比较输入中同类别基金，使用透明的加权归一化绝对距离生成 0–100 匹配分数；分数是 research signal，不是收益预测或交易建议。

输入必须严格匹配 `references/input-schema.json`：样本是最多 50 只候选基金；截止日、候选指标截止日、provider、mapping/version、百分比/年/分数单位及不适用复权口径均须明确。输入文件只能是当前工作目录下的安全相对 JSON；所有数值与派生算术必须有限，完整 UTF-8 输出不超过 64 KiB且成功 stdout 无换行，超限返回完整 `workload_too_large`/`reduce_scope`。

解释条件：仅在同一基金类别、相同指标定义与同一截止口径下比较。反例是费用更低但回撤/波动口径不同的基金，不能凭综合分替代分项判断。失效条件包括基金策略变更、指标样本期不同、幸存者偏差、缺失候选或来源日期晚于截止日。样本、截止日、参数和限制均保留在结果；

## 规范数据工具（DataHub）
本技能支持 **双模式执行**：
1. **在线拉数 + 确定性计算**：优先通过下方当前 Runtime 已暴露的规范 DataHub 工具获取原始序列/持仓/估值数据，核对日期、币种、复权及口径后整理为符合 `references/input-schema.json` 的输入 JSON（`provider="user_input"`），再运行 `scripts/calculate.py` 输出可复现结果。
2. **本地结构化文件直算**：用户已上传符合契约的 JSON/数据文件时，直接校验口径并执行 `scripts/calculate.py`。

优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `search_funds`：基金筛选（qa_only，当前仅支持 question 走 ext_finance_mcp 问答）
- `get_fund_detail`：获取单只公募基金净值、档案、分红或已披露持仓（eastmoney_fund）
- `get_fund_info`：获取基金基本档案、管理人/托管人与费率结构（eastmoney_fund 或 question 问答）
- `get_fund_performance`：基金业绩与排名（qa_only，当前仅支持 question 走 ext_finance_mcp 问答）
- `get_fund_kline`：获取基金日线或历史净值走势（eastmoney_fund，支持 6 位基金代码）
