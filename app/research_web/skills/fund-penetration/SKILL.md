---
name: fund-penetration
description: 对已提供的基金层级持仓做有界穿透，统一权重单位、检测循环并聚合重复暴露。
---
# 基金持仓穿透

运行 `scripts/calculate.py <relative-input.json>`。逐层相乘父子权重，将 percent/decimal 显式转换为 decimal，重复边和重复叶子路径确定性聚合；所有受理边必须属于同一个完整持仓快照，混合日期返回 `data_not_equivalent`，只在该快照内合并重复边。任一输入子图检测到循环、矛盾类型或权重和超过 100% 时失败关闭。

样本最多 5,000 条披露边，最大层级 20；每个 owner 的 1,000 行上限按聚合前的原始受理行计数。循环以全图拓扑检查失败关闭；合法 DAG 按深度动态聚合到达权重、路径数和日期，再展开下一层，因此汇合路径不会指数重复遍历，同时保持重复叶子路径计数。截止日、持仓披露日、provider、mapping/version、权重单位与不适用复权均严格验证。未披露下一层的基金保留为 terminal fund exposure，达到最大层级时结果 partial 并披露限制。安全相对 JSON loader、有限数算术、64 KiB 完整输出与无换行 stdout 复用 `cpu_bounded_v1`。

解释条件：结果只代表输入披露层级和单一快照时点。反例是同一底层证券经两只子基金重复持有，必须聚合而不能按行展示为独立风险；另一反例是把不同披露日边拼成完整树。失效条件包括披露滞后、循环或冲突关系、权重口径不明、层级超过上限和未披露持仓。结果仅为 research signal，不构成交易建议。

## 规范数据工具（DataHub）
本技能支持 **双模式执行**：
1. **在线拉数 + 确定性计算**：优先通过下方当前 Runtime 已暴露的规范 DataHub 工具获取原始序列/持仓/估值数据，核对日期、币种、复权及口径后整理为符合 `references/input-schema.json` 的输入 JSON（`provider="user_input"`），再运行 `scripts/calculate.py` 输出可复现结果。
2. **本地结构化文件直算**：用户已上传符合契约的 JSON/数据文件时，直接校验口径并执行 `scripts/calculate.py`。

优先使用以下规范工具（仅调用当前 Runtime 实际暴露且可用的工具；付费源未配置或字段缺失时如实标注缺口或改用用户提供材料，严禁编造数据）：
- `research_run_script`：在受控沙箱中执行确定性 Python 计算、校验与文件生成
- `get_fund_detail`：获取基金定期披露的重仓股票与持仓明细（eastmoney_fund）
- `get_fund_detail`：获取单只公募基金净值、档案、分红或已披露持仓（eastmoney_fund）
- `get_fund_detail`：获取基金基本档案、管理人/托管人与费率结构（eastmoney_fund）
- `search_assets`：按名称或代码检索沪深京、港股和美股。market 默认 CN，港股用 HK，美股用 US，同时查港股和美股用 ALL。查指数传 asset_type="index"，交易所与板块筛选仅限境内股票池
