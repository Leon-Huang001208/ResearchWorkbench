# DataHub 独立日线参考源读取

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"仅在 DataHub 内组合已有 Host 绑定和只读回执，不改变服务入口及存储结构。","diagrams":[]} -->

主源版本固定时，参考源单独换版也会使双源核验失效。旧的签发摘要无法逆推出参考源版本，缺少签发上下文时阻断，禁止用当前读到的版本补登记。

## Host 接线

1. 在可信签发端，将 `validate_daily` 原调用的两个绑定、业务期和原返回值直接交给 `reference_record`。按授权配置代次隔离，以 `validation_ref` 唯一、不可覆盖地保存记录。签发与登记之间的空窗按缺证处理。调用者不能提交记录或改配签发参数。
2. 在同一只读快照内，先对主源应用 `protect_evidence`，再调用 `bind_reference(primary, reference, resolve=records.get, generation=epoch)`。两个绑定均须独立核权。`epoch` 返回从不复用的非负整数，覆盖双源策略、配置、证据和快照切换。变化后重建绑定。历史查询也按当前权限执行。
3. 返回原绑定类型。只在最新可见正裁决匹配时按同一截止时刻读取一次参考源，通过完整事实身份核对修订。保留整个历史交给原绑定检测冲突。撤权、缺证、读取失败和版本差异均阻断，取消继续上抛。查询不重签、不写仓、不访问供应商。

## 范围与验证

`tests/unit/test_datahub_reference_version.py` 覆盖绑定、回执、读取和取消。父批需联验真实签发及历史，更新共享 Python 索引并接线。未提供跨库事务、持久登记、生产 Host 配置或自动更新。投影日线使用独立规则，不在此绑定中混用。
