# 多用户个股估值试点

本次为 macOS 功能开发，范围限于普通账户的共享存量读取、本人助手临时查询和主账户回归。使用合成记录，未接入真实共享库或变更常驻服务。见[请求时序](../../docs/architecture/research-web/04-api.md#多用户个股估值)和[安全验收方法](../../docs/architecture/research-web/05-security-validation.md)。

## 架构复核

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","diagrams":[],"reason":"网关增加两条估值路由，沿用原个人助手和长轮询中枢，部署节点与持久存储不变。新时序及旁路规则单列在接口清单。"} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","diagrams":[],"reason":"原资产观察入口增加普通账户估值边界，主账户的观察和冻结数据流保持原有拓扑。"} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","diagrams":[],"reason":"个股概览沿用现有工作区和网关，估值控制器在页面内存中维护当前结果，不增加部署节点、持久存储或独立工作区。"} -->

## 首次 CI 返修

`d9390cc5` 的 Research Web Checks 49307676892 首轮在 primary 151716695003 和 quaternary 151716695025 分别报告知丘 LRU、用户全景测试失败。远端 JUnit 未保留具体断言。离线 `ci-red` 两项一败，退出码 1，临时根已回收。

- 全景测试在同一浏览器切换到管理员，Alice 的活跃会话实测为 0，预期为 1。分开登录后仍要求强退 1 个会话，并核对原会话请求返回 401。
- LRU 原用例本机单跑通过。注入上海时间 12 月 14 日 22:28 只选中两个模拟账号，12 月 9 日 15:00 五个账号均在班且各被选中一次。两个测试池统一固定在后一个时点，保留重启与缓存断言。未修改产品、排班策略或 CI。

## 第二次 CI 返修

`761f039d` 的 Research Web Checks 49312191105 在 primary 分片发现磁盘上的两个新增测试模块未登记。离线复现 `test_four_lanes_cover_the_full_ci_suite_without_overlap` 退出码 1，临时根已回收。将 2 条估值合同用例归入资产工作区测试，6 条助手与网关用例归入本地数据桥测试，沿用原有四路分片和全覆盖断言。产品与 CI 配置未改动。

## 第三次 CI 返修

`a704453e` 的 Research Web Checks 49316521528 在 primary 分片报告直接导入与测试范围映射不一致。离线 `test_scoped_mappings_cover_all_direct_ast_test_importers` 退出码 1，临时根已回收。数据桥夹具直接引用令牌存储，导致 `mcp_facade` 包和 `harness` 模块两处映射遗漏。夹具改用进程内 ASGI 网关的本人签发和管理员撤销接口，检查签发状态、撤销状态与数量，保留原有隔离断言。未修改产品或 CI 路由规则。

## 第四次 CI 返修

`273df4ca` 的 Research Web Checks 49321086177 在 quaternary 分片报告仅服务模式 DataHub 测试断言失败，远端未保留断言行。本地原用例单跑及连同前两例运行均通过。另在合成源延迟 200 毫秒时，两次均在 33 毫秒内耗尽 30 次查询，随后约 213 至 221 毫秒才完成。这证实原测试存在等待竞态，无法据此断定远端失败位置。测试改为仅在 `running` 时让出 10 毫秒，单调时钟限定等待 5 秒，终态立即检查。保留原有成功、行数、调用次数及权限断言，未修改产品或工作流。

## 验收边界

- 安装沿用原 Web 要求、锁文件、安装脚本和 Bootstrap 工作流。个人助手在用户设备上单独运行。
- 真实共享授权、厂商许可、生产代理缓存与日志、容量和上线均未验收。Windows 与 Linux 原生检查由各自平台执行。
- 若出现串户、未经授权的调用、留存或重放，停止开放对应查询。保留原账户隔离、本人历史读取和主账户正常路径，禁止借用主账户补数。
