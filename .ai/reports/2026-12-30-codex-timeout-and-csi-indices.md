# 2026-12-30 FinGPT Harness 600s 默认超时与 DataHub 中证全收益/申万指数打通

- 宿主平台：macOS（Mac mini），任务类型：功能修复
- 本平台验收范围：macOS 本地静态/文档/架构门禁、Python 自动化测试、中证官方与 WorkDisk 本地湖实测，以及适用 GitHub CI（`check` / `checks` / `Clean Web install (macos-15)`）；Windows / Linux 原生及对应平台 CI 保持 `NOT_RUN`。

## 变更摘要

1. **FinGPT 外置 Harness 默认单步超时由 150s 提升至 600s（`app/research_web/harness_registry/models.py`、`store.py`）**
   - 诊断生产 `8088` 中证红利深度研究超时失败，确认为 `BUILTIN_HARNESSES` 中 `builtin-codex` 等默认 `timeout_seconds=150` 覆盖了 `fingpt_harness` 600s 兜底值，导致超长上下文深度思考/汇总单步超过 150s 被 `codex.py` `readline()` 超时强杀。
   - 统一将所有 FinGPT CLI / external_dsh 内置底座默认 `timeout_seconds` 提升至 `600`，并将可配置上限放宽至 `1800`。
2. **中证全收益/价格指数（`.CSI`）、申万一级行业指数（`801xxx.SI`）与北证指数（`899xxx.BJ`）打通（`task_contracts.py`、`providers_akshare.py`、`local_store/reader.py`）**
   - 扩展 `_CN_INDEX_PATTERN` 与 `_CN_INDEX_QUOTE_PATTERN` 接收 `(?:000xxx|93xxxx|[HN]xxxxx).CSI`、`801xxx.SI` 与 `899xxx.BJ`，避免 `H00922.CSI` 等在契约层即被 `invalid_index_identity` 拦截。
   - `providers_akshare.py` 对 `.CSI` 接入免密钥中证官方 `ak.stock_zh_index_hist_csindex`（规范化 `turnover` 亿元→元、`pe_ttm`、`constituent_count`、严格 `NaN -> None`），并将之作为 `000/93xxxx.SH` 故障兜底；`get_index_quote` 对 `.CSI`/`.SI` 路由至近 20 日 `market_bars` 返回最新官方日频行情与估值。
   - `local_store/reader.py` 登记 `akshare_csindex -> akshare` 血统映射，放行 `801xxx.SI`（WorkDisk 31 个申万一级行业 1999 至今）与价格指数 `.SH`↔`.CSI` 同口径读穿，严禁将 `H/N` 全收益与价格指数混用。
   - `research_engine/ingest/daily_equity_sync.py` 新增 `sync_csi_official_indices_incremental` 覆盖 12 只核心中证全收益与宽基指数（`H00922.CSI`、`H00300.CSI`、`H00905.CSI`、`H00852.CSI`、`H00016.CSI`、`H30269.CSI`、`000922.CSI`、`000510.CSI`、`932000.CSI`、`000688.SH`、`000016.SH`、`899050.BJ`），接入每日盘后增量同步并完成 WorkDisk 全历史回补。

## 独立评审记录

### FinGPT / Harness 独立评审（`alphadesk-qa`）
- 确认提升 `timeout_seconds` 默认值至 `600`（上限 `1800`）与 `fingpt_harness/harness_resolution.py` 既有兜底值一致，未放宽沙箱、凭据或网络边界，无回归。

### DataHub / LocalStore 独立评审（`datahub`）
- 确认 `H00922.CSI` / `H00300.CSI` 经中证官方接口实时返回真实收盘价与滚动市盈率，`801010.SI` 与 `000922.SH` 直接命中 WorkDisk 本地湖，且 `H00922.CSI` 严格不与价格指数 `000922.CSI` 交叉别名；未新增外部依赖或数据库表结构变更。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"仅调整 harness_registry/models.py 与 store.py 内内置 Harness 的默认 timeout_seconds（150s->600s，上限 1800s），与既有 fingpt_harness 600s 兜底对齐，不改动 HTTP 路由、执行边界或存储结构。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在既有 task_contracts.py、providers_akshare.py 与 local_store/reader.py 内扩展国内中证 .CSI/申万 801xxx.SI/北证 899xxx.BJ 指数契约并复用已安装 akshare 中证官方接口及 WorkDisk 既有 bars_daily_raw 表，不新增外部依赖、独立服务或表结构。","diagrams":[]} -->
