---
id: encyclopedia_index
title: 金融、经济、量化与 AI 投研个人百科手册
category: index
difficulty: beginner
updated_at: "2026-12-13"
related_ids:
  - macro_gdp_cpi_ppi_scissors
  - sent_erp_style_seesaw
  - fund_valuation_multiples
  - ind_cycle_taxonomy_lead_lag
  - tech_f5_15_indicators
  - quant_factors_and_ic
---

# 金融、经济、量化与 AI 投研个人百科手册

> **定位与边界**：本手册是面向系统学习、日常速查与长期演进的「个人投研参考百科全书」，与动态追踪每日行情、研报与公司边际变化的 `research-wiki` **彻底物理隔离、零耦合**。所有词条均采用**统一 6 段体实用结构**（大白话与精确公式 / 实战阈值区 / 因果传导网与双向链接 / **逻辑随时代的演变账本** / 常见误区与踩坑反例 / **在 RWB 里的实操查看入口**），并严格对齐 [数据源清单](../DATA_SOURCES.md) 与 [DataHub 47 工具参考](../manual/pages/reference-datahub-tools.md)。

---

## 一、快速上手与 3 条推荐学习路线图

### 路线 A：宏观 → 跨资产 → 大类仓位配置（适合先建立全局观）
1. [GDP、CPI/PPI 与 PPI-CPI 剪刀差](./01-macro-and-monetary/gdp-cpi-ppi-scissors.md)（物价与利润分配）
2. [PMI、社融与信贷脉冲](./01-macro-and-monetary/pmi-and-credit-pulse.md)（经济与信用发令枪）
3. [利率锚与收益率曲线](./01-macro-and-monetary/rates-and-yield-curve.md) → [美联储周期、美元与 TGA 流动性](./01-macro-and-monetary/fed-usd-tga-liquidity.md)
4. [黄金持仓、央行购金与新范式](./01-macro-and-monetary/gold-and-central-banks.md) → [股债性价比 ERP 与风格跷跷板](./02-market-sentiment-and-risk/erp-and-style-seesaw.md) → [VIX、MOVE 与信用利差](./02-market-sentiment-and-risk/vix-move-and-credit-spreads.md)

### 路线 B：基本面排雷 → 行业周期 → 量价筹码买卖纪律（适合个股与行业实战）
1. [A 股财务排雷红线手册](./03-fundamentals-and-valuation/financial-minefields.md)（先学活下去，一票否决）
2. [核心估值倍数](./03-fundamentals-and-valuation/valuation-multiples.md) → [三表勾稽与自由现金流](./03-fundamentals-and-valuation/financial-statements-and-fcf.md) → [一致预期与预期差](./03-fundamentals-and-valuation/consensus-and-expectation-gap.md)
3. [周期分类与股价领先规律](./04-industry-cycles-and-commodities/cycle-taxonomy-and-lead-lag.md) → 按兴趣精读 [猪/蛋](./04-industry-cycles-and-commodities/agriculture-hog-and-egg.md) / [能源有色与锂](./04-industry-cycles-and-commodities/energy-metals-and-lithium.md) / [存储与 AI 算力](./04-industry-cycles-and-commodities/tech-semiconductor-and-ai.md)
4. [市场宽度与电风扇](./02-market-sentiment-and-risk/breadth-fan-and-bubbles.md) → [RWB F5 15 项指标](./05-technical-and-microstructure/f5-15-indicators-handbook.md) → [筹码峰与威科夫](./05-technical-and-microstructure/chip-distribution-and-wyckoff.md) → [42 形态与止损纪律](./05-technical-and-microstructure/patterns-expectancy-and-stops.md)

### 路线 C：日频多因子量化与 AI 投研工程（适合系统化策略构建）
1. [什么是因子与 IC / RankIC / ICIR](./06-quant-and-ai-investing/quant-factors-and-ic.md)
2. [动量反转与 Barra CNE6 风险模型](./06-quant-and-ai-investing/momentum-reversal-and-barra.md)
3. [回测陷阱与 quant_audit R1-R10](./06-quant-and-ai-investing/backtest-pitfalls-and-audit.md)（防过拟合与未来函数必修）
4. [Ridge 到 LightGBM / XGBoost 截面树模型](./06-quant-and-ai-investing/ml-trees-in-quant.md) → [深度学习、GNN 与 LLM 多 Agent 边界](./06-quant-and-ai-investing/deep-learning-and-llm-agents.md)

---

## 二、六大板块全量 26 篇词条检索目录

### 板块一：宏观经济与货币信用（`01-macro-and-monetary/` · 6 篇）

| 词条 | 难度 | 核心覆盖关键词 |
| :--- | :--- | :--- |
| [GDP、CPI/PPI 与 PPI-CPI 剪刀差](./01-macro-and-monetary/gdp-cpi-ppi-scissors.md) | 入门 | 名义/实际 GDP、YoY vs SA MoM、翘尾因素、核心通胀、中下游毛利率 |
| [PMI、社融与信贷脉冲（含 M1-M2 剪刀差）](./01-macro-and-monetary/pmi-and-credit-pulse.md) | 入门 | 制造业/服务业 PMI、社融结构、信贷脉冲、2025 M1 新口径、宽货币 vs 宽信用 |
| [利率锚与收益率曲线（LPR / DR007 / 中美 10Y-2Y）](./01-macro-and-monetary/rates-and-yield-curve.md) | 进阶 | 7D OMO / MLF / LPR / DR007、牛陡/熊陡/牛平/熊平、期限利差倒挂、中美利差 |
| [美联储周期、美元与 TGA 全球流动性](./01-macro-and-monetary/fed-usd-tga-liquidity.md) | 进阶 | 加息/降息两剧本、QE/QT、美元净流动性公式（Fed − TGA − ON RRP）、SOFR |
| [黄金持仓、央行购金与去美元化新范式](./01-macro-and-monetary/gold-and-central-banks.md) | 进阶 | SPDR GLD、COMEX 净多头、WGC 全球央行购金、2022 后与实际利率脱钩重定价 |
| [居民存款搬家、长线资金与 IPO 抽血账本](./01-macro-and-monetary/flows-deposits-and-ipo.md) | 进阶 | 居民定存 vs 非银存款、险资/社保/ETF 压舱石、IPO/再融资/减持 vs 分红回购 |

### 板块二：全球情绪、跨资产与市场微结构（`02-market-sentiment-and-risk/` · 4 篇）

| 词条 | 难度 | 核心覆盖关键词 |
| :--- | :--- | :--- |
| [VIX 恐慌指数、MOVE 债市波动率与高收益信用利差](./02-market-sentiment-and-risk/vix-move-and-credit-spreads.md) | 进阶 | VIX 期限倒挂、0DTE 压低效应、MOVE 抵押品风险、US HY OAS、OFR FSI / Citi RAI |
| [股债性价比 ERP、风格跷跷板与美港 A 三地制度差异](./02-market-sentiment-and-risk/erp-and-style-seesaw.md) | 入门 | `1/PE - 10Y` ERP、杠铃策略、大小盘/成长价值超额、美港 A 流动性与制度对比 |
| [市场宽度、电风扇轮动速度与泡沫五阶段](./02-market-sentiment-and-risk/breadth-fan-and-bubbles.md) | 进阶 | `pct_above_ma20`、连板高度、电风扇转速（0–100）、康波周期、明斯基时刻五阶段 |
| [筹码拥挤度、资金画像与负反馈踩踏死亡循环](./02-market-sentiment-and-risk/chips-crowding-and-stampede.md) | 进阶 | 行业成交占比 95% 分位、国家队/公募/外资/游资/量化画像、2024 微盘与赎回踩踏 |

### 板块三：财务分析、估值体系与排雷（`03-fundamentals-and-valuation/` · 4 篇）

| 词条 | 难度 | 核心覆盖关键词 |
| :--- | :--- | :--- |
| [核心估值倍数（PE / PB-ROE / PS / PEG / EV/EBITDA / 股息率）](./03-fundamentals-and-valuation/valuation-multiples.md) | 入门 | PE(静/TTM/Forward)、PB-ROE 恒等式、EV/EBITDA、分行业估值锚与周期低 PE 陷阱 |
| [三表勾稽、ROE 杜邦拆解与自由现金流（FCF）](./03-fundamentals-and-valuation/financial-statements-and-fcf.md) | 进阶 | 利润/资产负债/现金流勾稽、杜邦三因子、ROIC、净现比、CapEx 周期与印钞机切换 |
| [分析师一致预期、EPS 上修与「利好出尽/上修却暴跌」拆解](./03-fundamentals-and-valuation/consensus-and-expectation-gap.md) | 进阶 | 卖方一致预期 vs 买方暗线、SUE/PEAD 漂移、5 大「业绩上修却暴跌」原因 |
| [A 股财务排雷红线手册](./03-fundamentals-and-valuation/financial-minefields.md) | 入门 | 存贷双高、商誉压顶、高比例质押爆仓、非标审计、新「国九条」退市与一票否决 |

### 板块四：行业周期与大宗商品逻辑（`04-industry-cycles-and-commodities/` · 4 篇）

| 词条 | 难度 | 核心覆盖关键词 |
| :--- | :--- | :--- |
| [周期分类（库存/产能/技术）与股价领先现货规律](./04-industry-cycles-and-commodities/cycle-taxonomy-and-lead-lag.md) | 进阶 | 基钦库存四象限、朱格拉产能周期、渗透率 S 曲线、股价领先现货 3–9 月机理 |
| [猪周期（能繁母猪/猪粮比/出栏均重）与鸡蛋周期](./04-industry-cycles-and-commodities/agriculture-hog-and-egg.md) | 入门 | 10 个月生物学延迟、3,900 万头新基准、猪粮比、头均市值、二次育肥与蛋鸡周期 |
| [能源、有色与碳酸锂：成本曲线与供给约束定价](./04-industry-cycles-and-commodities/energy-metals-and-lithium.md) | 进阶 | 90% 分位现金成本曲线、原油/煤炭红利化/钢铁/铜 TC 与铜金比/碳酸锂成本阶梯 |
| [存储芯片、半导体设备、北美云厂 CapEx 与 AI 光模块周期](./04-industry-cycles-and-commodities/tech-semiconductor-and-ai.md) | 进阶 | DRAM/NAND 与 HBM 挤占、DOI 库存天数、四大云厂 CapEx 二阶导、800G/1.6T 光模块 |

### 板块五：技术指标、筹码与量价行为（`05-technical-and-microstructure/` · 3 篇）

| 词条 | 难度 | 核心覆盖关键词 |
| :--- | :--- | :--- |
| [RWB F5 全部 15 项技术指标与 6 条均线完全手册](./05-technical-and-microstructure/f5-15-indicators-handbook.md) | 入门 | MA(5–250)、MACD/BOLL/SAR/DMI、KDJ/RSI/WR/CCI/BIAS/ROC、VOL/OBV/VR/EMV、ATR 止损 |
| [筹码峰分布与威科夫（Wyckoff）吸筹/派发/弹簧结构](./05-technical-and-microstructure/chip-distribution-and-wyckoff.md) | 进阶 | `rwb-chip-turnover-1` 换手衰减模型、获利盘/套牢峰/集中度、威科夫三定律与 Spring |
| [42 形态概率真相、期望值公式与移动止盈止损纪律](./05-technical-and-microstructure/patterns-expectancy-and-stops.md) | 入门 | RWB 6 类 42 形态 PIT 实证、期望值公式、Triple-Barrier、1%–2% 仓位反推与移动止盈 |

### 板块六：量化投资与 AI / 深度学习投研（`06-quant-and-ai-investing/` · 5 篇）

| 词条 | 难度 | 核心覆盖关键词 |
| :--- | :--- | :--- |
| [什么是因子：预处理、IC / RankIC / ICIR、换手率与分层单调性](./06-quant-and-ai-investing/quant-factors-and-ic.md) | 进阶 | MAD 去极值、行业市值中性化、RankIC > 0.03 / ICIR > 0.5、10 组分层单调性与半衰期 |
| [动量 vs 反转逻辑、经典风格因子与 Barra CNE6 风险模型](./06-quant-and-ai-investing/momentum-reversal-and-barra.md) | 进阶 | A 股短期反转 vs 行业/盈利动量、价值/质量/成长/低波、Barra CNE6 九大风格与正交残差 |
| [回测陷阱与 quant_audit R1-R10 门禁](./06-quant-and-ai-investing/backtest-pitfalls-and-audit.md) | 进阶 | 未来函数、幸存者偏差、P-Hacking 过拟合、T+1/一字涨跌停、`OosReleaseGate` 单次释放锁 |
| [从线性回归/Ridge 到 LightGBM / XGBoost 截面树模型](./06-quant-and-ai-investing/ml-trees-in-quant.md) | 高阶 | Ridge 基线、GBDT 浅树强正则安全参数表、Purged Walk-Forward 隔离带、SHAP 归因体检 |
| [深度学习（LSTM/Transformer/GNN/RL）与 LLM 多 Agent 投研边界](./06-quant-and-ai-investing/deep-learning-and-llm-agents.md) | 高阶 | GRU/Transformer/GNN 产业链溢出、RL 执行边界、IC Loss、LLM 防时间穿越与 L0/L1/L2 漏斗 |

---

## 三、离线静态阅读站（Stage E2：一键构建与浏览器全文检索）

本目录自带零依赖静态阅读站构建脚本 [build_reader.mjs](./build_reader.mjs)，可将全部 26 篇词条 + 总览打包为单文件离线网页 `reader.html`（支持左侧分类树、顶部毫秒级全文检索、难度筛选、深浅色主题切换与跨词条双向跳转）：

```bash
# 重新生成离线静态阅读站（修改或新增词条后运行）
node docs/finance-encyclopedia/build_reader.mjs

# 在 macOS 默认浏览器中打开阅读
open docs/finance-encyclopedia/reader.html
```

---

## 四、持续迭代维护约定（Stage E3）

1. **新增词条**：按所属板块放入 `01–06` 目录，带标准 YAML frontmatter（`id` / `title` / `category` / `difficulty` / `updated_at` / `related_ids`）及完整 6 段体结构，同步补入本页目录表并重跑 `node docs/finance-encyclopedia/build_reader.mjs`。
2. **更新时代演变账本**：在实战或深度研报拆解中发现某指标/因子发生范式切换或钝化时，直接在对应词条第 4 节追加新时间段记录并更新 `updated_at`。
3. **合规检验**：每次修改后运行 `node scripts/check_documentation_governance.mjs --project .`，确保 **0 违规、0 断链**。
