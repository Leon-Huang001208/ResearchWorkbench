# 长期项目接续、证据复核与留存预览

项目计划、知识库读取和管理员预览分别复用原有 Host、绑定及网关。技能筛选与数据回执不产生业务授权。留存清单由宿主注入。默认仅复用当前账号同一存储根的有效配额估计，清单及回收候选保持未知。就绪查询依赖前序 DataHub 与 Automation 模块，合入后需联验真实查询。冻结实验模块缺失时拒绝引用。

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在现有项目路由及账号存储中保存带版本的计划，恢复时复核引用，不改变委托生命周期。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"复用网关管理员认证，只读汇总当前范围已授权的清单，不启动租户或删除文件。","diagrams":[]} -->
<!-- architecture-review {"group":"knowledge-backend","structure":"unchanged","reason":"沿用冻结证据和原件存储，在两个读取入口分别复核上游授权和内容摘要。","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"按公开技能的已有工具、依赖及数据声明筛选，不增加注册入口或修改工具执行权限。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"验证历史仅由服务端在内存保存，按账号和事实版本查找，不新增持久化表、来源或业务接口。","diagrams":[]} -->

## 留存读权限回归

`cont03` 在网关回调内注销会话、停用账号及强制改密，三项均错误返回 200。修复后 `cont04` 的 14 项受管 WIP 通过，包括上述三项、注入管理员降级后的拒绝、配额缓存隔离与相邻认证回归。回调前后通过原会话同一次认证查询核对角色、启用状态与改密限制。未对生产目录或原件执行检查。

## DataHub 绑定与单期查询联验

隔离进程按包路径加载留存树的绑定及就绪树的查询与仓库，用合成事实和预登记的内存回执执行 `BoundReadiness.query`。修复前，允许路径在读取事实后返回 `blocked/reader_failed`，未查回执。补齐 `require_read_access` 后，每例都查到一条对应版本的回执。正常路径返回 `ready/verified`，读取回执时单独撤回仓库权限或绑定授权均返回 `blocked/access_denied`，不返回事实版本或引用。此处仅验证跨树模块组合，合树后仍需复验。
