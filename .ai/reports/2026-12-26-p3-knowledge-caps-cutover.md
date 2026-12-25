# Phase P3 Knowledge / Capabilities / Scheduler / Cutover 交付回执

本批在独立工作树 `codex/p3-knowledge-caps-cutover` 交付自包含子包 `app/research_web/p3_platform/` 与 `/api/research/platform-v3/*` 路由（21 个端点），收口 R23.5、R25.5、R26.5 与 R32：

1. **R23.5 Knowledge Depth (`knowledge_depth.py`)**：确定性深度解析注册中心（真实 Excel 公式/缓存值/单元格依赖抽取，支持 `openpyxl` 与纯标准库 OOXML 回退；OCR 页区块与 ASR 转录置信度及定位保留）、懒加载 SQLite 时序实体关系图谱（PIT `as_of` + `known_at` 防前视泄漏）、研报预测准确率评估器（bias/MAE/MAPE/命中率与按分析师/框架归因）、`personal`/`team` 作用域长期记忆库（拒绝临时讨论落库、撤权即时清除）。
2. **R25.5 Capabilities Depth (`capabilities_depth.py`)**：L0–L4 全行业覆盖地图与优先级缺口排序、`base -> industry -> segment/company` 框架继承与冲突显式披露解析器、本地 Skill 目录准入向导（frontmatter 校验、资产上限、路径穿越/符号链接越界拦截、敏感密钥脱敏拦截、权限声明核对，零脚本执行）。
3. **R26.5 Unified Scheduler Plane (`scheduler_router.py`)**：多设备宿主节点能力与心跳登记平面，任务能力路由在所需专属平台能力离线或心跳超时时严格 fail-closed 返回 `host_capability_unavailable`。
4. **R32 Shadow / Cutover / Fallback (`cutover_shadow.py`)**：隔离只读影子对照运行器（输入深拷贝不可变校验、字段级差异、数值容差、延迟差与门禁结论）、切换交接清单与未知外部回执阻断、按模块 `active`/`read_only_fallback`/`paused` 开关与审计轨迹。
5. **CI 与文档契约**：登记 `tests/research_web/test_p3_knowledge_caps_cutover.py`（`FULL_CI_SELECTORS` 362 → 363），同步 `api_parameter_docs.py`、`architecture-map.json`、`api-reference.json`（813 ops / 889 params）、`outputs/research-web-architecture/` 与 `docs/generated/py_file_index.md`。

<!-- architecture-review {"group": "research-api", "structure": "unchanged", "reason": "app/research_web/p3_platform/ 作为既有 Research Web 进程内的自包含懒加载子包挂载于 /api/research/platform-v3/*，复用既有 FastAPI 主进程、Store 根目录与 X-Research-User-Action/64 KiB 写守卫，未新增进程边界、外部服务或第三方依赖。", "diagrams": []} -->
<!-- architecture-review {"group": "verification-workflow", "structure": "unchanged", "reason": "仅向既有 4 路 Research Web Checks 分片登记新增离线单测 tests/research_web/test_p3_knowledge_caps_cutover.py（362->363）及 p3_platform 前缀映射，未变更 CI 拓扑、工作流触发条件、runner 或权限边界。", "diagrams": []} -->
