---
name: pattern-vcp-volatility-contraction
description: 专注识别第二阶段多头趋势中的 VCP 波动率收敛（振幅与量能逐级递减）放量突破买点与失败止损边界。
---

# VCP 波动率逐级收敛突破实证

- **所属研究所分组**：`quant`
- **分类标签**：量化研究
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **操作细则与边界**：详见 [playbook.md](references/playbook.md)

## VCP 波动率逐级收敛突破实证 执行协议
- **核心定位**：专注识别第二阶段多头趋势中的 VCP 波动率收敛（振幅与量能逐级递减）放量突破买点与失败止损边界。
- **硬风控约束**：所有股票标的必须先过 `veto_flags_daily` 五大排雷硬红线（触发即 0% 仓位），策略结论必须附带适用土壤与证伪条件。
- **时间因果铁律**：严格遵循 `available_at <= T`，拒绝事后数据穿越。
