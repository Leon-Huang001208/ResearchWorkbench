# DataHub 历史主体解析

内部解析器按指定时点核对主体名称、别名、代码和发行关系。调用方提供可信记录与授权判断，查询结果不写回供应商快照或研究仓库。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"主体解析在 DataHub 内存中筛选调用方已授权的主数据记录，不增加适配器、网络入口、数据库或跨模块依赖，原有协调器与供应商数据流保持不变。","diagrams":[]} -->
