# 就绪查询、证据复用与只读诊断

合树后初测 6 项失败、1 项通过。修正数组和对象误判、授权取消及文档关联后，联合回归 11 项通过。归入原套件后连同诊断与分片检查共 20 项通过。以上为受管 WIP，未验证生产事件与真实供应商。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"网关只读当前管理员的设备桥快照，不启动租户或改变设备任务生命周期。","diagrams":[]} -->
<!-- architecture-review {"group":"knowledge-backend","structure":"unchanged","reason":"在原读取入口重验当前资料权限，清单内引用继续使用现有冻结存储。","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"预检依据现有目录和来源状态判断冲突，不创建连接或授予工具权限。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"个人连接重放回执前沿用原会话检查，不改变委托状态机或令牌范围。","diagrams":[]} -->
<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"回撤计算复用既有公式，血缘和复算仅在内存中完成，不引入新数据源。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"只读查询复用仓库鉴权及验证回执，不注册新的事件生产者。","diagrams":[]} -->

cancel1 复现回执返回时取消丢失及空白事实误判。增加读取前后取消检查和空白识别，cancel2 8 项通过。

独评返修中，auth1 两项失败复现了同源整数与布尔值混用、查凭证期间撤权后仍可执行。逐条校验五个布尔字段，读取事实和凭证后复核原主体权限。auth2 十项通过，合并 Ruff 指出的重复分支后 auth3 十项通过，均为工作区回归。旧集成候选验收中止，新候选另行执行完整计划。

diag1 复现管理员取快照期间注销仍返回 200。读前和回包前复核会话、改密、管理员角色和页面身份，diag2 三项通过。改用单次账号查询后补齐 Ruff 发现的 Account 导入，diag3 七项 WIP 通过，包含重复身份和注销。
