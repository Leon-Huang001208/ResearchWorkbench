"""Reviewed OpenAPI parameter descriptions.

This module only enriches OpenAPI metadata: it never validates, coerces or
rewrites request or response values. Descriptions are keyed by location and
name so one accurate entry covers every operation that shares the parameter.
Prefix overrides handle names whose meaning depends on the route family.

Every entry must stay true to the live handler. ``tests/research_web/
test_api_parameter_docs.py`` fails when an operation parameter has no
description or when an override no longer matches a real route.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI

HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}

DEFAULTS: dict[str, str] = {
    "header:Idempotency-Key": "客户端重试标识；结果复用与参数冲突规则由当前接口决定",
    "header:X-Research-MCP-Key": "内部 MCP 工具调用键",
    "header:X-Research-User-Action": "显式用户写意图确认头（固定为 ?1），防止跨源或后台误写",
    "header:idempotency-key": "客户端重试标识；结果复用与参数冲突规则由当前接口决定",
    "path:action": "机器人动作：run、enable、disable 或 delete",
    "path:aid": "审批 ID",
    "path:alert_id": "资产提醒 ID",
    "path:approval_id": "MCP 审批 ID",
    "path:artifact_id": "历史报告产物 ID",
    "path:asset": "自选列表内的标的代码或资产标识",
    "path:assignment_id": "当前账号复核收件箱中的独立研究复核分配 ID",
    "path:automation_id": "自动化任务 ID",
    "path:batch_id": "批次 ID",
    "path:binding_id": "管理员月度数据源绑定记录 ID",
    "path:block": "资产观察区块名（overview、history、valuation 等）",
    "path:bot_id": "研究机器人 ID",
    "path:brief_id": "热点简报 ID",
    "path:capability_id": "数据能力 ID",
    "path:channel_id": "投递渠道 ID",
    "path:cid": "能力 ID",
    "path:claim_id": "逻辑命题或证伪项 ID",
    "path:dataset_id": "本地数据存储数据集 ID",
    "path:decision_id": "AI 数据源接入待决事项 ID",
    "path:did": "数据集 ID",
    "path:digest": "插件内容摘要（安装标识）",
    "path:dossier_id": "研究档案 ID",
    "path:draft_id": "自动化草稿 ID",
    "path:edition_date": "AI 日报期号日期（YYYY-MM-DD）",
    "path:eid": "档案证据 ID",
    "path:event_id": "事件 ID",
    "path:fact_id": "AI 事实分组 ID",
    "path:fid": "会话文件 ID",
    "path:field_code": "全局标准数据字典字段编码（如 equities.close、financials.net_profit_parent）",
    "path:grant_id": "管理员 AI 研报解读授权记录 ID",
    "path:handoff_id": "交接请求 ID",
    "path:id_or_symbol": "逻辑标的实体 ID 或标准证券代码（如 002290.SZ）",
    "path:identifier": "业务标识",
    "path:identity": "模型配置标识",
    "path:import_id": "自选导入批次 ID",
    "path:installation_id": "MCP 安装 ID",
    "path:item_id": "条目 ID（AI 资讯或集成项）",
    "path:job_id": "资产历史任务 ID",
    "path:key": "对象键",
    "path:lid": "档案关联 ID",
    "path:mode": "产品模式：claw 或 fingpt",
    "path:month": "月份（YYYY-MM）",
    "path:note_id": "资产笔记 ID",
    "path:observation_id": "资产观察 ID",
    "path:page": "研究项目草稿所绑定材料的原文页码（从 1 开始）",
    "path:plan_id": "热点简报计划 ID",
    "path:probe_id": "数据源探测 ID",
    "path:project_id": "项目 ID",
    "path:provider_id": "报告供应商 ID",
    "path:qid": "研究会话问题 ID",
    "path:query_id": "研究台查询 ID",
    "path:registry_id": "MCP Registry ID",
    "path:request_id": "请求 ID",
    "path:request_key": "交接请求键",
    "path:resource_path": "版本资源相对路径",
    "path:run_id": "运行 ID",
    "path:scenario_id": "研究场景 ID",
    "path:scope_key": "系统数据域键（market、intel、calendar、discovery、frameworks、event_timeline、market_scoring）",
    "path:server_name": "MCP 服务器名",
    "path:session_id": "研究会话 ID",
    "path:sha": "原始文件 SHA-256",
    "path:sid": "研究会话 ID",
    "path:skill_id": "研究机器人技能 ID",
    "path:slug": "稳定 URL slug",
    "path:source": "事件来源键（如 fed_fomc、bls_cpi）",
    "path:source_id": "数据源 ID",
    "path:source_session_id": "来源研究会话 ID",
    "path:story_id": "AI 资讯故事 ID",
    "path:study_id": "事件研究 ID",
    "path:symbol": "标准证券代码或标的代码（如 600519.SH、000001.SZ、600519）",
    "path:task_id": "AI 数据源自主接入任务 ID",
    "path:tool_name": "统一 DataHub 业务工具名称",
    "path:track_id": "发现跟踪任务 ID",
    "path:user_id": "用户标识，用于读写该用户的自然语言语义偏好",
    "path:verification_id": "本机集成验证 ID",
    "path:version": "版本号",
    "path:watchlist_id": "自选列表 ID",
    "path:workflow_id": "报告 Workflow ID",
    "query:admission_state": "事件准入状态筛选（如 confirmed）",
    "query:anchor": "日历锚定日期（YYYY-MM-DD）；省略时以当日为基准",
    "query:as_of": "评分时点（含时区的 ISO 8601 时间）；省略时使用当前 UTC 时间",
    "query:asset": "按关联标的代码或资产标识筛选",
    "query:automation_id": "按自动化任务 ID 筛选",
    "query:before": "上一页返回的 next_before 运行 ID；返回该运行之后的较早记录",
    "query:beta_stage": "按主线 Beta 周期阶段筛选（startup、resonance、exhausted、overseas_suppressed、ebbing、watch）",
    "query:broker": "按本地研报库券商目录筛选",
    "query:category": "分类筛选",
    "query:code": "证券代码",
    "query:cursor": "分页游标；续页时沿用上页返回的游标",
    "query:domain": "按主线研究域筛选（industry、macro、commodity、liquidity、strategy）",
    "query:dossier_id": "按研究档案 ID 筛选",
    "query:dry_run": "仅预演不写入（默认 true）",
    "query:enable": "确认后是否立即启用自动化（默认 false）",
    "query:end": "结束日期（含）",
    "query:entity_id": "按逻辑标的实体 ID 筛选",
    "query:event_id": "按事件 ID 筛选",
    "query:feed_id": "发现信息流 ID",
    "query:fields": "逗号分隔的按需聚合子域筛选（如 bars,pit,watchlist；省略时返回全部子域）",
    "query:format": "导出格式（默认 json）",
    "query:horizon": "时间跨度：short、medium、long",
    "query:id": "证据对象 ID",
    "query:include_archived": "是否包含已归档档案（默认 false）",
    "query:include_revoked": "是否包含已撤销的授权或数据绑定记录（默认 false）",
    "query:index_id": "指数标识：SSE、CSI300、CHINEXT、SP500、NASDAQ 等",
    "query:issuer": "OAuth issuer",
    "query:lifecycle": "事件生命周期：announced、occurred、ongoing 等",
    "query:limit": "返回条数上限",
    "query:market": "市场范围：all、ab、hk、us",
    "query:mode": "产品模式：claw 或 fingpt",
    "query:news_id": "新闻 ID",
    "query:observation_id": "按资产观察 ID 筛选",
    "query:offset": "跳过的记录数（从 0 开始）",
    "query:owner": "按目标账号标识筛选管理员自助授权与数据绑定记录",
    "query:preview": "true 时 HTML/PNG 以内联方式返回；其余类型仍作为附件下载",
    "query:provider_id": "数据供应商标识（如 wind、tushare、akshare、baostock、tinysoft、openbb）",
    "query:q": "搜索关键词",
    "query:range": "统计区间：today、7d、30d、custom",
    "query:refresh": "是否强制刷新缓存（默认按接口）",
    "query:registry_id": "按 MCP Registry ID 筛选",
    "query:review_status": "按投料拆解批次审阅状态筛选（pending、committed、discarded）",
    "query:revision": "事件修订号",
    "query:rule": "策略信号规则：volume_stall、sma5_close 等",
    "query:scope": "集成状态范围：all、data、local",
    "query:search": "搜索关键词",
    "query:section": "研究台查询分区：market、assets、funds 等",
    "query:session_id": "按研究会话 ID 筛选",
    "query:sha256": "证据文件 SHA-256",
    "query:source_id": "数据源标识",
    "query:stage": "按标的生命周期阶段筛选（watchlist_dormant、watchlist_triggered、tracking、core_holding、beta_trade_only、blocked_refuted）",
    "query:start": "开始日期（含）",
    "query:state": "状态筛选",
    "query:symbol": "标的代码筛选",
    "query:target_symbol": "按目标标的代码筛选拆解批次",
    "query:target_theme_slug": "按目标主线 slug 筛选拆解批次",
    "query:theme": "按归属主线 slug 筛选逻辑标的",
    "path:theme_id": "热点主线或发现主题 ID",
    "query:theme_id": "发现主题 ID",
    "query:theme_slug": "按关联主线 slug 筛选硬事件时间窗",
    "query:tier": "更新等级筛选（S、A、B、C）",
    "query:tool_id": "DataHub 业务工具 ID 筛选",
    "query:type": "证据类型：dataset、file、source",
    "query:verdict": "按标的定性分层筛选（core_alpha、beta_flawed、event_only、high_risk_blocked、unrated）",
    "query:version": "版本号",
}

# (location, name, path prefix, description). More specific prefixes first.
PREFIX_OVERRIDES: tuple[tuple[str, str, str, str], ...] = (
    (
        "query",
        "format",
        "/api/research/data/local-store/datasets/",
        "返回格式：records（行数组，默认）或 columnar（列式字典）",
    ),
    (
        "path",
        "approval_id",
        "/api/research/datahub/execution/",
        "DataHub 超额纳入更新计划的审批单 ID",
    ),
    ("path", "draft_id", "/api/research/strategy-experiments/", "策略实验工作草稿 ID"),
    (
        "query",
        "q",
        "/api/research/research-drafts/local-catalog",
        "按本地研报库文件名或路径关键词筛选",
    ),
    (
        "query",
        "limit",
        "/api/research/research-drafts/local-catalog",
        "本地研报库返回条数上限（1–200，默认 50）",
    ),
    (
        "query",
        "q",
        "/api/research/research-drafts/",
        "按 PIT 湖 ETF 代码或名称关键词筛选",
    ),
    (
        "query",
        "limit",
        "/api/research/research-drafts/",
        "回测载体返回条数上限（1–200，默认 50）",
    ),
    (
        "query",
        "status",
        "/api/research/logic/",
        "硬事件时间窗状态筛选：upcoming、triggered 或 passed",
    ),
    (
        "path",
        "action",
        "/api/research/sessions/",
        "文件动作：download 或 preview",
    ),
    ("path", "did", "/api/research/dossiers/", "研究档案 ID"),
    (
        "path",
        "name",
        "/api/research/sessions/",
        "数据集文件名：rows.csv、rows.json 或 manifest.json",
    ),
    (
        "path",
        "name",
        "/api/research/data/system/",
        "数据集文件名：rows.csv、rows.json 或 manifest.json",
    ),
    ("path", "name", "/api/research/plugins/", "插件源文件相对路径"),
    ("path", "name", "/api/research/documentation/", "架构文档文件名"),
    (
        "path",
        "key",
        "/api/research/aihot/reports/",
        "报告期号：日报 YYYY-MM-DD、周报 YYYY-Www、月报 YYYY-MM",
    ),
    ("path", "key", "/api/research/aihot/", "AI 媒体对象键"),
    ("path", "key", "/api/research/plugins/", "插件内 MCP 条目键"),
    (
        "path",
        "kind",
        "/api/research/aihot/reports/",
        "报告周期：daily、weekly、monthly",
    ),
    (
        "path",
        "kind",
        "/api/research/ai-news/feeds/",
        "订阅源类型：selected、selected-full、all、daily 等",
    ),
    ("path", "identifier", "/api/research/knowledge/", "资料证据标识"),
    ("path", "identifier", "/api/research/events/", "事件标识"),
    (
        "path",
        "project_id",
        "/api/research/report-projects/",
        "历史报告项目 ID",
    ),
    ("query", "state", "/api/research/mcp/oauth/", "OAuth state（防伪随机值）"),
    ("query", "code", "/api/research/mcp/oauth/", "OAuth 授权码"),
    ("query", "kind", "/api/research/dossiers/", "信号或时间线类型筛选"),
    ("query", "kind", "/api/research/capabilities", "能力类型筛选"),
    (
        "query",
        "kind",
        "/api/research/hot/aihot/digest",
        "AIHOT 远程简报周期：daily、weekly、monthly",
    ),
    (
        "query",
        "kind",
        "/api/research/discovery/",
        "研报或公告条目类型（如 report、announcement 等）",
    ),
    (
        "query",
        "tab",
        "/api/research/discovery/research-docs",
        "研报公告视图分栏（如 all、report、announcement、transcript、brief、overseas、quant、local）",
    ),
    (
        "query",
        "source",
        "/api/research/discovery/research-docs",
        "来源通道筛选（all、zhiqiu、eastmoney、golddata、local 等）",
    ),
    (
        "query",
        "sort_by",
        "/api/research/discovery/research-docs",
        "排序方式（如 time 按时间倒序或 relevance 按相关度）",
    ),
    (
        "query",
        "negative_only",
        "/api/research/discovery/research-docs",
        "是否仅返回负面/风险提示类公告或研报",
    ),
    (
        "query",
        "attach_id",
        "/api/research/discovery/research-docs/pdf/preview",
        "研报 PDF 附件唯一标识",
    ),
    (
        "query",
        "filename",
        "/api/research/discovery/research-docs/pdf/preview",
        "下载或预览时使用的目标文件名",
    ),
    (
        "query",
        "download",
        "/api/research/discovery/research-docs/pdf/preview",
        "是否以附件下载方式（Content-Disposition: attachment）返回 PDF",
    ),
    (
        "query",
        "pic_id",
        "/api/research/discovery/research-charts/",
        "研报图表唯一标识",
    ),
    (
        "query",
        "doc_id",
        "/api/research/discovery/research-charts/image",
        "所属研报文档标识",
    ),
    (
        "query",
        "filename",
        "/api/research/discovery/research-charts/excel",
        "导出图表 Excel 时使用的目标文件名",
    ),
    (
        "path",
        "filename",
        "/api/research/report-runs/",
        "固定报告运行产物文件名（不含路径遍历）",
    ),
    (
        "query",
        "include_templates",
        "/api/research/report-runs/",
        "是否在任务简报中包含关联模板底稿元数据",
    ),
    (
        "query",
        "due_only",
        "/api/research/report-workflows/due",
        "是否仅返回当前已到期或待派发的固定报告工作流",
    ),
    (
        "query",
        "include_drafts",
        "/api/research/report-workflows/due",
        "是否在到期/待办巡检列表中包含草稿状态的报告工作流",
    ),
    (
        "query",
        "run_id",
        "/api/research/report-workflows/",
        "可选指定某次运行 ID，用于拉取该期次的完整外部执行简报",
    ),
    (
        "query",
        "period_label",
        "/api/research/report-workflows/",
        "可选目标期次标签（如 2026-W50 或 2026-12-11）",
    ),
    (
        "query",
        "include_templates",
        "/api/research/report-workflows/",
        "是否在工作流简报中附带模板文件清单",
    ),
    ("query", "page", "/api/research/aihot/topics/", "页码（从 1 开始）"),
    (
        "query",
        "view",
        "/api/research/sessions",
        "会话视图：active、deleted、all",
    ),
    (
        "query",
        "start",
        "/api/research/operations/",
        "自定义统计开始日期（YYYY-MM-DD，UTC，含当日）",
    ),
    ("query", "end", "/api/research/operations/", "自定义统计结束日期（YYYY-MM-DD，UTC，含当日）"),
    ("query", "market", "/api/research/assets/search", "按市场筛选，默认 ALL，可选 CN、HK、US"),
    (
        "query",
        "asset_type",
        "/api/research/assets/search",
        "按资产类型筛选，默认 all，可选 stock（股票）、index（指数）",
    ),
    ("query", "market", "/api/research/events", "按事件关联市场筛选：CN、US、HK"),
    (
        "query",
        "view",
        "/api/research/events/calendar-feed",
        "财经日历视图粒度：week（周视图）或 month（月视图）",
    ),
    ("path", "probe_id", "/api/research/local-integrations/", "本机集成探测 ID"),
    ("path", "slug", "/api/research/frameworks/", "研究框架目录中的 slug"),
    ("path", "slug", "/api/research/aihot/topics/", "AI 资讯主题 slug"),
    (
        "header",
        "Idempotency-Key",
        "/api/research/delivery-channels/",
        "可选客户端幂等键（8-128位字母数字或 _.:-）；同渠道重放返回既有回执，键冲突返回 409，格式非法返回 400",
    ),
    (
        "query",
        "domain",
        "/api/research/datahub/governance/",
        "标准数据字典业务域筛选（equities、financials、macro、bonds、funds、announcements、events）",
    ),
    (
        "query",
        "q",
        "/api/research/datahub/governance/",
        "字段编码/别名或研究对象代码/名称查询关键词",
    ),
    (
        "query",
        "stage",
        "/api/research/datahub/governance/",
        "来源能力成熟度阶段筛选（L0、L1、L2、L3、L4、L5）",
    ),
    (
        "query",
        "as_of",
        "/api/research/datahub/governance/",
        "可选历史时点日期（YYYY-MM-DD），用于核对更名或退市前后的对象状态",
    ),
    (
        "query",
        "state",
        "/api/research/datahub/onboarding/",
        "按接入状态机阶段筛选：discovered、triaged、paused_for_decision、mapped、verified_l4、awaiting_default_approval、promoted 或 rejected",
    ),
    (
        "query",
        "limit",
        "/api/research/datahub/onboarding/",
        "返回接入任务条数上限（1–200，默认 50）",
    ),
    (
        "path",
        "proposal_id",
        "/api/research/datahub/rsi/",
        "DataHub 工具契约自进化（RSI）提案 ID",
    ),
    (
        "query",
        "tool_name",
        "/api/research/datahub/rsi/",
        "按 DataHub 业务工具名称筛选 RSI 遥测或自进化提案",
    ),
    (
        "query",
        "outcome",
        "/api/research/datahub/rsi/telemetry",
        "按调用结果筛选遥测事件：ok、normalized_ok、contract_violation、runtime_error 或 empty_result",
    ),
    (
        "query",
        "status",
        "/api/research/datahub/rsi/proposals",
        "按提案生命周期状态筛选：pending、verified、active、rejected 或 rolled_back",
    ),
    (
        "query",
        "limit",
        "/api/research/datahub/rsi/",
        "返回 RSI 遥测或自进化提案条数上限（1–500）",
    ),
    (
        "query",
        "as_of",
        "/api/research/platform-v3/knowledge/graph/query",
        "PIT 历史图谱查询时点（ISO 8601 UTC 时间戳），仅返回该时点生效且已披露的关系边",
    ),
    (
        "query",
        "subject_id",
        "/api/research/platform-v3/",
        "按主体实体或研究对象 ID 筛选",
    ),
    (
        "query",
        "object_id",
        "/api/research/platform-v3/knowledge/graph/query",
        "按目标实体 ID 筛选关系边",
    ),
    (
        "query",
        "predicate",
        "/api/research/platform-v3/knowledge/graph/query",
        "按关系谓词筛选（如 supplies_to、competes_with、controls）",
    ),
    (
        "query",
        "min_confidence",
        "/api/research/platform-v3/knowledge/graph/query",
        "关系边最低置信度阈值（0.0 到 1.0）",
    ),
    (
        "query",
        "respect_known_at",
        "/api/research/platform-v3/knowledge/graph/query",
        "是否同时校验 known_at <= as_of 以防止未来信息泄漏（默认 true）",
    ),
    (
        "query",
        "actor_id",
        "/api/research/platform-v3/knowledge/memories",
        "当前查询发起者用户 ID，用于强制校验 personal/team 作用域与撤权状态",
    ),
    (
        "query",
        "team_ids",
        "/api/research/platform-v3/knowledge/memories",
        "当前用户所属团队 ID 列表（逗号分隔），用于过滤 team 作用域记忆",
    ),
    (
        "query",
        "scope",
        "/api/research/platform-v3/knowledge/memories",
        "长期研究记忆作用域筛选：personal 或 team",
    ),
    (
        "query",
        "taxonomy",
        "/api/research/platform-v3/capabilities/industry-map",
        "行业分类体系筛选：SW、GICS 或 CUSTOM",
    ),
    (
        "query",
        "min_level",
        "/api/research/platform-v3/capabilities/industry-map",
        "最低行业能力成熟度筛选：L0、L1、L2、L3 或 L4",
    ),
    (
        "query",
        "as_of",
        "/api/research/platform-v3/scheduler/nodes",
        "可选心跳鲜活度评估时点（ISO 8601 UTC 时间戳）；省略时使用当前 UTC 时间",
    ),
    (
        "path",
        "handover_id",
        "/api/research/platform-v3/cutover/handovers/",
        "模块切换交接清单 ID",
    ),
    (
        "path",
        "module_id",
        "/api/research/platform-v3/cutover/fallback/",
        "目标模块标识（如 knowledge、capabilities、scheduler）",
    ),
    (
        "query",
        "workspace_id",
        "/api/research/platform/finops/summary",
        "可选工作区 ID 筛选；指定时返回该工作区的 LLM 成本账本与预算护栏状态",
    ),
    (
        "query",
        "since_utc",
        "/api/research/platform/analytics/funnel",
        "可选统计起始时间（ISO 8601 UTC 时间戳，含该时刻）",
    ),
    (
        "query",
        "until_utc",
        "/api/research/platform/analytics/funnel",
        "可选统计截止时间（ISO 8601 UTC 时间戳，含该时刻）",
    ),
    (
        "query",
        "limit",
        "/api/research/platform/analytics/funnel",
        "零结果检索与失败工具排行榜返回条数上限（1–100，默认 10）",
    ),
    (
        "query",
        "event_type",
        "/api/research/platform/events/stats",
        "可选领域事件类型筛选（如 lake.sync.completed、report.published、watchlist.updated、account.offboarded）",
    ),
    (
        "query",
        "limit",
        "/api/research/platform/events/stats",
        "返回的近期领域事件条数上限（0–256，默认 20）",
    ),
    (
        "query",
        "lane",
        "/api/research/platform/backpressure/status",
        "可选背压限流通道名称筛选（如 export、backtest、probe）；省略时返回全部通道状态",
    ),
    (
        "query",
        "cadence",
        "/api/research/rsi-today/command-deck",
        "今日投研指挥台节奏视图：daily（日度）、weekly（周度）或 monthly（月度）",
    ),
    (
        "query",
        "depth",
        "/api/research/rsi-today/command-deck",
        "今日指挥台阅读深度：1m（一分钟结论）、5m（五分钟摘要）或 deep（完整证据）",
    ),
    (
        "query",
        "session_slot",
        "/api/research/rsi-today/command-deck",
        "可选交易时段槽位覆盖（pre_market、intraday、post_market）",
    ),
    (
        "query",
        "available_minutes",
        "/api/research/rsi-today/command-deck",
        "用户当前可用决策时长预算（分钟，用于按优先级裁剪并延后低优事项）",
    ),
    (
        "path",
        "strategy_id",
        "/api/research/rsi-studio/strategies/",
        "策略工坊策略唯一标识",
    ),
    (
        "query",
        "library_scope",
        "/api/research/rsi-studio/factors",
        "可选因子库作用域筛选：draft（个人草稿库）或 shared（共享库）",
    ),
    (
        "query",
        "lifecycle_stage",
        "/api/research/rsi-studio/factors",
        "可选因子生命周期阶段筛选（R0–R6）",
    ),
    (
        "query",
        "status",
        "/api/research/rsi-knowledge/reports",
        "可选研报状态筛选（如 active、needs_revalidation、invalidated）",
    ),
    (
        "query",
        "dedup_status",
        "/api/research/rsi-knowledge/reports",
        "可选研报去重状态筛选（unique、exact_duplicate、layout_variant、content_revision、secondary_citation）",
    ),
    (
        "query",
        "validity_status",
        "/api/research/rsi-knowledge/lineage/methods",
        "可选方法有效性状态筛选（valid、needs_revalidation、invalidated）",
    ),
    (
        "query",
        "include_merged",
        "/api/research/rsi-knowledge/graph",
        "是否在知识图谱查询结果中包含已合并归档的历史实体节点",
    ),
    (
        "query",
        "queue_status",
        "/api/research/rsi-knowledge/obsidian/annotations",
        "可选 Obsidian 回流批注队列状态筛选（默认 candidate_review）",
    ),
    (
        "query",
        "target_id",
        "/api/research/rsi-knowledge/obsidian/annotations",
        "可选按目标研报/方法/实体标识筛选 Obsidian 批注",
    ),
)


def parameter_description(location: str, name: str, path: str) -> str | None:
    """Return the reviewed description for one OpenAPI parameter, if any."""

    for target_location, target_name, prefix, description in PREFIX_OVERRIDES:
        if target_location == location and target_name == name and path.startswith(prefix):
            return description
    return DEFAULTS.get(f"{location}:{name}")


def _enrich(schema: dict[str, Any]) -> None:
    for path, item in (schema.get("paths") or {}).items():
        if not isinstance(item, dict):
            continue
        for method, operation in item.items():
            if method.lower() not in HTTP_METHODS or not isinstance(operation, dict):
                continue
            for parameter in operation.get("parameters") or []:
                if not isinstance(parameter, dict) or parameter.get("description"):
                    continue
                description = parameter_description(
                    str(parameter.get("in") or ""),
                    str(parameter.get("name") or ""),
                    path,
                )
                if description:
                    parameter["description"] = description


def install_openapi_parameter_docs(app: FastAPI) -> None:
    """Attach the glossary to this app's lazily built OpenAPI schema."""

    original = app.openapi

    def openapi() -> dict[str, Any]:
        schema = app.openapi_schema or original()
        _enrich(schema)
        app.openapi_schema = schema
        return schema

    app.openapi = openapi  # type: ignore[method-assign]
