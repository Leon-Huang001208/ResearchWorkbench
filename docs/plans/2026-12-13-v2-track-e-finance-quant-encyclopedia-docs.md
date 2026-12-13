# Track E 任务书：金融、经济、量化与 AI 投研个人百科手册（独立学习参考知识站）

> **隶属总控**：[V2 多窗口并行总控调度书](./2026-12-13-v2-master-orchestration-index.md)  
> **并行波次**：**Wave 1 立即独立并行启动（100% 零代码冲突、零数据仓阻塞）**  
> **独立定位**：与动态追踪每日行情/行业/公司边际变化的 `research-wiki` **彻底独立分离**！本手册面向用户本人**系统学习、日常随时查阅、长期持续迭代**，类似 ReadTheDocs / RWB 文档中心的「金融经济与量化 AI 投研百科全书」。  
> **专属目录边界**：`docs/finance-encyclopedia/`（Markdown 源文件 + 轻量导航索引 + 可选一键生成离线可检索静态 HTML 阅读站）

---

## 一、单篇词条标准结构（6 段体，拒绝教科书空话）

每一个指标、模型或概念独立成页（或按主题归组），强制写透以下 **6 个实用维度**，并带标准 YAML frontmatter（`id`, `category`, `difficulty`, `updated_at`, `related_ids`）：

1. **大白话解释 + 精确定义与公式**：30 秒听懂它到底在衡量什么，再给出严谨数学公式与口径差异（如同比 YoY vs 环比 MoM、季调 vs 未季调、TTM vs MRQ）。
2. **怎么读 & 实战阈值区**：高了代表什么、低了代表什么、拐点怎么看、不同市场的常见历史分位区间（例如 VIX < 15 / 20–30 / > 40；单因子 RankIC > 0.03、ICIR > 0.5 意味着什么）。
3. **与其他指标和资产的因果传导网**：用清晰箭头/Mermaid 讲透传导链（例如 `PPI-CPI 剪刀差 → 中下游毛利率 → 周期 vs 消费风格`、`美债实际利率 + 央行购金 → 黄金定价`、`社融/M1-M2 剪刀差 → 股市流动性`），并互链相关词条。
4. **逻辑随时代的演变账本（重点！）**：明确记录“以前这套逻辑怎么生效、近年来为什么发生钝化或范式切换”（如黄金与美债实际利率 2022 年后的脱钩重构、A 股壳价值与微盘逻辑在新“国九条”后的变化）。
5. **常见误区与踩坑反例**：把散户和卖方最容易用错的地方直接标红（如看单一低 PE 掉进价值陷阱、忽略财报公告日导致回测造假、混淆普通 IC 与行业中性化后纯 Alpha）。
6. **在 RWB 里的实操查看入口**：明确标出在你的 RWB / 本地数据仓 / DataHub 里对应哪个工具、数据表或界面可以直接查到它的实时与历史曲线。

---

## 二、六大知识板块目录规划（首版核心词条 + 持续增量扩充）

```text
docs/finance-encyclopedia/
├── README.md                          # 总入口、学习路线图与词条检索目录
├── 01-macro-and-monetary/             # 板块一：宏观经济与货币信用
│   ├── gdp-cpi-ppi-scissors.md        # GDP、CPI/PPI、同比 vs 环比、PPI-CPI 剪刀差、核心通胀
│   ├── pmi-and-credit-pulse.md        # 制造业/服务业 PMI、社融存量/增量、信贷脉冲、M1-M2 剪刀差
│   ├── rates-and-yield-curve.md       # LPR/MLF/DR007、中美 10Y/2Y 国债收益率、期限利差与倒挂
│   ├── fed-usd-tga-liquidity.md       # 美联储加息/降息周期、缩表/扩表、SOFR/ON RRP/TGA 与全球美元流动性
│   ├── gold-and-central-banks.md      # 黄金持仓（SPDR/COMEX）、全球央行购金、实际利率与去美元化新范式
│   └── flows-deposits-and-ipo.md      # 居民定期存款搬家、险资/社保/养老金流向、大型 IPO 抽血与流动性枯竭
├── 02-market-sentiment-and-risk/      # 板块二：全球情绪、跨资产与市场微结构
│   ├── vix-move-and-credit-spreads.md # VIX 恐慌指数、MOVE 债市波动率、高收益信用利差、OFR FSI / Citi RAI
│   ├── erp-and-style-seesaw.md        # 股债性价比 ERP、大小盘/成长价值跷跷板、美港A三地制度与流动性差异
│   ├── breadth-fan-and-bubbles.md     # 市场宽度、连板高度、电风扇轮动速度、康波/明斯基时刻与泡沫五阶段
│   └── chips-crowding-and-stampede.md # 筹码拥挤度、公募/外资/国家队/游资行为、负反馈踩踏死亡循环
├── 03-fundamentals-and-valuation/     # 板块三：财务分析、估值体系与排雷
│   ├── valuation-multiples.md         # PE(静/动/TTM)、PB、PB-ROE、PS、PEG、EV/EBITDA、股息率与适用行业
│   ├── financial-statements-and-fcf.md# 三表勾稽、ROE 杜邦拆解、经营现金流与自由现金流 FCF、资本开支周期
│   ├── consensus-and-expectation-gap.md# 分析师一致预期、EPS 上修/下修、预期差与“利好出尽/上修却暴跌”拆解
│   └── financial-minefields.md        # 财务排雷红线（存贷双高、应收/商誉、质押爆仓、非标审计、面值退市）
├── 04-industry-cycles-and-commodities/# 板块四：行业周期与大宗商品逻辑
│   ├── cycle-taxonomy-and-lead-lag.md # 库存周期/产能周期/技术周期叠加、股价为何领先现货几个月
│   ├── agriculture-hog-and-egg.md     # 猪周期（能繁母猪/猪粮比/出栏均重）与鸡蛋周期
│   ├── energy-metals-and-lithium.md   # 原油、煤炭、钢铁、铜金比、碳酸锂供需与成本曲线定价
│   └── tech-semiconductor-and-ai.md   # 存储芯片(DRAM/NAND)、半导体设备、北美云厂 CapEx 与 AI 光模块周期
├── 05-technical-and-microstructure/   # 板块五：技术指标、筹码与量价行为
│   ├── f5-15-indicators-handbook.md   # RWB F5 全部 15 项指标（MA/BOLL/MACD/KDJ/RSI/BIAS/OBV/ATR等）原理与盲区
│   ├── chip-distribution-and-wyckoff.md# 筹码峰分布（获利盘/套牢盘/平均成本）与威科夫吸筹/派发/弹簧
│   └── patterns-expectancy-and-stops.md# 42 形态概率真相、期望值公式（胜率×盈亏比）、移动止盈与止损纪律
└── 06-quant-and-ai-investing/         # 板块六：量化投资与 AI / 深度学习投研
    ├── quant-factors-and-ic.md        # 什么是因子、因子计算与标准化、IC / RankIC / ICIR / 换手率 / 分层单调性
    ├── momentum-reversal-and-barra.md # 动量 vs 反转逻辑、价值/质量/成长/低波因子、Barra CNE6 风险模型与中性化
    ├── backtest-pitfalls-and-audit.md # 未来函数、幸存者偏差、过拟合、样本外 OOS、T+1/滑点与 quant_audit R1-R10
    ├── ml-trees-in-quant.md           # 线性回归/Ridge 到 LightGBM / XGBoost 树模型在截面选股里的实战原理与调参坑
    └── deep-learning-and-llm-agents.md# 时序神经网络(LSTM/GRU/Transformer)、图神经网络(GNN 产业链)、强化学习与 LLM 多 Agent 投研边界
```

---

## 三、渐进式建设与持续迭代机制

1. **Stage E1（首版核心百科，Wave 1 立即交付）**：完成 `docs/finance-encyclopedia/` 目录骨架 + 全部 6 大板块 **25 篇核心长文词条**（把用户点名的 CPI/PPI 同比环比、黄金持仓、VIX、IC/RankIC/ICIR、动量反转、Barra、树模型、深度学习等全部写透）+ 词条间双向相对链接 + `README.md` 学习路径导航。
2. **Stage E2（可视化阅读站与全文检索）**：提供离线静态 HTML 构建脚本（风格对齐 RWB 文档中心：左侧分类树 + 顶部全文搜索 + 深浅色切换 + Mermaid 传导图渲染），支持一键在浏览器里舒适翻阅学习，也可挂接进 RWB 文档中心入口。
3. **Stage E3（与实战联动持续迭代）**：后续在 Track A–D 的实证与研报深拆中发现任何新指标（如新宏观指标、新金工因子、新 AI 模型架构）或既有逻辑发生时代变化，随时增量追加词条或更新对应词条的「时代演变账本」章节。

---

## 四、验收标准
- 全部 Markdown 严格通过 `node scripts/check_documentation_governance.mjs --project .`（0 违规、0 断链）；
- 每篇词条完整包含 6 段体结构（定义公式 / 阈值读法 / 因果传导 / 时代逻辑演变 / 常见误区 / RWB 查数入口），语言通俗清晰、拒绝堆砌晦涩黑话；
- 与 `research-wiki` 物理和职责完全分离，零耦合、可独立长期演进。
