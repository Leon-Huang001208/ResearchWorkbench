# 确定性系统、AI 公共能力与 Agent 编排三层职责边界（Phase 7 · 4C）

本规范明确 Research Workbench 内部三层职责与单向依赖契约，由 `tests/unit/test_three_layer_boundaries.py` 执行 AST 边界校验。

## 三层职责划分

| 层级 | 职责边界 | 代表模块 | 允许依赖 |
| --- | --- | --- | --- |
| **L1 · 确定性系统** | 行情/基本面取数、PIT 仓读写、金融数学、估值、事件研究、策略验证、排雷、租户隔离与冻结快照 | `core/`、`app/research_web/{local_store,market_store,event_timeline,event_studies,market_scoring,strategy_validation,portfolio_decisions,quant_audit,valuation.py,pit_lake.py,research_arithmetic.py,research_calculations.py,research_web_numeric.py}`、`research_engine/` | 仅标准库、`core/` 与同层确定性模块；**严禁导入 L3 Agent 编排层** |
| **L2 · AI 公共能力** | 模型配置与凭据统一解析（`model_credentials.py::resolve_runtime_credential_context`）、LLM 流式适配（`qa_model.py`、`runtime/compatible-model.mjs`）、知识/维基检索（`knowledge_backend/`、`llm_wiki/`）、确定性证据与质量门（`research_quality*`、`research_evidence*`、`delivery*`） | `model_profiles.py`、`model_credentials.py`、`qa_model.py`、`knowledge_backend/`、`llm_wiki/`、`research_quality*.py` | L0/L1 与同层 AI 公共原语 |
| **L3 · Agent 编排层** | 会话生命周期、DSH/QA 执行循环、多 Agent 协作 DAG、技能/MCP/插件准入、定时研究 Bot 与报告工作流 | `service.py`、`client.py`、`runtime/`、`specialists/`、`qa_execution.py`、`research_bots.py`、`automation/`、`capabilities/`、`scenarios/`、`mcp_facade/`、`report_workflows/` | L0/L1/L2（作为上层编排与装配根） |

## 4C 已收敛项与后续解耦路线

1. **已收敛**：将 `qa_model.py::_credential()` 中重复的 `RWB_MODEL_BACKEND` / `RWB_DSH_STAGED` / `RESEARCH_CREDENTIAL_HOME` 凭据后端解析逻辑统一收口至 L2 `app/research_web/model_credentials.py::resolve_runtime_credential_context()`。
2. **已固化门禁**：`tests/unit/test_three_layer_boundaries.py` 强制校验 13 组核心 L1 确定性模块不得静态导入 L3 Agent 编排模块（`client`、`specialists`、`qa_execution`、`qa_model`、`research_bots`、`report_workflows`、`research_quality_service`）。
3. **后续渐进解耦项**：
   - 将 `datahub/routes.py` 中 6 条 `/internal/data/*` 运行时回调路由迁出至独立路由模块（保持 URL 兼容）；
   - 将 `service.py` 中 L2 模型连接配置方法（`configure_model`/`test_model`/`compatible_connection`）逐步抽离至独立 `ModelConnectionService`。
