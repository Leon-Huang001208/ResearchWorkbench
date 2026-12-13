# Track A 任务书：统一 DataHub 标准数值仓、读穿闭环与全市场 5,584 股四维补全（M1 + M3）

> **隶属总控**：[V2 多窗口并行总控调度书](./2026-12-13-v2-master-orchestration-index.md) · [V2 完整蓝图](./2026-12-13-a-share-pit-research-v2-continuation-plan.md)  
> **并行波次**：Wave 1 启动 `Phase A1（M1）`（零阻塞）→ 合入 `master` 后继续 `Phase A2（M3）`  
> **专属文件边界**：`research_engine/ingest/`、`research_engine/attribution/`、`app/research_web/local_store/`、`app/research_web/datahub/`、外置盘 `/Volumes/WorkDisk/Data/RWB/a_share_research_lake/`

---

## 一、核心目标
把分散的本地数据仓收口为 **选项 A 单一事实源**，让 RWB 前端、`/mcp/harness` 与离线量化研究全部通过 DataHub 读穿共享同一套机构级标准底盘，并将 5,584 只在市 A 股从「纯日线」升级为「行情 + PIT 财务估值 + 股东/国家队 + 一致预期/两融 + 60+ 宏观/产业高频 + 排雷一票否决」完整四维底盘。

---

## 二、Phase A1（M1：统一底座、DQ 防毒门与读穿闭环 — Wave 1 立即启动）

### 4 条一次锁死的防返工底线
1. 统一规范代码：`000001.SZ` / `600519.SH` / `920000.BJ` / `00700.HK` / `AAPL.US` / `801010.SI` / `AU0.FUT`。
2. **日线不复权 OHLCV 与独立 `adjustment_factors` 彻底分表**（动态算前/后复权，根除除权破坏增量）。
3. **K 线分层**：`bars_daily_raw` 全市场全历史落库；`bars_minute_raw` 仅做近窗口按需热缓存与重点池增量。
4. **实体表与 DataHub 工具适配层解耦**：19 张标准实体表 + 6 张治理表（`data_catalog` / `sync_runs` / `sync_watermarks` / `sync_checkpoints` / `sync_gaps` / `raw_originals`）+ `dq_quarantine` 防毒隔离表；非行情表强制 `business_date + available_at + pit_basis`（5 级 PIT 口径）。

### 原子工作包
- **`V2-0.1` 统一标准 Schema + DQ Firewall（6 项硬校验）**：
  - 建表与迁移脚本：`research_engine/ingest/lake_store.py`、`research_engine/ingest/dq_firewall.py`。
  - DQ 6 项硬拦截：价格/量额合法性、非除权日复权因子突跳检测、分板块涨跌幅越界检测、财报元/万元量级突变（>100x）拦截、月度宏观披露滞后日校验、主键与交易日历缺口对账。
- **`V2-0.2` 既有 1,771 万行日线无损迁移**：
  - 将现有 5,584 股日线与 20.4 万行龙虎榜无损迁入新标准表与 ZSTD Parquet + DuckDB 视图；抽样核对动态前复权与原值误差 `< 1e-8`。
- **`V2-0.3` DataHub `LocalDataReader` 读穿挂载**：
  - 接入 [app/research_web/local_store/reader.py](../../app/research_web/local_store/reader.py) 与 [app/research_web/datahub/__init__.py](../../app/research_web/datahub/__init__.py)：历史窗口毫秒直读本地、当日/缺口按 `trading_calendar` 仅向上游补拉拼接、`get_stock_quote` 与 `refresh=True` 强制直连上游。
- **`V2-0.4` 10 股端到端真增量闭环实测**：
  - 选取 10 只代表股（含刚除权、刚发财报、北交/ST/双创）真实跑通「收盘增量拉数 → DQ 拦截演练 → `sync_gaps` 自动回补 → 复权更新 → 增量特征/形态刷新 → 原子发布 → F9 与 `/mcp/harness` 实时读到新交易日」，全绿后提交 PR 合并并部署上线。

---

## 三、Phase A2（M3：全市场 5,584 股四维数据补全与排雷门 — Wave 2）

- **`V2-1.1` 全市场 PIT 财报、业绩预告与分红**：BaoStock 断点续传 + 北交补源，将 `financial_records_pit` 从 46 股补全至全市场（≥98% 沪深 + 北交），100% 强制真实 `pubDate` PIT 与 DQ 量级检查。
- **`V2-1.2` 全市场股东户数与十大流通股东（国家队/社保/公募/北向）**：AKShare 去代理礼貌限速补全全部在市股历史季度，自动打标汇金/证金/社保/养老/北向/公募持仓变化与筹码集中度。
- **`V2-1.3` 商业数据源受管入湖（需用户只读 PAT）**：经 `/mcp/harness` 合法拉取 Wind/天软/国盛/华源的历史分析师一致预期（EPS/营收/目标价上修下修）、Barra CNE6 风格收益、两融、解禁减持回购、可转债及国盛行业赔率/趋势/拥挤度；绝不绕过 OS Keychain，早年无记录年份诚实标 `证据缺失`。
- **`V2-1.4` 60+ 宏观流动性、抽血账本与产业高频现货库**：将 `macro_series_pit` 从 12 条扩充至 60+ 条（社融/M1-M2/PPI-CPI/国债期限利差/居民存款/IPO 抽血事件/港股南向/央行月度购金/生猪与能繁母猪/鸡蛋/DRAM & NAND/北美云厂 CapEx/航运运价/金属能源现货），月度数据全加统计局/央行发布滞后偏移。
- **`V2-1.5` 四维联合归因 2.0 + 重大事件轴 + 排雷一票否决门（Hard Veto）**：
  - 全市场 51.1 万段波段重跑四维归因；专项产出「同赛道一致预期上修却分化暴跌 vs 创出新高」定量判别树；
  - 上线 `veto_flags_daily`（面值退市风险、立案调查/造假、高比例质押爆仓、审计非标、流动性枯竭），命中即强制一票否决（0 仓位）。

---

## 四、验收标准
- M1 交付门：DQ 单测 + 动态复权 `<1e-8` + DataHub 读穿回归 + 10 股真增量闭环报告 + GitHub Actions 全绿。
- M3 交付门：`financial_records_pit` 与 `holders_events_pit` 覆盖全市场、`macro_series_pit >= 60`、排雷门与四维归因 2.0 通过 PIT 截断不变性门禁。
