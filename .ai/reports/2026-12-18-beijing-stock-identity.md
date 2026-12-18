# 北交所股票身份校验

macOS 功能修复。`920185.BJ` 在报价、公司概况和日线合同中均触发 `invalid_asset`，原共享校验器仅接受沪深股票。显式启用北交所 920 代码后，保留沪深专用合同，修正 AKShare 目录的市场映射和东财公司概况的请求校验。

离线回归先在报价合同复现错误。首次组合检查因股东历史用例所属类写错而未执行，修正后 15 项通过，含模拟 SDK 参数、跨市场拒绝及既有股东历史限制。未据此认定上游数据可用或完成部署。

<!-- architecture-review {"group":"datahub","structure":"unchanged","diagrams":[],"reason":"沿用股票报价、资料和日线的原有路由及来源，只修正交易所校验和证券目录映射。"} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","diagrams":[],"reason":"仅在现有研发进展数据中登记北交所股票修复范围，不改变组件、路由与交互。"} -->
