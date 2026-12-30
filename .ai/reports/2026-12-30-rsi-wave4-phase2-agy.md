# RSI Wave 4 多资产复用与 AGY Harness 提取集成复核（2026-12-30）

2026-12-30，macOS 集成 Wave 4 三轨实现：Phase-2 多资产策略模板引擎（`strategy_templates.py`、`evidence.py`、`reproduction.py`）、Phase-2 前端多模板编辑与对照 UI（`rsi-model.ts`、`RsiFields.tsx`、`RsiReproductionCompare.tsx`、`ResearchRsi.tsx`、`rsi-workbench-m2m4.css`）及 AGY CLI Harness 证据提取（`grants.py`、`sources.py`）。

## 结构决策

- **策略模板单一真相源**：`strategy_templates.py` 统一定义 `pb_lf_60_inclusive_full`、`composite_score_timing` 与 `sector_rotation_top_k` 三类策略的校验、单参数创新覆盖、确定性月度回放与首次分歧比较，保持既有 PB 规则逐字段兼容，无新增 HTTP 路由或数据库表。
- **隔离 CLI Harness 提取通道**：`grants.py` 与 `sources.py` 支持严格白名单 `harness://<harness_id>`（如 `harness://builtin-agy` + `gemini-4-neon` / `gemini-4-neon-high`），先调用 `dispatch()` 预留/核验再在独立空临时目录以 `shell=False` 派生受控子进程，禁用回退到第三方默认模型，超时清理整进程组并对错误日志脱敏。
- **CI 分片登记**：将 `test_rsi_phase2_multi_asset.py` 与 `test_rsi_agy_harness_extract.py` 纳入 `FULL_CI_SELECTORS`（370→372）、权重表与配额治理断言。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 RSI 前端表单与 M3 复现对照面板中新增多资产策略模板选择、参数输入与模板专属列展示，ResearchRsi.tsx 转发模板字段，未新增顶级导航、外部状态库或新接口。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 research_rsi 包内新增纯标准库 strategy_templates.py 并于 grants.py/sources.py 接入受控 harness:// CLI 提取，不新增路由、进程常驻服务或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有四路加权分片清单与权重表中登记 test_rsi_phase2_multi_asset.py 与 test_rsi_agy_harness_extract.py（370→372），同步单测与配额治理断言，不改变工作流拓扑、执行器或超时。","diagrams":[]} -->
