# R34 Q1=B 衍生引用与报告暂停

Host 在同一次授权读取中固定审批、报告和计算快照。每个 `BoundInput` 同时绑定 `Dependency` 和来源三元组。`source_id` 必须由可信来源唯一定位原记录、证券、期间和指标，`source_version` 是实际输入或计算产物的版本。公式版本、同值结果和最新版本均不能替代它。授权失败或根引用与审批不一致时，Host 拒绝整份取证。不得将用户可见子集标为完整。

从已批准引用调用 `citation_lineage(root, proofs, context=ctx)`。只遍历可达输入，保留中间计算和原始记录，按三元组去重。仅完整且明确标为 `leaf=True` 的空输入可证明叶节点。缺记录、缺版本、上下文不符、环、未认证空输入或部分输入都不能证明排除。已知路径仍可命中。调用方负责保证每个键只有一份可信证明，冲突时不得覆盖后标为完整。

Host 将根映射为 Operations 的 `Citation.source`，将 `upstream` 中每项映射为 `Source(*ref)`，保留 `None`。整份 `CorrectionEvidence.complete` 必须同时满足报告引用全集已核和每个 `CitationLineage.complete` 为真。尤其不能因部分链非空而丢掉完整性标志。`CorrectionResolver` 统一判定 `hit`、`excluded`、`unknown`，命中或未知均暂停整份报告。排除后仍须检查授权、争议和时限。本函数不查库、不改冻结快照、不执行暂停或恢复。

<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"在现有 Analytics 纯计算模块读取调用方提供的冻结依赖，不增加跨模块导入或交付入口。","diagrams":[]} -->
