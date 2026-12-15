# 第七阶段第四批 · 4A 系统分层、业务分域与依赖治理

本批为 macOS 架构治理（原始第 6 问），基于 `1990d8e8` 在独立工作树实施。未修改 `.github/workflows/`、未新增第三方依赖、未变更 HTTP 接口或常驻服务。

Product-Progress: not-required — 纯架构分层契约与 AST 依赖边界门禁建设，无用户可见界面或交互变更。

## 改造内容

1. 新增机器可读分层分域契约 `docs/architecture/research-web/layer-boundaries.json` 及人类可读契约 `docs/architecture/research-web/layer-boundaries.md`，明确 L0 公共内核、L1 确定性 Web 域、L2 AI 公共能力、L3 Agent 编排、离线实证引擎与 12 个已退役遗留包的边界。
2. 新增纯标准库 AST 依赖边界门禁 `scripts/check_layer_boundaries.py`，检查静态导入与字面量 `importlib.import_module` 调用，执行 4 项零容忍硬禁止规则（`web_no_research_engine`、`web_no_retired_legacy_packages`、`core_no_upper_layers`、`valuation_isolation`）与 3 项只减不增存量棘轮规则（`core_legacy_ratchet`、`web_data_layer_ratchet`、`research_engine_web_ratchet`）。
3. 新增单元测试 `tests/unit/test_layer_boundaries.py`，在真实全仓与合成反例仓库上验证所有硬禁止与棘轮门均 fail-closed。
4. 说明：将 `scripts/check_layer_boundaries.py` 接入 `.github/workflows/project-constraints.yml` 属于 CI/CD 变更，留待用户单独授权后启用；当前通过 `tests/unit/test_layer_boundaries.py` 随既有单元测试链路自动执行。
