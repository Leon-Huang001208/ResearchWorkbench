# 国金美股同码证券校验

macOS 上已安装客户端将菲律宾证券识别成 `FB.US`，详见[来源核对](../../docs/overseas-source-audit.md#国金美股同码证券)。隔离测试先复现 15 例失败。修复后初次 14 例通过，批量报价拒绝错误身份时沿用并发任务的通用错误码。校正测试以核验失败、无结果且未查询行情表，15 例通过。未刷新在用服务或既有快照。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在国金现有资料筛选中核对交易市场，复用错误处理和日志，不改变查询接口、授权或持久化。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"国金证券目录通过现有依赖读取同一份市场映射，保留原搜索类别、分页与缓存规则。","diagrams":[]} -->
