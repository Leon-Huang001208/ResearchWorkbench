"""Pydantic request models, path/query/form aliases, and parameter bundles for report workflow routes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Any, Literal

from fastapi import Depends, Form, Header, Path, Query, UploadFile
from pydantic import BaseModel, ConfigDict, Field


class DraftUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manifest: dict[str, Any] | None = None
    workflow: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None


class WorkflowCopy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", min_length=2, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    version: int | None = Field(default=None, ge=1)


class RenameWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)


class ReorderWorkflowsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_ids: list[str] = Field(min_length=1, max_length=500)


class QuickCreateWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_id: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", min_length=2, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=4000)
    institute_group: str = Field(default="", max_length=80)
    skill_ids: list[str] = Field(default_factory=list, max_length=16)
    datahub_tools: list[str] = Field(default_factory=list, max_length=64)
    instructions: str = Field(default="", max_length=16000)
    blocks: list[dict[str, Any]] = Field(default_factory=list, max_length=128)
    steps: list[dict[str, Any]] = Field(default_factory=list, max_length=32)
    delivery_formats: list[str] = Field(default_factory=lambda: ["html", "md"], max_length=7)
    schedule: dict[str, Any] | None = None
    publish: bool = True


class DispatchRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period_label: str = Field(default="", max_length=80)
    agent_name: str = Field(default="", max_length=80)
    revision_notes: str = Field(default="", max_length=4000)
    webhook_url: str | None = Field(default=None, max_length=500)


class ClaimRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str | None = Field(default=None, max_length=120)
    agent_name: str = Field(default="codex", max_length=80)
    period_label: str = Field(default="", max_length=80)


class ExternalStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["dispatched", "running", "awaiting_review", "failed"] | None = None
    summary: str | None = Field(default=None, max_length=4000)
    data_status: Literal["pending", "passed", "blocked_data"] | None = None
    quality_status: Literal["pending", "passed", "incomplete"] | None = None
    missing: list[str] | None = Field(default=None, max_length=50)
    evidence: list[dict[str, Any]] | None = Field(default=None, max_length=40)
    step_updates: list[dict[str, Any]] | None = Field(default=None, max_length=32)
    failure_code: str | None = Field(default=None, max_length=120)
    agent_name: str | None = Field(default=None, max_length=80)


class ArtifactIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=160)
    content: str
    encoding: Literal["utf-8", "base64"] = "utf-8"
    format_hint: str | None = Field(default=None, max_length=32)
    append: bool = False
    mark_ready_for_review: bool = False
    source_label: str = Field(default="external_harness", max_length=60)
    submission_id: str | None = Field(default=None, min_length=1, max_length=96)


class ReviewRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    notes: str = Field(default="", max_length=4000)
    redispatch: bool = False
    expected_updated_at: float | None = None


class IndependentFile(BaseModel):
    """Host attests an unrelated origin and current access for this exact account request."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)
    principal: str
    session_id: str
    file_id: str
    path: str
    sha256: str
    source_run: str = Field(pattern="^[a-f0-9]{32}$")
    version: str = Field(min_length=1)
    action: Literal["download", "preview"]
    expires: float


class DeliveryPresendVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    filename: str = Field(min_length=5, max_length=160, description="待发送的已定稿 PDF 文件名")
    approval: dict[str, Any] = Field(description="已冻结审批快照")
    scope: dict[str, Any] = Field(description="目标投递范围与定稿清单")
    execution: dict[str, Any] = Field(description="当前交付执行记录")
    event: dict[str, Any] = Field(description="自动化触发事件载荷")
    plan_target: dict[str, Any] = Field(description="交付方案目标配置")
    attempt_id: str | None = Field(default=None, max_length=128, description="重试对应的原尝试 ID")
    authorized: bool = Field(default=True, description="当前主体验证后的发送授权状态")
    group_ready: bool = Field(default=True, description="同组交付依赖是否已全部就绪")


class DeliveryTrackingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    mode: Literal["approve", "assess", "track"] = Field(
        default="track",
        description="核验模式：approve 冻结范围、assess 对比变更、track 评估送达证据",
    )
    scope: dict[str, Any] = Field(description="目标交付范围与定稿清单")
    approval: dict[str, Any] | None = Field(default=None, description="已冻结审批快照")
    execution: dict[str, Any] | None = Field(default=None, description="交付执行记录")
    execution_id: str | None = Field(default=None, max_length=128, description="执行记录 ID")
    now: float | None = Field(default=None, gt=0, description="核验时间戳（秒），省略取当前时间")


class DeliveryCorrectionPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    before: dict[str, Any] = Field(description="原已交付版本元数据")
    after: dict[str, Any] = Field(description="新更正版本元数据")
    history: list[dict[str, Any]] = Field(description="历史受影响交付暴露记录")
    decisions: dict[str, Any] = Field(default_factory=dict, description="各目标替代交付评审决策")
    executions: dict[str, Any] | None = Field(default=None, description="新版替代执行证据")
    execution_ids: dict[str, str] | None = Field(
        default=None, description="各目标对应的新版执行 ID"
    )
    now: float | None = Field(default=None, gt=0, description="核验时间戳（秒）")


class DeliveryNotificationSummaryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    batch: dict[str, Any] = Field(description="已授权账号、接收人与时间窗内的事件匹配批次")


EditorFilename = Annotated[str, Path(description="本期 Office 稿件或底稿的文件名")]
EditorRevision = Annotated[str, Path(description="已保存文件的 SHA-256 摘要")]
SmartTemplateId = Annotated[str, Path(description="智能模板 ID")]
StyleRuleId = Annotated[str, Path(description="写作风格与长期规则 ID")]
WorkflowPathId = Annotated[str, Path(description="固定报告项目 ID")]
RunPathId = Annotated[str, Path(description="报告期次运行 ID")]
CollabPathId = Annotated[str, Path(description="期次章节协作任务 ID")]
QualityIssuePathId = Annotated[str, Path(description="质检问题 ID")]
AnnotationPathId = Annotated[str, Path(description="原位批注 ID")]
ShareGrantPathId = Annotated[str, Path(description="共享授权记录 ID")]
ConflictPathId = Annotated[str, Path(description="并发合稿冲突记录 ID")]
ViewpointPathId = Annotated[str, Path(description="研究观点记录 ID")]
DeliveryPlanPathId = Annotated[str, Path(description="可复用交付方案 ID")]
DeliveryExecPathId = Annotated[str, Path(description="交付执行记录 ID")]
AgentProfilePathId = Annotated[str, Path(description="外部 Agent 配置 ID")]
AgentJobPathId = Annotated[str, Path(description="外部 Agent 执行任务 ID")]
PreviewFilenamePath = Annotated[str, Path(description="编辑稿件文件名")]
PreviewPageNoPath = Annotated[int, Path(ge=1, description="预览页码（从 1 开始）")]
SlotPathId = Annotated[str, Path(description="占位符或章节槽位 ID")]
OoxmlFilenamePath = Annotated[str, Path(description="本期 Office 稿件或底稿文件名")]
TemplatePackagePathId = Annotated[str, Path(description="版本化模板包 ID")]
TemplatePackageVersionPath = Annotated[int, Path(ge=1, description="模板包版本号（从 1 开始）")]

HandoffRunPathId = Annotated[str, Path(description="报告草稿运行 ID")]
EditorOpenRunPathId = Annotated[str, Path(description="已有报告期次运行 ID")]
AgentTaskPathId = Annotated[str, Path(description="本期局部改稿任务 ID")]
DocKeyPath = Annotated[str, Path(description="Office 文档或报告期次对话键")]
GrantIdQuery = Annotated[str, Query(description="作者指定的改稿连接 ID")]
ResourcePathForm = Annotated[str, Form(min_length=1, max_length=240)]
ReadyForReviewForm = Annotated[bool, Form()]
IdempotencyKeyHeader = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=160)]
OptionalIdempotencyKeyHeader = Annotated[
    str | None, Header(alias="Idempotency-Key", max_length=128)
]
ReviewPackFilenameQuery = Annotated[
    str, Query(max_length=160, description="指定对比差异的目标文件名")
]
AgentWorkflowIdQuery = Annotated[
    str, Query(max_length=80, description="可选报告项目 ID，用于返回项目默认 Agent")
]
PreviewForceQuery = Annotated[bool, Query(description="是否忽略缓存强制重新渲染 PDF 与分页图")]
PreviewDownloadQuery = Annotated[bool, Query(description="是否作为附件下载 PDF")]
ManifestOriginQuery = Annotated[
    str | None,
    Query(max_length=240, description="可选 HTTPS 或 localhost 源地址，用于生成 Office 插件清单"),
]
PlaceholderFilenameQuery = Annotated[
    str,
    Query(
        max_length=160,
        description="可选指定稿件文件名（.docx / .pptx / .md），省略时自动选取主报告稿件",
    ),
]
AgainstVersionQuery = Annotated[
    int | None,
    Query(ge=1, description="对比基准版本号；省略时默认与该版本的父版本对比"),
]


@dataclass
class WorkflowBriefParams:
    run_id: str | None = None
    period_label: str | None = None
    include_templates: bool = True


@dataclass
class EditorSourcesParams:
    kind: str | None = Query(
        default=None,
        max_length=120,
        description="可选来源类别筛选（单个或逗号分隔，如 fingpt,logic,market,intel,strategy）",
    )
    q: str = Query(
        default="",
        max_length=200,
        description="可选关键词检索（匹配标题、摘要、来源模块与元数据）",
    )


@dataclass
class EditorUploadForm:
    file: UploadFile
    period: str = Form()
    workflow_id: str = Form("")
    title: str = Form("")
    prompt: str = Form("")
    workbook: UploadFile | None = None


@dataclass
class EditorUploadOfficeForm:
    file: UploadFile
    revision: str = Form()
    base: str = Form()
    resolutions: str = Form("{}")


@dataclass
class HandoffLookupParams:
    request_id: str | None = Query(default=None, max_length=128, description="原保存请求幂等键")
    source_kind: str | None = Query(default=None, max_length=60, description="来源模块类型")
    source_run_id: str | None = Query(default=None, max_length=160, description="来源运行或快照 ID")
    limit: int = Query(default=20, ge=1, le=100, description="最多返回的草稿条数")


@dataclass
class SmartTemplatesListParams:
    scope: str | None = Query(default=None, description="模板粒度筛选：full / section / block")
    dimension: str | None = Query(default=None, description="复用维度筛选")
    q: str = Query(default="", description="关键词搜索")


@dataclass
class SmartTemplatesExtractForm:
    files: list[UploadFile] | None = None
    workbooks: list[UploadFile] | None = None
    workflow_id: str = Form("")
    run_ids: str = Form("")


@dataclass
class SmartUpdateForm:
    period: str = Form(...)
    title: str = Form("")
    workflow_id: str = Form("")
    source_run_id: str = Form("")
    update_mode: str = Form("classified_default")
    style_rule_ids: str = Form("")
    source_doc: UploadFile | None = None
    workbooks: list[UploadFile] | None = None


@dataclass
class StyleRulesListParams:
    status: str | None = Query(
        default=None,
        max_length=24,
        description="规则状态筛选：proposed / confirmed / archived",
    )
    category: str | None = Query(
        default=None,
        max_length=24,
        description="规则类别筛选：writing / structure / data / visual / analysis",
    )
    workflow_id: str | None = Query(
        default=None,
        max_length=80,
        description="按关联报告项目 ID 筛选",
    )
    template_id: str | None = Query(
        default=None,
        max_length=32,
        description="按关联智能模板 ID 筛选",
    )


@dataclass
class ReportLibrarySearchParams:
    query: str = Query(default="", max_length=200, description="全文或自然语言检索关键词")
    space: str = Query(
        default="all", max_length=32, description="空间筛选（all/personal/team/project）"
    )
    symbol: str = Query(default="", max_length=40, description="按资产标的或指数关键词筛选")
    sector: str = Query(default="", max_length=80, description="按行业或主题筛选")
    tag: str = Query(default="", max_length=60, description="按自定义标签筛选")
    author: str = Query(default="", max_length=80, description="按作者筛选")
    workflow_id: str = Query(default="", max_length=80, description="按固定报告项目 ID 筛选")
    period: str = Query(default="", max_length=60, description="按报告期筛选")
    latest_only: bool = Query(default=True, description="是否仅返回每期最新正式版本")
    principal_id: str = Query(
        default="", max_length=80, description="权限校验主体 ID（空为当前账号）"
    )
    principal_groups: str = Query(
        default="", max_length=240, description="权限校验用户组（逗号分隔）"
    )
    is_admin: bool = Query(default=False, description="是否以管理员身份检索")


@dataclass
class ViewpointsListParams:
    workflow_id: str = Query(default="", max_length=80, description="按报告项目 ID 筛选观点")
    symbol: str = Query(default="", max_length=40, description="按标的代码或关键词筛选观点")
    status: str = Query(default="", max_length=40, description="按观点验证状态筛选")
    query: str = Query(default="", max_length=200, description="按原句或指标关键词筛选观点")
    principal_id: str = Query(default="", max_length=80, description="权限校验主体 ID")
    principal_groups: str = Query(
        default="", max_length=240, description="权限校验用户组（逗号分隔）"
    )
    is_admin: bool = Query(default=False, description="是否以管理员身份查询")


@dataclass
class ViewpointsTraceParams:
    query: str = Query(..., min_length=1, max_length=200, description="要溯源的历史观点关键词")
    symbol: str = Query(default="", max_length=40, description="限定资产标的或指数关键词")
    principal_id: str = Query(default="", max_length=80, description="权限校验主体 ID")
    principal_groups: str = Query(
        default="", max_length=240, description="权限校验用户组（逗号分隔）"
    )
    is_admin: bool = Query(default=False, description="是否以管理员身份溯源")


@dataclass
class TemplatePackagesListParams:
    workflow_id: str = Query(default="", max_length=80, description="可选报告项目 ID 过滤")
    fmt: str = Query(
        default="all",
        alias="format",
        max_length=16,
        description="按模板格式过滤：all / docx / pptx / xlsx",
    )


@dataclass
class TemplatePackageUploadForm:
    file: UploadFile
    name: Annotated[str, Form(min_length=1, max_length=160, description="模板包显示名称")]
    workflow_id: Annotated[str, Form(max_length=80, description="可选关联报告项目 ID")] = ""
    description: Annotated[str, Form(max_length=2000, description="模板包说明")] = ""


WorkflowBriefDep = Annotated[WorkflowBriefParams, Depends()]
EditorSourcesDep = Annotated[EditorSourcesParams, Depends()]
EditorUploadDep = Annotated[EditorUploadForm, Depends()]
EditorUploadOfficeDep = Annotated[EditorUploadOfficeForm, Depends()]
HandoffLookupDep = Annotated[HandoffLookupParams, Depends()]
SmartTemplatesListDep = Annotated[SmartTemplatesListParams, Depends()]
SmartTemplatesExtractDep = Annotated[SmartTemplatesExtractForm, Depends()]
SmartUpdateDep = Annotated[SmartUpdateForm, Depends()]
StyleRulesListDep = Annotated[StyleRulesListParams, Depends()]
ReportLibrarySearchDep = Annotated[ReportLibrarySearchParams, Depends()]
ViewpointsListDep = Annotated[ViewpointsListParams, Depends()]
ViewpointsTraceDep = Annotated[ViewpointsTraceParams, Depends()]
TemplatePackagesListDep = Annotated[TemplatePackagesListParams, Depends()]
TemplatePackageUploadDep = Annotated[TemplatePackageUploadForm, Depends()]


DESC: dict[str, str] = {
    "thread_clear": "清空指定文档的 Office/Web AI 助手对话线程。须携带 `X-Research-User-Action: ?1`。",
    "companion_apply": "将 Web 阅读器内采纳的 Word 修订操作写回本期 .docx 原稿。须携带 `X-Research-User-Action: ?1`。",
    "open_in_office": "在 macOS 上用本机 Microsoft Word / Excel / PowerPoint 打开本期 Office 产物。须携带 `X-Research-User-Action: ?1`。",
    "citations_upsert": "保存报告引用绑定。须携带 `X-Research-User-Action: ?1`，缺失或值不符返回 403。",
    "corrections_apply": "应用更正，已定稿报告另建修订版。须携带 `X-Research-User-Action: ?1`，缺失或值不符返回 403。",
    "refresh_data": "触发三路定期报告数据刷新（Mac 原生 DataHub/PIT 快照 / Excel 上传引导 / Wind 平台诚实探针）。须携带 `X-Research-User-Action: ?1`。",
    "rules_check": "执行零 LLM 确定性规则核验（数字、单位、期间、引用与来源多样性）。须携带 `X-Research-User-Action: ?1`。",
    "viewpoints_sync": "将已定稿报告的核心观点同步至 Logic OS。须携带 `X-Research-User-Action: ?1`。",
    "placeholders_bulk": "批量保存或同步本期报告的 placeholders.json 规则。须携带 `X-Research-User-Action: ?1`。",
    "placeholder_upsert": "保存单个占位符/章节槽位的 JSON 规则配置。须携带 `X-Research-User-Action: ?1`。",
    "placeholder_delete": "删除单个占位符槽位的自定义规则覆写。须携带 `X-Research-User-Action: ?1`。",
    "placeholder_rerun": "基于槽位 JSON 规则单节精准重跑（支持 .docx/.pptx/.md，经外置 Harness 或数据绑定执行）。须携带 `X-Research-User-Action: ?1`。",
    "ooxml_charts_update": "无头更新 .docx/.pptx 内嵌原生图表 XML 与 embeddings/*.xlsx 底稿数据。须携带 `X-Research-User-Action: ?1`。",
    "ooxml_workbook_writeback": "向 .xlsx 底稿写回 DataHub/PIT 数据（保留原格式/公式/图表引用并执行必检格与日期校验）。须携带 `X-Research-User-Action: ?1`。",
    "modern_export": "现代 Markdown 研报出版级导出（PDF：Typst/WeasyPrint/HTML-Paged/ReportLab；Word：Pandoc --reference-doc / python-docx 降级）。",
    "pkg_create": "创建版本化模板包 v1（支持 .docx/.pptx/.xlsx 脚手架并原子生成 placeholders.json）。须携带 `X-Research-User-Action: ?1` 且受主账号管理员写边界保护。",
    "pkg_upload": "上传既有 Word/PPT/Excel 母版创建版本化模板包 v1 并原子提取 placeholders.json。须携带 `X-Research-User-Action: ?1`。",
    "pkg_ai_edit": "经外置 Harness 或结构化操作调整模板包并原子联动同步 placeholders.json / extraction_rules.json（生成 vN+1，支持 dry_run 预览与 PPT 防溢出校验）。须携带 `X-Research-User-Action: ?1`。",
    "pkg_rollback": "一键回滚模板包至指定历史版本（生成可审计的新版本快照 vN+1）。须携带 `X-Research-User-Action: ?1`。",
}
