# Workflow 已发布组合的可用性

R25 补充 6C、8C。目录根据当前发布版本的步骤检查所引用的 Skill。未发布的步骤编辑不改变可用性。没有关联 Skill 的步骤不占绑定位置。同一 Skill 出现两次就需要两个对应绑定。

例如步骤依次引用甲、无引用、乙、甲，发布清单须依次保存甲、乙、甲。每项的 ID、正整数版本和原生名称必须与当前启用的 Skill 一致。`selection` 省略版本时使用当前启用版本。显式指定主项版本时必须传入当前正整数版本，否则返回 `version_conflict`。主项和关联项均不接受布尔值或浮点数代替版本号。没有任何关联的流程使用显式空列表。

缺项、多项、错序或关联失效时，目录数据预检返回 `unavailable`、`admitted=false` 和 `linked_version_conflict`。预检不会补写清单或跟随新版。检查关联 Skill，必要时编辑 Workflow 并重新发布。有效清单仍需通过原有数据、工具及运行环境检查。

主项及每个不同的关联 Skill 都须有与发布摘要一致的原生文件。绑定正确但文件缺失或内容变化时，预检和选择返回 `native_package_unavailable`。恢复原文件后可重新检查。

关联 Skill 的发布记录必须存在，记录版本须与当前版本相符，且 Skill 自身的绑定必须为显式空列表。记录缺失、版本不符或出现嵌套绑定时，工作流数据预检报告 `linked_version_conflict`，选择时沿用依赖校验的 `blocked_dependencies`。重启读取用户工作流时，异常绑定项不会阻断其他能力加载，也不会自动改写用户发布记录。

`ResearchService.capability_readiness` 优先保留目录已判定的绑定冲突。即使模型工具尚未验证、工作流未声明必需工具，整键缺失 `bindings` 时仍返回 `status=unavailable`、`admitted=false`、`model_tools=unverified` 和 `linked_version_conflict`，不会按空列表处理或改写发布记录。恢复有效绑定后，含 Skill 的工作流仍须通过模型工具验证才能准入。
若工作流已经停用，目录优先报告 `capability_disabled`。此时缺少绑定键也不会触发异常或恢复准入。
