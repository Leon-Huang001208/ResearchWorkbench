# 第七阶段第四批 · 4C 确定性系统、AI 公共能力与 Agent 编排职责边界

本批为 macOS 架构治理（原始第 8 问），基于 `1990d8e8` 在独立工作树实施。未修改任何依赖锁、CI 工作流、公开 HTTP 路由或常驻服务。

Product-Progress: not-required — 纯内部三层职责边界治理、L2 凭据解析收敛与 AST 门禁测试，无用户可见产品界面变更。

## 改造内容

1. **收敛 L2 AI 公共凭据解析**：在 `app/research_web/model_credentials.py` 新增 `resolve_runtime_credential_context()`，消除 `app/research_web/qa_model.py::_credential()` 对 `RWB_MODEL_BACKEND`、`RWB_DSH_STAGED`、`RESEARCH_CREDENTIAL_HOME` 与 `RWB_MODEL_INSTANCE_ID` 的重复判断逻辑。
2. **三层职责边界规范与 AST 门禁**：新增 `docs/architecture/research-web/three-layer-boundaries.md` 与 `tests/unit/test_three_layer_boundaries.py`，明确 L1 确定性系统、L2 AI 公共能力与 L3 Agent 编排层边界，并强制校验 13 组核心 L1 确定性模块零导入 L3 Agent 编排模块。

## 结构复核

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","diagrams":[],"reason":"qa_model 仅将环境变量与凭据后端解析委托给 model_credentials 公共函数，凭据安全边界、问答执行链与运行时拓扑保持不变。"} -->
<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","diagrams":[],"reason":"model_credentials 仅抽取统一凭据上下文解析辅助函数，Native Keychain 与 Docker 加密凭据后端契约保持不变。"} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","diagrams":[],"reason":"三层边界契约仅固化既有 L1/L2/L3 单向依赖并复用统一凭据上下文解析，DSH 与问答执行拓扑不变。"} -->
