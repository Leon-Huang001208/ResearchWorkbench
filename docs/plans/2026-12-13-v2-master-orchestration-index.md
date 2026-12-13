# V2 全链路投研系统与金融百科 — 多窗口并行总控调度书（Master Orchestration Index）

> **文档定位**：将原超长 [V2 完整蓝图](./2026-12-13-a-share-pit-research-v2-continuation-plan.md) 拆分为 **5 条职责边界清晰、文件互不踩脚的独立可执行轨道（Track A～E）**，支持多主窗口（独立 Git worktree）分波次并行推进、每轨独立验收合并上线。  
> **基线版本**：`master` `8df34336acb5299498761e4dd7dc11f7fcb1e696`（Mac mini 常驻已上线）  
> **创建日期**：2026-12-13

---

## 一、五条独立执行轨道总览（职责与文件边界完全隔离）

| 轨道 | 独立任务书 | 覆盖里程碑 | 专属代码 / 目录边界（防并行冲突） | 外部依赖 / 阻塞项 |
| :--- | :--- | :--- | :--- | :--- |
| **Track A**<br/>数据底座与四维补全 | [Track A 任务书](./2026-12-13-v2-track-a-datahub-warehouse-and-pit-backfill.md) | `M1` + `M3` | `research_engine/ingest/`、`app/research_web/local_store/`、`app/research_web/datahub/`、外置盘统一标准仓 | `M1` **零阻塞**；`M3.3` 商业源需用户只读 PAT |
| **Track B**<br/>RWB 能力中心与真机验收 | [Track B 任务书](./2026-12-13-v2-track-b-rwb-capabilities-resonance-and-qa.md) | `M2` | `app/research_web/capabilities/`、`ui_frontend/src/StockResonancePanel.tsx`、`ui/asset-f9-view.mjs`、`asset_routes.py` | 建议在 `M1` 合并后再合主线（避开 `architecture-map.json` 合并冲突）；真机联调需 1 个测试 PAT |
| **Track C**<br/>知识图谱、国金资产与活图表/Excel底稿 | [Track C 任务书](./2026-12-13-v2-track-c-research-wiki-gj-skills-and-frameworks.md) | `M4` | `app/research_web/llm_wiki/`、`research_skills/`、`frameworks/`、`finboard/`、`model_updater/`、外置盘 `research-wiki/` | `Phase C1`（国金 19 zip 评测 + `research-wiki` 内核 + 1,896 PDF L0 提取）**零阻塞可立即并行** |
| **Track D**<br/>日频量化因子、动态常胜框架与自动运维 | [Track D 任务书](./2026-12-13-v2-track-d-quant-factors-dynamic-frameworks-and-ops.md) | `M5` + `M6` | `research_engine/quant/`、`research_engine/frameworks/`、`app/research_web/quant_audit/`、`scripts/pit_lake_schedule.py` | 依赖 `Track A` 四维数据补全后跑全市场实证；`M6` 定时任务需用户明确授权 |
| **Track E**<br/>金融/经济/量化/AI 个人学习百科（全新独立） | [Track E 任务书](./2026-12-13-v2-track-e-finance-quant-encyclopedia-docs.md) | **独立持续迭代** | `docs/finance-encyclopedia/`（独立文档站 + 可检索静态阅读器） | **100% 零阻塞、零代码冲突，可立即独立开窗并行编写** |

---

## 二、三波次无冲突并行调度矩阵（Wave 1 → Wave 3）

```mermaid
flowchart LR
    subgraph W1["Wave 1 · 立即并行启动（3 个独立窗口 · 零文件冲突）"]
      A1["窗口 1 · Track A-P1<br/>M1 统一标准仓 + DQ防毒 + DataHub读穿 + 10股闭环"]
      C1["窗口 2 · Track C-P1<br/>国金19zip全量评测 + research-wiki防雪崩内核 + 1896 PDF L0提取"]
      E1["窗口 3 · Track E<br/>金融/经济/量化/AI 个人参考百科（6大板块首版 + 检索阅读站）"]
    end

    subgraph W2["Wave 2 · M1 合入 master 后并行（3 个窗口）"]
      A2["Track A-P2<br/>M3 5584股财报/股东/PAT商业源/60+宏观 + 排雷门"]
      B1["窗口 4 · Track B<br/>M2 17项Skill接能力中心UI + 7维共振 + F9/PAT真机验收"]
      C2["Track C-P2<br/>PPTX 4大报告重写 + 逻辑模块活图表 + ExcelRelay底稿 + 小红书红黑榜"]
    end

    subgraph W3["Wave 3 · M3 四维数据就绪后（1–2 个窗口）"]
      D1["窗口 5 · Track D-P1<br/>M5 日频因子货架 + 金工复现 + 8-15套动态常胜框架 + 31行业/百级Skill"]
      D2["Track D-P2<br/>M6 Mac mini分频自动运维(L0/L1/L2) + 衰减告警 + 主仓收口"]
    end

    A1 --> A2
    A1 --> B1
    A1 --> C2
    C1 --> C2
    A2 --> D1
    C2 --> D1
    B1 --> D1
    D1 --> D2
```

---

## 三、多窗口并行防冲突纪律（所有子窗口强制遵守）

1. **Git 隔离**：任何改动源码的窗口必须使用独立 Git worktree（从最新 `origin/master` 切出 `feat/v2-track-<x>`），严禁多窗口共用同一工作目录。
2. **共享治理文件串行合入**：涉及 `docs/architecture/research-web/architecture-map.json`、`docs/manual/api-reference.json`、`scripts/select_ci_pytest_shard.py`、`scripts/ci_scope.py` 的 PR，后合入者先 rebase 最新 `origin/master` 并重跑生成器脚本，绝不手改生成产物。
3. **外置盘目录互不重叠**：
   - Track A 写 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/`（受 `WorkDiskLock` 保护）；
   - Track C 写 `/Volumes/WorkDisk/Data/RWB/research-wiki/`；
   - Track E 仅写仓库内 `docs/finance-encyclopedia/`（及可选静态导出目录）。
4. **共同铁律**：全轨遵守第零号 PIT 铁律、凭据零绕过、`UI_STANDARDS.md` 零新增债、L0/L1/L2 算力漏斗与 `check_documentation_governance.mjs` 0 违规。
