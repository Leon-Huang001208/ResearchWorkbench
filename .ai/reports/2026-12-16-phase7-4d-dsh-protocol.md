# 第七阶段第四批 · 4D DSH 职责边界收敛与保留/退出成本评估

本批为 macOS 运行时架构治理（原始第 9 问），基于 `a56201b8` 在独立工作树实施。未变更 DSH 固定版本、未修改依赖锁、未变更常驻服务或 CI 工作流。

Product-Progress: not-required — 纯内部运行时抽象协议收敛与 DSH 保留/退出成本评估文档，无用户可见界面或交互变更。

## 改造内容

1. 新增 `app/research_web/runtime_protocol.py`，定义传输无关的 `ResearchRuntimeClient` Protocol 与 `RuntimeCapabilities` 数据契约，并从 `app/research_web/client.py` 导出。
2. 在 `DSHClient`（`supports_embedded_execution = True`）与 `ExternalExecutionClient`（`supports_embedded_execution = False`）显式声明能力位；将 `ResearchService.__init__` 从 `isinstance(client, ExternalExecutionClient)` 硬编码解耦为基于协议能力位的判断（同时对未声明该属性的既有测试替身保持完全向后兼容）。
3. 新增实证评估报告 `docs/architecture/research-web/dsh-assessment.md`，量化 DSH 耦合面（7 Python 文件 / 68 调用点 / 17 RPC、13 个 Cordis `.mjs` 插件 ~2,700 行、16,098 文件外部闭包），给出「短期保留在协议边界后、中期沿 Host 原生执行链渐进退出」的可执行结论。
4. 新增单元测试 `tests/unit/test_runtime_protocol.py`，验证非 DSH 最小替身可直接装配 `ResearchService` 且 `app/research_web/` 与遗留 `runtimes/dsh/` 保持零耦合。

## 结构复核

<!-- architecture-review {"group":"runtime","structure":"unchanged","diagrams":[],"reason":"仅在 client.py 与 service.py 间引入 ResearchRuntimeClient 抽象协议和能力位，不改变 DSH 运行时进程、RPC 协议或双运行时拓扑。"} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","diagrams":[],"reason":"ResearchService 公开接口、路由装配与服务生命周期保持不变。"} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","diagrams":[],"reason":"service.py 仅将 service_only 判定改为读取客户端协议能力位，Automation 调度、投递与持久化边界保持不变。"} -->
