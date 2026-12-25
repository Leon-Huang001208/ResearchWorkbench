# 更新主线后的 Web 合同验证

<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"沿用 Research Web Checks 的 scope、contracts 和 checks 及 Project Constraints 独立检查。仅在原 scope 内核对同一 PR 的历史执行，汇总仍验证当前候选，未新增工作流、执行节点或产品依赖，原验证架构图的职责和连线保持有效。","diagrams":[]} -->

首次项目约束检查发现两项模块说明和结构决策缺失，本次补齐。临时 Git 仓库测试覆盖纯刷新、附加修改、缺失分片及重复引用。风险未知时执行原分片。独立评审、平台检查和最新基线要求继续生效。需要停止复用时可回退本次 PR，恢复每次执行选定分片。
