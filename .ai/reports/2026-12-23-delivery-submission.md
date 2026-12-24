# 报告交付登记与重试的幂等边界

Product-Progress: not-required — 本次仅为已有投递接口提供可选请求头，当前页面未接入该请求头，既有无键操作不变。

同键并发曾生成不同执行 ID。执行与重试现在在同一临界区读取当前方案并写入原子索引。保存方案修改、删除、失权和外部定稿字节变化都需检查。个人空间采用显式所有者授权，默认占位符不推导主管理员所有权。详见[登记契约](../../docs/delivery-submission.md)。

<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"在既有 report-delivery-plans 存储内将幂等收据和执行记录一起原子写入，delivery_submission 只承担键解析和索引操作，沿用报告目录锁与原有服务端身份核验，无新增路由、后台进程或渠道发送。","diagrams":[]} -->
