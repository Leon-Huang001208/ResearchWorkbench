---
name: quant-multifactor-ic-cne6-audit
description: 执行全市场横截面 IC/RankIC/ICIR、分层单调性、SW1+市值+CNE6 风格中性化及带空仓阴影净值检验，剔除伪 Alpha。
---

# 日周频多因子 IC 与 CNE6 中性化审计

- **所属研究所分组**：`quant`
- **分类标签**：因子研究
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **操作细则与边界**：详见 [playbook.md](references/playbook.md)

## 日周频多因子 IC 与 CNE6 中性化审计 执行协议
- **核心定位**：执行全市场横截面 IC/RankIC/ICIR、分层单调性、SW1+市值+CNE6 风格中性化及带空仓阴影净值检验，剔除伪 Alpha。
- **硬风控约束**：所有股票标的必须先过 `veto_flags_daily` 五大排雷硬红线（触发即 0% 仓位），策略结论必须附带适用土壤与证伪条件。
- **时间因果铁律**：严格遵循 `available_at <= T`，拒绝事后数据穿越。
