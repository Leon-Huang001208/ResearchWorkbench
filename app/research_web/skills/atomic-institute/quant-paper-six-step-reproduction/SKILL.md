---
name: quant-paper-six-step-reproduction
description: 按六步复现流水线（公式抽取→标准仓映射→IC/分层→CNE6 中性化→quant_audit R1-R10 门禁→上架/避坑库）独立复现金工研报与前沿论文。
---

# 金工研报与量化论文六步 PIT 复现

- **所属研究所分组**：`quant`
- **分类标签**：因子研究
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **操作细则与边界**：详见 [playbook.md](references/playbook.md)

## 金工研报与量化论文六步 PIT 复现 执行协议
- **核心定位**：按六步复现流水线（公式抽取→标准仓映射→IC/分层→CNE6 中性化→quant_audit R1-R10 门禁→上架/避坑库）独立复现金工研报与前沿论文。
- **硬风控约束**：所有股票标的必须先过 `veto_flags_daily` 五大排雷硬红线（触发即 0% 仓位），策略结论必须附带适用土壤与证伪条件。
- **时间因果铁律**：严格遵循 `available_at <= T`，拒绝事后数据穿越。
