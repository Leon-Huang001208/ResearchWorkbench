"""Mode-scoped local navigation metadata, without changing research ownership."""

import copy
from collections.abc import Callable, Iterable
from urllib.parse import parse_qs, urlsplit

from core.observability import get_logger

from .claw_projects import ClawProjects
from .project_tasks import ProjectTasks
from .store import StoreError

log = get_logger(__name__)

OPTIONAL_WORKSPACE_ROUTES: tuple[dict[str, object], ...] = (
    {
        "page": "overview",
        "title": "总览",
        "label": "总览",
        "href": "#/overview",
        "optional": True,
    },
)

DEFAULT_STARTUP_ROUTE = "#/market"


def _normalize_hash_route(raw: str | None) -> str:
    text = str(raw or "").strip()
    if not text or text in {"#", "#/"}:
        return ""
    if text.startswith("#/"):
        return text
    if text.startswith("/"):
        return f"#{text}"
    return f"#/{text.lstrip('#')}"


def _extract_resource_id(href: str | None) -> str | None:
    normalized = _normalize_hash_route(href)
    if not normalized:
        return None
    parsed = urlsplit(normalized[1:])
    params = parse_qs(parsed.query)
    for key in ("session", "dossier", "run", "event", "resource", "doc"):
        values = params.get(key)
        if values and values[0].strip():
            return values[0].strip()
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) >= 2 and parts[0] == "reports":
        return parts[1]
    if len(parts) >= 3 and parts[0] == "frameworks" and parts[1] in {"entities", "themes"}:
        return parts[2]
    return None


def resolve_startup_route(
    *,
    initial_hash: str = "",
    startup_mode: str = "default",
    default_home: str = DEFAULT_STARTUP_ROUTE,
    restore_last_view: bool = False,
    last_visited_route: str | None = None,
    can_access_route: Callable[[str], bool] | None = None,
) -> dict[str, object]:
    """R30.3C explicit startup priority: deep link -> permission-checked restore -> default/Today."""
    checker = can_access_route or (lambda _href: True)
    denied_fallback = False

    deep = _normalize_hash_route(initial_hash)
    if deep:
        try:
            if checker(deep):
                return {
                    "target_hash": deep,
                    "source": "deep_link",
                    "permission_checked": True,
                    "denied_fallback": False,
                }
            denied_fallback = True
        except (StoreError, ValueError, RuntimeError):
            log.warning("startup_deep_link_permission_check_failed", route=deep)
            denied_fallback = True

    wants_restore = startup_mode == "restore_last" or bool(restore_last_view)
    candidate_last = _normalize_hash_route(last_visited_route)
    if (
        wants_restore
        and candidate_last
        and not candidate_last.startswith(("#/settings", "#/account"))
    ):
        try:
            if checker(candidate_last):
                return {
                    "target_hash": candidate_last,
                    "source": "restore_last",
                    "permission_checked": True,
                    "denied_fallback": denied_fallback,
                }
            denied_fallback = True
        except (StoreError, ValueError, RuntimeError):
            log.warning("startup_restore_permission_check_failed", route=candidate_last)
            denied_fallback = True

    normalized_default = _normalize_hash_route(default_home)
    if normalized_default == "#/today":
        normalized_default = "#/overview"
    if (startup_mode in {"overview", "today"} or normalized_default == "#/overview") and checker(
        "#/overview"
    ):
        return {
            "target_hash": "#/overview",
            "source": "overview",
            "permission_checked": True,
            "denied_fallback": denied_fallback,
        }

    chosen = normalized_default or DEFAULT_STARTUP_ROUTE
    if not checker(chosen):
        chosen = DEFAULT_STARTUP_ROUTE
        denied_fallback = True
    return {
        "target_hash": chosen,
        "source": "overview" if chosen == "#/overview" else "default_home",
        "permission_checked": True,
        "denied_fallback": denied_fallback,
    }


def purge_revoked_references(
    payload: dict[str, object],
    allowed_ids: Iterable[str],
) -> dict[str, object]:
    """R30.8C scrub revoked titles, search hints, recent items, and favorites without leaking metadata."""
    allowed = {str(item) for item in allowed_ids}
    purged_count = 0

    def _keep(item: object) -> bool:
        nonlocal purged_count
        if not isinstance(item, dict):
            return False
        rid = str(item.get("resource_id") or item.get("resourceId") or "").strip()
        if not rid:
            rid = _extract_resource_id(item.get("href")) or ""
        if rid and rid not in allowed:
            purged_count += 1
            return False
        return True

    result = copy.deepcopy(payload) if isinstance(payload, dict) else {}
    for key in ("pinned_favorites", "named_views", "recent_items", "search_hints"):
        entries = result.get(key)
        if isinstance(entries, list):
            result[key] = [entry for entry in entries if _keep(entry)]
    last_route = result.get("last_visited_route")
    if isinstance(last_route, str):
        rid = _extract_resource_id(last_route)
        if rid and rid not in allowed:
            result["last_visited_route"] = None
            purged_count += 1
    result["purged_count"] = purged_count
    if purged_count > 0:
        log.info("revoked_navigation_references_purged", purged_count=purged_count)
    return result


class Navigation:
    """Callers hold ResearchService.lock for the entire read/update operation."""

    def __init__(self, research, mode):
        self.projects = ClawProjects(research, mode)
        self.mode = mode
        self.store = research.store

    def _live_ids(self, pinned):
        projects = {item["id"] for item in self.projects.list()["items"] if not item["archived"]}
        tasks = ProjectTasks(self.projects.research)
        sessions = set()
        for item in pinned:
            if not isinstance(item, dict) or item.get("kind") != "session":
                continue
            sid = item.get("id")
            if not isinstance(sid, str) or sid in sessions:
                continue
            row = self.store.data["sessions"].get(sid)
            if (
                not row
                or row.get("mode") != self.mode
                or row.get("project_id", "default") not in projects
            ):
                continue
            try:
                tasks.session(sid)
            except StoreError as exc:
                if exc.status >= 500:
                    raise
                log.debug("navigation_session_unavailable", code=exc.code)
                continue
            sessions.add(sid)
        return {"session": sessions, "project": projects}

    def get(self):
        state = self.store.data.get("session_navigation", {}).get(self.mode, {})
        live = self._live_ids(state.get("pinned", []))
        return {
            "mode": self.mode,
            "revision": state.get("revision", 0),
            "pinned": [
                dict(item) for item in state.get("pinned", []) if item["id"] in live[item["kind"]]
            ],
            "project_order": [
                pid for pid in state.get("project_order", []) if pid in live["project"]
            ],
        }

    def update(self, *, revision, pinned, project_order):
        current = self.store.data.get("session_navigation", {}).get(self.mode, {})
        if type(revision) is not int or revision < 0:
            raise StoreError("导航版本无效", "invalid_navigation", 422)
        if revision != current.get("revision", 0):
            raise StoreError("导航已变化，请刷新后重试", "navigation_changed", 409)
        if not isinstance(pinned, list) or not isinstance(project_order, list):
            raise StoreError("导航列表无效", "invalid_navigation", 422)
        live = self._live_ids(pinned)
        seen = set()
        for item in pinned:
            if (
                not isinstance(item, dict)
                or set(item) != {"kind", "id"}
                or not isinstance(item["kind"], str)
                or item["kind"] not in live
                or not isinstance(item["id"], str)
                or item["id"] not in live[item["kind"]]
                or (item["kind"], item["id"]) in seen
            ):
                raise StoreError("置顶对象无效、重复或已失效", "invalid_navigation", 422)
            seen.add((item["kind"], item["id"]))
        if any(
            not isinstance(pid, str) or pid not in live["project"] for pid in project_order
        ) or len(set(project_order)) != len(project_order):
            raise StoreError("项目排序无效或重复", "invalid_navigation", 422)
        previous = self.store.data.get("session_navigation")
        updated = copy.deepcopy(previous) if previous is not None else {}
        updated[self.mode] = {
            "revision": revision + 1,
            "pinned": copy.deepcopy(pinned),
            "project_order": list(project_order),
        }
        self.store.data["session_navigation"] = updated
        try:
            self.store.save()
        except (OSError, StoreError) as exc:
            if previous is None:
                self.store.data.pop("session_navigation", None)
            else:
                self.store.data["session_navigation"] = previous
            log.error("research_navigation_save_failed", mode=self.mode)
            if isinstance(exc, StoreError):
                raise
            raise StoreError("导航保存失败", "navigation_save_failed", 500) from exc
        log.info("research_navigation_saved", mode=self.mode, revision=revision + 1)
        return self.get()
