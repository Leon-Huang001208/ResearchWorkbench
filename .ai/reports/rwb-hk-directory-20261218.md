# 港美证券目录与自选兼容

macOS 功能修复。个人自选兼容港股旧码，指数目录按完整身份补缺，股票目录和资料按当地退市生效日筛选。国金请求失败先记录具体原因，自动日线仍按原策略选源。来源现场与产品口径见[港美股补源审计](../../docs/overseas-source-audit.md)。供应商对退市日期的具体定义尚未确认。

<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"复用自选原键、写锁和目录合并逻辑，按资产类型匹配旧别名，不迁移存量列表或更换账号权限边界。","diagrams":[]} -->

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"国金资料与目录复用日期解析，更新股票缓存分区并保留授权代次。失败码沿现有结果和审计链传递，不新增供应商或调用路径。","diagrams":[]} -->
