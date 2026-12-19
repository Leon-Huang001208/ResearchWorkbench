# 腾讯港股不复权日线附注兼容

macOS 后端修复。六列限制使港股带附注的日线整段失败。按[原站抽样](../../docs/overseas-source-audit.md#腾讯港股日线附注)识别第七列后，仍按原顺序校验日期及 OHLCV。受管离线回归先复现 `invalid_series_shape`，修复后混合样本与去掉附注的原始行情完全一致。未对部署实例复测。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"仅在腾讯港股日线解析器内校验可选附注，复用原身份核验、行情输出与失败日志，不引入来源、接口或存储。","diagrams":[]} -->
