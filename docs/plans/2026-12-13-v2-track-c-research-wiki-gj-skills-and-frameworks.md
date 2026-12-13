# Track C 任务书：防雪崩知识图谱、国金路演全套资产改写、逻辑模块活图表与 ExcelRelay 底稿（M4）

> **隶属总控**：[V2 多窗口并行总控调度书](./2026-12-13-v2-master-orchestration-index.md) · [V2 完整蓝图](./2026-12-13-a-share-pit-research-v2-continuation-plan.md)  
> **并行波次**：Wave 1 立即启动 `Phase C1`（零阻塞）→ `M1` 合入后推进 `Phase C2`  
> **专属文件边界**：`app/research_web/llm_wiki/`、`app/research_web/research_skills/`、`app/research_web/frameworks/`、`app/research_web/finboard/`、`app/research_web/model_updater/`、`research_engine/knowledge/`、外置盘 `/Volumes/WorkDisk/Data/RWB/research-wiki/`

---

## 一、核心目标
1. 建成一套**永不爆盘、不会更新雪崩、改分类零断链、能忠实记录逻辑随时间演变（Era 链）**的投研实战知识图谱 `research-wiki`；
2. 把前序窗口 [国金金工 MCP 接入与 Skills 改造](./2026-12-13-v2-master-orchestration-index.md) 留下的全部路演资产（19 个 zip 分包 + PPTX 4 大报告 Skill + 微信/文件自动导入思路）**全量审查改写为消费你自有底层仓的透明资产**；
3. 将 1,896 份本地 PDF 研报及增量研报里的**核心图表反哺激活 RWB「逻辑模块（`frameworks/` + `finboard/`）」**，并打通 **Wind + `ExcelRelayClient`** 投研底稿模板库与 **小红书 157 博主红黑打假榜**。

---

## 二、Phase C1（Wave 1 零阻塞立即启动）

- **`V2-3.1` 落地 `research-wiki` 防雪崩、可重构知识图谱内核**
  - 复用升级 [app/research_web/llm_wiki/vault.py](../../app/research_web/llm_wiki/vault.py) 与 [app/research_web/research_skills/kb_classify.py](../../app/research_web/research_skills/kb_classify.py)：
    - **1 个统一大图谱 + 最多 2 层浅目录**（`00-intake/`、`01-macro/`、`02-strategy/`、`03-industries/`、`04-themes/`、`05-companies/`、`06-methodology/`）；
    - **全局稳定短 ID（`node_id`）+ YAML 多维分类**（链接绝不写死路径，重分类只改 1 行 YAML 零断链）；
    - **双区结构 + 逻辑范式演变链**：上半区 `Current Active Thesis` + 下半区只追加的 `Thesis Evolution Ledger（Era 卡片）` + 4 选 1 变更路由（`Reinforce` / `Marginal_Delta` / `Regime_Shift` 自动打 `Snapshot` / `Falsified`）；
    - **防雪崩写入机制**：`00-intake` 统一收件 → L0/L1 原子化拆条（唯一哈希 `atom_id` 幂等锁）→ **严格 1-Hop 单跳写入叶子页** + 周度 **单向 DAG 汇总**（`公司 → 二级行业 → 一级行业 → 主题/策略`）；
    - **双轨秒查索引**：1 秒自动构建 `wiki_index.sqlite`（元数据关系边 + FTS5 全文倒排），支持万页级 5ms 精准检索。
- **`V2-3.2` 国金 19 个 zip 分包全量逐项审查评测 & 核心解析器改造**
  - 对 `/Users/leon/.t3/userdata/attachments/6b939913-f430-4651-a4ef-7d55beab1c70-192fbba0-252e-414e-a393-8739140dbd60-zip.zip` 内全部 19 个子包出具《逐项质量评审与改造方案》（保留改造 / 吸收重写 / 废弃）；
  - 重点把 **`mineru-pdf-extractor`**（高精度表格+切图）与 **`tencent-meeting-minutes`**（纪要结构化）改造接入 `00-intake/`；绝不照搬违规爬虫，仅提炼字段结构。
- **`V2-3.5a` 1,896 份本地 PDF 研报 L0 批量转档与去重索引**
  - 用 L0 零 Token 流水线将 `/Volumes/WorkDisk/Data/RWB/crawlers-zq-archive-20261127` 中 1,896 份 PDF 批量转为衍生 Markdown + 表格 CSV + 图表切图，生成轻量 `00-intake/sources/` 溯源卡与价值分级队列（过滤简评、聚焦深度与金工/周期专题），不重复囤积原始 PDF。

---

## 三、Phase C2（`M1` 合入后推进，接通统一数据仓）

- **`V2-3.2b` 9 个已落骨架全面改接选项 A 统一仓**：`announcements_lhb`、`wyckoff`、`finboard`、`gj-framedistill`、`model_updater`、`investment_masters` 等全部改读统一 DataHub 本地仓与 `research-wiki`。
- **`V2-3.3` PPTX 4 大高频分析报告 Skill 透明重写**：对照国金 PPTX S09–S12 章节框架，用你自己的统一仓与知识库重写 **ETF/指数投价报告**、**基金 6 模块深度分析**、**个股 7 章深度复盘（`stock-review`）**、**业绩点评（`earnings-comment`）**，接入能力中心与 `/mcp/harness`。
- **`V2-3.4` 多入口自动摄入管道（热文件夹 + 微信/飞书 Bot）**：建立本机热文件夹监听 + 微信/飞书合法导出文件自动触发通道，文件投入即进入 `00-intake/` → 去噪拆条 → 1-Hop 更新叶子页并记 `dispatch-log.md`（具体微信/飞书入口开工前与用户确认）。
- **`V2-3.5b` 高价值深度研报逻辑链与图表四要素解构**：按 L0/L1/L2 分级算力预算解构核心研报逻辑与图表（横纵轴 / 底层 DataHub 或 Wind 字段 / 因果领先滞后 / 失效条件），写入 `research-wiki` 与 `chart_specs/`（LLM 精读粒度开工前与用户确认）。
- **`V2-3.6` 活图表反哺升级 RWB「逻辑模块（`frameworks/` + `finboard/`）」**：将验真有效的图表规格 `chart_spec.json` 接入 [app/research_web/frameworks/](../../app/research_web/frameworks) 与 [app/research_web/finboard/](../../app/research_web/finboard)，替换升级现有 ~10 个静态 HTML，由统一本地仓自动更新。
- **`V2-3.7` Wind 插件 + `ExcelRelayClient` 标准化投研底稿模板库**：复用 [app/research_web/model_updater/updater.py](../../app/research_web/model_updater/updater.py)，沉淀公司三表预测、行业供需平衡、宏观指标与图表复现标准 Excel 模板，支持公式审计配平 + `ExcelRelayClient(refresh_wind=True)` 刷新重算并反哺回写知识库。
- **`V2-3.8` 小红书 157 博主 / 3,228 帖 / 3,323 claims 逐博主打假红黑榜**：修复 `published_raw` 日期、隔离无日期帖与 20 个 `crawl_gap` 月，输出 157 博主真实 PIT 胜率红黑榜与常见流派战法打假卡，写入 `06-methodology/xhs-audit/`。

---

## 四、验收标准
- `research-wiki` 通过：1-Hop 防循环单测、YAML 改分类零断链单测、Era 范式切换自动生成 `Snapshot` 单测、万页级 `wiki_index.sqlite` FTS5 毫秒查询验证。
- 国金 19 分包评审报告完整、4 大报告 Skill 与逻辑模块活图表上线可运行、小红书红黑榜严格标注信源分级与 `crawl_gap`。
