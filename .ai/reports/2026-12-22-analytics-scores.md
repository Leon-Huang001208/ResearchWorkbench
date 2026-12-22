# Analytics 评分试算

合成样例中正向 80 分、逆向 20 分按 3 比 1 加权得 65，改等权得 50。真实 Host 测试覆盖显式操作、请求大小、非法输入、缺项和跨期贡献变化。用户提交的来源和方法版本仅用于当前请求，不作为实际投资或历史准入凭证。

复审曾发现替代权重键去空格后相互覆盖，两种顺序分别得到 65 和 50。修复后两种顺序都返回 422。API 手册同步列出显式动作、长度和 64 KiB 限制。

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在现有 Research Web Host 注册无状态评分试算，复用既有研究请求保护，不增加服务或存储。","diagrams":[]} -->
<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"复用 Host 测试夹具验证试算隔离，市场评分的生产准入和封存摘要保持原样。","diagrams":[]} -->
<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"接口在现有研究框架手册与 Atlas 分类中展示，原有导航、生成流程与访问边界保持不变。","diagrams":[]} -->
