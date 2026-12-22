# 会话外部研究委托

项目任务保存于账户索引。个人连接领取所选资料并写回文本。合成测试覆盖项目、版本、连接与回执。未使用真实客户端或外发资料。

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在现有 Web 主入口挂载项目委托路由，复用研究会话锁、账户索引及附件权限，无新增运行节点。","diagrams":[]} -->
<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"个人连接复用所属租户的现有后端和授权头，仅处理指定委托，未改变 OAuth 工具或部署拓扑。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"会话工具栏以现有弹窗组件展示委托表单和回执，沿用同源 API，无新页面或执行服务。","diagrams":[]} -->
<!-- architecture-review {"group":"files","structure":"unchanged","reason":"会话永久删除沿用原有删除锁和账户索引清理路径，同步去除该会话的委托与回执，不新增存储根或后台进程。","diagrams":[]} -->

<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"沿用现有 OpenAPI 快照、会话分域页和完整手册的生成链路，仅细分项目委托认证说明，未新增页面、服务或授权通道。","diagrams":[]} -->

复审发现原附件限额超过 MCP 响应上限、删除后遗留记录、关闭弹窗后可能保留资料选择。限制为 96 KiB 附件和一万字符成果，单独请求领取。关闭即卸载表单，永久删除会话同步移除其委托。核验按提交版本记录，重复接收仅返回原回执。

人工交接使用账户内的未分配任务，按相同项目和文件版本校验生成 JSON，关闭连接分配，人工录入的成果复用版本核验流程。问答使用 FinGPT 会话，专家模式无项目入口。
