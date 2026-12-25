# R34 单条来源更正证据

<!-- architecture-review: DataHub 只读使用 MarketStoreService，不持有下游策略或外发权限。 -->

Host 在冻结引用时保存 `SourceRecord.capture(scope, dataset, fact, as_of)`，并将它绑定到报告引用 ID 或 Analytics 原输入节点。读取时先核验该绑定与当前权限。对每条原输入调用下列接口。

```python
result = match_correction(store, lookup, actor=actor, scope=scope,
                          correction_id=event_id, citation=frozen_input, as_of=now)
```

`lookup(actor, scope, correction_id)` 必须从服务端已核验且当前可见的更正台账返回唯一 `TrustedCorrection(correction_id, old, new, recorded_at)`。无法确认更正关系、存在冲突或已撤销时返回 None。禁止直接从事件请求构造台账或引用。普通换版不能单独证明更正。一次更正覆盖多条记录时由 Host 逐条展开并检查完整性。

`result.correction.old` 和 `new` 带授权范围摘要、数据集、证券、业务日期、期次、指标、维度、来源版本、事实身份和读取截止。报告的 source_version 对应 source_version，metric_key 需映射到 metric。source_id 不能默认当 record_id。Analytics 应以原始输入的 revision 核对来源版本，计算版本、输入集合摘要均不能替代原记录。以服务端证据保存 reasons 和引用路径，勿直接对外暴露内部定位字段。

`matched` 命中旧记录。`unrelated` 仅排除这一个已重读的输入，包括同值的独立历史版本。`unknown` 包括未绑定引用、字段缺失、截止时不可重读、冲突及授权失败。缺字段可见于 reasons，如 `citation.period`。禁止先按版本过滤掉缺版本引用。任一命中或不能排除、空集合或路径不完整时均不能放行整份报告。全部排除仍需下游核对授权和有效期。

macOS 离线使用内存仓库和模拟可信查询。未接入生产台账、报告或 Analytics 调用链。无新增依赖、路由、安装或配置变更。
