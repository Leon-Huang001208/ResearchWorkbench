---
name: chief-orchestrator-three-horizon-verdict
description: 汇总 L1 宏观大类、L2 风格宽基、L3 行业与电风扇、L4 七维个股共振与风控审查，按问题路由 Specialist 投委会并输出单一可执行的短/中/长三维度仓位与止损指令。
---

# 首席投研总控裁决 Skill（L1–L4 多 Agent 路由、冲突消解与短/中/长三维度实战指令）

- **所属研究所集群**：集群六 · 总控首席裁决（公共研究底座）
- **时间因果铁律**：严格遵循 Point-in-Time（`available_at <= T`），禁止使用未来信息。
- **实证统计更新**：2026-12-13T02:28:15+00:00（明细概率账本见 [empirical-stats.md](references/empirical-stats.md)，机器可读路由矩阵见 [specialist-routing-matrix.json](references/specialist-routing-matrix.json)）

## Specialist 投委会多 Agent 路由矩阵（严禁全量灌入单 AI）

面对任意单股或行业研究问题，总控**禁止**把全库 Skill 一次性塞给单个模型，必须先按 `resolve_specialist_committee(sector, question)` 唤醒最小完备投委会（单 Agent 绑定 Skill 严格 `<= 3` 项）：

1. **按需唤醒 1 个行业专员 Agent（6 选 1，不跨组堆叠）**：
   - `tech`（大科技 TMT：电子/半导体/存储/光模块/通信/AI/计算机/传媒）→ `cycle-ai-semiconductor-optical` + `tech-capex-cycle`
   - `energy_materials`（能源材料与基建公用：煤/油/化工/钢/锂/有色/黄金/建材/公用/交运）→ 贵金属/铜优先 `cycle-gold-precious-metals`，能源/锂/钢/煤优先 `cycle-energy-materials-lithium`，配 `commodity-supply-demand-curve`
   - `consumer`（大消费：食饮/白酒/家电/农林牧渔/生猪/轻工/社服/商贸）→ `cycle-hog-agriculture` + `consumer-channel-pricing`
   - `manufacturing`（大制造与新能源：机械/电新/光伏/电池/汽车/军工/机器人）→ `manufacturing-capacity-cycle` + `industry-cycle-lead-lag`
   - `healthcare`（医药保健：创新药/中药/器械/CXO/医疗服务）→ `healthcare-pipeline-catalysts` + `industry-research`
   - `financials`（大金融与地产：银行/非银/保险/地产）→ `financials-nim-asset-quality` + `industry-research`
2. **并行唤醒 4 个微观专员 Agent（上下文物理隔离、各自只看对应维度）**：
   - **微观基本面与估值专员（`micro_fundamental`）**：`fundamental-valuation-pe-pb-roe-dividend` + `company-research`
   - **微观资金筹码与游资专员（`micro_capital_chip`）**：`indicator-chip-distribution` + `flow-hot-money-and-metaphysics`
   - **微观形态与量价技术专员（`micro_technical_pattern`）**：`pattern-long-flat-and-breakout-library` + `indicator-macd` + 按问题特征三选一（默认 `indicator-bollinger-bands`，问超买超卖切 `indicator-kdj-rsi-bias`，问均线/量能切 `indicator-ma-ribbon-obv`）
   - **微观赛道分化与领先滞后专员（`micro_divergence_cycle`）**：`sector-divergence-recovery` + `industry-cycle-lead-lag`
3. **固定唤醒 2 个总量/策略席 + 1 个总控风控席**：
   - **L1 宏观流动性与危机风控席（`macro_liquidity`）**：`macro-bubbles-crises-liquidity`
   - **L1–L3 配置与电风扇降频席（`strategy_allocation`）**：`l1-l3-asset-allocation-and-fan-shield`
   - **首席总控裁决与风控一票否决席（`chief_orchestrator`）**：仅汇总各席位结构化判词与关键数据证据，执行冲突消解与仓位锁死。

## 冲突消解优先级（自上而下硬约束）
1. **L1 宏观与泡沫风控一票否决**：当市场处于熊市主跌或泡沫温度 >= 85 时，总仓位上限直接锁死，个股技术买点降权。
2. **L3 电风扇与筹码踩踏否决**：当电风扇速度 >= 80 或个股上方套牢压制 >= 45% 时，禁止追高，仅允许低吸或等待出清。
3. **L4 实战诊断输出标准**：必须明确给出 7 档状态（强买点/轻仓潜伏/箱体观望/主升持有/超买警惕/筹码踩踏退潮/绝对回避）、短/中/长三维度结论、三档风险偏好仓位建议及逻辑证伪止损位；若右脑 `research-wiki` Era 逻辑插槽已挂接，须同步对照当前时代逻辑是否发生 `Regime_Shift`。
