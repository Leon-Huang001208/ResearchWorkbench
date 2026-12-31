# 全资产本地湖读穿缺口保全、多别名按日去重与指数上游官方兜底修复（2026-12-31）

## 交付范围与平台声明

- **宿主平台**：macOS（Mac mini 24GB），任务类型：缺陷修复（系统性热修复）及 macOS 本平台验证（不冒充 Windows/Linux 实机或跨平台 CI）。
- **分支与基线**：`fix/index-kline-local-readthrough-and-alias`（基于 `origin/master` `acc5c96d1`）。
- **核心修复**：
  1. **全资产盘中/尾部缺口保全（`local_readthrough_mixin.py`、`datahub/__init__.py`）**：`as_of is None` 且非 `refresh=True` 时，若单日未收盘尾部缺口补数未返回行，立即保留返回本地湖历史行并附加中文时效说明；若多日尾部缺口或仅本地湖标的（如 `801010.SI`）在全量上游亦空/失败时，回退保留已授权本地湖行，不返回空图。
  2. **多别名严格按日去重与全球指数日历修正（`unified_lake_reader.py`）**：对 `.SH ↔ .CSI`、`.SZ ↔ .CNI`、商品（`GC.CMX ↔ COMEXGC`）及 `bond_data`/`fund_data` 多候选查询按日期严格去重（精确匹配 `symbol == asset` 优先，严禁交叉 `H`/`N` 全收益）；同时修正 `global_index`（如 `SP500`/`HSI`）使用 US/HK 市场日历，消除海外休市日被误判为 A 股缺口。
  3. **全量 `.SH`/`.SZ` 指数上游官方接口兜底（`providers_akshare.py`）**：对新浪/东财返回帧先按 `[start_date, end_date]` 切片再判空，避免陈旧历史帧短路兜底；全面支持 `000xxx.SH`/`93xxxx.SH` 兜底中证官网、`399xxx.SZ` 兜底国证官网并保留请求 `asset` 标签。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"仅修复 UnifiedLakeReader 多别名去重与全球指数日历映射、DataHub 本地湖缺口保全回退及 AKShare 指数官方兜底切片逻辑，沿用既有 Broker 授权、PIT 边界、熔断器与快照契约，未新增路由、存储表或外部依赖。","diagrams":[]} -->
