"""Per-document thread ledger, harness bootstrap discovery, and Office.js XML manifest."""

from __future__ import annotations

import copy
import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from xml.sax.saxutils import escape as xml_escape

from fastapi import Request
from fastapi.responses import Response

from core.observability import get_logger

from .. import editor, smart_update
from ..external_harness import _atomic_write
from ..models import WorkflowError
from ._facade import _facade
from .models import (
    _DEFAULT_REASONING_LEVELS,
    _MAX_THREAD_TURNS,
    _OFFICE_ADDIN_MANIFEST_ID,
    _THREAD_LOCK,
    _validate_doc_key,
    require_user_action,
)

log = get_logger(__name__)


def _thread_path(manager: Any, doc_key: str) -> Path:
    digest = hashlib.sha256(doc_key.encode("utf-8")).hexdigest()[:32]
    return Path(manager.catalog.root) / "office-addin-threads" / f"{digest}.json"


def _load_thread(manager: Any, doc_key: str) -> dict[str, Any]:
    path = _thread_path(manager, doc_key)
    if not path.is_file():
        return {"schema_version": 1, "doc_key": doc_key, "turns": [], "updated_at": 0.0}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("turns"), list):
            return data
    except (OSError, ValueError) as exc:
        log.warning(
            "office_companion_thread_read_failed",
            doc_key=doc_key,
            error_type=type(exc).__name__,
        )
    return {"schema_version": 1, "doc_key": doc_key, "turns": [], "updated_at": 0.0}


def _save_thread(manager: Any, doc_key: str, thread: dict[str, Any]) -> None:
    turns = thread.get("turns") or []
    if len(turns) > _MAX_THREAD_TURNS:
        thread["turns"] = turns[-_MAX_THREAD_TURNS:]
    thread["updated_at"] = time.time()
    payload = (json.dumps(thread, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _atomic_write(_thread_path(manager, doc_key), payload)


def get_thread(doc_key: str, request: Request) -> dict[str, Any]:
    clean_key = _validate_doc_key(doc_key)
    manager = editor._manager(request)
    with _THREAD_LOCK:
        thread = _facade()._load_thread(manager, clean_key)
    rules = smart_update.active_rules_for_context(request)
    return {
        "doc_key": clean_key,
        "turns": copy.deepcopy(thread.get("turns") or []),
        "confirmed_rules_count": len(rules),
        "updated_at": float(thread.get("updated_at") or 0.0),
    }


def clear_thread(doc_key: str, request: Request) -> dict[str, Any]:
    require_user_action(request)
    clean_key = _validate_doc_key(doc_key)
    manager = editor._manager(request)
    with _THREAD_LOCK:
        _facade()._save_thread(
            manager, clean_key, {"schema_version": 1, "doc_key": clean_key, "turns": []}
        )
    log.info("office_companion_thread_cleared", doc_key=clean_key)
    return {"doc_key": clean_key, "cleared": True}


def _discover_harnesses_readonly(request: Request) -> tuple[list[dict[str, Any]], str]:
    """Read-only bridge to unified HarnessRegistryService, excluding desktop_app & legacy builtin engines."""
    harnesses: list[dict[str, Any]] = []
    default_id = ""
    try:
        from .. import agent_executors

        listing = agent_executors.list_agents(request)
        default_id = str(
            listing.get("effective_default_agent_id") or listing.get("default_agent_id") or ""
        )
        for item in listing.get("items") or []:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "")
            hid = str(item.get("id") or "")
            if kind in {"desktop_app", "builtin"} or bool(item.get("legacy_builtin")):
                continue
            effective_model = (
                str(item.get("default_model") or "").strip()
                or str(item.get("model") or "").strip()
                or "default"
            )
            raw_models = item.get("available_models")
            available_models: list[str] = []
            if isinstance(raw_models, list):
                for entry in raw_models:
                    if isinstance(entry, str) and entry.strip():
                        available_models.append(entry.strip())
                    elif isinstance(entry, dict):
                        mid = str(entry.get("id") or entry.get("model") or "").strip()
                        if mid:
                            available_models.append(mid)
            if (
                effective_model
                and effective_model != "default"
                and effective_model not in available_models
            ):
                available_models.insert(0, effective_model)
            raw_levels = item.get("model_reasoning_levels")
            model_reasoning_levels: dict[str, list[dict[str, str]]] = (
                copy.deepcopy(raw_levels) if isinstance(raw_levels, dict) else {}
            )
            raw_default_map = item.get("model_default_reasoning")
            model_default_reasoning: dict[str, str] = (
                copy.deepcopy(raw_default_map) if isinstance(raw_default_map, dict) else {}
            )
            raw_labels = item.get("model_labels")
            model_labels: dict[str, str] = (
                {
                    str(k).strip(): str(v).strip()
                    for k, v in raw_labels.items()
                    if str(k).strip() and str(v).strip()
                }
                if isinstance(raw_labels, dict)
                else {}
            )
            raw_entries = item.get("model_entries")
            if isinstance(raw_entries, list):
                for entry in raw_entries:
                    if not isinstance(entry, dict):
                        continue
                    mid = str(entry.get("id") or "").strip()
                    if not mid:
                        continue
                    lbl = str(entry.get("label") or "").strip()
                    if lbl and mid not in model_labels:
                        model_labels[mid] = lbl
                    lvls = entry.get("reasoning_levels")
                    if isinstance(lvls, list) and lvls and mid not in model_reasoning_levels:
                        model_reasoning_levels[mid] = [
                            {
                                "id": str(lv.get("id") or "").strip(),
                                "label": str(lv.get("label") or lv.get("id") or "").strip(),
                            }
                            for lv in lvls
                            if isinstance(lv, dict) and str(lv.get("id") or "").strip()
                        ]
                    def_r = str(entry.get("default_reasoning_effort") or "").strip()
                    if def_r and mid not in model_default_reasoning:
                        model_default_reasoning[mid] = def_r
            default_effort = (
                str(model_default_reasoning.get(effective_model) or "").strip()
                or str(item.get("default_reasoning_effort") or "").strip()
                or "medium"
            )
            harnesses.append(
                {
                    "id": hid,
                    "name": str(item.get("name") or hid),
                    "kind": kind,
                    "model": effective_model,
                    "default_model": effective_model,
                    "available_models": available_models,
                    "model_labels": model_labels,
                    "model_reasoning_levels": model_reasoning_levels,
                    "model_default_reasoning": model_default_reasoning,
                    "default_reasoning_effort": default_effort,
                    "reasoning_levels": list(
                        model_reasoning_levels.get(effective_model) or _DEFAULT_REASONING_LEVELS
                    ),
                    "available": bool(item.get("available", True)),
                    "enabled": bool(item.get("enabled", True)),
                    "is_default": hid == default_id,
                }
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("office_bootstrap_harnesses_unavailable", error_type=type(exc).__name__)
    if not harnesses:
        default_id = "claude_code"
        default_levels = [dict(lv) for lv in _DEFAULT_REASONING_LEVELS]
        harnesses = [
            {
                "id": "claude_code",
                "name": "Claude Code",
                "kind": "local_cli",
                "model": "claude-sonnet-4.5",
                "default_model": "claude-sonnet-4.5",
                "available_models": ["claude-sonnet-4.5", "claude-opus-4.1"],
                "model_reasoning_levels": {
                    "claude-sonnet-4.5": default_levels,
                    "claude-opus-4.1": default_levels,
                },
                "model_default_reasoning": {
                    "claude-sonnet-4.5": "medium",
                    "claude-opus-4.1": "high",
                },
                "default_reasoning_effort": "medium",
                "reasoning_levels": default_levels,
                "available": True,
                "enabled": True,
                "is_default": True,
            },
            {
                "id": "codex",
                "name": "Codex",
                "kind": "local_cli",
                "model": "gpt-5.4",
                "default_model": "gpt-5.4",
                "available_models": ["gpt-5.4"],
                "model_reasoning_levels": {"gpt-5.4": default_levels},
                "model_default_reasoning": {"gpt-5.4": "medium"},
                "default_reasoning_effort": "medium",
                "reasoning_levels": default_levels,
                "available": True,
                "enabled": True,
                "is_default": False,
            },
        ]
    if not default_id and harnesses:
        default_id = harnesses[0]["id"]
    return harnesses, default_id


def _detect_macos_office_apps() -> list[str]:
    if sys.platform != "darwin":
        return []
    found: list[str] = []
    for app_name in ("Microsoft Word", "Microsoft Excel", "Microsoft PowerPoint"):
        if Path(f"/Applications/{app_name}.app").exists():
            found.append(app_name)
    return found


def _request_origin(request: Request) -> str:
    base = str(request.base_url).rstrip("/")
    parsed = urlsplit(base)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return "https://127.0.0.1:18088"


def bootstrap(request: Request) -> dict[str, Any]:
    manager = editor._manager(request)
    harnesses, default_id = _facade()._discover_harnesses_readonly(request)
    confirmed_rules = smart_update.active_rules_for_context(request)

    active_runs: list[dict[str, Any]] = []
    with manager.catalog._exclusive():
        workflows = manager.catalog.data.get("workflows") or {}
        runs = sorted(
            (manager.catalog.data.get("runs") or {}).values(),
            key=lambda r: float(r.get("updated_at") or 0),
            reverse=True,
        )
        for row in runs[:20]:
            wf_id = str(row.get("workflow_id") or "")
            if not row.get("id") or wf_id not in workflows or row.get("status") == "cancelled":
                continue
            wf_name = str(workflows[wf_id].get("name") or wf_id)
            artifacts = [
                str(a["name"]) for a in (row.get("artifacts") or []) if a.get("valid", True)
            ]
            active_runs.append(
                {
                    "id": str(row["id"]),
                    "workflow": wf_id,
                    "workflow_name": wf_name,
                    "period": str(row.get("period_label") or ""),
                    "status": str(row.get("status") or ""),
                    "artifacts": artifacts,
                }
            )

    installed_apps = _facade()._detect_macos_office_apps()
    origin = _request_origin(request)
    manifest_url = f"{origin}/api/research/office-addin/manifest.xml"
    return {
        "harnesses": harnesses,
        "default_harness_id": default_id,
        "style_rules": [
            {
                "id": str(r.get("id") or ""),
                "title": str(r.get("title") or ""),
                "category": str(r.get("category") or "writing"),
                "instruction": str(r.get("instruction") or ""),
                "status": str(r.get("status") or "confirmed"),
            }
            for r in confirmed_rules
        ],
        "confirmed_rules_count": len(confirmed_rules),
        "active_runs": active_runs,
        "host_capabilities": {
            "platform": sys.platform,
            "macos_office_available": sys.platform == "darwin" and bool(installed_apps),
            "installed_apps": installed_apps,
            "sideload_manifest_url": manifest_url,
            "sideload_command": f"python3 scripts/office_addin_sideload.py install --origin {origin}",
        },
    }


def validate_manifest_origin(raw_origin: str) -> str:
    cleaned = (raw_origin or "").strip().rstrip("/")
    if not cleaned or "\r" in cleaned or "\n" in cleaned or "<" in cleaned or ">" in cleaned:
        raise WorkflowError("插件源地址格式无效", "invalid_manifest_origin", 422)
    parsed = urlsplit(cleaned)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and parsed.netloc and not parsed.username:
        return f"https://{parsed.netloc}"
    if parsed.scheme == "http" and host in {"localhost", "127.0.0.1"} and parsed.netloc:
        return f"http://{parsed.netloc}"
    raise WorkflowError(
        "Office 插件源地址必须为 HTTPS 或本机 localhost/127.0.0.1",
        "invalid_manifest_origin",
        422,
    )


def render_office_manifest_xml(origin: str) -> str:
    safe_origin = validate_manifest_origin(origin)
    escaped_origin = xml_escape(safe_origin)
    source_url = xml_escape(f"{safe_origin}/office-addin/")
    icon_32 = xml_escape(f"{safe_origin}/static/assets/brand/favicon-32.png")
    icon_80 = xml_escape(f"{safe_origin}/static/assets/brand/favicon-32.png")
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1"
           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
           xmlns:bt="http://schemas.microsoft.com/office/officeappbasictypes/1.0"
           xmlns:ov="http://schemas.microsoft.com/office/taskpaneappversionoverrides"
           xsi:type="TaskPaneApp">
  <Id>{_OFFICE_ADDIN_MANIFEST_ID}</Id>
  <Version>1.0.0.0</Version>
  <ProviderName>Research Workbench</ProviderName>
  <DefaultLocale>zh-CN</DefaultLocale>
  <DisplayName DefaultValue="Research Workbench AI 助手"/>
  <Description DefaultValue="在 Word / Excel / PowerPoint 中以原生修订、批注与单元格写回协同撰写投研报告。"/>
  <IconUrl DefaultValue="{icon_32}"/>
  <HighResolutionIconUrl DefaultValue="{icon_80}"/>
  <SupportUrl DefaultValue="{escaped_origin}/"/>
  <AppDomains>
    <AppDomain>{escaped_origin}</AppDomain>
  </AppDomains>
  <Hosts>
    <Host Name="Document"/>
    <Host Name="Workbook"/>
    <Host Name="Presentation"/>
  </Hosts>
  <DefaultSettings>
    <SourceLocation DefaultValue="{source_url}"/>
  </DefaultSettings>
  <Permissions>ReadWriteDocument</Permissions>
  <VersionOverrides xmlns="http://schemas.microsoft.com/office/taskpaneappversionoverrides" xsi:type="VersionOverridesV1_0">
    <Hosts>
      <Host xsi:type="Document">
        <DesktopFormFactor>
          <ExtensionPoint xsi:type="PrimaryCommandSurface">
            <OfficeTab id="TabHome">
              <Group id="RWB.Word.Group">
                <Label resid="GroupLabel"/>
                <Control xsi:type="Button" id="RWB.Word.OpenPane">
                  <Label resid="TaskpaneButton.Label"/>
                  <Supertip>
                    <Title resid="TaskpaneButton.Label"/>
                    <Description resid="TaskpaneButton.Tooltip"/>
                  </Supertip>
                  <Icon>
                    <bt:Image size="16" resid="Icon.16x16"/>
                    <bt:Image size="32" resid="Icon.32x32"/>
                    <bt:Image size="80" resid="Icon.80x80"/>
                  </Icon>
                  <Action xsi:type="ShowTaskpane">
                    <TaskpaneId>RWB.OfficeCompanion</TaskpaneId>
                    <SourceLocation resid="Taskpane.Url"/>
                  </Action>
                </Control>
              </Group>
            </OfficeTab>
          </ExtensionPoint>
        </DesktopFormFactor>
      </Host>
      <Host xsi:type="Workbook">
        <DesktopFormFactor>
          <ExtensionPoint xsi:type="PrimaryCommandSurface">
            <OfficeTab id="TabHome">
              <Group id="RWB.Excel.Group">
                <Label resid="GroupLabel"/>
                <Control xsi:type="Button" id="RWB.Excel.OpenPane">
                  <Label resid="TaskpaneButton.Label"/>
                  <Supertip>
                    <Title resid="TaskpaneButton.Label"/>
                    <Description resid="TaskpaneButton.Tooltip"/>
                  </Supertip>
                  <Icon>
                    <bt:Image size="16" resid="Icon.16x16"/>
                    <bt:Image size="32" resid="Icon.32x32"/>
                    <bt:Image size="80" resid="Icon.80x80"/>
                  </Icon>
                  <Action xsi:type="ShowTaskpane">
                    <TaskpaneId>RWB.OfficeCompanion</TaskpaneId>
                    <SourceLocation resid="Taskpane.Url"/>
                  </Action>
                </Control>
              </Group>
            </OfficeTab>
          </ExtensionPoint>
        </DesktopFormFactor>
      </Host>
      <Host xsi:type="Presentation">
        <DesktopFormFactor>
          <ExtensionPoint xsi:type="PrimaryCommandSurface">
            <OfficeTab id="TabHome">
              <Group id="RWB.PPT.Group">
                <Label resid="GroupLabel"/>
                <Control xsi:type="Button" id="RWB.PPT.OpenPane">
                  <Label resid="TaskpaneButton.Label"/>
                  <Supertip>
                    <Title resid="TaskpaneButton.Label"/>
                    <Description resid="TaskpaneButton.Tooltip"/>
                  </Supertip>
                  <Icon>
                    <bt:Image size="16" resid="Icon.16x16"/>
                    <bt:Image size="32" resid="Icon.32x32"/>
                    <bt:Image size="80" resid="Icon.80x80"/>
                  </Icon>
                  <Action xsi:type="ShowTaskpane">
                    <TaskpaneId>RWB.OfficeCompanion</TaskpaneId>
                    <SourceLocation resid="Taskpane.Url"/>
                  </Action>
                </Control>
              </Group>
            </OfficeTab>
          </ExtensionPoint>
        </DesktopFormFactor>
      </Host>
    </Hosts>
    <Resources>
      <bt:Images>
        <bt:Image id="Icon.16x16" DefaultValue="{icon_32}"/>
        <bt:Image id="Icon.32x32" DefaultValue="{icon_32}"/>
        <bt:Image id="Icon.80x80" DefaultValue="{icon_80}"/>
      </bt:Images>
      <bt:Urls>
        <bt:Url id="Taskpane.Url" DefaultValue="{source_url}"/>
      </bt:Urls>
      <bt:ShortStrings>
        <bt:String id="GroupLabel" DefaultValue="Research Workbench"/>
        <bt:String id="TaskpaneButton.Label" DefaultValue="RWB AI 助手"/>
      </bt:ShortStrings>
      <bt:LongStrings>
        <bt:String id="TaskpaneButton.Tooltip" DefaultValue="打开 Research Workbench AI 侧栏，支持修订模式改稿、批注、底稿联动与数值一致性核验。"/>
      </bt:LongStrings>
    </Resources>
  </VersionOverrides>
</OfficeApp>
"""


def manifest_response(request: Request, origin: str | None = None) -> Response:
    resolved_origin = origin.strip() if origin and origin.strip() else _request_origin(request)
    xml_text = render_office_manifest_xml(resolved_origin)
    return Response(
        content=xml_text.encode("utf-8"),
        media_type="application/xml; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="rwb-office-addin-manifest.xml"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
