# 系统分层、业务分域与依赖治理契约（Phase 7 · 4A）

本契约定义 Research Workbench 的权威系统分层、活跃域 vs 冻结遗留包边界，以及自动化 AST 门禁规则。机器可读权威配置位于 [layer-boundaries.json](layer-boundaries.json)，执行入口为 `scripts/check_layer_boundaries.py`。

## 分层与分域模型

| 层级 | 目录/模块 | 职责边界 |
| --- | --- | --- |
| **L0 公共内核** | `core/` | 纯标准库金融与研究公共原语（`symbols.py`、`performance.py`、`units.py`、`pit_time.py`、`financial_history.py`、`roe_history.py`），供 Web 与离线引擎共用；严禁反向导入 `app/` 或 `research_engine/` |
| **L1 确定性 Web 域** | `app/research_web/{datahub,local_store,market_store,event_timeline,event_studies,market_scoring,strategy_validation,portfolio_decisions,dossiers,quant_audit,valuation.py,pit_lake.py,store.py}` | 行情与基本面取数、PIT 仓读写、估值、事件研究、风控/排雷、租户隔离 |
| **L2 AI 公共能力** | `app/research_web/{model_profiles.py,model_credentials.py,qa_model.py,knowledge_backend,llm_wiki,research_quality*,research_evidence*,delivery*}` | 模型配置与凭据解析、LLM 流式适配、知识检索、确定性证据与质量门 |
| **L3 Agent 编排层** | `app/research_web/{service.py,client.py,runtime,specialists,qa_execution.py,research_bots.py,automation,capabilities,scenarios,mcp_facade,mcp_runtime,plugins,discovery,report_workflows,frameworks}` | 会话生命周期、DSH/QA 执行循环、多 Agent 协作、技能/MCP/插件、定时任务与报告工作流 |
| **L1 离线实证引擎** | `research_engine/` | 全 A 股 PIT 研究湖构建、多因子评测、策略回测与批处理 |
| **运维与入口** | `research_workbench_entrypoint/`、`app/cli/` | 命令行入口、Mac mini 常驻不可变槽位部署与生命周期管理 |
| **冻结遗留包** | `cognitive_agents/`、`connectors/`、`data_sources/`、`ingestion/`、`knowledge_layer/`、`memory_learning/`、`reasoning/`、`reporting/`、`signal_lab/`、`storage/`、`timing_engine/`、`services/`、`data_layer/`、`runtimes/dsh/` | 零活跃 Web 引用（仅 `data_layer/` 保留 6 处既有适配器/校验器桥接）；禁止新增任何活跃依赖 |

## 自动化门禁与棘轮收敛规则

运行 `python3 scripts/check_layer_boundaries.py --project .` 与 `pytest tests/unit/test_layer_boundaries.py` 强制执行：

1. **硬禁止（0 容忍）**：
   - `app/research_web/**` 禁止静态或 `importlib.import_module` 导入 `research_engine`。
   - `app/research_web/**` 禁止导入 12 个已退役遗留顶层包及遗留 `runtimes.dsh`。
   - `core/**` 禁止反向导入 `app` 或 `research_engine`。
   - `app/research_web/valuation.py` 禁止导入 `datahub`、`local_store`、`store`、`service`、`client`、`multiuser` 或 `research_engine`。
2. **存量棘轮（只减不增）**：
   - `core/` 对遗留包的反向导入冻结在 6 个历史兼容垫片文件；所有新增 `core/` 模块必须保持零遗留导入。
   - `app/research_web/` 对 `data_layer` 的导入冻结在 6 个既有适配器/校验器文件。
   - `research_engine/` 对 `app.research_web` 的导入冻结在 7 个既有文件并按逐文件上限封顶（4B 已先消除 `xhs_auditor.py` 的 `normalize_a_share_symbol` 跨层导入，后续继续收敛）。
