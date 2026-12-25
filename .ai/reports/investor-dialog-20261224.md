# 投资大师面对面和独立对比

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"技能目录在现有 React 弹窗中读取同源发布版本并调用既有 Claw 会话接口。各侧请求状态只在组件中保留，未新增路由、服务、持久化或跨服务依赖。","diagrams":[]} -->

Product-Progress: not-required — 本地复核外部草稿 #562，尚未发布。用户入口及费用提示见 [UI 手册](../../docs/research-web-ui.md)。

原实现会在受理后读取失败时恢复草稿，在结果未知时用旧历史清除请求键，且刷新可能展示撤权后的迟到回复。离线回归覆盖单侧受理、双侧重试隔离、刷新与取消前的绑定核验。测试使用模拟接口，不发送真实提问。
