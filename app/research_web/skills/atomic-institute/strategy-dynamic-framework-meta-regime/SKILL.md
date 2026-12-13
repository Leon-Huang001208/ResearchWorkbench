---
name: strategy-dynamic-framework-meta-regime
description: 每日/每周诊断大盘土壤（牛/震荡/熊、电风扇速度、泡沫温度、风格跷跷板），自动输出激活顺风框架权重与红灯强制休眠清单。
---

# Meta-Regime 动态常胜框架调度器

- **所属研究所分组**：`strategy`
- **分类标签**：研究框架
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **操作细则与边界**：详见 [playbook.md](references/playbook.md)

## Meta-Regime 动态常胜框架调度器 执行协议
- **核心定位**：每日/每周诊断大盘土壤（牛/震荡/熊、电风扇速度、泡沫温度、风格跷跷板），自动输出激活顺风框架权重与红灯强制休眠清单。
- **硬风控约束**：所有股票标的必须先过 `veto_flags_daily` 五大排雷硬红线（触发即 0% 仓位），策略结论必须附带适用土壤与证伪条件。
- **时间因果铁律**：严格遵循 `available_at <= T`，拒绝事后数据穿越。
