# 观察池执行与研究主张联验

在 fdf453ec3 上接入网关，并以真实 Logic 服务验证回写失败后并发重试、编辑保留、撤权、冲突和跨空间重载。受管 WIP market1 五项通过，含网关注册和快照损坏检查。market2、market3 暴露分片和直接导入缺口，调整后 market4 17 项通过，资产 66 项、历史选版 5 项通过。逻辑 6 项复现失败后，logicgreen 9 项通过。同值来源反序另复现 1 项失败。撤权限制提升和重试，账号内独立副本沿用账号可见性。未验证生产账号映射、报告消费或远端安装。

<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"账号内资产笔记通过既有 Logic 服务写入主张，引用仍存放在账号 Store，未增加独立服务。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"冻结和重读路由复用网关会话、团队观察池和 shared 目录，未增加跨租户访问入口。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"条件检查和人工决定均由研究 Host 现有 Logic 路由及主张仓库处理，不新增执行进程。","diagrams":[]} -->
<!-- architecture-review {"group":"discovery","structure":"unchanged","reason":"事件候选与分组操作沿用当前账号 Store 和发现服务，不启动新采集器或调度器。","diagrams":[]} -->
<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"按时点选版仅对调用方提供的授权历史输入计算，不承担数据采集或正式回测准入。","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"关联技能在现有目录核验运行依赖与工具回执，不创建新的授权来源。","diagrams":[]} -->

ties1 参数未收集，显式编号后 ties2 复现反序失败。ties3 11 项通过，ties4 发现两项空白来源失败，统一清理空白后 ties5 13 项通过，含第 49 行实际冲突。

跨空间旧记录、混组重组、历史隐藏影响合规重算、同名空间账号混淆及重放先写后验均已复现。普通视图过滤受保护来源，按可信账号和冻结映射复核，拒绝无从证明的旧键。asset-green2 十项、logic-p1 十四项 WIP 通过。公开提升入口保持关闭，生产账号映射仍待验证。
