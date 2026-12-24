# Knowledge 团队交接与冻结证据读取

本批提供项目证据的只读清单。Knowledge 使用当前账号验证已发布来源，保留原作者和可空的负责人标识。System 仍需提供成员授权索引、在确认前重查版本并负责责任变更。没有接入私人资料扫描或责任写入。

冻结清单在校验后返回 `historical_eligible=false`。旧命中可读、来源时间获批或报告冻结成功，均不足以证明某个历史时点可用。

离线用例见 `test_weknora_service.py` 的身份错配、索引异常和跨项撤权，以及 `test_weknora_current_api.py` 的旧版本和报告冻结资格检查。本文只记录源码合同，实际测试和 CI 结果以父批回执为准，未据此认定真实团队交接已上线。

<!-- architecture-review {"group":"knowledge-backend","structure":"unchanged","reason":"在现有 Knowledge 服务内按当前绑定核验调用方提供的项目引用，沿用原冻结清单和原件目录。仅改变读取投影，未新增持久化节点、公开路由或独立服务。","diagrams":[]} -->
