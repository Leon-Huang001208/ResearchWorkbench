# R22 Q6=C 系统回放中的计算输入版本

`review_history` 对每个观察检查披露和系统获知的 UTC 先后。获知早于披露时记录 `before_publication`。即便两者都早于信号，问题仍可见。晚于信号的证据独立保留，状态优先为 `future_information`。

例如年报在 09:29 披露、09:30 获知，09:31 生成信号。`Calculation("fit", cutoff, ("annual@1",))` 若宣称最新输入止于 09:29，就会报告 `after_latest_input`，并分别保留操作名和 `input_revision`。等于 09:30 可用。没有引用的其他观察不参与该步骤的截止比较，仍接受数据层检查。

调用方应在一次审查内用能唯一区分来源、对象、期间和修订的标识，提供已授权且实际使用的全部依赖。按原标识精确匹配，同标识同一对时间可重复，时间冲突报 `ambiguous_revision`，缺版报 `revision_missing`，时间不完整或倒置报 `invalid_input_clock`。不会代选新版。空元组报告 `no_evidence`，旧调用省略版本时仅核查时间。该诊断不验证内容真实性、授权或历史全集，不授予回测资格。

<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"沿用历史诊断纯函数，仅关联调用方提供的版本与时间证据。","diagrams":[]} -->
