# 恒生价格指数旧标识兼容

macOS 后端。旧代码查询复现 `gjresearch_index_unknown`。按[八项确定身份](../../docs/overseas-indices.md#恒生价格指数别名)接入原查询与共享搜索。官方目录离线复算 560 个唯一资产，24 个新旧标识与官方代码搜索均首位命中。原短码的源端核验不代替部署后旧代码验收。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"复用国金指数请求与行身份校验，仅加入明确核验的别名。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"在共享目录合并和个人自选新增时按正式身份去重，删除和重排优先匹配原键，不新增接口或修改存量数据。","diagrams":[]} -->
