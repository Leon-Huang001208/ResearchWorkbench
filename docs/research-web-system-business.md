# 技术诊断中的业务观测

由集成窗口在管理影响和环境观测提供方都已配置后组合一次，保留网关在请求前后的会话、角色及强制改密检查。

```python
app.state.system_snapshot = business_snapshot_reader(
    accounts, app.state.system_snapshot, app.state.system_impact_source, management_impact
)
```

`management_impact` 必须使用治理批的服务端投影。每次展开或刷新重新读取当前账号的获准运行。读取前后复核管理员身份，跨账号和撤权拒绝整次读取。诊断路由须在 `OSError` 之前处理 `PermissionError`，返回 403 和 `Cache-Control: no-store`。影响源暂不可用时保留当次环境观测，不沿用旧摘要。

数量为可见异常运行数，研究与交付分别归入自动化、交付。失败记为 failed，阻断、版本受阻或待处理记为 waiting，状态混合或无法映射时保留 unknown。空列表不证明正常。已有同类直接观测优先。运行摘要没有设备或服务依赖证据，省略 depends_on，诊断保留未确认。摘要不返回运行标识、人员、重试动作、原始错误或技术明细。此接入不启动租户、调度或设备任务。
