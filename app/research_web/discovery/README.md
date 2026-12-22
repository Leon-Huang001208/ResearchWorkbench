# 今日发现读取与手动研究

本模块属于现有 Research Web Host；通过 DataHub（`get_intel_feed` / `ext_golddata_intel` / `providers_intel.py`）获取 Golddata 端点（原 `intel_routes.py` 已下线），
Fed RSS 使用 DataHub 已登记的 `ext_fed/news`。会话、模型执行和历史仍由 Host 已选的研究执行链负责。
模块不启动 Hot、PostgreSQL、采集器或第二调度器。

## Fed RSS 跟踪

`POST /api/research/discovery/registered-feeds/fed` 接收本人 `session_id`、可选的已冻结 `dataset_id`
与 `horizon`，没有 dataset 时实际读取固定 Fed RSS。历史快照可作为已见基线，原读取时间保持不变。
跟踪创建、手动运行、启停及运行历史沿原 `/tracks` 与 Automation 调度器；手动运行入口为
`POST /tracks/{id}/run`，历史为 `GET /tracks/{id}/runs`，写操作继续要求明确用户动作。

执行时重新取得 RSS；成功读取、明确读取时点与条目发布时间分别保留，未知不推成新鲜。
指纹使用稳定条目身份和内容，排除抓取时间与快照 ID。同值定时触发记录 `skipped_unchanged`，
不重复调用模型。实际变化才进入原 FinGPT、Markdown 交付、Host 质量检查及通知判断。
基线按稳定条目 ID 与内容 SHA 保存，只将相对最近已接受集合（尚无接受结果时为初始基线）的新增或修订条目送入报告。
每次运行保留完整当前集合；只有 Host 接受报告后推进已接受集合，质量未通过时仍按原基线修复。
已接受集合保留离开窗口的条目及每个 ID 最近一次已接受的内容 SHA；恢复原样不算新增，实际修订或内容回滚仍按最新已接受 SHA 比较。
同指纹定时观察先记录 `skipped_unchanged`；窗口变化但无新增/修订时记录 `skipped_no_new_material`，不推断官方删除或新发公告，也不调用模型。
旧任务缺少集合时，只能按独立 `registered_feed_baseline` 中的本人会话、精确 dataset 与 manifest SHA 重建；缺引用不猜造基线。
定时/自动触发保留每日一次尝试。Fed 显式手动请求在首次运行或前次运行已 completed 时执行，
包括修复已完成但质量未通过的研究；同 request_id 去重，进行中、未知或中断的运行不重放，历史和每日记录不清零。
冻结材料只包含 RSS 标题和摘要，保留 XML 摘要、原始 pubDate、链接及快照身份；没有抓取公告全文。
RSS 默认报告要求限于所选来源的标题、原始发布日期、链接、摘要及范围，不无条件要求反证、失效条件或分期计数。

## 读取与选材

`DiscoveryService(research, reader=None)` 的 `feed(horizon="medium", refresh=False)` 是有限
GET，只读已有事件及第三方判断，不调用模型或写 Store。缓存以当前用户 Service 实例隔离，90秒
复用、最多6份/8 MiB（含私有预览投影）、30分钟后失效，最多投影60个真实事件和180条原始资讯。来源空、失败、
上游陈旧、未知日期与已有分析错误分别保留；读取失败后保留旧资料会明确标记陈旧。

期限仅表达研究问题范围；来源未提供期限时不伪造分类。每个主题的可选资料是事件归档包，稳定
ID/hash 绑定事件身份及统一display_fields，包含传导/反证/失效、verification、priority、资产、分组及结构存在性；显示判断变化即使revision不变也拒绝。首页摘要不证明正文无变化。首次新研究/跟踪抽屉调用GET /selection：cached_preview校验当前用户的精确feed_id/horizon/theme和event_ids，selection_preview只读完整详情，生成独立scope feed及证据Hash，不改首页feed、不写Store、不创建会话或调用模型。freeze/save再次核对这一详情Hash，变化409；未知或已经prepared的抽屉沿用原请求/会话，不刷新替换。
跟踪保存则先读取批准event_id的完整详情建立基线，refresh_theme后续只读同一批准事件，不依赖首页排名；稳定evidence_sha256覆盖event/articles/revisions/explanation，排除retrieved_at/acquired_at/fetched_at采集时钟。正文/报道变化也触发；缺批准事件/Hash的旧记录不补猜。不存在的传导、反证和失效条件保留空列表。

## 显式研究合同

严格 `Prepare` 字段：`request_id`（UUID字符串）、`feed_id`、`horizon`（short/medium/long）、
`theme_id`、`material_ids`（1至20个、不重复）、`target_mode`（fingpt/claw）、非空`question`
（最多6000字符）。后端仅接受缓存中已登记的选择，不信任浏览器传入正文、URL、版本或哈希。

`await prepare(body)` 再取所选事件详情，比较用户已核对的展示投影/版本及完整证据哈希；发生变化即拒绝。
随后预分配会话ID、持久归属和交接元数据，在 DataHub 发布 `discovery_evidence` 快照与只读
上下文，最后创建并配置同一ID/cwd的真实 DSH 会话。此步骤不发送模型提示。
回执可返回经request_sha256核验的原七字段prepare_request，供同UUID显式恢复配置，不能更换选择或重复发送模型。
成功返回 `snapshot_ready`、`execution_started=false`、会话/快照身份、冻结时间、实际归档
报道清单及哈希。资料源为 `golddata_intel`，不借 CLS、Hot 或 `web_evidence` 身份。

`await execute(handoff_id, request_id)` 是单独的用户提交动作。执行键由交接及上下文哈希固定，
发送前持久 `execution_starting`，只调用一次原有 `ResearchService.send`。受理未知只查原
receipt/DSH历史中的精确标记；同一交接换 request_id 也不能重新发送。没有receipt的发送前
失败为 `failed`，不自动重试。跟踪只有 Host 已绑定的 `automation_research_scope` 才传递其
approved_tools，手动研究不自行增加日程、权限或外部投递。

`await get_handoff(id)` 只查询 DSH，不创建、选模型、重命名或发送提示。丢失创建回执后，找不到
同ID会话保持 `session_outcome_unknown`；相同ID但不同cwd拒绝；发现同ID/cwd则等待显式动作
完成配置。`list_handoffs()` 仅返回当前用户最多100项收据投影。

`trusted_context(sid)` 给原质量合同使用，重新验证会话归属、快照manifest/rows、私有原始
归档以及上下文全部哈希。普通会话返回 `None`；不一致抛结构化错误。返回`cutoff`是本次
冻结时点，不是文章来源时间。质量、报告与输出状态必须取现有 ResearchService/Host 质量
服务；`running`只说明执行已受理，绝不等于质量通过。

私有raw-0001.bin保存已解析detail及选择包经json_bytes规范化的JSON字节，不是远端HTTP压缩/空白等transport原字节，也不是Host抓取URL网页正文；Hash绑定该规范归档。

Store首次显式prepare才增加懒`discovery_handoffs`元数据索引，不保存另一份对话；原始资料
保存在现有会话隔离不可变DataHub归档。跨会话显式复制保留原快照映射，但不授予旧交接执行权。

## 验证

`tests/research_web/test_discovery.py` 使用离线读取器、真实Store/DataHub文件合同和可丢失回执
的DSH替身。覆盖不调用模型、不改旧索引、空/错/陈旧源、选择/版本校验、原始归档、未知时间、
重复请求、未知创建禁止重建、归属与哈希篡改、执行至多一次及持久失败。没有真实模型或生产
服务验收声明。服务器权限与独立跟踪由相邻tracking模块及Host策略维护。

## 原生双栏与最新原始资讯（2026-10-24）

默认原生RWB双栏，使用appearance.css暖灰令牌、字体和控件，不再继承hot-reader的独立配色。最新原始资讯与事件/已有研判分栏，均先按明确发布时间排序后截取；未知时间置后，不以读取时间代替发布或研判时点。保留事件传导、关联资产、反证、跟踪条件与判断履历。

既有Intel /radar与/intelligence通过同一个固定只读reader分别读取；原始资讯最多180条、事件最多60条，共用原90秒/6份/8MiB/30分钟账号内存缓存。两个读取lane分别保存成功/空/失败、原读取时间、本次尝试、最新发布时间、上游缓存状态/明确时点与覆盖信息。一侧失败只保留这一侧旧资料，不能重新赋予旧资料新读取时间；两侧首次失败明确报错。显式refresh跳过Host缓存，只执行既有GET，不触发上游重算、模型或采集计划。上游缺失cache_stale保持not_reported，显式true传递到预览/冻结并阻断跟踪基线，不能改成新鲜。

原始资讯使用news-身份（来源与安全URL的内容地址），source_kind=news、news_id，与event_id分开；无有效身份、冲突版本仅可阅读。内容指纹包括正文/标题/明确发布时间，排除取得时钟与来源的相对time标签。GET selection只读重新取得当前归档；prepare再次核对完整内容及关联指纹，然后复用原DataHub discovery_evidence/唯一DSH两步提交。原始归档是现有源返回内容，不宣称独立抓取链接网页全文。旧event行和旧context v1/SOURCE_POLICY字节不迁移；只有新raw上下文采用v2条件分支。

GET /api/research/discovery/association仅接受本人同一feed中的news_id和已展示event_id；逐次读取指定事件归档，只有article的精确安全URL匹配才建立地址关联，标题近似和同主题无效。最多保留5个已核验候选，记录匹配报道指纹、事件原件和分别报告的研判截止/事件更新时间；缺研判截止保持未知。关系不是事实核验，也不增加独立来源数。GET仅修改有限内存预览，不能创建会话、快照或计划。

raw跟踪继续复用discovery-tracking-v1与原Automation，不更换调度器；批准news_id及显式关联事件范围绑定在锁定定义中，旧event任务的指纹/批准范围/冷恢复保持。原始资讯滚出/radar窗口时标不可观察，不报unchanged、不删除计划、不回退旧档当新观察。已登记的发现任务定义失效时分派直接拒绝，不回退通用执行器。无变化不模型、未知受理不重发、每日一次尝试、模型连接/工具范围与原精确版本质量门保持。

本轮验证只使用隔离Store/DSH替身和只读来源，真实模型、生产跟踪启用及实际常驻切换分别保留NOT_RUN，不能由源码或CI通过推导。

## 场景交接（2026-10-26）

可选 `scenario_id/scenario_inputs` 通过Host纯目录和当前能力版本校验，绑定明确研究截止与
完整所选资料身份；新上下文v3保存方法、输出要求、缺口和仅datahub来源范围。未提供场景时
省略null字段，保留旧七字段请求摘要及v1/v2上下文字节。来源重要性只投影已给出的字段，
日期按Asia/Shanghai自然日判断，不以取得时间替代发布时间。
场景prepare仍不发送，execute和追问沿原send的能力、原生发现、幂等及质量合同。
详见 `docs/research-web-scenario-handoffs.md`；完整资料选择不声称任意网页全文或字符选段功能。


场景质量合同的schema2另绑定全部必需能力资源身份；required/discovered/loaded三类事实分开，
未发现第二能力不能发送，未收到真实加载回调不能因报告可读宣称通过。raw news仅将源明确给出的
规范asset_codes投影为关联，不从标题或简称猜证券。无关联的自选筛选显示缺口而非“没有自选资讯”。

## 情报候选箱

`POST /api/research/discovery/candidates` 用本人预览的 `feed_id`、`theme_id`、`horizon` 重新读取 Golddata 事件详情。GET 同路径只读。按上游事件 ID 聚合，最多 100 篇报道，保留发布者、链接、发布时间和内容摘要哈希。归档更正保留前版指纹并重置已读和处理状态。来源身份依赖发布者与上游报道 ID，缺 ID 时依次使用链接、内容指纹。缺稳定身份时更正可能呈现为新来源。

`POST /api/research/discovery/candidates/{event_id}/actions` 要求 `expected_revision`、`group_id`、`action`。两种 POST 均须明确用户动作。`read` 与 `processed` 独立。`split` 提交非空真子集 `source_ids`，保留拆分映射并撤销分组授权。`authorize` 和 `revoke` 控制单组规则。授权或重新采集时，仅已发布、非预定、未陈旧、上游明确闭环且无阻塞、每篇有发布者、标题、链接及已到发布时间时，建立一条账号内研究待办。`reasons` 列出缺口。上游闭环不代表研究员核验。更正或撤权后旧待办转待复核。显式重新授权且证据齐备时将旧待办转入 `task_history` 并按当前来源重建唯一有效待办，不会调用模型、调度器或通知渠道。此接口不主动轮询来源。
