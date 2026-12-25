# 旧报告日程移交

<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"复用现有报告目录锁、报告日程计算和 Automation 服务，不增加路由、执行器或存储。","diagrams":[]} -->

Product-Progress: not-required — 本批补齐现有预览和移交的安全检查，页面随父任务集成。

macOS Web 离线夹具覆盖周报新旧触发时间、旧计划停用顺序、重复触发、异常回滚和执行权限限制。模拟仅核对下一次触发，不生成正式报告。两个文件之间断电可能留下双停状态，需核对原日程及迁移 ID 后恢复。未运行真实计划、外发或数据库迁移。共享 README 复核、独立评审与 CI 由父任务处理。
