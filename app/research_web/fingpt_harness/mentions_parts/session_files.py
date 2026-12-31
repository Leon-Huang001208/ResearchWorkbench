"""Session workspace file search for `@` mentions."""

from __future__ import annotations

from typing import Any

from ...store import StoreError
from .ticker_search import DEFAULT_MENTION_LIMIT, _clamp_limit


def search_session_files_for_mentions(
    orch: Any,
    *,
    session_id: str | None,
    query: str,
    limit: int = DEFAULT_MENTION_LIMIT,
) -> list[dict[str, Any]]:
    """List matching files in the specified external-harness session workspace (empty on missing/invalid sid)."""
    bounded = _clamp_limit(limit)
    sid = str(session_id or "").strip()
    if not sid or orch is None:
        return []
    try:
        orch._assert_external_session_row(sid)
        files = orch._workspace(sid).list_files()
    except (StoreError, OSError, ValueError, AttributeError):
        return []

    q_low = str(query or "").strip().lower()
    matched: list[tuple[int, float, dict[str, Any]]] = []
    for item in files:
        if not isinstance(item, dict):
            continue
        rel_path = str(item.get("path") or "").strip()
        name = str(item.get("name") or rel_path).strip()
        if not rel_path:
            continue
        score = 10
        if q_low:
            name_low = name.lower()
            path_low = rel_path.lower()
            if name_low == q_low or path_low == q_low:
                score = 100
            elif name_low.startswith(q_low):
                score = 80
            elif q_low in name_low:
                score = 60
            elif q_low in path_low:
                score = 40
            else:
                continue
        matched.append(
            (
                score,
                float(item.get("modified_at") or 0.0),
                {
                    "kind": "session_file",
                    "id": rel_path,
                    "path": rel_path,
                    "name": name,
                    "title": name,
                    "category": str(item.get("category") or "artifacts"),
                    "size_bytes": max(0, int(item.get("size_bytes") or 0)),
                    "subtitle": rel_path,
                },
            )
        )
    matched.sort(key=lambda tup: (tup[0], tup[1]), reverse=True)
    return [entry for _, _, entry in matched[:bounded]]
