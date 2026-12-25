# 完整对象清单的只读接入

当前仅提供 `inventory_reader` 工厂，网关尚未挂载。调用方需提供独立授权查询、已发布清单和具有 `Asset`、`Inventory`、`RetentionSource` 的模型。以下示例假定这些依赖已由服务端提供。读取失败时应保留未知状态，不能用配额估算代替清单。

```python
from app.research_web.multiuser.system_inventory import inventory_reader

source = inventory_reader(accounts, pool, authorize, publications, model)
# 在异步调用方中使用 await source(user_id)
```

`authorize(user_id)` 是同步、只读的服务端授权查询。返回当前 `Grant`，由权威目录独立确认账号根、空间、卷、统计口径、授权及发布代次、当前业务日、含空样本的全部获准历史日期 `history_days`，以及每个样本日期获准统计的全部物理对象键。撤权抛出 `PermissionError`。权限、目录绑定或清单变化必须更新代次。不得由客户端、业务责任人或待验清单自身生成授权集合。读取器在工作线程中前后复核管理员、授权和配额根。

`publications.get(user_id)` 读取按账号原子替换的不可变 `Publication`，同一代次重复读取返回同一对象。过期时间为 Unix 秒。每份 `Sample` 使用原保留模型的 `Inventory`，范围为 `grant.scope`。生产者须独立确认完整性、对象数和总字节，按卷内物理对象去重并合并全部引用和占用证据。缺任何证据保留默认保护标志。只有明确完整且授权集合一致才能报告零对象。历史清单同样校验，缺少授权要求的日期时拒绝整份清单。读取器不传递附加估算，不启动租户、不遍历目录、不读取原件、不更新清单或触发清理。

当前独立模块不生产全量清单，也不把目录估算、配额缓存或单个数据集快照升级为对象证据。现有网关继续负责会话注销、强制改密、页面身份及禁止缓存。

> **2026-12-25 V3-M1 去内置化**：系统清单与单进程 Web 子进程托管移除内置 DSH (`3081`) 进程项。
