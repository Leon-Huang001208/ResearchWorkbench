# 恒生价格指数旧标识兼容

macOS Web。旧代码查询复现 `gjresearch_index_unknown`。按[八项确定身份](../../docs/overseas-indices.md#恒生价格指数别名)接入原查询与共享搜索。官方目录离线复算 560 个唯一资产，24 个新旧标识与官方代码搜索均首位命中。原短码的源端核验不代替部署后旧代码验收。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"复用国金指数请求与行身份校验，仅加入明确核验的别名。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"在共享目录合并和个人自选新增时按正式身份去重，删除和重排优先匹配原键，不新增接口或修改存量数据。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"F5 和 F9 使用已有行情控制器按短码查询，星标菜单保留自选原码编辑语义，不增加接口、组件或依赖。","diagrams":[]} -->

前端回归先复现八个旧链接及一组跨别名星标错误。用控制器和模拟行情验证八项旧码的日线、报价、资料、成分与预览，检查收益版本独立、重复记录不误删和切换账户拒绝操作。真实行情可用性以数据源授权和覆盖为准。

三项早期缺价的测试中，修改前 4 项失败、1 项通过。改用已核实的完整日线起点重查后，5 项通过，涵盖 F5 和 F9 提示、停止向前翻页、拒收缺值及错配数据、保留其他错误原查询区间。来源和样本见[复核记录](../../docs/overseas-indices.md#恒生价格指数别名)。

复审后增加嵌套质量拒绝、失败刷新保留旧日线和再次成功清除提示的回归。修改前两个场景均复现错误。
两个场景修复后海外图表 66 项通过。旧候选 77925a9cb 第六批启动时复审修改已写入，candidate_worktree_dirty 拒绝准入，该批未执行，以新候选重跑。
