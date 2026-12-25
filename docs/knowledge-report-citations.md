# 报告引用的 Knowledge 实时核验

适配报告 `15af9616e` 的 `correction_impact` 与 `delivery_presend`。离线组合基线包含 Knowledge `ef2085316`、`16651287b` 和 R23 的读取复查。三个文件均为新增，需由报告宿主接线。沿用已锁定的 AnyIO。

## 服务端绑定

- 保存引用时，宿主从账号自己的已校验冻结记录选择摘录，用 `knowledge_source_id(frozen["id"], excerpt)` 构造 `source_id`。格式为冻结清单 SHA-256、一个冒号和规范化完整摘录 SHA-256，共 129 字符。`source_kind` 固定为 `knowledge_evidence`。报告的 `citation_id` 仍为行标识。`source_version` 未通过该回调传递，不能单独证明版本。
- 宿主从受信身份解析对应的 `KnowledgeService` 和 `principal_id`，逐请求创建 `KnowledgeCitationChecker(service, principal_id=principal_id)`。全局 `report_source_access_checker` 只能放按身份分派的函数。同步回调接受 `principal`、`source_kind`、`source_run_id` 三个关键字，最后一项取上述 `source_id`。同步调用需在 AnyIO 工作线程，异步宿主用 `await checker.verify(principal_id, source_kind, source_id)`。缺少上下文、异常或非明确成功均应拒绝。
- 宿主须独立保管预期引用集合和报告内容绑定，每次使用核对集合完整、逐条复验。应有引用却为空、被替换或缺失时拒绝。不能用请求自报的正文、裸证据 ID、`capture_ref` 或过去的成功结果代替。保留报告自身 ACL、审批、附件摘要和保留期限检查。在 `check_pdf` 两次 `resolve` 中均将现有 `authorized` 与全部核验结果取逻辑与。核验器不签发下载权或保留期限，也不判断报告转述是否准确。

## 语义和验收

批准范围检查范围清单，当前研究检查会话、回执、同步与发布版本。两者均检查冻结文件、身份、文档、库、两轮原件和分块、摘录及定位。上游提供的文件哈希仅作追加变化信号。任何缺失或换版均不得回退历史副本。通过只表示该摘录在核验期间可用，当前研究仍不能据此进入历史计算或成为正式采纳依据。

合成测试重建 Store 和服务，再经报告回调核验正常与拒绝路径。覆盖撤权、缺件、读取中变更、同字节发布换版、附件读取期间变化。上游、凭据、同步清单和 PDF 均为夹具。按项目测试流程运行 `tests/research_web/test_weknora_report_citations.py`，需上述报告模块及测试夹具。

每条引用都需上游读取，沿用单次操作超时。多个读取不构成原子快照，最后一次对应检查之后发生的变化可能无法观察。尚未测量真实上游延迟。
