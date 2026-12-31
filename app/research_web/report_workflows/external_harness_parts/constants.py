"""Constants, schedule math, sanitization, and atomic file helpers for external report harness."""

from __future__ import annotations

import calendar
import hashlib
import os
import tempfile
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypedDict
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..models import WorkflowError

SHANGHAI = ZoneInfo("Asia/Shanghai")

ALLOWED_ARTIFACT_EXTENSIONS = frozenset(
    {
        "md",
        "html",
        "htm",
        "pdf",
        "docx",
        "xlsx",
        "pptx",
        "png",
        "jpg",
        "jpeg",
        "svg",
        "csv",
        "json",
        "txt",
    }
)
INLINE_PREVIEW_EXTENSIONS = frozenset(
    {"md", "html", "htm", "pdf", "png", "jpg", "jpeg", "svg", "txt"}
)
FORMAT_ALIASES = {
    "htm": "html",
    "jpeg": "png",
    "jpg": "png",
    "markdown": "md",
}
MAX_ARTIFACT_BYTES = 32 * 1024 * 1024
MAX_TEXT_TEMPLATE_EXCERPT = 4000
MAX_TOTAL_TEMPLATE_EXCERPT = 12000
OPEN_HARNESS_STATUSES = frozenset({"dispatched", "revision_requested", "running"})
VALID_STEP_STATUSES = frozenset({"pending", "running", "completed", "skipped", "failed"})
_PROVIDER_CHANNEL_LABELS = {
    "wind_excel": "Wind Excel",
    "ifind_excel": "iFinD Excel",
    "datahub": "DataHub MCP",
}
_CHART_TYPE_LABELS = {
    "column_bar": "柱状图",
    "dual_axis_line": "双轴折线图",
    "line": "折线图",
    "bar": "条形图",
    "area": "面积图",
    "pie": "饼图",
}


def _summarize_cell_groups(cells: list[str]) -> list[str]:
    counts: dict[str, int] = {}
    for cell in cells:
        sheet = cell.split("!", 1)[0].strip() if "!" in cell else "默认工作表"
        counts[sheet] = counts.get(sheet, 0) + 1
    return [f"{sheet}（{count} 格）" for sheet, count in counts.items()]


def _normalize_step_channels(raw: Any) -> list[str]:
    if isinstance(raw, list):
        items = [str(item).strip()[:40] for item in raw if str(item).strip()]
    elif isinstance(raw, str):
        items = [part.strip()[:40] for part in raw.replace("，", ",").split(",") if part.strip()]
    else:
        items = []
    seen: list[str] = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen[:8]


class _BlockPayload(TypedDict):  # noqa: PYI049 - exported to briefing.py and external_harness.py
    id: str
    title: str
    kind: str
    required: bool
    source_refs: list[str]


def _config_dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sanitize_custom_steps(steps: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    cleaned: list[dict[str, Any]] = []
    for idx, raw in enumerate(steps or [], 1):
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()[:160]
        if not title:
            continue
        step_id = str(raw.get("id") or f"step_{idx:02d}").strip()[:64] or f"step_{idx:02d}"
        stage = str(raw.get("stage") or raw.get("type") or "custom").strip()[:48] or "custom"
        channels = _normalize_step_channels(raw.get("channels"))
        instruction = str(raw.get("instruction") or "").strip()[:2000]
        targets = [str(t).strip()[:160] for t in (raw.get("targets") or []) if str(t).strip()][:20]
        entry: dict[str, Any] = {
            "id": step_id,
            "title": title,
            "type": stage,
            "stage": stage,
            "channels": channels,
            "instruction": instruction,
        }
        if targets:
            entry["targets"] = targets
        if raw.get("workbook"):
            entry["workbook"] = str(raw["workbook"]).strip()[:200]
        if raw.get("tool"):
            entry["tool"] = str(raw["tool"]).strip()[:120]
        cleaned.append(entry)
    return cleaned[:32]


def _zone(name: str | None) -> ZoneInfo:
    if name:
        try:
            return ZoneInfo(name)
        except ZoneInfoNotFoundError:
            pass
    return SHANGHAI


def compute_next_run(schedule: dict[str, Any], now: datetime) -> str | None:
    """Compute the next scheduled UTC ISO timestamp for once/daily/weekly/monthly schedules."""
    if not schedule.get("enabled"):
        return None
    kind = schedule.get("kind")
    tz = _zone(schedule.get("timezone"))
    if kind == "once":
        once_at = schedule.get("once_at")
        if not isinstance(once_at, str) or not once_at.strip():
            return None
        value = datetime.fromisoformat(once_at)
        if value.tzinfo is None:
            value = value.replace(tzinfo=tz)
        return value.astimezone(UTC).isoformat()

    local = now.astimezone(tz)
    hour = int(schedule.get("hour") or 0)
    minute = int(schedule.get("minute") or 0)

    if kind == "daily":
        target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= local:
            target += timedelta(days=1)
        return target.astimezone(UTC).isoformat()

    if kind == "weekly":
        raw_weekday = schedule.get("weekday")
        weekday = int(raw_weekday if raw_weekday is not None else 4)
        target = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        target += timedelta(days=(weekday - target.weekday()) % 7)
        if target <= local:
            target += timedelta(days=7)
        return target.astimezone(UTC).isoformat()

    if kind == "monthly":
        desired_day = max(1, min(31, int(schedule.get("day_of_month") or 1)))
        year, month = local.year, local.month
        day = min(desired_day, calendar.monthrange(year, month)[1])
        target = local.replace(
            year=year, month=month, day=day, hour=hour, minute=minute, second=0, microsecond=0
        )
        if target <= local:
            if month == 12:
                year += 1
                month = 1
            else:
                month += 1
            day = min(desired_day, calendar.monthrange(year, month)[1])
            target = target.replace(year=year, month=month, day=day)
        return target.astimezone(UTC).isoformat()

    return None


def default_period_label(
    schedule: dict[str, Any] | None = None, now: datetime | None = None
) -> str:
    local = (now or datetime.now(UTC)).astimezone(_zone((schedule or {}).get("timezone")))
    kind = (schedule or {}).get("kind") or "manual"
    if kind == "weekly":
        iso_year, iso_week, _ = local.isocalendar()
        return f"{iso_year}-W{iso_week:02d}"
    if kind == "monthly":
        return f"{local.year}-{local.month:02d}"
    return local.strftime("%Y-%m-%d")


def _safe_filename(raw: str) -> tuple[str, str]:
    name = Path(str(raw or "").replace("\\", "/")).name.strip()
    if not name or name in {".", ".."} or any(ord(ch) < 32 for ch in name):
        raise WorkflowError("产物文件名无效", "invalid_artifact_filename", 422)
    if len(name) > 160 or "/" in name or "\\" in name:
        raise WorkflowError("产物文件名过长或包含非法字符", "invalid_artifact_filename", 422)
    ext = Path(name).suffix.lower().lstrip(".")
    if ext not in ALLOWED_ARTIFACT_EXTENSIONS:
        raise WorkflowError(
            f"不支持的报告产物格式（.{ext or '无后缀'}）",
            "unsupported_artifact_format",
            422,
        )
    return name, ext


def _canonical_format(ext: str, hint: str | None = None) -> str:
    candidate = (hint or ext or "").strip().lower().lstrip(".")
    return FORMAT_ALIASES.get(candidate, candidate)


def _validate_webhook_url(url: str) -> str:
    cleaned = str(url or "").strip()
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise WorkflowError("Webhook 地址无效，仅支持 http/https URL", "invalid_webhook_url", 422)
    return cleaned


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            with suppress(OSError):
                os.unlink(tmp)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
