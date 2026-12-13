---
name: macro-liquidity-ipo-drain-monitor
description: 跟踪 M1-M2 剪刀差、社融脉冲、中美利差、IPO/再融资抽血与南向资金分流，严守月度官方发布滞后（DQ5_MACRO_LAG）。
---

# 宏观流动性、社融与 IPO 抽血监测

- **所属研究所分组**：`macro`
- **分类标签**：宏观与资产
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **操作细则与边界**：详见 [playbook.md](references/playbook.md)

## 宏观流动性、社融与 IPO 抽血监测 执行协议
- **核心定位**：跟踪 M1-M2 剪刀差、社融脉冲、中美利差、IPO/再融资抽血与南向资金分流，严守月度官方发布滞后（DQ5_MACRO_LAG）。
- **硬风控约束**：所有股票标的必须先过 `veto_flags_daily` 五大排雷硬红线（触发即 0% 仓位），策略结论必须附带适用土壤与证伪条件。
- **时间因果铁律**：严格遵循 `available_at <= T`，拒绝事后数据穿越。
