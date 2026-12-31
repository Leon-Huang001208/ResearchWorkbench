"""Lifecycle, runtime event pump, model configuration, and session CRUD mixin for ResearchService."""

from __future__ import annotations

import asyncio
import base64
import copy
import os
import re
import secrets
import shutil
import sys
import time
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

from core.observability import get_logger

from .automation.service import automation_feature_enabled
from .capabilities.tools import LEGACY_TO_CANONICAL_DEFAULT, SELECTABLE
from .claw_projects import ClawProjects
from .client import ExternalHarnessRuntimeClient, RuntimeFailure
from .credential_backend import default_credential_backend
from .maintenance import task_admission
from .mcp_runtime.authorization import AuthorizationManager
from .mcp_runtime.control import load_control as load_mcp_control
from .mcp_runtime.credentials import RuntimeCredentialStore
from .mcp_runtime.installation_store import (
    INTEGRITY_KEY_SERVICE,
    ConfirmationTokenManager,
    InstallationStore,
)
from .mcp_runtime.oauth import OAuthCoordinator, OAuthDiscovery
from .mcp_runtime.package_installer import PackageInstaller
from .mcp_runtime.package_planner import PackagePlanner
from .mcp_runtime.package_resolver import PackageResolver
from .mcp_runtime.sdk_host import SDKHost
from .mcp_runtime.service import MCPRuntimeService, runtime_feature_enabled
from .model_profile_registry import LEGACY_IDS, LEGACY_REFS, PROFILE_PREFIX
from .projection import content_text, merge_event_records, project
from .store import Store, StoreError
from .tenant_policy import enabled as tenant_mode_enabled

log = get_logger(__name__)
SESSION_DELETE_BLOCKED_STATUSES = {
    "running",
    "queued",
    "pending",
    "waiting",
    "waiting_approval",
    "awaiting_approval",
    "waiting_input",
    "busy",
    "cancelling",
}
SESSION_RETENTION_SECONDS = 30 * 24 * 60 * 60
SESSION_PURGE_INTERVAL_SECONDS = 6 * 60 * 60
MCP_CONFIRMATION_KEY_ACCOUNT = "confirmation-signing-v1"
MCP_INTERNAL_URL = "http://127.0.0.1:8088"


def _service_constant(name: str, default):
    """Read patchable constants from app.research_web.service when loaded."""
    mod = sys.modules.get("app.research_web.service")
    if mod is not None and hasattr(mod, name):
        return getattr(mod, name)
    return default


def _mcp_internal_url() -> str:
    """Resolve the manager-provided loopback origin for this Web process."""

    return os.environ.get("RESEARCH_WEB_INTERNAL_URL", MCP_INTERNAL_URL).rstrip("/")


def _persistent_mcp_key(account: str, keyring_backend=None) -> bytes:
    """Load one fixed-size Host key without ever persisting it in the data root."""

    try:
        if keyring_backend is None:
            resolver = _service_constant("default_credential_backend", default_credential_backend)
            keyring_backend = resolver()
        encoded = keyring_backend.get_password(INTEGRITY_KEY_SERVICE, account)
        if encoded is None:
            generated = secrets.token_bytes(32)
            encoded = base64.urlsafe_b64encode(generated).rstrip(b"=").decode("ascii")
            keyring_backend.set_password(INTEGRITY_KEY_SERVICE, account, encoded)
            if keyring_backend.get_password(INTEGRITY_KEY_SERVICE, account) != encoded:
                raise RuntimeError("mcp_runtime_key_race")
        raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    except RuntimeError:
        raise
    except Exception as exc:
        log.error("mcp_runtime_key_load_failed", error_type=type(exc).__name__)
        raise RuntimeError("mcp_runtime_key_unavailable") from exc
    if len(raw) != 32:
        raise RuntimeError("mcp_runtime_key_invalid")
    return raw


class _SessionOwnedMCPRuntime:
    """Enforce Research Store ownership before any session-scoped MCP operation."""

    def __init__(self, runtime, store: Store) -> None:
        self.runtime = runtime
        self.store = store

    def __getattr__(self, name):
        return getattr(self.runtime, name)

    async def start(self):
        return await self.runtime.start()

    async def close(self):
        return await self.runtime.close()

    def _owned(self, session_id: str) -> None:
        if not isinstance(session_id, str):
            raise StoreError("研究会话不存在或不属于当前产品")
        self.store.session(session_id)

    def authorize_session(self, session_id: str, **binding):
        self._owned(session_id)
        return self.runtime.authorize_session(session_id, **binding)

    def register_automation_session(self, session_id: str, locks: list[dict]):
        self._owned(session_id)
        return self.runtime.register_automation_session(session_id, locks)

    async def read_resource(self, session_id: str, installation_id: str, uri: str):
        self._owned(session_id)
        return await self.runtime.read_resource(session_id, installation_id, uri)

    async def get_prompt(
        self,
        session_id: str,
        installation_id: str,
        name: str,
        arguments: dict[str, str] | None,
    ):
        self._owned(session_id)
        return await self.runtime.get_prompt(session_id, installation_id, name, arguments)

    async def call_tool(self, **request):
        self._owned(request.get("session_id"))
        return await self.runtime.call_tool(**request)

    def approvals(self, *, session_id: str | None = None):
        if session_id is not None:
            self._owned(session_id)
        return self.runtime.approvals(session_id=session_id)

    async def decide_approval(self, approval_id: str, *, session_id: str, approve: bool):
        self._owned(session_id)
        return await self.runtime.decide_approval(
            approval_id,
            session_id=session_id,
            approve=approve,
        )


def automation_execution_context(runs, sid):
    """Return only the exact execution Run snapshot, never the mutable task."""
    matches = [run for run in runs.values() if run.get("session_id") == sid]
    if len(matches) != 1 or not matches[0].get("definition_snapshot"):
        return None
    run = matches[0]
    snapshot = copy.deepcopy(run["definition_snapshot"])
    return {
        "run_id": run["id"],
        "automation_id": run["automation_id"],
        "definition_version": snapshot.get("definition_version"),
        "trigger": run.get("trigger"),
        "definition_snapshot": snapshot,
    }


def automation_followup_scope(
    scope, context, skill_id, capability_id, capability_version, tool_ids, method_ids, formats
):
    """A continuation keeps the original approved tools and delivery contract."""
    if context is None:
        raise StoreError("执行快照未确认", "automation_execution_unverified", 409)
    locked_formats = context["definition_snapshot"]["output_formats"]
    raw_approved = list(scope["approved_tools"])
    canonical_approved = list(
        dict.fromkeys(LEGACY_TO_CANONICAL_DEFAULT.get(tool, tool) for tool in raw_approved)
    )
    allowed_tool_ids = set(raw_approved) | set(canonical_approved)
    if (
        skill_id
        or capability_id
        or capability_version is not None
        or method_ids
        or set(tool_ids) - allowed_tool_ids
        or (formats is not None and formats != locked_formats)
    ):
        log.warning("automation_followup_scope_change_denied")
        raise StoreError("执行会话不能更改批准范围或输出", "automation_scope_immutable", 409)
    return canonical_approved, list(locked_formats)


def _explicit_automation_trial(text, automation, context):
    """Accept a bounded imperative grammar, never quoted or inferred permission."""
    compact = re.sub(r"\s", "", text)
    if not compact or len(compact) > 12000:
        return False
    name = re.escape(re.sub(r"\s", "", automation["name"]))
    aid = re.escape(automation["id"])
    quoted_name = (
        "(?:"
        + "|".join(
            opening + name + closing
            for opening, closing in [("", ""), ("「", "」"), ("“", "”"), ('"', '"'), ("'", "'")]
        )
        + ")"
    )
    named = quoted_name + r"(?:[（(]" + aid + r"[）)])?"
    target = r"(?P<target>" + named + "|" + aid + r"|这个任务|该任务)?"
    match = re.fullmatch(
        r"(?:请|帮我)?(?:先|再|立即)?(?:试跑(?:一次)?|跑一次|运行一次|运行一遍|执行一次)"
        r"(?:(?:刚|刚才)(?:创建|修改|更新)的)?"
        + target
        + r"(?:(?:[vV]|版本)(?P<version>[1-9]\d{0,8}))?(?:看看)?"
        r"(?P<constraints>[。.!！；;，,\n].*)?",
        compact,
    )
    if not match:
        return False
    target_text = match["target"] or ""
    if (
        target_text in {"", "这个任务", "该任务"}
        and context.get("automation_id") != automation["id"]
    ):
        return False
    # Every continuation is a complete finite phrase. A harmless prefix must
    # never turn arbitrary appended prose into execution authorization.
    conjunction = r"(?:和|与|及)"
    verb = r"(?:写入|读回|生成|保存|交付)"
    document = r"(?:真实)?(?:MD|Markdown|markdown)(?:文件|报告)?"
    output_action = verb + "(?:" + conjunction + verb + ")*" + document
    unchanged_object = r"(?:日程|任务定义|下次执行时间|下次计划时间|模型|权限|批准范围|输出要求|输出格式|时间|时区)"
    unchanged = unchanged_object + "(?:" + conjunction + unchanged_object + ")*"
    constraint = (
        r"(?:只(?:运行|执行|试跑)(?:这一任务|这个任务|该任务)"
        r"|按(?:已批准|批准的|既有|当前)(?:定义|要求|范围)"
        + output_action
        + r"|(?:不|不要)联网|(?:不|不要)(?:修改|改变)"
        + unchanged
        + r"|(?:不|不要)(?:创建|新增)(?:日程|定时任务|新任务|其他任务))"
    )
    for clause in re.split(r"[。.!！；;，,、]", match["constraints"] or ""):
        if clause and not re.fullmatch(constraint, clause):
            return False
    if match["version"] and int(match["version"]) != automation.get("definition_version", 1):
        log.warning("automation_explicit_trial_version_conflict")
        raise StoreError("明确试跑的定义版本已变化", "automation_version_conflict", 409)
    return True


def is_external_harness_row(row: object) -> bool:
    """Return True iff `row` belongs to an external harness session."""
    return isinstance(row, dict) and (
        row.get("session_family") == "external_harness"
        or row.get("execution_engine") == "external_harness"
    )


def is_legacy_builtin_session_row(row: object) -> bool:
    """Return True iff `row` is a retired built-in AlphaDesk/DSH chat session."""
    return (
        isinstance(row, dict)
        and row.get("mode") in {"fingpt", "claw"}
        and not is_external_harness_row(row)
        and not row.get("data_only")
        and not row.get("mcp_data_grant_id")
    )


def _safe_remove_session_tree(path: Path) -> bool:
    """Remove a retired legacy session directory safely without following symlinks."""
    if not path.exists() or path.is_symlink() or not path.is_dir():
        return False
    if (path / "fingpt_harness_ledger.json").exists():
        return False
    for entry in sorted(path.rglob("*"), reverse=True):
        if entry.is_symlink():
            continue
        with suppress(OSError):
            entry.chmod(0o700 if entry.is_dir() else 0o600)
    with suppress(OSError):
        path.chmod(0o700)
    shutil.rmtree(path)
    return True


class ServiceLifecycleMixin:
    """Runtime lifecycle, event pump, model configuration, and session CRUD operations."""

    def _build_mcp_runtime(self, keyring_backend=None):
        """Build the private Host graph only when the runtime feature is enabled."""

        if self.service_only or not runtime_feature_enabled():
            return MCPRuntimeService(enabled=False)

        runtime_root = self.store.root / "mcp-runtime"
        staging_root = runtime_root / "staging"
        installation_root = runtime_root / "packages"
        credentials = RuntimeCredentialStore(keyring_backend)
        signing_key = _persistent_mcp_key(MCP_CONFIRMATION_KEY_ACCOUNT, keyring_backend)
        tokens = ConfirmationTokenManager(signing_key, replay_root=self.store.root)
        manifests = InstallationStore(self.store.root, keyring_backend=keyring_backend)
        staging_root.mkdir(mode=0o700, exist_ok=True)
        resolver = PackageResolver(staging_root)
        planner = PackagePlanner()
        installer = PackageInstaller(
            staging_root,
            installation_root,
            credentials=credentials,
        )
        host = SDKHost(credentials=credentials)
        internal_url = _mcp_internal_url()
        oauth = OAuthCoordinator(
            OAuthDiscovery(),
            credentials,
            redirect_uri=f"{internal_url}/api/research/mcp/oauth/callback",
            client_id="research-workbench",
        )
        control = load_mcp_control(self.store.root, internal_url)
        return MCPRuntimeService(
            self.store.root,
            enabled=True,
            evidence_store=self.store,
            registry=self.mcp_registry,
            resolver=resolver,
            planner=planner,
            tokens=tokens,
            store=manifests,
            installer=installer,
            host=host,
            authorization=AuthorizationManager(self.store.root),
            idle_gate=self._mcp_idle_gate,
            restart_callback=self._restart_mcp_runtime,
            control=control,
            oauth=oauth,
        )

    def _is_external_harness_client(self) -> bool:
        return isinstance(self.client, ExternalHarnessRuntimeClient) or bool(
            getattr(self.client, "is_external_harness_runtime", False)
        )

    def purge_legacy_builtin_sessions(self) -> dict[str, int]:
        """Idempotently purge legacy built-in AlphaDesk/DSH chat rows & orphan dirs.

        Strictly preserves external harness sessions, data_only/mcp_data_grant_id rows,
        private knowledge base, report library, and credentials.
        """
        if self.service_only:
            return {"deleted_sessions": 0, "deleted_orphan_dirs": 0}
        sessions = self.store.data.get("sessions")
        if not isinstance(sessions, dict):
            return {"deleted_sessions": 0, "deleted_orphan_dirs": 0}
        receipts = self.store.data.get("receipts")
        legacy_ids = [
            sid for sid, row in list(sessions.items()) if is_legacy_builtin_session_row(row)
        ]
        deleted_sessions = 0
        sessions_root = self.store.root / "sessions"
        for sid in legacy_ids:
            sessions.pop(sid, None)
            if isinstance(receipts, dict):
                prefix = f"{sid}:"
                for key in [
                    k for k in list(receipts) if isinstance(k, str) and k.startswith(prefix)
                ]:
                    receipts.pop(key, None)
            self.events.pop(sid, None)
            self.loaded.discard(sid)
            self.running.pop(sid, None)
            try:
                _safe_remove_session_tree(sessions_root / sid)
            except OSError as exc:
                log.warning(
                    "legacy_session_dir_purge_failed",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
            deleted_sessions += 1

        referenced_sids: set[str] = set(sessions.keys())
        for run in (self.store.data.get("report_runs") or {}).values():
            if isinstance(run, dict) and isinstance(run.get("session_id"), str):
                referenced_sids.add(run["session_id"])

        deleted_orphan_dirs = 0
        if sessions_root.is_dir() and not sessions_root.is_symlink():
            for entry in list(sessions_root.iterdir()):
                if not entry.is_dir() or entry.is_symlink():
                    continue
                if entry.name in referenced_sids:
                    continue
                if (entry / "fingpt_harness_ledger.json").exists():
                    continue
                if (entry / "inputs" / "datasets").exists():
                    continue
                try:
                    if _safe_remove_session_tree(entry):
                        deleted_orphan_dirs += 1
                except OSError as exc:
                    log.warning(
                        "legacy_orphan_dir_purge_failed",
                        session_id=entry.name,
                        error_type=type(exc).__name__,
                    )

        if deleted_sessions > 0:
            self.store.save()
        if deleted_sessions or deleted_orphan_dirs:
            log.info(
                "legacy_builtin_sessions_purged",
                deleted_sessions=deleted_sessions,
                deleted_orphan_dirs=deleted_orphan_dirs,
            )
        return {
            "deleted_sessions": deleted_sessions,
            "deleted_orphan_dirs": deleted_orphan_dirs,
        }

    async def ensure_owned(self):
        if getattr(self, "service_only", False):
            log.warning("embedded_research_disabled")
            raise RuntimeFailure("请使用外部研究宿主", "embedded_research_disabled")
        if self._is_external_harness_client():
            self.owned = True
            return
        if self.expected_cwd is not None:
            info = await self.client.rpc("host.describe", {})
            self.owned = info.get("cwd") == str(self.expected_cwd.resolve())
        if not self.owned:
            raise RuntimeFailure(
                "该连接不是已确认的 Research Workbench 专属实例，禁止修改", "read_only_runtime"
            )

    async def start(self):
        if self.service_only:
            await self.start_knowledge_sync()
            log.info("research_service_only_started")
            return
        if self._is_external_harness_client():
            self.owned = True
        self.purge_legacy_builtin_sessions()
        await self.maintenance.start_control(self)
        await self.frameworks.start()
        await self.mcp_registry.start()
        await self.mcp_runtime.start()
        if not self._is_external_harness_client() and callable(
            getattr(self.client, "frames", None)
        ):
            self.pump = asyncio.create_task(self._connect(), name="dsh-events")
        await self.report_workflows.start()
        if not tenant_mode_enabled() and automation_feature_enabled():
            await self.automations.start()
        elif self.discovery_tracking_allowed() and self.discovery_tracking.has_enabled():
            await self.ensure_discovery_scheduler()
        # Recovery must initialize its existing Automation jobs before the
        # directory heartbeat makes their shared scheduler appear running.
        await self.start_knowledge_sync()
        await self.start_local_data_sync()
        await self.purge_expired_sessions()
        self.retention_task = asyncio.create_task(
            self._retention_loop(), name="research-session-retention"
        )
        self.integrations.load()
        if self.auto_probe_on_start:
            self.integrations.start()

    async def start_knowledge_sync(self):
        """Use the existing scheduler without resuming historical Automation runs."""
        identity = "knowledge-directory-sync"
        scheduler = self.automations.scheduler
        state = self.knowledge.sync_status()
        if not state.get("enabled"):
            if scheduler not in (None, False) and scheduler.get_job(identity) is not None:
                scheduler.remove_job(identity)
            return
        if scheduler is False:
            return
        if scheduler is None:
            from apscheduler.schedulers.asyncio import AsyncIOScheduler

            scheduler = AsyncIOScheduler(timezone="UTC")
            self.automations.scheduler = scheduler
        scheduler.add_job(
            self._knowledge_sync_fire,
            "interval",
            seconds=60,
            id=identity,
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )
        if not scheduler.running:
            scheduler.start()
        log.info("knowledge_directory_sync_armed")

    async def start_local_data_sync(self):
        """Register periodic local-data-sync job on the shared scheduler when enabled."""
        identity = "local-data-sync"
        scheduler = self.automations.scheduler
        if self.local_sync is None:
            if scheduler not in (None, False) and scheduler.get_job(identity) is not None:
                scheduler.remove_job(identity)
            return
        if scheduler is False:
            return
        if scheduler is None:
            from apscheduler.schedulers.asyncio import AsyncIOScheduler

            scheduler = AsyncIOScheduler(timezone="UTC")
            self.automations.scheduler = scheduler
        self.local_sync.register_with_apscheduler(scheduler, job_id=identity)
        if not scheduler.running:
            scheduler.start()
        log.info("local_data_sync_armed")

    async def _knowledge_sync_fire(self):
        try:
            if self.knowledge.sync_status().get("enabled"):
                await self.knowledge.sync.scan()
        except StoreError as exc:
            log.warning("knowledge_directory_sync_failed", code=exc.code)

    @staticmethod
    def discovery_tracking_allowed():
        """Tenant discovery consent never opens its disabled general manager."""
        if tenant_mode_enabled():
            return os.environ.get("RWB_DISCOVERY_TRACKING_ENABLED") == "1"
        return automation_feature_enabled()

    async def ensure_discovery_scheduler(self):
        """Start only the existing scheduler after an explicit enable or recovery."""
        if not self.discovery_tracking_allowed():
            raise StoreError("持续跟踪已由宿主关闭", "discovery_tracking_disabled", 403)
        async with self.discovery_scheduler_lock:
            if not getattr(self.automations.scheduler, "running", False):
                await self.automations.start()
            if not getattr(self.automations.scheduler, "running", False):
                log.warning("discovery_scheduler_unavailable")
                raise StoreError(
                    "跟踪调度尚未就绪，草稿已保留", "discovery_scheduler_unavailable", 503
                )

    async def ensure_event_scheduler(self):
        """Collection consent does not open a disabled tenant/general automation lane."""
        if tenant_mode_enabled() or not automation_feature_enabled():
            raise StoreError("当前宿主未开放来源采集日程", "event_collection_disabled", 403)
        async with self.discovery_scheduler_lock:
            if not getattr(self.automations.scheduler, "running", False):
                await self.automations.start()
            if not getattr(self.automations.scheduler, "running", False):
                raise StoreError("来源调度器尚未就绪", "event_scheduler_unavailable", 503)

    async def close(self):
        await self.maintenance.close()
        if self.retention_task:
            self.retention_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.retention_task
            self.retention_task = None
        scheduler = self.automations.scheduler
        if (
            scheduler not in (None, False)
            and scheduler.get_job("knowledge-directory-sync") is not None
        ):
            scheduler.remove_job("knowledge-directory-sync")
        if scheduler not in (None, False) and scheduler.get_job("local-data-sync") is not None:
            scheduler.remove_job("local-data-sync")
        if self.local_sync is not None:
            await self.local_sync.close()
        self.knowledge.sync.close()
        await self.automations.close()
        await self.event_timeline.close()
        await self.report_workflows.close()
        await self.asset_workspace.close()
        await self.market_financial_calendar.close()
        await self.market.close()
        await self.integrations.close()
        await self.local_integrations.close()
        await self.frameworks.close()
        await self.mcp_runtime.close()
        await self.mcp_registry.close()
        await self.fingpt_harness.close()
        await self.datahub.close()
        if self.pump:
            self.pump.cancel()
            with suppress(asyncio.CancelledError):
                await self.pump
        await self.client.close()

    async def _retention_loop(self):
        """Retry expired tombstones while the service remains online."""
        while True:
            await asyncio.sleep(
                _service_constant("SESSION_PURGE_INTERVAL_SECONDS", SESSION_PURGE_INTERVAL_SECONDS)
            )
            try:
                await self.purge_expired_sessions()
            except asyncio.CancelledError:
                raise
            except (RuntimeFailure, StoreError, OSError) as exc:
                log.warning(
                    "research_session_retention_cycle_failed",
                    error_type=type(exc).__name__,
                )

    def notify(self):
        for listener in self.listeners:
            listener.set()

    async def _wait_for_terminal_events(self):
        """Only wait before reservation. Never resend a potentially accepted turn."""
        if self.connected == {"mux", "host"}:
            return
        if not self.pump or self.pump.done():
            raise RuntimeFailure("DSH 事件未连接，草稿已保留。", "terminal_events_unavailable")
        changed = asyncio.Event()
        self.listeners.add(changed)
        try:
            async with asyncio.timeout(7):
                while self.connected != {"mux", "host"}:
                    changed.clear()
                    await changed.wait()
        except TimeoutError as exc:
            log.warning("fingpt_terminal_events_unavailable")
            raise RuntimeFailure(
                "DSH 正在重新连接，本次未提交，草稿已保留。", "terminal_events_unavailable"
            ) from exc
        finally:
            self.listeners.discard(changed)

    async def _snapshot_catalog(self, sid):
        # Copying hundreds of files on the event loop can miss both DSH pings.
        # The caller holds the service lock until the worker finishes, even on cancellation.
        worker = asyncio.create_task(
            asyncio.to_thread(self.capabilities.snapshot_catalog, self.store.directory(sid))
        )
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            await asyncio.gather(worker, return_exceptions=True)
            raise

    async def _connect(self):
        delay = 0.5
        while True:
            tasks = [asyncio.create_task(self._consume(channel)) for channel in ("mux", "host")]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            except asyncio.CancelledError:
                raise
            except (
                OSError,
                RuntimeFailure,
                StoreError,
                ValueError,
                KeyError,
                TypeError,
            ) as exc:
                log.warning("dsh_events_disconnected", error_type=type(exc).__name__)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                self.connected.clear()
                self.event_revision += 1
                self.loaded.clear()
                self.approvals.clear()
                self.questions.clear()
                self.child_views.clear()
                self.notify()
            await asyncio.sleep(delay)
            delay = min(delay * 2, 5)

    async def _consume(self, channel):
        async for envelope in self.client.frames(channel):
            self.event_revision += 1
            if envelope.get("type") == "connected":
                self.connected.add(channel)
                self.last_runtime_success_at = time.time()
                self.notify()
                continue
            frame = envelope["payload"]
            sid = frame.get("sessionId")
            kind = frame["type"]
            owner = sid
            if sid not in self.store.data["sessions"]:
                if kind.startswith(("approval/", "question/")):
                    owner = await self._interaction_owner(sid)
                    if owner is None:
                        continue
                elif sid in self.child_parents:
                    self.notify()
                    continue
                else:
                    continue  # Never expose unowned sessions.
            if kind == "session/event":
                event = frame["event"]
                merge_event_records(self.events.setdefault(sid, {}), [{"event": event}])
                if event["type"] == "turn/start":
                    self.errors.pop(sid, None)
                    self.running[sid] = True
                if event["type"] == "turn/end":
                    self.running[sid] = False
                    row = self.store.session(sid)
                    row["status"] = project(list(self.events[sid].values()))["status"]
                    row["updated_at"] = time.time()
                    self.store.save()
            elif kind == "host/session-status":
                self.running[sid] = frame["running"]
                # Current DSH publishes list-state invalidations separately
                # from its durable follow stream. Reload the authoritative log
                # on the next detail read, especially after a turn settles.
                self.loaded.discard(sid)
            elif kind == "host/session-activity":
                self.loaded.discard(sid)
            elif kind == "host/agent-error":
                self.errors[sid] = frame["message"]
            elif kind == "approval/requested":
                self.approvals[frame["approvalId"]] = {
                    **frame,
                    "rpc_id": envelope["rpcId"],
                    "ownerSessionId": owner,
                }
            elif kind == "approval/resolved":
                self.approvals.pop(frame["approvalId"], None)
            elif kind == "question/requested":
                self.questions[envelope["rpcId"]] = {**frame, "ownerSessionId": owner}
            elif kind == "question/resolved":
                self.questions.pop(frame["questionRpcId"], None)
            self.notify()

    async def _interaction_owner(self, sid):
        if sid in self.child_parents:
            return self.child_parents[sid]
        # Pending interactions may replay before the first detail projection.
        # Resolve only via the native parent-scoped registry, never claimed IDs.
        for row in list(self.store.data["sessions"].values()):
            if not row["created"]:
                continue
            try:
                children = await self.client.rpc("subagent.list", {"parentSessionId": row["id"]})
            except RuntimeFailure as exc:
                log.warning("research_interaction_parent_unavailable", code=exc.code)
                continue
            if any(c.get("kind") == "child" and c.get("id") == sid for c in children["entries"]):
                self.child_parents[sid] = row["id"]
                return row["id"]
        log.warning("research_unowned_interaction_ignored")
        return None

    @staticmethod
    def _model_plane(provider):
        if provider == "openai-compatible":
            return (
                "RESEARCH_COMPAT_API_KEY",
                "compatible_model_configuration_uncertain",
                "compatible_model_credential_cleared",
            )
        return "RESEARCH_DSH_API_KEY", "model_configuration_uncertain", "model_credential_cleared"

    def compatible_connection(self):
        """Detached public facts; credentials remain exclusively in the OS store."""
        if self.store.data.get("compatible_model_configuration_uncertain"):
            raise RuntimeFailure("兼容模型配置结果未知", "model_configuration_uncertain")
        value = self.store.data.get("compatible_model_connection")
        if value is None:
            return None
        from pydantic import ValidationError

        from .main import ModelConfig

        fields = {"provider", "protocol", "model", "base_url", "credential_mode"}
        try:
            if not isinstance(value, dict) or set(value) != fields:
                raise ValueError("invalid connection shape")
            parsed = ModelConfig.model_validate(value)
            if parsed.provider != "openai-compatible":
                raise ValueError("invalid connection route")
            result = dict(value)
            revision = self.store.data.get("compatible_model_connection_revision")
            if revision is not None:
                if not isinstance(revision, str) or not re.fullmatch(r"[0-9a-f]{32}", revision):
                    raise ValueError("invalid connection generation")
                result["revision"] = revision
            return result
        except (ValidationError, ValueError):
            log.warning("research_compatible_configuration_invalid")
            raise RuntimeFailure("兼容模型非秘密配置无效", "model_connection_invalid") from None

    async def _require_model_credentials(self, provider):
        ref, uncertain, cleared = self._model_plane(provider)
        if self.store.data.get(uncertain):
            raise RuntimeFailure(
                "凭据写入结果未知，请先在设置页处理", "model_configuration_uncertain"
            )
        connection = self.compatible_connection() if provider == "openai-compatible" else None
        if provider == "openai-compatible" and connection is None:
            raise RuntimeFailure("兼容模型连接未配置", "model_connection_missing")
        if connection and connection["credential_mode"] == "none":
            return
        if self.store.data.get(cleared):
            raise RuntimeFailure("模型凭据已清除，请重新配置", "model_credentials_missing")
        auth = await self.client.rpc("credentials.describe", {"refs": [ref]})
        configured = auth.get("credentials", {}).get(ref, {}).get("configured")
        if configured is not True:
            raise RuntimeFailure(
                "模型凭据未配置或状态未确认",
                (
                    "model_credentials_missing"
                    if configured is False
                    else "model_credential_state_unavailable"
                ),
            )

    async def runtime(self):
        if self.service_only:
            return {
                "execution_mode": "external",
                "connected": False,
                "health_check_passed": True,
                "owned_runtime": False,
                "legacy_engines_enabled": False,
                "credential_configured": None,
                "code": "embedded_research_disabled",
                "message": "请使用外部研究宿主",
            }
        if self._is_external_harness_client():
            self.last_runtime_success_at = time.time()
            return {
                "execution_mode": "external_harness",
                "execution_engine": "external_harness",
                "connected": True,
                "health_check_passed": True,
                "owned_runtime": False,
                "legacy_engines_enabled": False,
                "provider": "external_harness",
                "runtime_provider": "external_harness",
                "model": None,
                "version": "external-harness",
                "credential_required": False,
                "credential_configured": None,
                "configuration_saved": True,
                "runtime_applied": True,
                "configuration_uncertain": False,
                "last_successful_communication_at": self.last_runtime_success_at,
                "message": "外置 Harness 模式就绪",
            }
        try:
            info = await self.client.rpc("host.describe", {})
            self.last_runtime_success_at = time.time()
            if self.expected_cwd is not None:
                self.owned = info.get("cwd") == str(self.expected_cwd.resolve())
            ready = self.connected == {"mux", "host"}
            credential_code = None
            ref, uncertain_key, _cleared = self._model_plane(self.default_model["provider"])
            connection = None
            required = True
            try:
                if self.default_model["provider"] == "openai-compatible":
                    connection = self.compatible_connection()
                    required = not connection or connection["credential_mode"] != "none"
                if required:
                    auth = await self.client.rpc("credentials.describe", {"refs": [ref]})
                    credential = auth.get("credentials", {}).get(ref, {})
                    configured = credential.get("configured")
                    credential_source = credential.get("source")
                else:
                    configured, credential_source = None, "not-required"
            except RuntimeFailure as exc:
                # Model store failure must not erase the successful Host probe.
                log.warning("research_model_credential_backend_unavailable")
                configured, credential_source = None, None
                credential_code = (
                    exc.code
                    if exc.code in {"model_connection_invalid", "model_configuration_uncertain"}
                    else "model_credential_backend_unavailable"
                )
            return {
                "execution_mode": "external_harness",
                "connected": ready,
                "health_check_passed": True,
                "execution_engine": "external_harness",
                "legacy_engines_enabled": False,
                "provider": self.default_model["provider"],
                "runtime_provider": info.get("provider"),
                "model": self.default_model["model"],
                "version": info["version"],
                "owned_runtime": self.owned,
                "credential_required": required,
                "connection": connection,
                "inference_verified": bool(
                    (self.store.data.get("model_test") or {}).get("status") == "passed"
                    and (self.store.data.get("model_test") or {}).get("selection")
                    == self.default_model
                    and not self.store.data.get(uncertain_key)
                ),
                "credential_configured": configured,
                "credential_code": credential_code,
                "credential_storage": {
                    "file": "dsh_private_file",
                    "env": "environment",
                    "project-env": "project_dotenv",
                    "user-env": "runtime_home_dotenv",
                    "system-keychain": "system_keychain",
                    "docker-encrypted": "docker_encrypted",
                    "docker-encrypted-file": "docker_encrypted_file",
                    "not-required": "not_required",
                }.get(credential_source, "unknown"),
                "configuration_saved": "model" in self.store.data,
                "runtime_applied": self.owned
                and ready
                and not self.store.data.get(
                    self._model_plane(self.default_model["provider"])[1], False
                )
                and self.store.data.get("model_application", {}).get("selection")
                == self.default_model
                and (
                    self.default_model["provider"] != "openai-compatible"
                    or self.store.data.get("model_application", {}).get("connection_revision")
                    == self.store.data.get("compatible_model_connection_revision")
                )
                and self.store.data.get("model_application", {}).get("runtime_instance")
                == getattr(self.client, "runtime_instance_id", "fixture"),
                "configuration_uncertain": self.store.data.get(
                    self._model_plane(self.default_model["provider"])[1], False
                ),
                "model_application_scope": "new_sessions",
                "last_model_test": self.store.data.get("model_test"),
                "last_successful_communication_at": self.last_runtime_success_at,
                "message": (
                    (
                        "DSH 已连接；模型凭据后端不可用"
                        if credential_code
                        else (
                            "DSH 已连接；此连接无需Key"
                            if not required
                            else (
                                "DSH 已连接" if configured else "DSH 已连接；请先在下方配置 API Key"
                            )
                        )
                    )
                    if ready
                    else "DSH 事件通道连接中"
                ),
            }
        except RuntimeFailure as exc:
            return {
                "connected": False,
                "health_check_passed": False,
                "provider": self.default_model["provider"],
                "model": self.default_model["model"],
                "version": None,
                "owned_runtime": self.owned,
                "configuration_saved": "model" in self.store.data,
                "runtime_applied": False,
                "credential_configured": None,
                "configuration_uncertain": self.store.data.get(
                    self._model_plane(self.default_model["provider"])[1], False
                ),
                "last_model_test": self.store.data.get("model_test"),
                "code": exc.code,
                "last_successful_communication_at": self.last_runtime_success_at,
                "message": str(exc),
            }

    async def configure_model(
        self,
        provider,
        model,
        api_key=None,
        *,
        clear_api_key=False,
        base_url=None,
        protocol=None,
        credential_mode="api_key",
        _profile_id=None,
    ):
        await self.ensure_owned()
        compatible = provider == "openai-compatible"
        ref, uncertain_key, cleared_key = self._model_plane(provider)
        connection = None
        if compatible:
            from .main import ModelConfig

            try:
                parsed = ModelConfig(
                    provider=provider,
                    model=model,
                    api_key=api_key,
                    clear_api_key=clear_api_key,
                    base_url=base_url,
                    protocol=protocol,
                    credential_mode=credential_mode,
                )
            except ValueError:
                raise RuntimeFailure("模型连接请求无效", "invalid_request") from None
            connection = {
                name: getattr(parsed, name)
                for name in ("provider", "protocol", "model", "base_url", "credential_mode")
            }

        if self.model_test_lock.locked():
            raise RuntimeFailure("模型保存或测试正在运行", "model_change_busy")
        async with self.model_test_lock, self.lock:
            profile_registry = (
                self.model_profile_registry()
                if (_profile_id is not None or "model_profiles" in self.store.data)
                else None
            )
            old_profile_registry = self.store.data.get("model_profiles")
            if profile_registry is not None:
                await self.require_model_profiles_idle()
                profile_identity = (
                    _profile_id or profile_registry["routes"].get(provider) or LEGACY_IDS[provider]
                )
                profile = profile_registry["items"].get(profile_identity)
                legacy_addition = profile is None and _profile_id is None
                if legacy_addition:
                    profile = {
                        "id": profile_identity,
                        "name": (
                            "DeepSeek 官方"
                            if provider == "deepseek-official"
                            else "兼容服务（已有连接）"
                        ),
                        "provider": provider,
                        "model": model,
                        "credential_ref": LEGACY_REFS[provider],
                        "credential_mode": credential_mode,
                        "archived": False,
                    }
                    if compatible:
                        profile.update(base_url=base_url, protocol=protocol)
                    profile_registry["items"][profile_identity] = profile
                if profile is None or profile["archived"] or profile["provider"] != provider:
                    raise RuntimeFailure("模型连接不存在", "model_profile_missing")
                if _profile_id is not None:
                    if any(
                        profile.get(key) != value
                        for key, value in (
                            ("model", model),
                            ("base_url", base_url),
                            ("credential_mode", credential_mode),
                        )
                    ):
                        raise RuntimeFailure(
                            "连接配置已更新，请刷新后重新选择", "model_profile_changed"
                        )
                    if profile.get("uncertain"):
                        raise RuntimeFailure(
                            "此连接凭据提交结果未知", "model_configuration_uncertain"
                        )
                    if credential_mode != "none":
                        status = await self.client.rpc(
                            "credentials.describe", {"refs": [PROFILE_PREFIX + profile_identity]}
                        )
                        if (
                            status.get("credentials", {})
                            .get(PROFILE_PREFIX + profile_identity, {})
                            .get("configured")
                            is not True
                        ):
                            raise RuntimeFailure(
                                "此连接尚未配置凭据或状态未知", "model_credentials_missing"
                            )
                ref = (
                    LEGACY_REFS[provider] if legacy_addition else PROFILE_PREFIX + profile_identity
                )
            selection = {"provider": provider, "model": model}
            native = await self.client.rpc("session.list", {})
            if any(item["running"] for item in native["items"]) or any(self.running.values()):
                raise RuntimeFailure(
                    "研究任务正在运行；请空闲后保存或清除模型凭据", "model_change_busy"
                )
            read_children = self._model_activity_reader(native)
            for row in self.store.data["sessions"].values():
                if row["created"]:
                    children = await read_children(row["id"])
                    if any(child.get("activity") == "running" for child in children["entries"]):
                        raise RuntimeFailure(
                            "研究子任务正在运行；请空闲后保存或清除模型凭据", "model_change_busy"
                        )
            if clear_api_key and api_key is not None:
                raise RuntimeFailure("替换与清除不能同时提交", "invalid_request")
            if (
                self.store.data.get(uncertain_key)
                and api_key is None
                and not clear_api_key
                and _profile_id is None
            ):
                raise RuntimeFailure(
                    "凭据更新回执未知；请明确重新录入或清除后再测试",
                    "model_configuration_uncertain",
                )
            catalog = await self.client.rpc("llm.models", {})
            supported = any(
                group["id"] == provider
                and (compatible or any(item["id"] == model for item in group["models"]))
                for group in catalog["groups"]
            )
            if compatible and any(
                item.get("id") == provider
                and item.get("message") == "compatible_catalog_unavailable"
                for item in catalog.get("failures", [])
            ):
                supported = True
            if provider not in {"deepseek-official", "openai-compatible"} or not supported:
                raise RuntimeFailure(
                    "固定 Runtime 不支持该模型；请刷新模型目录", "model_unavailable"
                )
            previous_connection = self.store.data.get("compatible_model_connection")
            if (
                compatible
                and _profile_id is None
                and credential_mode == "api_key"
                and api_key is None
                and not clear_api_key
                and (
                    not previous_connection
                    or previous_connection.get("credential_mode") != "api_key"
                    or previous_connection.get("base_url", "").rstrip("/") != base_url.rstrip("/")
                )
            ):
                raise RuntimeFailure(
                    "新端点必须重新录入专用Key，不能继承其他地址的凭据",
                    "model_connection_key_reentry_required",
                )
            if api_key is not None or clear_api_key:
                auth = await self.client.rpc("credentials.describe", {"refs": [ref]})
                if auth["credentials"][ref].get("writable") is False:
                    raise RuntimeFailure(
                        "当前模型凭据后端只读；未更改旧配置", "model_credentials_read_only"
                    )
            old_selection = self.store.data.get("model")
            old_test = self.store.data.get("model_test")
            old_application = self.store.data.get("model_application")
            old_uncertain = self.store.data.get(uncertain_key)
            old_cleared = self.store.data.get(cleared_key, False)
            old_connection = self.store.data.get("compatible_model_connection")
            old_revision = self.store.data.get("compatible_model_connection_revision")
            changing_credential = api_key is not None or clear_api_key
            mutation_started = False
            try:
                if changing_credential or compatible:
                    # Crash-safe: keep the old model and a durable fail-closed
                    # marker until both credential mutation and final save finish.
                    self.store.data[uncertain_key] = True
                    self.store.data.pop("model_test", None)
                    self.store.save()
                if changing_credential:
                    mutation_started = True
                    await self.client.rpc(
                        "credentials.unset" if clear_api_key else "credentials.set",
                        {
                            "ref": ref,
                            **({"value": api_key} if not clear_api_key else {}),
                        },
                    )
                if compatible:
                    self.store.data["compatible_model_connection"] = connection
                    self.store.data["compatible_model_connection_revision"] = secrets.token_hex(16)
                if profile_registry is not None:
                    profile.update(model=model, credential_mode=credential_mode)
                    if compatible:
                        profile.update(base_url=base_url, protocol=protocol)
                    if changing_credential:
                        profile.update(uncertain=False, cleared=clear_api_key)
                    profile_registry["active_id"] = profile_identity
                    profile_registry["routes"][provider] = profile_identity
                    self.store.data["model_profiles"] = profile_registry
                    self._sync_profile_flags(profile_registry)
                self.store.data["model"] = selection
                self.store.data.pop("model_test", None)
                self.store.data.pop("model_application", None)
                self.store.data.pop(uncertain_key, None)
                if changing_credential:
                    self.store.data[cleared_key] = clear_api_key
                self.store.save()
            except (RuntimeFailure, StoreError, OSError, asyncio.CancelledError) as exc:
                if compatible:
                    for name, value in [
                        ("compatible_model_connection", old_connection),
                        ("compatible_model_connection_revision", old_revision),
                    ]:
                        if value is None:
                            self.store.data.pop(name, None)
                        else:
                            self.store.data[name] = value
                if old_profile_registry is None:
                    self.store.data.pop("model_profiles", None)
                else:
                    self.store.data["model_profiles"] = old_profile_registry
                if old_selection is None:
                    self.store.data.pop("model", None)
                else:
                    self.store.data["model"] = old_selection
                if old_test is not None:
                    self.store.data["model_test"] = old_test
                if old_application is not None:
                    self.store.data["model_application"] = old_application
                if old_uncertain:
                    self.store.data[uncertain_key] = True
                else:
                    self.store.data.pop(uncertain_key, None)
                self.store.data[cleared_key] = old_cleared
                # The pinned controller maps even a provider's post-commit
                # observer failure to credential/rejected; it is not a rollback receipt.
                uncertain = mutation_started
                if uncertain:
                    if old_profile_registry is not None:
                        if profile_identity not in old_profile_registry["items"]:
                            old_profile_registry["items"][profile_identity] = dict(profile)
                        old_profile_registry["items"][profile_identity]["uncertain"] = True
                    self.store.data[uncertain_key] = True
                    self.store.data.pop("model_test", None)
                try:
                    self.store.save()
                except (StoreError, OSError) as rollback:
                    log.error(
                        "research_model_save_recovery_failed", error_type=type(rollback).__name__
                    )
                    raise RuntimeFailure(
                        "配置恢复失败；停止配置操作并检查本地存储", "model_recovery_failed"
                    ) from exc
                log.warning("research_model_save_failed", error_type=type(exc).__name__)
                if isinstance(exc, asyncio.CancelledError):
                    raise
                if uncertain:
                    raise RuntimeFailure(
                        "凭据写入结果未知；旧选模已恢复，请在设置页重新录入或清除凭据",
                        "model_configuration_uncertain",
                    ) from exc
                if isinstance(exc, RuntimeFailure):
                    raise
                raise RuntimeFailure("模型配置保存失败；未更新凭据", "model_save_failed") from exc
            self.default_model = selection
            log.info("research_model_configured", provider=provider)
            return {"configured": True, "applied_to": "new_sessions", "inference_verified": False}

    @task_admission()
    async def test_model(self):
        """Bounded explicit smoke through the existing native research channel."""
        if self.model_test_lock.locked():
            raise RuntimeFailure("模型测试正在运行", "model_test_busy")
        async with self.model_test_lock:
            await self.ensure_owned()
            await self._require_model_credentials(self.default_model["provider"])
            selection = dict(self.default_model)
            result = {"status": "failed", "selection": selection, "checked_at": time.time()}
            sid = None
            try:
                async with asyncio.timeout(60):
                    row = await self.create(
                        title="模型最小生成测试",
                        purpose="model_test",
                        agent_preset="framework-explain",
                    )
                    sid = row["id"]
                    result["session_id"] = sid
                    await self.send(
                        sid,
                        "这是用户显式发起的最小模型测试。不要调用任何工具，只回复：模型生成测试完成。",
                        secrets.token_hex(16),
                        formats=[],
                    )
                    while True:
                        # Read native final events, not port health or SSE establishment.
                        entries = await self.client.history(sid)
                        view = project(entries)
                        if view["status"] in {
                            "completed",
                            "failed",
                            "cancelled",
                            "blocked",
                            "incomplete",
                            "interrupted",
                        }:
                            final_text = any(
                                entry["event"]["type"] == "assistant/message"
                                and content_text(
                                    entry["event"]["data"].get("message", {}).get("content")
                                ).strip()
                                for entry in entries
                            )
                            if view["status"] == "completed" and final_text:
                                result["status"] = "passed"
                            else:
                                error = view.get("error", "").casefold()
                                result["code"] = next(
                                    (
                                        code
                                        for tokens, code in [
                                            (
                                                ("401", "invalid api key", "authentication"),
                                                "model_auth_failed",
                                            ),
                                            (
                                                ("403", "permission", "access denied"),
                                                "model_access_denied",
                                            ),
                                            (("429", "rate limit"), "model_rate_limited"),
                                            (("timeout", "timed out"), "model_network_timeout"),
                                        ]
                                        if any(token in error for token in tokens)
                                    ),
                                    "model_generation_failed",
                                )
                            break
                        await asyncio.sleep(0.5)
            except TimeoutError:
                result["code"] = "model_test_timeout"
                if sid is not None:
                    try:
                        async with asyncio.timeout(3):
                            await self.client.rpc("session.cancel", {"sessionId": sid})
                    except (RuntimeFailure, TimeoutError):
                        result["cancel_confirmed"] = False
                        log.warning("research_model_test_cancel_unconfirmed")
            except RuntimeFailure as exc:
                result["code"] = exc.code
            self.store.data["model_test"] = result
            self.store.save()
            log.info(
                "research_model_test_finished", status=result["status"], code=result.get("code")
            )
            return result

    @task_admission()
    async def create(
        self,
        mode="fingpt",
        title=None,
        *,
        research_depth="instant",
        research_mode=None,
        source_scope=None,
        agent_preset="research-web",
        purpose=None,
        metadata=None,
        project_id=None,
        model_selection=None,
        expected_model_profile=None,
        fingpt_terminal=False,
        fingpt_engine=None,
    ):
        await self.ensure_owned()
        async with self.lock:
            selection = dict(self.default_model if model_selection is None else model_selection)
            if (
                expected_model_profile is not None
                and expected_model_profile != self.model_profile_identity(selection["provider"])
            ):
                raise RuntimeFailure(
                    "模型连接已切换，未创建研究，请切回批准的连接", "model_profile_changed"
                )
            if project_id is not None:
                project = ClawProjects(self, mode).get(project_id)
                if project["archived"]:
                    raise StoreError("只能在本模式未归档的项目中新建研究", "project_archived", 409)
            if research_mode is not None:
                if mode != "fingpt" or research_mode not in {
                    "quick",
                    "deep",
                    "agent",
                    "specialist",
                }:
                    raise StoreError("不支持的研究模式")
                research_depth = "instant" if research_mode == "quick" else "deep"
            if research_depth not in {"instant", "deep"}:
                raise StoreError("不支持的研究深度")
            sources = ["datahub", "web", "uploads"] if source_scope is None else source_scope
            if (
                not isinstance(sources, list)
                or not sources
                or len(sources) > 3
                or any(not isinstance(s, str) for s in sources)
                or len(set(sources)) != len(sources)
                or any(s not in {"datahub", "web", "uploads"} for s in sources)
            ):
                raise StoreError("资料范围无效")
            if fingpt_engine:
                raise StoreError(
                    "内置问答引擎已下线，请使用外置 Harness", "builtin_engine_removed", 410
                )
            if fingpt_terminal and (
                mode != "fingpt"
                or research_mode == "specialist"
                or "web" in sources
                or "datahub" not in sources
                or self.service_only
            ):
                log.warning("fingpt_terminal_scope_invalid")
                raise StoreError(
                    "FinGPT 需要外置 Harness 与 DataHub 会话", "terminal_scope_invalid", 422
                )
            row = self.store.create(mode, title or ("Claw 研究" if mode == "claw" else "新研究"))
            row["research_depth"] = research_depth
            if mode == "fingpt":
                row["research_mode"] = research_mode or (
                    "deep" if research_depth == "deep" else "quick"
                )
            row["source_scope"] = list(sources)
            log.info("research_depth_selected", mode=mode, depth=research_depth)
            if project_id is not None:
                row["project_id"] = project_id
            if purpose is not None:
                row["purpose"] = purpose
            if metadata:
                row.update(metadata)
            if fingpt_terminal:
                row["fingpt_terminal"] = True
            sid = row["id"]
            if self._is_external_harness_client():
                row.update(
                    session_family="external_harness",
                    execution_engine="external_harness",
                    created=True,
                    status="idle",
                )
                self.store.save()
                self.notify()
                return self.summary(row)
            shutil.copytree(
                Path(__file__).parent / "resources",
                self.store.directory(sid) / "resources",
                ignore=shutil.ignore_patterns("__pycache__"),
                copy_function=shutil.copy,
                dirs_exist_ok=True,
            )
            try:
                await self.client.rpc(
                    "session.create",
                    {
                        "sessionId": sid,
                        "cwd": str(self.store.directory(sid)),
                        "agentPreset": agent_preset,
                    },
                )
                row["created"] = True
                row["model"] = selection["model"]
                row["model_provider"] = selection["provider"]
                row["model_profile_id"] = self.model_profile_identity(selection["provider"])
                if row["model_provider"] == "openai-compatible":
                    connection = self.compatible_connection()
                    row["model_connection_binding"] = {
                        name: connection[name]
                        for name in ("base_url", "protocol", "credential_mode")
                    }
                await self.client.rpc("session.selectModel", {"sessionId": sid, **selection})
                application = {
                    "selection": dict(selection),
                    "connection_revision": (
                        self.store.data.get("compatible_model_connection_revision")
                        if selection["provider"] == "openai-compatible"
                        else None
                    ),
                    "runtime_instance": getattr(self.client, "runtime_instance_id", "fixture"),
                }
                if model_selection is None:
                    self.store.data["model_application"] = application
                else:
                    row["model_application"] = application
                await self.client.rpc("session.rename", {"sessionId": sid, "title": row["title"]})
                self.store.save()
            except RuntimeFailure:
                row["status"] = "failed"
                self.store.save()
                raise
            return self.summary(row)

    async def ensure_hot_session(self, record: dict):
        """Bind Hot's reserved session directly to an external harness session."""
        await self.ensure_owned()
        origin = {
            "runId": record["runId"],
            "instanceId": record["instanceId"],
            "manifestHash": record["evidenceManifestHash"],
        }
        async with self.lock:
            row = self.store.reserve_hot_session(record["sessionId"], record["targetMode"], origin)
            sid = row["id"]
            if not row.get("created") or not is_external_harness_row(row):
                destination = self.store.directory(sid) / "resources"
                from .datahub.security import _is_reparse_point

                if _is_reparse_point(destination) or (
                    destination.exists()
                    and any(
                        _is_reparse_point(path) or (path.is_file() and path.stat().st_nlink != 1)
                        for path in destination.rglob("*")
                    )
                ):
                    raise StoreError("研究资源目录类型非法")
                resources_src = Path(__file__).parent / "resources"
                if resources_src.is_dir():
                    shutil.copytree(
                        resources_src,
                        destination,
                        ignore=shutil.ignore_patterns("__pycache__"),
                        copy_function=shutil.copy,
                        dirs_exist_ok=True,
                    )
                row.update(
                    session_family="external_harness",
                    execution_engine="external_harness",
                    fingpt_terminal=True,
                    created=True,
                    hot_creation_state="ready",
                    status="idle",
                    updated_at=time.time(),
                )
                self.store.save()
                self.notify()
                log.info("hot_session_reconciled", session_id=sid, engine="external_harness")
            return self.summary(row)

    @staticmethod
    def _is_external_harness_row(row) -> bool:
        return is_external_harness_row(row)

    @staticmethod
    def summary(row):
        result = {
            key: row[key]
            for key in ("id", "mode", "title", "workspace_id", "status", "model", "updated_at")
        }
        if is_external_harness_row(row):
            result.update(
                fingpt_terminal=bool(row.get("fingpt_terminal", True)),
                session_family="external_harness",
                execution_engine="external_harness",
            )
            if row.get("harness_id"):
                result["harness_id"] = row["harness_id"]
            if row.get("harness_name"):
                result["harness_name"] = row["harness_name"]
        result["research_depth"] = row.get("research_depth", "instant")
        if row.get("mode") == "fingpt":
            result["research_mode"] = row.get(
                "research_mode", "deep" if result["research_depth"] == "deep" else "quick"
            )
        result["source_scope"] = row.get("source_scope", ["datahub", "web", "uploads"])
        if isinstance(result["updated_at"], (int, float)):
            result["updated_at"] = datetime.fromtimestamp(result["updated_at"], UTC).isoformat()
        result["project_id"] = row.get("project_id", "default")
        if row.get("deleted_at") is not None:
            deleted_at = row["deleted_at"]
            result["deleted_at"] = (
                datetime.fromtimestamp(deleted_at, UTC).isoformat()
                if isinstance(deleted_at, (int, float))
                else deleted_at
            )
            if isinstance(deleted_at, (int, float)):
                result["purge_at"] = datetime.fromtimestamp(
                    deleted_at
                    + _service_constant("SESSION_RETENTION_SECONDS", SESSION_RETENTION_SECONDS),
                    UTC,
                ).isoformat()
            if row.get("purge_started_at") is not None:
                result["purge_state"] = "pending"
        return result

    async def create_automation_research_session(self, name, definition, *, model_profile_id=None):
        """Pin the approved model and scope to a fresh native execution session."""
        from .automation.models import ResearchTaskDefinition

        task = ResearchTaskDefinition.model_validate(definition)
        if task.model_provider not in {"deepseek-official", "openai-compatible"}:
            raise RuntimeFailure("任务模型服务不在受支持范围", "model_unavailable")
        if any(
            tool not in SELECTABLE and tool not in LEGACY_TO_CANONICAL_DEFAULT
            for tool in task.approved_tools
        ):
            raise StoreError("研究任务包含未批准的工具", "automation_tool_unavailable", 409)
        catalog = await self.client.rpc("llm.models", {})
        if not any(
            group["id"] == task.model_provider
            and any(model["id"] == task.model_id for model in group["models"])
            for group in catalog["groups"]
        ):
            raise RuntimeFailure("任务锁定模型不可用", "model_unavailable")
        expected_profile = model_profile_id or LEGACY_IDS[task.model_provider]
        if expected_profile != self.model_profile_identity(task.model_provider):
            raise RuntimeFailure(
                "日程绑定的连接未激活，请切回原连接或重新批准日程", "model_profile_changed"
            )
        await self._require_model_credentials(task.model_provider)
        result = await self.create(
            "claw",
            f"{name} · Automation",
            source_scope=task.approved_data_sources,
            purpose="automation",
            metadata={"automation_research_scope": task.model_dump(mode="json")},
            model_selection={"provider": task.model_provider, "model": task.model_id},
            expected_model_profile=expected_profile,
        )
        log.info("automation_research_session_created")
        return result

    async def run_automation_from_chat(self, sid, automation_id):
        """Only an actual human trial request can start an independent Run."""
        row = self.store.session(sid)
        if row["mode"] != "claw" or row.get("purpose") == "automation":
            raise StoreError("试跑必须来自用户 Claw 对话", "automation_trial_scope_denied", 409)
        entries = await self.client.history(sid)
        messages = project(entries)["messages"]
        latest_user = next((m for m in reversed(messages) if m["role"] == "user"), None)
        if not latest_user:
            raise StoreError("未找到明确试跑请求", "automation_trial_not_requested", 409)
        text = latest_user["text"]
        for key, receipt in self.store.data["receipts"].items():
            if key.startswith(sid + ":") and receipt.get("delivery"):
                text = text.split("\n\n" + receipt["delivery"]["marker"], 1)[0]
        previous = next(
            (m for m in reversed(messages) if m["seq"] < latest_user["seq"]),
            None,
        )
        context = row.get("automation_trial_context", {})
        automation = self.automations.get(automation_id)
        normalized = re.sub(r"[\s，,。！!：:]", "", text)
        name = re.escape(automation["name"])
        explicit = _explicit_automation_trial(text, automation, context)
        pending_question = (
            previous
            and previous["role"] == "assistant"
            and re.search(
                r"(?:^|[。\n])\s*(?:你)?(?:是否(?:需要)?|要不要|需要|要)(?:现在|立即|再|先)?(?:手动)?(?:试跑(?:一次)?|跑一次|运行一次)(?:这个任务|该任务|"
                + name
                + r")?(?:吗)?[？?]\s*$",
                previous["text"],
            )
        )
        # A reply to a task-bound, explicit trial invitation is also contextual;
        # explanation, negation and other-task invitations cannot grant execution.
        invitation = previous["text"].rsplit("\n\n", 1)[-1] if previous else ""
        pending_invitation = (
            previous
            and previous["role"] == "assistant"
            and automation_id in previous["text"]
            and not re.search(r"不需要|不要|取消|解释|为什么|另一|其他任务", invitation)
            and re.search(
                r"(?:若|如果)你(?:想|希望|需要).{0,100}(?:验证|试跑).{0,160}明确说一声.{0,100}(?:我再|我会).{0,100}(?:发起|触发)(?:手动)?试跑[。.!]?\s*$",
                invitation,
            )
        )
        contextual = (
            normalized in {"需要", "是", "好的"}
            and (pending_question or pending_invitation)
            and context.get("automation_id") == automation_id
        )
        authorization = row.get("automation_question_authorization", {})
        question_confirmed = False
        if authorization.get("user_seq") == latest_user["seq"]:
            if (
                authorization.get("status") != "confirmed"
                or authorization.get("approved") is not True
            ):
                raise StoreError(
                    "后续回答未批准试跑；不能沿用此前请求", "automation_trial_not_requested", 409
                )
            if authorization.get("automation_id") != automation_id:
                raise StoreError("提问确认属于另一任务", "automation_trial_conflict", 409)
            if authorization.get("definition_version") not in (
                None,
                automation.get("definition_version", 1),
            ):
                raise StoreError("提问确认的定义版本已变化", "automation_version_conflict", 409)
            question_confirmed = True
        if not explicit and not contextual and not question_confirmed:
            raise StoreError(
                "请明确说明要试跑哪个任务；增加等回复不能触发运行",
                "automation_trial_not_requested",
                409,
            )
        self.automations.get(automation_id)
        key = (
            f"{sid}:question:{authorization['question_id']}"
            if question_confirmed
            else f"{sid}:{latest_user['seq']}"
        )
        requests = self.store.data.setdefault("automation_trial_requests", {})
        if key in requests:
            record = requests[key]
            if record.get("automation_id") != automation_id:
                raise StoreError("同一试跑请求不能运行另一任务", "automation_trial_conflict", 409)
            if not record.get("run_id"):
                raise StoreError(
                    "上次试跑受理结果未知，请核对运行记录", "automation_trial_unknown", 409
                )
            return self.automations._public(self.automations._run_row(record["run_id"]))
        requests[key] = {"status": "submitting", "automation_id": automation_id}
        try:
            self.store.save()
        except StoreError:
            requests.pop(key, None)
            raise
        result = await self.automations.run(automation_id, trigger="manual")
        run = self.automations._run_row(result["id"])
        run["source_session_id"] = sid
        requests[key] = {
            "status": "accepted",
            "run_id": result["id"],
            "automation_id": automation_id,
        }
        row["automation_trial_context"] = {
            "automation_id": automation_id,
            "run_id": result["id"],
            "definition_version": automation.get("definition_version", 1),
        }
        self.store.save()
        self.notify()
        log.info("automation_chat_trial_accepted")
        return self.automations._public(run)

    async def search_sessions(self, query, mode=None):
        """Search owned active external harness sessions (title + local turns; zero DSH RPC)."""
        if (
            not isinstance(query, str)
            or "\x00" in query
            or any(0xD800 <= ord(char) <= 0xDFFF for char in query)
            or mode not in (None, "claw", "fingpt")
        ):
            raise StoreError("搜索参数无效", "invalid_request", 422)
        query = query.strip()
        if not query or len(query.encode("utf-16-le")) // 2 > 500:
            raise StoreError("搜索内容须为 1–500 个 UTF-16 单元", "invalid_request", 422)
        await self.ensure_owned()

        from .fingpt_harness.events import SessionLedgerStore

        ledger_store = (
            getattr(getattr(self, "fingpt_harness", None), "ledger_store", None)
            or SessionLedgerStore()
        )
        candidates = sorted(
            (
                row
                for row in self.store.data["sessions"].values()
                if isinstance(row, dict)
                and is_external_harness_row(row)
                and row.get("created") is True
                and row.get("deleted_at") is None
                and row.get("mode") in {"claw", "fingpt"}
                and (mode is None or row["mode"] == mode)
            ),
            key=lambda row: row.get("updated_at") or 0,
            reverse=True,
        )
        if len(candidates) > 10000:
            raise StoreError("正文搜索会话范围超过上限", "session_search_scope_exceeded", 422)

        def _clean_snippet(raw: str) -> str:
            cleaned = "".join(
                ch for ch in raw if ch != "\x00" and not (0xD800 <= ord(ch) <= 0xDFFF)
            )
            return cleaned[:240]

        needle = query.casefold()
        matches: list[dict] = []
        unavailable_count = 0
        for row in candidates:
            sid = row["id"]
            title_raw = row.get("title")
            title = title_raw if isinstance(title_raw, str) and title_raw.strip() else "未命名会话"
            snippet: str | None = None
            try:
                ledger = ledger_store.load(sid, self.store.directory(sid))
            except (OSError, ValueError, TypeError, StoreError):
                unavailable_count += 1
                ledger = None
            if isinstance(ledger, dict):
                messages = ledger.get("messages")
                if isinstance(messages, list):
                    for message in reversed(messages):
                        if not isinstance(message, dict):
                            continue
                        content = message.get("text")
                        if not isinstance(content, str):
                            content = message.get("content")
                        if not isinstance(content, str):
                            continue
                        idx = content.casefold().find(needle)
                        if idx >= 0:
                            snippet = _clean_snippet(content[max(0, idx - 30) : idx + 210])
                            break
                if snippet is None:
                    turns = ledger.get("turns")
                    if isinstance(turns, list):
                        for turn in reversed(turns):
                            if not isinstance(turn, dict):
                                continue
                            for field_name in ("answer", "final_answer", "prompt"):
                                content = turn.get(field_name)
                                if not isinstance(content, str):
                                    continue
                                idx = content.casefold().find(needle)
                                if idx >= 0:
                                    snippet = _clean_snippet(content[max(0, idx - 30) : idx + 210])
                                    break
                            if snippet is not None:
                                break
            if snippet is None:
                idx = title.casefold().find(needle)
                if idx >= 0:
                    snippet = _clean_snippet(title)
            if snippet is not None:
                matches.append(
                    {
                        "id": sid,
                        "title": title,
                        "mode": row["mode"],
                        "snippet": snippet,
                    }
                )
        has_more = len(matches) > 20
        items = matches[:20]
        log.info("research_session_search_completed", count=len(items))
        return {
            "items": items,
            "has_more": has_more,
            "source": "research_web",
            "unavailable_count": unavailable_count,
        }

    async def list_sessions(self, view="active"):
        if view not in {"active", "deleted", "all"}:
            raise StoreError("未知的会话列表视图", "invalid_session_view", 422)
        if not self.service_only:
            self.purge_legacy_builtin_sessions()
        if view in {"deleted", "all"} and not self.service_only:
            await self.purge_expired_sessions()
        rows = sorted(
            self.store.data["sessions"].values(),
            key=lambda row: row.get("deleted_at") or row["updated_at"],
            reverse=True,
        )
        rows = [
            row
            for row in rows
            if view == "all"
            or (view == "deleted" and row.get("deleted_at") is not None)
            or (view == "active" and row.get("deleted_at") is None)
        ]
        if self.service_only:
            return [self._external_history_summary(row) for row in rows]
        rows = [
            row
            for row in rows
            if not row.get("data_only")
            and not row.get("mcp_data_grant_id")
            and not is_legacy_builtin_session_row(row)
            and not (view == "active" and is_external_harness_row(row))
        ]
        results = []
        for row in rows:
            result = self.summary(row)
            if (
                row.get("deleted_at") is None
                and is_external_harness_row(row)
                and self.fingpt_harness.has_active_turn(row["id"])
            ):
                result["status"] = "running"
            results.append(result)
        return results

    async def soft_delete_session(self, sid: str):
        await self.ensure_owned()
        async with self.lock:
            row = self.store.session(sid, include_deleted=True)
            if row.get("deleted_at") is not None:
                return self.summary(row)
            if is_external_harness_row(row):
                if self.fingpt_harness.has_active_turn(sid):
                    raise StoreError("会话仍在运行", "session_busy", 409)
                return self.summary(self.store.soft_delete(sid))
            current_status = row.get("status", "idle")
            waiting = any(
                value.get("ownerSessionId", value.get("sessionId")) == sid
                for value in [*self.approvals.values(), *self.questions.values()]
            )
            if current_status in SESSION_DELETE_BLOCKED_STATUSES or waiting:
                raise StoreError(
                    "会话仍在运行或等待处理，结束当前任务后才能删除",
                    "session_busy",
                    409,
                )
            row["status"] = current_status
            row["updated_at"] = time.time()
            self.store.save()
            return self.summary(self.store.soft_delete(sid))

    async def restore_session(self, sid: str):
        await self.ensure_owned()
        async with self.lock:
            row = self.store.session(sid, include_deleted=True)
            deleted_at = row.get("deleted_at")
            if isinstance(deleted_at, (int, float)) and deleted_at <= (
                time.time()
                - _service_constant("SESSION_RETENTION_SECONDS", SESSION_RETENTION_SECONDS)
            ):
                raise StoreError(
                    "会话已超过 30 天恢复期限，等待永久删除",
                    "session_restore_expired",
                    410,
                )
            return self.summary(self.store.restore(row["id"]))

    async def permanent_delete_session(self, sid: str):
        """Delete the DSH transcript first, then all Workbench-owned session data."""
        from .dossiers.lock import retention_lock

        await self.ensure_owned()
        async with self.lock:
            with retention_lock(self.store.root):
                self.dossiers.metadata.assert_deletable(sid)
                return await self._permanent_delete_retention_checked(sid)

    async def _permanent_delete_retention_checked(self, sid: str):
        """The retention fence spans the native RPC, acknowledgement and Host purge."""
        from .scenario_handoffs import assert_handoff_deletable

        assert_handoff_deletable(self.store, sid)
        row = self.store.session(sid, include_deleted=True)
        if row.get("deleted_at") is None:
            raise StoreError("会话必须先移至已删除", "session_not_deleted", 409)
        await self.asset_workspace.history_jobs.cancel_session(sid)
        if (is_external_harness_row(row) or self._is_external_harness_client()) and row.get(
            "native_deleted_at"
        ) is None:
            row["native_deleted_at"] = time.time()
            self.store.save()
        if row.get("native_deleted_at") is None:
            try:
                native = await self.client.rpc("session.delete", {"sessionId": sid})
            except RuntimeFailure as exc:
                if exc.code != "session/not-found":
                    raise
                # A prior delete may have committed before Workbench wrote
                # its tombstone acknowledgement. Authoritative absence is
                # sufficient to finish the retained local purge safely.
                native = {"deletedSessionIds": [sid]}
                log.info("research_native_session_already_absent", session_id=sid)
            deleted_ids = native.get("deletedSessionIds")
            if not isinstance(deleted_ids, list) or sid not in deleted_ids:
                raise RuntimeFailure(
                    "DSH 未确认原生日志已经删除，Workbench 数据保持不变",
                    "native_session_delete_unconfirmed",
                )
            self.store.mark_native_deleted(sid)
        self.store.purge(sid)
        self.events.pop(sid, None)
        self.loaded.discard(sid)
        self.approvals = {
            key: value
            for key, value in self.approvals.items()
            if value.get("ownerSessionId", value.get("sessionId")) != sid
        }
        self.questions = {
            key: value
            for key, value in self.questions.items()
            if value.get("ownerSessionId", value.get("sessionId")) != sid
        }
        self.running.pop(sid, None)
        self.notify()
        return {"id": sid, "purged": True}

    async def purge_expired_sessions(self, now: float | None = None) -> int:
        """Best-effort purge of sessions whose recoverable window has elapsed."""
        cutoff = (time.time() if now is None else now) - _service_constant(
            "SESSION_RETENTION_SECONDS", SESSION_RETENTION_SECONDS
        )
        expired = [
            row["id"]
            for row in self.store.data["sessions"].values()
            if isinstance(row.get("deleted_at"), (int, float)) and row["deleted_at"] <= cutoff
        ]
        purged = 0
        for sid in expired:
            try:
                await self.permanent_delete_session(sid)
                purged += 1
            except (RuntimeFailure, StoreError, OSError) as exc:
                log.warning(
                    "research_session_auto_purge_failed",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
        return purged

    def _external_history_summary(self, row):
        return {
            **self.summary(row),
            "execution_restricted": True,
            "history_warning": "仅服务模式保留历史索引和文件，原生对话正文暂不可读取",
        }
