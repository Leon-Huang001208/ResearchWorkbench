# RSI Wave 1 真实模式集成结构复核（2026-12-30）

2026-12-30，macOS 集成 Wave 1 双轨实现（M2-A 真实 PDF 上传/预览、操作员许可侧车、实盘研报证据规则放宽与 UI 控件；M2-B–M6 SQLite 月度事实仓、`historical_vintage` PIT 合同、仅展示字段非阻塞与只读 WorkDisk 账户核验器）并在 `app/research_web/service.py` 接线默认绑定。

## 结构决策

- **账号隔离上传与许可侧车**：上传与沙箱预览复用 `/api/research/research-drafts` 前缀与 `resolve_request_principal`/`upload_principal`，拒绝 `local_primary`；模型提取许可落盘在独立原子 `0o600` 侧车 `<store.root>/research_rsi_grants.json`，避免与常驻进程 `index.json` 互相覆盖。
- **持久化月度事实与账户核验接线**：`ResearchService.__init__` 在 `daily_host` 后默认绑定 `build_default_rsi_data_bindings(store)` 与 `build_default_account_verifier(store)`（仅当未预先注入时生效），启动不自动建库或采集；WorkDisk PIT 湖严格只读访问并校验固定 APFS VolumeUUID。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"研究草稿与 RSI 页面在既有 React 工作区内新增账号级 PDF 上传、引文编辑/删除、分页范围及可选 index_return 控件，未新增顶级导航、独立状态库或跨域请求。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 research_draft_routes 下新增 /uploads 与 /sources/upload/{version}/preview 路由，许可使用本地原子 0o600 侧车文件，ResearchService 接线默认只读账户核验与月度绑定，无新增进程、队列或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在 DataHub 内新增纯标准库 SQLite 月度事实仓 rsi_monthly_store.py 与显式 historical_vintage 合同，保持 realtime_captured 为前向 M6 强制默认，不新增外部数据库服务、自动采集任务或供应商依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"仅在 ResearchService.__init__ 中紧随 daily_host 接线默认 RSI 月度绑定与只读账户核验器，不改变 AutomationService 调度拓扑、correction_window、handoff_authority 或运行态生命周期。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有四路加权分片清单与权重表中登记 test_rsi_real_m2a.py 与 test_rsi_real_data_and_account.py（367→369），同步配额治理断言与文档，不改变工作流拓扑、执行器或超时。","diagrams":[]} -->
