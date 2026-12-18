# 港美个股行情来源

macOS 功能开发。单栏和公司档案缺少行情来源，React 挂载和兼容 HTML 用例均先复现，修复后功能分支资产与自选测试 431 项通过。首次集成检查指出模块说明缺失，本次补齐。未改变安装、查询或授权。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"F5 单栏复用现有资料行，双栏布局不变。F9 速览与档案复用同一来源行，缺失时省略。","diagrams":[]} -->

<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"沿用当前证券报价和日线元数据，优先显示有效报价来源，独立保留财报提供方，不增加请求或持久化字段。","diagrams":[]} -->
