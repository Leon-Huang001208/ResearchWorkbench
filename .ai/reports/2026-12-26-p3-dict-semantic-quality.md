# P3 DataHub 治理：许可策略、数据字典与成熟度、主数据语义与多市场日历、10 维质量与缺口修复

本批在 Phase P3（基于 `origin/master` `55b199787`）闭环 R4.2、R6.2、R14、R15 与 R18 后端治理引擎与 HTTP 路由：

1. **R4.2 存储许可策略表与自动写回分类（`app/research_web/datahub/governance/storage_license.py`）**：内置核心供应商/接口许可策略并支持惰性 SQLite 覆写，`evaluate_write_back` 对未知许可或禁止存储严格 fail-closed 拒绝写盘。
2. **R14 全局标准数据字典与 L0–L5 来源成熟度状态机（`app/research_web/datahub/governance/data_dictionary.py`）**：覆盖七大域标准字段定义及非等价警示；L0–L5 状态机禁止跳级，L4 即开放自动选源，L5 强制要求已达 L4 且获用户明确批准。
3. **R15 研究对象主数据、跨源可逆语义映射、多市场日历核验与 NL 歧义披露（`app/research_web/datahub/governance/semantic_master.py`）**：惰性 SQLite `subject_identity` 表支持跨 Wind/Tushare/AKShare/Tinysoft/OpenBB 别名与更名/退市历史；可逆语义换算拒绝相似不等价自动替换；多市场日历覆盖 A 股/北交所、港股半日市与台风、美股夏令时及期货夜盘 `T+1` 归属；自然语言歧义解析强制显式披露并保存单用户偏好。
4. **R6.2 & R18 10 维场景质量评分、异常与错误分离及全市场缺口分级修复（`app/research_web/datahub/governance/quality_engine.py`）**：四场景预设与硬门槛拦截，区分市场异动与真实数据错误，支持北交所 4 日缺口闭环及 Tier1→Tier2→Tier3 分级修复且严禁伪造合成价格。
5. **HTTP 路由、CI 分片与文档中心同步**：新增 `app/research_web/datahub/governance_routes.py` 挂载至 `/api/research/datahub/governance/*`（15 条端点，强制 `X-Research-User-Action: ?1` + `64 KiB` 写边界），登记 `tests/research_web/test_p3_dict_semantic_quality.py`（357→358）并同步 `api_parameter_docs.py`、`architecture-map.json`、文档中心与 Python 索引。

<!-- architecture-review {"group": "datahub", "structure": "unchanged", "reason": "新增 app/research_web/datahub/governance/ 独立子包与 governance_routes.py 均归属既有 datahub 分组，采用纯标准库与严格惰性 SQLite（无跨层反向依赖或新增进程/外部服务），系统模块拓扑不变。", "diagrams": []} -->
<!-- architecture-review {"group": "research-api", "structure": "unchanged", "reason": "main.py 仅挂载 datahub_governance_router 并将 /api/research/datahub/governance 加入既有 X-Research-User-Action 与 64 KiB 写边界，api_parameter_docs.py 补充对应 OpenAPI 参数说明，不改变整体部署与调用链拓扑。", "diagrams": []} -->
<!-- architecture-review {"group": "documentation", "structure": "unchanged", "reason": "scripts/documentation_center.py 与 build_research_web_api_atlas.mjs 仅扩展 /datahub/ 前缀归类至既有 datahub 域并执行标准 --sync 与 Atlas 构建，未增删文档页面或改变生成链路拓扑。", "diagrams": []} -->
<!-- architecture-review {"group": "verification-workflow", "structure": "unchanged", "reason": "仅在既有 Research Web CI 分片清单、权重与 ci_scope 中登记新增离线测试模块 test_p3_dict_semantic_quality.py（357→358），未改变 CI 工作流拓扑或门禁边界。", "diagrams": []} -->
