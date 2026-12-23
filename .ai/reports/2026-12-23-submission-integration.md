# 知识库与能力目录结构复核

<!-- architecture-review {"group":"knowledge-backend","structure":"unchanged","reason":"分块和原文读取后复用现有 WeKnora 客户端复核文档元数据，仍由当前知识库服务处理授权与历史观测，接口和存储边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"目录就绪检查与显式选择复用现有能力包及绑定技能的原生正文，校验在原进程内完成，未新增工具、服务或数据源。","diagrams":[]} -->

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"工作流步骤声明的工具由研究服务原有的能力准入方法复核，列表、详情和会话发送沿用现有接口和错误码，服务边界与持久化格式不变。","diagrams":[]} -->

<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"scripts/ci_scope.py 将研究仓入口和 operation.py 纳入既有四路全量，覆盖超出 45 模块限制的调度取消测试。自动化单路补选仓库就绪检查，复用现有作业、分片和时限。","diagrams":[]} -->

Product-Progress: not-required — 本记录仅补充模块结构判断，不记录运行验收结果。
