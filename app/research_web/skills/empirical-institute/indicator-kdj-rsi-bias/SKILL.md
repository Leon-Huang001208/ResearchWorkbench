---
name: indicator-kdj-rsi-bias
description: 1:1 复刻 RWB F5 KDJ(9,3,3)、RSI(6,12,24) 与 BIAS(6,12,24) 参数，量化短线极值反抽与高位超买预警的牛熊边界。
---

# KDJ / RSI / BIAS 超买超卖摆动指标实证 Skill

- **所属研究所集群**：集群三 · 技术面·指标与筹码专员
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **实证统计更新**：2026-12-12T18:41:31+00:00（明细概率账本见 [empirical-stats.md](references/empirical-stats.md)）

## 纯视角研判清单
1. **震荡市高胜率反抽**：KDJ 低位金叉、RSI6 超卖与负乖离 BIAS 在非主跌震荡箱体中反弹胜率显著高于常态。
2. **强趋势钝化警告**：牛市主升浪中 KDJ/RSI6 长期 > 80 属强势钝化，不可机械卖飞；熊市阴跌中长期 < 20 属弱势钝化，不可机械抄底。
