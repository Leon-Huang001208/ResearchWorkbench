# 个股估值第二批隔离试点

本次 macOS 功能开发只验证合成场景。默认安装没有试点授权。升级后，即使用户持有有效令牌并连接了助手，网页个人估值也将拒绝未授权请求。本人原有本地直连、普通桥任务和主账户持久化研究路径继续沿用原规则。

## 架构复核

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","diagrams":[],"reason":"复用原单进程网关、用户会话与个人助手，执行确认只增加一次网关往返，不增加服务和持久存储。请求时序及接口清单同步更新。"} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","diagrams":[],"reason":"共享授权只投影合成标量，未改资产观察、快照或研究交接路径。"} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","diagrams":[],"reason":"沿用个股概览和已有会话失效通知，未新增工作区、定时刷新或浏览器存储。"} -->

[请求时序](../../docs/architecture/research-web/04-api.md#多用户个股估值)列出共享撤回、个人授权代次、助手执行确认和频率限制。确认后撤回不保证免扣费。需要停止隔离试点时撤销对应授权，保留原账户和已有数据。重新授权不能恢复旧任务。

## 验证边界

- 基线 `e4cc91a9` 上关键 Python 回归 27 项、估值 Node 回归 22 项通过。候选另按完整差异验收，基线结果不替代候选验证。
- [撤权与容量验证](../../docs/architecture/research-web/05-security-validation.md#估值试点的撤权与容量)使用临时网关、合成用户和模拟来源。磁盘等待、生产代理、真实数据与厂商许可、设备计费和真实可承载人数均未验证。
- 安装沿用原入口与依赖锁。未增加用户配置入口，未开放真实数据，未变更常驻服务。Windows 与 Linux 原生验收由对应平台执行。
