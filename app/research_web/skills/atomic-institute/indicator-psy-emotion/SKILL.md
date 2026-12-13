---
name: indicator-psy-emotion
description: 纯粹从 PSY 心理线极高（>=75）与极低（<=25）定位短期群体情绪过热或冰点。
---

# PSY(12,6) 心理线情绪纯视角实证

- **所属研究所分组**：`quant`
- **分类标签**：量化研究
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **操作细则与边界**：详见 [playbook.md](references/playbook.md)

## PSY(12,6) 心理线情绪纯视角实证 原子化执行标准
- **单一职责原则**：本 Skill 仅输出 `indicator-psy-emotion` 自身严格 PIT 口径的计算信号、历史胜率边界与失真盲区，严禁越权替代基本面或宏观裁决。
- **牛熊钝化防线**：强趋势主升期严禁仅凭超买机械卖飞；熊市主跌期严禁仅凭超卖/底背离盲目接飞刀。
- **与 F5 对齐**：参数 1:1 复刻 RWB 资产页 F5 副图口径，输入序列仅读取 `close_qfq` 严格因果窗口。
