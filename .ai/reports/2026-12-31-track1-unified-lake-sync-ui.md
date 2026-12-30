# 2026-12-31 Track 1：统一数据湖调度状态、DataHub Center UI 打磨与 Parquet Schema 加固

- **宿主与验收边界**：Mac mini (macOS)，功能开发；本平台完成 UI 构建、Token 门禁、JS/Python 回归与通用/macOS CI，Windows/Linux 保持 `NOT_RUN`。
- **结构决策**：
  - `datahub`：`structure=unchanged`，复用 `/api/research/data/local-store/status` 透出统一湖调度心跳与核心表优先排序；`daily_equity_sync.py` 与 `export_duckdb_parquet.py` 内部加固 `data_catalog` 自动刷新与显式 SQLite→PyArrow Schema，不新增路由、依赖或部署拓扑。
  - `ui`：`structure=unchanged`，在既有 `WarehouseModule.tsx`、`SyncJobsModule.tsx` 与 `datahub-center.css` 中适配 `option_a_unified_lake` 只读观测视图与表格防断词排版，保持 0 新增 Token 违规。
