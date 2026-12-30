# 2026-12-31 阶段 C：DataHub 模块化拆分与统一 Asset/Source 注册表（SSOT）

- **宿主与验收边界**：Mac mini (macOS)，架构优化与功能重构；本平台完成 7 组 DataHub/Docker 打包回归、分层边界门禁、WorkDisk 最小 `.venv` 导入校验及通用/macOS CI，Windows/Linux 保持 `NOT_RUN`。
- **结构决策**：
  - `datahub`：`structure=unchanged`，将 `app/research_web/datahub/__init__.py`（3,360 → 1,594 行）按职责拆出 `probe_mixin.py`、`local_readthrough_mixin.py`、`market_session_mixin.py`、`weekly_report_mixin.py`，并下沉纯标准库 `core/asset_registry.py`（SSOT）供 DataHub、`compare_prefetch.py` 及离线引擎共用，不改变外部路由、数据契约或权限边界。
  - `dual-runtime`：`structure=unchanged`，向 `Dockerfile` 已有 `core/` 拷贝行补入 `core/asset_registry.py` 以维持容器最小 Python 闭包。
  - `alphadesk-qa`：`structure=unchanged`，`fingpt_harness/compare_prefetch.py` 仅将静态基准指数映射改为派生自 `core/asset_registry.py`，不改变编排与协议边界。
