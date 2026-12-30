"""Open pluggable external agent registry and real execution engine for Reports.

Supports zero-lock-in switching across any external agent:
- local_cli: auto-discovered CLIs (claude, codex, opencode, openclaw, agy, hermes-agent) + unlimited custom commands
- desktop_app: installed desktop AI apps (WorkBuddy, Claude Desktop, or any custom macOS .app) via app launch + MCP / prompt handoff
- webhook: any HTTP/HTTPS agent endpoint
- openai_compatible: any OpenAI-compatible chat/completions API (cloud or local Ollama/vLLM)
- mcp: personal Harness MCP connections
"""

from __future__ import annotations

import copy
import difflib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from contextlib import suppress
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..harness_registry import (
    BUILTIN_HARNESSES,
    EXTRA_BIN_DIRS,
    HarnessRegistryError,
    HarnessRegistryService,
    SaveHarnessRequest,
    resolve_executable,
    resolve_secret_token,
    search_path,
    validate_http_url,
)
from . import editor as report_editor
from . import smart_update as _smart_update
from .models import WorkflowError
from .office_edits import OfficeDocument

log = get_logger(__name__)

_STORE_LOCK = threading.RLock()
_ACTIVE_PROCS_LOCK = threading.Lock()
_ACTIVE_PROCS: dict[str, subprocess.Popen[str]] = {}
_JOBS_MEM: dict[str, dict[str, Any]] = {}

_EXTRA_BIN_DIRS = EXTRA_BIN_DIRS

_NUMBER_RE = re.compile(
    r"(?:[+＋﹢−－﹣-][ \t\u00a0\u3000]*)?\d+(?:[,，]\d{3})*(?:[.．]\d+)?[%％]?"
)

ReasoningEffort = Literal["", "off", "none", "low", "medium", "high", "max", "ultra", "persistent"]
_VALID_REASONING_EFFORTS: frozenset[str] = frozenset(
    {"", "off", "none", "low", "medium", "high", "max", "ultra", "persistent"}
)


def normalize_reasoning_effort(raw: Any) -> str:
    """Validate and normalize reasoning effort to FinGPT V3 canonical enum."""
    cleaned = str(raw or "").strip().lower()
    if cleaned not in _VALID_REASONING_EFFORTS:
        raise WorkflowError(
            f"不支持的思考档位「{cleaned}」，仅允许 off / none / low / medium / high / max / ultra / persistent",
            "invalid_reasoning_effort",
            422,
        )
    return cleaned


def _search_path() -> str:
    return search_path()


BUILTIN_CLI_AGENTS: list[dict[str, Any]] = [
    copy.deepcopy(item) for item in BUILTIN_HARNESSES if item.get("reports_supported", True)
]


class SaveAgentProfileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(default="", max_length=80)
    name: str = Field(..., min_length=1, max_length=120)
    kind: Literal["local_cli", "desktop_app", "webhook", "openai_compatible", "mcp"]
    description: str = Field(default="", max_length=400)
    command: str = Field(default="", max_length=260)
    args: list[str] = Field(default_factory=list, max_length=40)
    input_mode: Literal["arg", "stdin"] = "arg"
    app_path: str = Field(default="", max_length=400)
    url_scheme: str = Field(default="", max_length=120)
    mcp_config_path: str = Field(default="", max_length=400)
    model: str = Field(default="", max_length=120)
    model_flag: str = Field(default="--model", max_length=40)
    working_dir: str = Field(default="", max_length=400)
    url: str = Field(default="", max_length=500)
    base_url: str = Field(default="", max_length=500)
    api_key_env: str = Field(default="", max_length=80)
    api_key: str | None = Field(default=None, max_length=400)
    auth_env: str = Field(default="", max_length=80)
    auth_token: str | None = Field(default=None, max_length=400)
    system_prompt: str = Field(default="", max_length=4000)
    headers: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=120, ge=10, le=600)
    enabled: bool = True
    set_default: bool = False


class SetDefaultAgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    agent_id: str = Field(..., min_length=1, max_length=120)
    workflow_id: str = Field(default="", max_length=80)


class ExecuteAgentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    agent_id: str = Field(..., min_length=1, max_length=120)
    filename: str = Field(..., min_length=1, max_length=160)
    revision: str = Field(default="", max_length=64)
    task_kind: Literal["rewrite_object", "section_review", "custom_prompt"] = "rewrite_object"
    object_id: str = Field(default="", max_length=512)
    section_group: str = Field(default="", max_length=200)
    instruction: str = Field(..., min_length=1, max_length=4000)
    preserve_numbers: bool = False
    model_override: str = Field(default="", max_length=120)
    reasoning_effort: ReasoningEffort = Field(default="")
    wait_seconds: float = Field(default=0.0, ge=0.0, le=30.0)


class ApplyAgentJobRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: str = Field(default="", max_length=64)
    override_text: str | None = Field(default=None, max_length=50000)
    preserve_numbers: bool = False


def _store_root(request: Request) -> Path:
    manager = request.app.state.research.report_workflows
    return Path(manager.catalog.root).parent


def _root_dir(request: Request) -> Path:
    return _store_root(request) / "report-agents"


def _registry_service(request: Request) -> HarnessRegistryService:
    research = getattr(request.app.state, "research", None)
    existing = getattr(research, "harness_registry", None)
    if isinstance(existing, HarnessRegistryService):
        return existing
    svc = HarnessRegistryService(_store_root(request), service=research)
    if research is not None:
        research.harness_registry = svc
    return svc


def _as_workflow_error(exc: HarnessRegistryError) -> WorkflowError:
    code_map = {
        "builtin_harness_protected": "builtin_agent_protected",
        "harness_not_found": "agent_not_found",
    }
    return WorkflowError(str(exc), code_map.get(exc.code, exc.code), exc.status)


def _jobs_path(root: Path) -> Path:
    return root / "jobs.json"


def _atomic_write_json(path: Path, payload: Any, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            with suppress(OSError):
                os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            with suppress(OSError):
                os.unlink(tmp)


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return copy.deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return copy.deepcopy(default)


def _load_jobs(root: Path) -> list[dict[str, Any]]:
    raw = _read_json(_jobs_path(root), [])
    return raw if isinstance(raw, list) else []


def _save_job(root: Path, job: dict[str, Any]) -> None:
    with _STORE_LOCK:
        _JOBS_MEM[job["job_id"]] = copy.deepcopy(job)
        jobs = _load_jobs(root)
        jobs = [item for item in jobs if item.get("job_id") != job["job_id"]]
        jobs.insert(0, copy.deepcopy(job))
        _atomic_write_json(_jobs_path(root), jobs[:80])


def _get_job(root: Path, job_id: str) -> dict[str, Any]:
    with _STORE_LOCK:
        if job_id in _JOBS_MEM:
            return copy.deepcopy(_JOBS_MEM[job_id])
        for item in _load_jobs(root):
            if item.get("job_id") == job_id:
                _JOBS_MEM[job_id] = copy.deepcopy(item)
                return copy.deepcopy(item)
    raise WorkflowError("未找到该外部 Agent 执行任务", "agent_job_not_found", 404)


def _validate_url(url: str, label: str) -> str:
    try:
        return validate_http_url(url, label)
    except HarnessRegistryError as exc:
        raise _as_workflow_error(exc) from exc


def list_agents(request: Request, workflow_id: str = "") -> dict[str, Any]:
    return _registry_service(request).list_report_agents(workflow_id=workflow_id)


def save_agent(body: SaveAgentProfileRequest, request: Request) -> dict[str, Any]:
    svc = _registry_service(request)
    try:
        result = svc.save_harness(
            SaveHarnessRequest(
                id=body.id,
                name=body.name,
                kind=body.kind,
                description=body.description,
                command=body.command,
                args=list(body.args),
                input_mode=body.input_mode,
                app_path=body.app_path,
                url_scheme=body.url_scheme,
                mcp_config_path=body.mcp_config_path,
                model=body.model,
                model_flag=body.model_flag,
                working_dir=body.working_dir,
                url=body.url,
                base_url=body.base_url,
                api_key_env=body.api_key_env,
                api_key=body.api_key,
                auth_env=body.auth_env,
                auth_token=body.auth_token,
                system_prompt=body.system_prompt,
                headers=dict(body.headers),
                timeout_seconds=body.timeout_seconds,
                enabled=body.enabled,
                set_default=body.set_default,
            ),
            enforce_access=False,
            scope="reports",
        )
    except HarnessRegistryError as exc:
        raise _as_workflow_error(exc) from exc
    agent_id = str(result["harness"]["id"])
    log.info("report_external_agent_saved", agent_id=agent_id, kind=body.kind)
    listing = list_agents(request)
    saved = next((it for it in listing["items"] if it["id"] == agent_id), None)
    return {"agent": saved, **listing}


def delete_agent(agent_id: str, request: Request) -> dict[str, Any]:
    svc = _registry_service(request)
    try:
        svc.delete_harness(agent_id, enforce_access=False, scope="reports")
    except HarnessRegistryError as exc:
        raise _as_workflow_error(exc) from exc
    log.info("report_external_agent_deleted", agent_id=agent_id)
    return list_agents(request)


def set_default_agent(body: SetDefaultAgentRequest, request: Request) -> dict[str, Any]:
    svc = _registry_service(request)
    try:
        return svc.set_report_default_agent(body.agent_id, workflow_id=body.workflow_id)
    except HarnessRegistryError as exc:
        raise _as_workflow_error(exc) from exc


def probe_agent(agent_id: str, request: Request) -> dict[str, Any]:
    svc = _registry_service(request)
    try:
        return svc.probe_report_agent(agent_id)
    except HarnessRegistryError as exc:
        raise _as_workflow_error(exc) from exc


def _resolve_secret_token(profile: dict[str, Any], secrets: dict[str, str]) -> str:
    return resolve_secret_token(profile, secrets)


def _build_prompt(
    *,
    task_kind: str,
    title: str,
    period: str,
    filename: str,
    section_group: str,
    object_label: str,
    original_text: str,
    context_excerpt: str,
    instruction: str,
    preserve_numbers: bool,
    style_rules: list[dict[str, Any]],
) -> str:
    rules_block = ""
    if style_rules:
        lines = [
            f"- {r.get('title')}: {r.get('rule_text')}"
            for r in style_rules[:6]
            if r.get("rule_text")
        ]
        if lines:
            rules_block = "\n[长期风格与口径规则]\n" + "\n".join(lines) + "\n"

    if task_kind == "rewrite_object":
        guard = (
            "严格保留原文中的所有数字、日期、百分比与顺序，不得编造或改动任何数值。"
            if preserve_numbers
            else "如需结合指示调整表述，请确保专业严谨、逻辑清晰，切勿编造未经提供的具体数据。"
        )
        return (
            f"你是资深卖方研究报告编辑助手。请根据用户要求改写下面这段研报正文。\n"
            f"报告：{title}（{period}） · 文件：{filename} · 章节：{section_group} · 位置：{object_label}\n"
            f"{rules_block}"
            f"\n[原文]\n{original_text}\n"
            f"\n[相邻上下文参考]\n{context_excerpt[:1200]}\n"
            f"\n[修改要求]\n{instruction}\n"
            f"\n[输出约束]\n{guard}\n"
            f"请直接输出修改后的纯正文内容，不要添加「修改后如下：」或 Markdown 代码块包裹。"
        )
    if task_kind == "section_review":
        return (
            f"你是投研质检与合规审阅专家。请对以下研报章节内容进行结构化审阅。\n"
            f"报告：{title}（{period}） · 章节：{section_group}\n"
            f"{rules_block}"
            f"\n[待审内容]\n{context_excerpt[:4500]}\n"
            f"\n[审阅重点]\n{instruction}\n"
            f"\n请分点列出：1) 核心问题或风险点（注明对应原句）；2) 可直接替换的优化建议；3) 需核验的数据或口径。"
        )
    return (
        f"你是投研报告写作专家。\n"
        f"报告：{title}（{period}） · 章节：{section_group}\n"
        f"{rules_block}"
        f"\n[当前段落/上下文]\n{(original_text or context_excerpt)[:4000]}\n"
        f"\n[任务要求]\n{instruction}\n"
        f"\n请输出清晰、可直接用于研报的中文结果。"
    )


def _clean_agent_output(text: str) -> str:
    cleaned = str(text or "").strip()
    if cleaned.startswith("```") and cleaned.endswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2:
            cleaned = "\n".join(lines[1:-1]).strip()
    return cleaned


def _run_local_cli(
    job_id: str,
    profile: dict[str, Any],
    prompt: str,
    model_override: str,
    reasoning_effort: str = "",
) -> tuple[str, str]:
    resolved = resolve_executable(profile.get("command", ""))
    if not resolved:
        raise RuntimeError(f"本机未找到可执行命令：{profile.get('command', '')}")
    model = (
        model_override
        or str(profile.get("default_model") or "").strip()
        or str(profile.get("model") or "").strip()
    )
    effort = normalize_reasoning_effort(reasoning_effort)
    model_flag = str(profile.get("model_flag") or "").strip()
    input_mode = profile.get("input_mode") or "arg"
    raw_args = list(profile.get("args") or [])
    argv: list[str] = [resolved]
    if model and model_flag and model_flag not in raw_args:
        argv.extend([model_flag, model])

    effort_injected = False
    prompt_injected = False
    for token in raw_args:
        rendered = str(token).replace("{model}", model)
        if "{reasoning_effort}" in rendered:
            rendered = rendered.replace("{reasoning_effort}", effort)
            effort_injected = True
        if "{prompt}" in rendered:
            rendered = rendered.replace("{prompt}", prompt)
            prompt_injected = True
        argv.append(rendered)

    if effort and not effort_injected:
        hid = str(profile.get("id") or "").strip().lower()
        cmd_base = Path(str(profile.get("command") or "")).name.strip().lower()
        is_codex = "codex" in hid or cmd_base == "codex"
        is_claude_or_agy = hid in {
            "claude_code",
            "claude",
            "builtin-claude",
            "antigravity",
            "agy",
            "builtin-agy",
        } or cmd_base in {"claude", "agy"}
        if is_claude_or_agy and effort not in {"off", "none"}:
            if "--effort" not in argv:
                argv.extend(["--effort", effort])
        elif is_codex and not any("model_reasoning_effort" in str(a) for a in argv):
            codex_effort = "none" if effort in {"off", "none"} else effort
            argv.extend(["-c", f'model_reasoning_effort="{codex_effort}"'])

    stdin_payload: str | None = None
    if input_mode == "stdin" or not prompt_injected:
        stdin_payload = prompt

    cwd = str(profile.get("working_dir") or "").strip() or None
    if cwd and not Path(cwd).is_dir():
        cwd = None
    timeout_s = int(profile.get("timeout_seconds") or 120)
    env = {**os.environ, "PATH": _search_path()}
    if effort:
        env["RWB_FINGPT_REASONING_EFFORT"] = effort
        env["RWB_REPORT_REASONING_EFFORT"] = effort
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE if stdin_payload is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        shell=False,
        cwd=cwd,
        env=env,
    )
    with _ACTIVE_PROCS_LOCK:
        _ACTIVE_PROCS[job_id] = proc
    try:
        stdout, stderr = proc.communicate(input=stdin_payload, timeout=timeout_s)
    except subprocess.TimeoutExpired as exc:
        with suppress(OSError):
            proc.kill()
        proc.communicate()
        raise RuntimeError(f"外部 CLI 执行超时（>{timeout_s} 秒）") from exc
    finally:
        with _ACTIVE_PROCS_LOCK:
            _ACTIVE_PROCS.pop(job_id, None)

    if proc.returncode != 0:
        err_snip = (stderr or stdout or "").strip()[:600]
        raise RuntimeError(f"外部 CLI 退出码 {proc.returncode}：{err_snip or '无错误详情'}")
    output_text = _clean_agent_output(stdout)
    if not output_text:
        raise RuntimeError(f"外部 CLI 未返回正文内容（stderr: {(stderr or '').strip()[:300]}）")
    return output_text, (stderr or "").strip()[:1000]


def _run_webhook(
    profile: dict[str, Any],
    secrets: dict[str, str],
    payload: dict[str, Any],
) -> tuple[str, str]:
    url = _validate_url(profile.get("url", ""), "Webhook 地址")
    headers = {"Content-Type": "application/json", **dict(profile.get("headers") or {})}
    token = _resolve_secret_token(profile, secrets)
    if token and "Authorization" not in headers:
        headers["Authorization"] = f"Bearer {token}"
    timeout_s = float(profile.get("timeout_seconds") or 120)
    with httpx.Client(timeout=timeout_s, trust_env=False) as client:
        resp = client.post(url, json=payload, headers=headers)
    if not resp.is_success:
        raise RuntimeError(f"Webhook 返回 HTTP {resp.status_code}：{resp.text[:300]}")
    try:
        data = resp.json()
    except ValueError:
        text = _clean_agent_output(resp.text)
        if text:
            return text, ""
        raise RuntimeError("Webhook 返回空内容")
    if isinstance(data, dict):
        for key in ("value", "output", "text", "content", "result"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                return _clean_agent_output(val), ""
    raise RuntimeError("Webhook JSON 中未包含 value/output/text/content 字段")


def _run_openai_compatible(
    profile: dict[str, Any],
    secrets: dict[str, str],
    prompt: str,
    model_override: str,
    reasoning_effort: str = "",
) -> tuple[str, str]:
    base_url = _validate_url(profile.get("base_url", ""), "API Base URL").rstrip("/")
    endpoint = (
        base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    )
    model = (
        model_override
        or str(profile.get("default_model") or "").strip()
        or str(profile.get("model") or "").strip()
    )
    if not model:
        raise RuntimeError("未配置模型名称")
    effort = normalize_reasoning_effort(reasoning_effort)
    headers = {"Content-Type": "application/json", **dict(profile.get("headers") or {})}
    token = _resolve_secret_token(profile, secrets)
    if token and "Authorization" not in headers:
        headers["Authorization"] = f"Bearer {token}"
    messages: list[dict[str, str]] = []
    if profile.get("system_prompt"):
        messages.append({"role": "system", "content": str(profile["system_prompt"])})
    messages.append({"role": "user", "content": prompt})
    request_body: dict[str, Any] = {"model": model, "messages": messages, "temperature": 0.2}
    if effort and effort != "off":
        request_body["reasoning_effort"] = effort
    timeout_s = float(profile.get("timeout_seconds") or 120)
    with httpx.Client(timeout=timeout_s, trust_env=False) as client:
        resp = client.post(
            endpoint,
            json=request_body,
            headers=headers,
        )
    if not resp.is_success:
        raise RuntimeError(f"模型 API 返回 HTTP {resp.status_code}：{resp.text[:300]}")
    data = resp.json()
    choices = data.get("choices") if isinstance(data, dict) else None
    if isinstance(choices, list) and choices:
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(content, str) and content.strip():
            return _clean_agent_output(content), ""
    raise RuntimeError("模型 API 响应中缺少 choices[0].message.content")


def _compute_diff_summary(original: str, proposed: str) -> dict[str, Any]:
    orig_nums = _NUMBER_RE.findall(original or "")
    prop_nums = _NUMBER_RE.findall(proposed or "")
    diff_lines = list(
        difflib.unified_diff(
            (original or "").splitlines(),
            (proposed or "").splitlines(),
            fromfile="原文",
            tofile="Agent建议",
            lineterm="",
            n=2,
        )
    )
    return {
        "changed": (original or "").strip() != (proposed or "").strip(),
        "original_chars": len(original or ""),
        "proposed_chars": len(proposed or ""),
        "numbers_preserved": orig_nums == prop_nums,
        "original_numbers": orig_nums[:30],
        "proposed_numbers": prop_nums[:30],
        "unified_diff": "\n".join(diff_lines[:80]),
    }


def execute_agent_job(run_id: str, body: ExecuteAgentRequest, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    manager = request.app.state.research.report_workflows
    profile, secrets = _registry_service(request).get_report_agent_with_secrets(body.agent_id)
    if not profile:
        raise WorkflowError(
            "指定的外部 Agent 不存在，请先在外部 Agent 管理中配置", "agent_not_found", 404
        )
    if profile["kind"] == "mcp":
        raise WorkflowError("MCP 代理请通过原有 MCP 派发入口执行", "agent_kind_unsupported", 422)
    if not profile.get("available"):
        raise WorkflowError(
            f"外部 Agent「{profile['name']}」当前不可用：{profile.get('status_label')}",
            "agent_unavailable",
            409,
        )

    with manager.catalog._exclusive():
        row = report_editor._run(manager, run_id, auto_attach=True)
        report_editor._writable(row)
        raw = report_editor._current(manager, row, body.filename, body.revision or None)
        revision = report_editor._digest(raw)
        doc = OfficeDocument(body.filename, raw)
        wf_row = manager.catalog._row(row["workflow_id"])
        title = str(wf_row.get("draft_manifest", {}).get("name") or row["workflow_id"])
        period = str(row.get("period_label") or "")

        original_text = ""
        object_label = ""
        section_group = body.section_group
        if body.task_kind == "rewrite_object":
            if not body.object_id or body.object_id not in doc.items:
                raise WorkflowError("请先选中一个正文段落再执行改稿", "report_object_required", 422)
            target = doc.items[body.object_id]
            if target.get("kind") not in {"text", "chart_text", "string"}:
                raise WorkflowError("当前选中项不是可改写的文本对象", "report_text_required", 422)
            original_text = str(target.get("value") or "")
            object_label = str(target.get("label") or body.object_id)
            section_group = section_group or str(target.get("group") or "")
        elif body.object_id and body.object_id in doc.items:
            target = doc.items[body.object_id]
            original_text = str(target.get("value") or "")
            object_label = str(target.get("label") or body.object_id)
            section_group = section_group or str(target.get("group") or "")

        section_items = [
            it
            for it in doc.items.values()
            if (not section_group or it.get("group") == section_group)
            and it.get("kind") in {"text", "chart_text", "string"}
            and str(it.get("value") or "").strip()
        ]
        context_excerpt = "\n\n".join(str(it["value"]) for it in section_items[:20])
        tpl_id = (row["editor"].get("creation") or {}).get("template_id")
        style_rules = _smart_update.active_rules_for_context(
            request,
            workflow_id=row.get("workflow_id"),
            template_id=str(tpl_id) if tpl_id else None,
        )

    prompt = _build_prompt(
        task_kind=body.task_kind,
        title=title,
        period=period,
        filename=body.filename,
        section_group=section_group or "正文",
        object_label=object_label or "当前章节",
        original_text=original_text,
        context_excerpt=context_excerpt,
        instruction=body.instruction,
        preserve_numbers=body.preserve_numbers,
        style_rules=style_rules,
    )

    effective_model = (
        body.model_override.strip()
        or str(profile.get("default_model") or "").strip()
        or str(profile.get("model") or "").strip()
    )
    default_effort_map = profile.get("model_default_reasoning")
    inferred_effort = (
        str(default_effort_map.get(effective_model) or "").strip()
        if isinstance(default_effort_map, dict) and effective_model
        else ""
    ) or str(profile.get("default_reasoning_effort") or "").strip()
    effective_reasoning_effort = normalize_reasoning_effort(
        body.reasoning_effort or inferred_effort
    )

    job_id = uuid.uuid4().hex
    now = time.time()
    job: dict[str, Any] = {
        "job_id": job_id,
        "run_id": run_id,
        "workflow_id": row["workflow_id"],
        "filename": body.filename,
        "revision": revision,
        "task_kind": body.task_kind,
        "object_id": body.object_id,
        "object_label": object_label,
        "section_group": section_group,
        "instruction": body.instruction,
        "preserve_numbers": body.preserve_numbers,
        "agent_id": profile["id"],
        "agent_name": profile["name"],
        "agent_kind": profile["kind"],
        "model": effective_model,
        "model_override": body.model_override.strip(),
        "reasoning_effort": effective_reasoning_effort,
        "status": "running",
        "original_text": original_text,
        "proposed_text": "",
        "stderr_excerpt": "",
        "error": "",
        "diff": None,
        "applied": False,
        "applied_revision": "",
        "created_at": now,
        "started_at": now,
        "finished_at": None,
        "duration_ms": 0,
    }
    _save_job(root, job)
    log.info(
        "report_agent_job_started",
        run_id=run_id,
        job_id=job_id,
        agent_id=profile["id"],
        model=effective_model,
        reasoning_effort=effective_reasoning_effort,
    )

    if profile["kind"] == "desktop_app":
        app_path = str(profile.get("app_path") or "").strip()
        launched = False
        if app_path and Path(app_path).exists() and shutil.which("open"):
            with suppress(OSError, subprocess.SubprocessError):
                subprocess.Popen(
                    ["open", "-a", app_path],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                )
                launched = True
        job["status"] = "handoff"
        job["handoff_prompt"] = prompt
        job["app_launched"] = launched
        job["finished_at"] = time.time()
        _save_job(root, job)
        log.info(
            "report_agent_desktop_handoff",
            run_id=run_id,
            job_id=job_id,
            agent_id=profile["id"],
            launched=launched,
        )
        return job

    done_event = threading.Event()
    webhook_payload = {
        "event": "rwb.report.agent_execute",
        "job_id": job_id,
        "run_id": run_id,
        "filename": body.filename,
        "revision": revision,
        "task_kind": body.task_kind,
        "object_id": body.object_id,
        "section_group": section_group,
        "original": original_text,
        "instruction": body.instruction,
        "prompt": prompt,
        "model": effective_model,
        "model_override": body.model_override.strip(),
        "reasoning_effort": effective_reasoning_effort,
    }

    def _worker() -> None:
        t0 = time.perf_counter()
        try:
            if profile["kind"] == "local_cli":
                proposed, stderr_text = _run_local_cli(
                    job_id,
                    profile,
                    prompt,
                    effective_model,
                    effective_reasoning_effort,
                )
            elif profile["kind"] == "webhook":
                proposed, stderr_text = _run_webhook(profile, secrets, webhook_payload)
            else:
                proposed, stderr_text = _run_openai_compatible(
                    profile,
                    secrets,
                    prompt,
                    effective_model,
                    effective_reasoning_effort,
                )
            current_job = _get_job(root, job_id)
            if current_job.get("status") == "cancelled":
                return
            current_job["status"] = "completed"
            current_job["proposed_text"] = proposed
            current_job["stderr_excerpt"] = stderr_text
            current_job["diff"] = _compute_diff_summary(original_text, proposed)
            current_job["finished_at"] = time.time()
            current_job["duration_ms"] = int((time.perf_counter() - t0) * 1000)
            _save_job(root, current_job)
            log.info(
                "report_agent_job_completed",
                run_id=run_id,
                job_id=job_id,
                agent_id=profile["id"],
                duration_ms=current_job["duration_ms"],
            )
        except (
            RuntimeError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            WorkflowError,
            httpx.HTTPError,
            subprocess.SubprocessError,
        ) as exc:
            current_job = _get_job(root, job_id)
            if current_job.get("status") == "cancelled":
                return
            current_job["status"] = "failed"
            current_job["error"] = str(exc)[:600]
            current_job["finished_at"] = time.time()
            current_job["duration_ms"] = int((time.perf_counter() - t0) * 1000)
            _save_job(root, current_job)
            log.warning(
                "report_agent_job_failed",
                run_id=run_id,
                job_id=job_id,
                agent_id=profile["id"],
                error=str(exc)[:240],
            )
        finally:
            done_event.set()

    thread = threading.Thread(target=_worker, name=f"rwb-report-agent-{job_id[:8]}", daemon=True)
    thread.start()
    if body.wait_seconds > 0:
        done_event.wait(timeout=body.wait_seconds)
    return _get_job(root, job_id)


def get_agent_job(job_id: str, request: Request) -> dict[str, Any]:
    return _get_job(_root_dir(request), job_id)


def list_run_agent_jobs(run_id: str, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    with _STORE_LOCK:
        jobs = [j for j in _load_jobs(root) if j.get("run_id") == run_id]
        for j in jobs:
            mem = _JOBS_MEM.get(j["job_id"])
            if mem:
                j.update(mem)
    return {"items": jobs[:20]}


def cancel_agent_job(job_id: str, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    job = _get_job(root, job_id)
    if job.get("status") in {"completed", "failed", "cancelled"}:
        return job
    with _ACTIVE_PROCS_LOCK:
        proc = _ACTIVE_PROCS.pop(job_id, None)
    if proc is not None:
        with suppress(OSError):
            proc.terminate()
        with suppress(OSError, subprocess.SubprocessError):
            proc.wait(timeout=2)
        if proc.poll() is None:
            with suppress(OSError):
                proc.kill()
    job["status"] = "cancelled"
    job["error"] = "已由用户手动取消"
    job["finished_at"] = time.time()
    _save_job(root, job)
    log.info("report_agent_job_cancelled", job_id=job_id)
    return job


def apply_agent_job(job_id: str, body: ApplyAgentJobRequest, request: Request) -> dict[str, Any]:
    root = _root_dir(request)
    manager = request.app.state.research.report_workflows
    job = _get_job(root, job_id)
    if job.get("status") not in {"completed", "handoff"}:
        raise WorkflowError("任务尚未完成，无法写入稿件", "agent_job_not_completed", 409)
    object_id = str(job.get("object_id") or "")
    if not object_id:
        raise WorkflowError("该任务未绑定具体段落对象，请手动复制采纳", "agent_job_no_object", 422)
    final_text = (
        body.override_text if body.override_text is not None else job.get("proposed_text") or ""
    ).strip()
    if not final_text:
        raise WorkflowError("采纳内容不能为空", "report_text_required", 422)

    with manager.catalog._exclusive():
        row = report_editor._run(manager, job["run_id"])
        report_editor._writable(row)
        expected_rev = body.revision or job.get("revision") or None
        raw = report_editor._current(manager, row, job["filename"], expected_rev)
        doc = OfficeDocument(job["filename"], raw)
        item = doc.items.get(object_id)
        if not item:
            raise WorkflowError("目标段落在最新版稿件中已不存在", "report_object_missing", 409)
        if (body.preserve_numbers or job.get("preserve_numbers")) and (
            _NUMBER_RE.findall(str(item.get("value") or "")) != _NUMBER_RE.findall(final_text)
        ):
            raise WorkflowError(
                "改稿中的数字与原文不一致，请先取消「严格保留原数字」或核对数值",
                "report_numbers_changed",
                422,
            )
        doc.change(object_id, final_text)
        report_editor._save(
            manager,
            row,
            job["filename"],
            doc.render(),
            "agent",
            objects=[object_id],
            task_id=job_id,
        )
        new_revision = row["editor"]["versions"][job["filename"]][-1]["sha"]
        summary = report_editor._summary(manager.runtime.public_run(row))

    job["applied"] = True
    job["applied_revision"] = new_revision
    job["proposed_text"] = final_text
    _save_job(root, job)
    log.info(
        "report_agent_job_applied",
        run_id=job["run_id"],
        job_id=job_id,
        agent_id=job["agent_id"],
    )
    return {"job": job, "revision": new_revision, "run": summary}
