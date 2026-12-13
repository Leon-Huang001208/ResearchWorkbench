---
name: indicator-ema-expma
description: 纯粹从 EXPMA 金叉/死叉与快慢线斜率过滤震荡假突破并跟踪机构趋势段。
---

# EXPMA(12,50) 指数平滑均线实证

- **所属研究所分组**：`quant`
- **分类标签**：量化研究
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **操作细则与边界**：详见 [playbook.md](references/playbook.md)

## EXPMA(12,50) 指数平滑均线实证 原子化执行标准
- **单一职责原则**：本 Skill 仅输出 `indicator-ema-expma` 自身严格 PIT 口径的计算信号、历史胜率边界与失真盲区，严禁越权替代基本面或宏观裁决。
- **牛熊钝化防线**：强趋势主升期严禁仅凭超买机械卖飞；熊市主跌期严禁仅凭超卖/底背离盲目接飞刀。
- **与 F5 对齐**：参数 1:1 复刻 RWB 资产页 F5 副图口径，输入序列仅读取 `close_qfq` 严格因果窗口。
