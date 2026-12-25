"""Fixed frozen GET adapter. No discovery, arbitrary URL, or execution fallback."""

import hashlib
import json
import re
from collections.abc import Callable
from pathlib import PurePosixPath
from types import SimpleNamespace
from uuid import UUID

import httpx

from core.observability import get_logger

from ..capabilities.discovery import discovery_fields, matches, public_skill
from ..datahub.contracts import BusinessQuery
from ..datahub.public_data import PUBLIC_DATA_SOURCES, public_data_query  # noqa: F401
from ..multiuser.runtime import RuntimeErrorSafe
from .config import MATERIAL_BYTES
from .models import CONFIGURED_DATA_SCOPE, TokenRecord, has_data_scope
from .read_policy import HEADER, VERSION

log = get_logger(__name__)


class ReadError(Exception):
    """Stable safe error; never carry upstream bodies or credentials."""


def canonical_id(value: str, *, file=False) -> str:
    try:
        valid = bool(re.fullmatch(r"[0-9a-f]{24}", value)) if file else str(UUID(value)) == value
    except (ValueError, TypeError, AttributeError):
        valid = False
    if not valid:
        raise ReadError("invalid_material_identifier")
    return value


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def decode(raw: bytes):
    try:
        return json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise ReadError("frozen_material_invalid") from None


class FrozenBackend:
    def __init__(self, pool, client: httpx.AsyncClient):
        self.pool, self.client = pool, client

    async def _get(self, backend, path, *, probe=False):
        headers = {"Origin": backend.url, HEADER: "probe-v1" if probe else VERSION}
        if backend.key:
            headers["X-RWB-Tenant-Gateway-Key"] = backend.key
        # Direct construction avoids defaults/cookie-jar merging; never mutate
        # shared cookie state while independent accounts are reading.
        request = httpx.Request("GET", backend.url + path, headers=headers)
        try:
            response = await self.client.send(
                request, auth=None, stream=True, follow_redirects=False
            )
            try:
                if response.status_code != 200:
                    raise ReadError("frozen_read_unavailable")
                if response.headers.get(HEADER) != VERSION:
                    raise ReadError("frozen_read_protocol_required")
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > (1024 if probe else MATERIAL_BYTES):
                        raise ReadError("frozen_material_too_large")
                return bytes(raw)
            finally:
                await response.aclose()
        except httpx.HTTPError:
            log.warning("mcp_frozen_backend_unavailable")
            raise ReadError("frozen_read_unavailable") from None

    async def read(self, user_id, material, *, offset=0, limit=100, view="rows"):
        if view not in {"manifest", "rows"}:
            raise ReadError("unsupported_dataset_view")
        sid = canonical_id(material.context_id)
        oid = canonical_id(material.object_id, file=material.kind == "source")
        if material.kind not in {"dataset", "source"}:
            raise ReadError("unsupported_material_kind")
        lookup = getattr(self.pool, "backend_for_readonly", None)
        if not callable(lookup):
            raise ReadError("readonly_runtime_lookup_required")
        try:
            backend = await lookup(user_id)
        except RuntimeErrorSafe as exc:
            log.warning("mcp_runtime_busy", code=exc.code)
            raise ReadError(exc.code) from None
        # An old host can ignore the strict header and write during GET. Probe
        # the existing pure catalog route before ANY material read; never cache.
        probe = decode(await self._get(backend, "/api/research/data/catalog", probe=True))
        if probe != {"frozen_read_protocol": VERSION}:
            raise ReadError("frozen_read_protocol_required")
        base = f"/api/research/sessions/{sid}"
        if material.kind == "source":
            raw = await self._get(backend, f"{base}/files/{oid}/download")
            if digest(raw) != material.sha256:
                raise ReadError("frozen_material_changed")
            try:
                text = raw.decode("utf-8", errors="strict")
            except UnicodeError:
                raise ReadError("source_not_utf8") from None
            if any(ord(char) < 32 and char not in "\n\r\t" for char in text):
                raise ReadError("source_not_text")
            fragment = text[offset : offset + limit]
            return {
                "text": fragment,
                "offset": offset,
                "limit": limit,
                "total_characters": len(text),
                "partial": offset > 0 or offset + len(fragment) < len(text),
                "original_sha256": digest(raw),
                "fragment_sha256": digest(fragment.encode()),
                "representation": "frozen_extracted_utf8_text",
                "provenance": {"status": "missing", "as_of": None, "url": None, "pit": "unknown"},
            }
        base += f"/datasets/{oid}/files"
        manifest_raw = await self._get(backend, base + "/manifest.json")
        if digest(manifest_raw) != material.sha256:
            raise ReadError("frozen_material_changed")
        manifest = decode(manifest_raw)
        if not isinstance(manifest, dict) or manifest.get("dataset_id") != oid:
            raise ReadError("frozen_manifest_invalid")
        if view == "manifest":
            try:
                original = manifest_raw.decode("utf-8", errors="strict")
            except UnicodeError:
                raise ReadError("manifest_not_utf8") from None
            return {
                "view": "manifest",
                "manifest": manifest,
                "original_manifest": original,
                "manifest_sha256": digest(manifest_raw),
                "representation": "original_manifest_json_utf8",
                "original_bytes": len(manifest_raw),
                "partial": False,
            }
        files = manifest.get("files", [])
        entries = (
            [item for item in files if isinstance(item, dict) and item.get("name") == "rows.json"]
            if isinstance(files, list)
            else []
        )
        if len(entries) != 1:
            raise ReadError("frozen_rows_unavailable")
        raw = await self._get(backend, base + "/rows.json")
        if digest(raw) != entries[0].get("sha256"):
            raise ReadError("frozen_rows_changed")
        rows = decode(raw)
        if not isinstance(rows, list):
            raise ReadError("frozen_rows_invalid")
        selected = rows[offset : offset + limit]
        fragment = json.dumps(selected, ensure_ascii=False, separators=(",", ":")).encode()
        return {
            "view": "rows",
            "items": selected,
            "offset": offset,
            "limit": limit,
            "total": len(rows),
            "partial": offset > 0 or offset + len(selected) < len(rows),
            "manifest_sha256": digest(manifest_raw),
            "rows_sha256": digest(raw),
            "fragment_sha256": digest(fragment),
            "fragment_encoding": "utf8_json_compact",
            "manifest": manifest,
        }


class DataHubBackend(FrozenBackend):
    """Opt-in public queries on an already-running account Host/DataHub."""

    async def _backend(self, user_id):
        try:
            return await self.pool.backend_for_readonly(user_id)
        except (RuntimeErrorSafe, AttributeError) as exc:
            code = (
                exc.code
                if isinstance(exc, RuntimeErrorSafe)
                else "readonly_runtime_lookup_required"
            )
            log.warning("mcp_datahub_runtime_unavailable", code=code)
            raise ReadError(code) from None

    async def _request(self, backend, method, path, *, body=None, key=None, report_grant=None):
        headers = {"Origin": backend.url}
        if report_grant:
            headers["X-RWB-Report-Grant"] = canonical_id(report_grant)
        if backend.key:
            headers["X-RWB-Tenant-Gateway-Key"] = backend.key
        if key:
            headers["Idempotency-Key"] = key
        request = httpx.Request(method, backend.url + path, headers=headers, json=body)
        try:
            response = await self.client.send(
                request, auth=None, stream=True, follow_redirects=False
            )
            try:
                raw = bytearray()
                async for chunk in response.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > MATERIAL_BYTES:
                        raise ReadError("data_query_response_too_large")
                value = decode(bytes(raw))
                if response.status_code not in (200, 201, 202):
                    detail = value.get("error", {}) if isinstance(value, dict) else {}
                    code = detail.get("code") if isinstance(detail, dict) else None
                    raise ReadError(
                        code
                        if isinstance(code, str) and re.fullmatch(r"[a-z0-9_]{1,80}", code)
                        else "data_query_unavailable"
                    )
                if not isinstance(value, dict):
                    raise ReadError("data_query_response_invalid")
                return value
            finally:
                await response.aclose()
        except httpx.HTTPError:
            log.warning("mcp_datahub_backend_unavailable")
            raise ReadError("data_query_unavailable") from None

    async def _context(self, backend, record, *, create=False):
        value = await self._request(
            backend,
            "POST",
            "/api/research/data/contexts",
            body={"grant_id": canonical_id(record.grant_id), "create": create},
        )
        if value.get("grant_id") != record.grant_id:
            raise ReadError("data_context_mismatch")
        return canonical_id(value.get("session_id"))

    async def configured_catalog(self, record):
        if CONFIGURED_DATA_SCOPE not in record.scopes:
            raise ReadError("access_denied")
        backend = await self._backend(record.user_id)
        catalog = await self._request(backend, "GET", "/api/research/data/catalog")
        sources = [
            item
            for item in catalog["sources"]
            if item.get("readiness", {}).get("callable") and item["readiness"].get("allowed")
        ]
        ids = {item["id"] for item in sources}
        bindings = [
            item
            for item in catalog["bindings"]
            if item["source_id"] in ids and item.get("implemented")
        ]
        capabilities = {item["capability_id"] for item in bindings}
        return {
            "sources": [
                {key: item[key] for key in ("id", "name", "fee", "limitations", "readiness")}
                for item in sources
            ],
            "bindings": bindings,
            "capabilities": [
                item for item in catalog["capabilities"] if item["id"] in capabilities
            ],
        }

    async def configured_query(self, record, request_id, query):
        if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,64}", request_id):
            raise ValueError("invalid_query_request_id")
        query = BusinessQuery.model_validate(query)
        catalog = await self.configured_catalog(record)
        if not any(
            item["source_id"] == query.source and item["capability_id"] == query.capability
            for item in catalog["bindings"]
        ):
            raise ReadError("configured_source_unavailable")
        query = query.model_copy(update={"allow_fallback": False})
        return await self._submit_business_query(record, request_id, query)

    async def task_query(self, record, tool_name, arguments):
        """Reuse the account's original query job; the Host selects the source."""
        if CONFIGURED_DATA_SCOPE not in record.scopes:
            raise ReadError("access_denied")
        from ..datahub.task_contracts import business_query

        request_id, query = business_query(tool_name, arguments)
        return await self._submit_business_query(record, request_id, query)

    async def _submit_business_query(self, record, request_id, query):
        backend = await self._backend(record.user_id)
        sid = await self._context(backend, record, create=True)
        key = hashlib.sha256((record.grant_id + ":" + request_id).encode()).hexdigest()
        result = await self._request(
            backend,
            "POST",
            "/api/research/data/queries",
            key=key,
            body={"session_id": sid, "section": "market", "query": query.model_dump(mode="json")},
        )
        if result.get("session_id") != sid:
            raise ReadError("data_context_mismatch")
        log.info(
            "mcp_configured_data_query_submitted", source=query.source, capability=query.capability
        )
        return result

    async def _owned_query(self, record, query_id):
        backend = await self._backend(record.user_id)
        sid = await self._context(backend, record)
        result = await self._request(
            backend, "GET", "/api/research/data/queries/" + canonical_id(query_id)
        )
        if result.get("session_id") != sid or not (
            CONFIGURED_DATA_SCOPE in record.scopes
            or (
                has_data_scope(record.scopes)
                and result.get("source") in PUBLIC_DATA_SOURCES
                and result.get("capability") == "external_data"
            )
        ):
            raise ReadError("access_denied")
        return backend, result

    async def status(self, record, query_id, *, offset=0, limit=100):
        backend, result = await self._owned_query(record, query_id)
        result["data_success"] = None if result.get("status") == "running" else False
        dataset = result.get("dataset")
        if (
            result.get("status") == "completed"
            and isinstance(dataset, dict)
            and dataset.get("dataset_id")
        ):
            sid, did = canonical_id(result["session_id"]), canonical_id(dataset["dataset_id"])
            base = f"/api/research/sessions/{sid}/datasets/{did}/files/"
            raw = await self._get(backend, base + "manifest.json")
            material = SimpleNamespace(
                context_id=sid, object_id=did, kind="dataset", sha256=digest(raw)
            )
            # Reuse the original bounded/hash-checked dataset reader. This new
            # scope authorizes only results of this grant's public queries;
            # it does not approve unrelated materials for the four old tools.
            result["result"] = await self.read(record.user_id, material, offset=offset, limit=limit)
            manifest = result["result"]["manifest"]
            result["data_success"] = manifest.get("provider_metadata", {}).get(
                "quality_accepted", manifest["status"] in {"complete", "snapshot", "empty"}
            )
        return result

    async def cancel(self, record, query_id):
        backend, _ = await self._owned_query(record, query_id)
        return await self._request(
            backend, "POST", "/api/research/data/queries/" + canonical_id(query_id) + "/cancel"
        )

    async def list_skills(
        self,
        record,
        *,
        institute_group: str | None = None,
        scope: str | None = None,
        query: str | None = None,
    ) -> dict:
        """List enabled public skills (built-in and user-created) for this account."""
        if CONFIGURED_DATA_SCOPE not in record.scopes:
            raise ReadError("access_denied")
        backend = await self._backend(record.user_id)
        payload = await self._request(
            backend, "GET", "/api/research/capabilities?kind=skill&external=true"
        )
        raw_items = payload.get("items") if isinstance(payload, dict) else []
        if (
            not isinstance(payload, dict)
            or not isinstance(raw_items, list)
            or payload.get("publication_uncertain")
        ):
            raise ReadError("skills_catalog_invalid")
        group_filter = (institute_group or "").strip().lower()
        scope_filter = (scope or "").strip().lower()
        query_filter = (query or "").strip().lower()
        skills: list[dict] = []
        seen = set()
        for item in raw_items:
            if not public_skill(item) or not item.get("id") or item["id"] in seen:
                continue
            meta = value if isinstance(value := item.get("metadata"), dict) else {}
            item_group = str(item.get("institute_group") or "").strip()
            item_scope = str(item.get("skill_scope") or "").strip()
            if group_filter:
                if group_filter == "investors":
                    if not item_group.startswith("investors"):
                        continue
                elif item_group.lower() != group_filter:
                    continue
            if scope_filter and item_scope.lower() != scope_filter:
                continue
            item_id = str(item.get("id") or "")
            item_name = str(item.get("name") or item_id)
            item_desc = str(item.get("description") or "")
            if not matches(item, query_filter):
                continue
            seen.add(item_id)
            skills.append(
                {
                    **discovery_fields(item),
                    "id": item_id,
                    "name": item_name,
                    "description": item_desc,
                    "builtin": bool(item.get("builtin")),
                    "institute_group": item_group,
                    "institute_group_name": str(
                        item.get("institute_group_name") or item.get("institute_group_label") or ""
                    ),
                    "skill_scope": item_scope,
                    "skill_scope_label": str(item.get("skill_scope_label") or ""),
                    "required_tools": list(meta.get("required_tools") or []),
                    "inputs": [
                        {
                            "name": str(inp.get("name") or ""),
                            "label": str(inp.get("label") or ""),
                            "type": str(inp.get("type") or "text"),
                            "required": bool(inp.get("required")),
                        }
                        for inp in (meta.get("inputs") or [])
                        if isinstance(inp, dict)
                    ],
                }
            )
        log.info("mcp_skills_listed", count=len(skills))
        return {"total": len(skills), "skills": skills}

    async def get_skill_guide(
        self,
        record,
        skill_id: str,
        *,
        include_references: bool = False,
        expected_version: int | None = None,
    ) -> dict:
        """Read full SKILL.md guide, bound tools, and optional reference index for one enabled public skill."""
        if CONFIGURED_DATA_SCOPE not in record.scopes:
            raise ReadError("access_denied")
        clean_id = str(skill_id or "").strip()
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,99}", clean_id):
            raise ReadError("invalid_skill_id")
        backend = await self._backend(record.user_id)
        path = f"/api/research/capabilities/{clean_id}?external=true&include_references={int(include_references)}"
        try:
            item = await self._request(backend, "GET", path)
        except ReadError as exc:
            if str(exc) in {"capability_not_found", "not_found"}:
                raise ReadError("skill_not_found") from None
            raise
        if not public_skill(item) or item.get("id") != clean_id:
            raise ReadError("skill_not_found")
        if expected_version is not None:
            if type(expected_version) is not int or expected_version < 1:
                raise ReadError("invalid_skill_version")
            if item["version"] != expected_version:
                raise ReadError("skill_version_conflict")
        current_ver = item.get("current_version")
        if not isinstance(current_ver, dict):
            raise ReadError("skill_not_found")
        meta = item.get("metadata") or {}
        instructions = current_ver.get("instructions")
        if not isinstance(instructions, str) or not instructions.strip():
            raise ReadError("skill_guide_unavailable")
        files = current_ver.get("files", [])
        ref_paths: list[str] = []
        ref_excerpts: dict[str, str] = {}
        if isinstance(files, list):
            for entry in files:
                if not isinstance(entry, dict):
                    continue
                rel_path = str(entry.get("path") or "")
                if not rel_path.startswith("references/"):
                    continue
                ref_paths.append(rel_path)
                if include_references and isinstance(entry.get("content"), str):
                    ref_excerpts[rel_path] = entry["content"]
        result = {
            **discovery_fields(item),
            "id": clean_id,
            "name": str(item.get("name") or clean_id),
            "description": str(item.get("description") or ""),
            "builtin": bool(item.get("builtin")),
            "institute_group": str(item.get("institute_group") or ""),
            "institute_group_name": str(
                item.get("institute_group_name") or item.get("institute_group_label") or ""
            ),
            "skill_scope": str(item.get("skill_scope") or ""),
            "skill_scope_label": str(item.get("skill_scope_label") or ""),
            "required_tools": list(meta.get("required_tools") or []),
            "inputs": list(meta.get("inputs") or []),
            "default_formats": list(meta.get("default_formats") or []),
            "instructions": instructions,
            "references": ref_paths,
        }
        if include_references:
            result["reference_contents"] = ref_excerpts
        log.info("mcp_skill_guide_read", skill_id=clean_id, include_references=include_references)
        return result

    @staticmethod
    def _clean_workflow_id(workflow_id: str) -> str:
        clean = str(workflow_id or "").strip()
        if (
            not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", clean)
            or len(clean) < 2
            or len(clean) > 80
        ):
            raise ReadError("invalid_workflow_id")
        return clean

    @staticmethod
    def _clean_run_id(run_id: str) -> str:
        clean = str(run_id or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{1,119}", clean):
            raise ReadError("invalid_run_id")
        return clean

    async def list_report_workflows(
        self,
        record,
        *,
        due_only: bool = False,
        include_drafts: bool = False,
    ) -> dict:
        """List fixed report workflows with schedule/due status for external Harness Agents."""
        if CONFIGURED_DATA_SCOPE not in record.scopes:
            raise ReadError("access_denied")
        backend = await self._backend(record.user_id)
        query = f"due_only={'true' if due_only else 'false'}&include_drafts={'true' if include_drafts else 'false'}"
        result = await self._request(backend, "GET", f"/api/research/report-workflows/due?{query}")
        log.info("mcp_report_workflows_listed", due_only=due_only, total=result.get("total", 0))
        return result

    async def get_report_workflow_brief(
        self,
        record,
        workflow_id: str,
        *,
        run_id: str | None = None,
        period_label: str | None = None,
        include_templates: bool = True,
    ) -> dict:
        """Read full production brief, outline blocks, skills, DataHub tools, and template excerpts."""
        if CONFIGURED_DATA_SCOPE not in record.scopes:
            raise ReadError("access_denied")
        clean_wf = self._clean_workflow_id(workflow_id)
        params = [f"include_templates={'true' if include_templates else 'false'}"]
        if run_id:
            params.append(f"run_id={self._clean_run_id(run_id)}")
        if period_label:
            from urllib.parse import quote

            params.append(f"period_label={quote(str(period_label).strip()[:80], safe='')}")
        backend = await self._backend(record.user_id)
        result = await self._request(
            backend,
            "GET",
            f"/api/research/report-workflows/{clean_wf}/brief?{'&'.join(params)}",
        )
        log.info("mcp_report_workflow_brief_read", workflow_id=clean_wf, run_id=run_id)
        return result

    async def claim_report_run(
        self,
        record,
        workflow_id: str,
        *,
        run_id: str | None = None,
        period_label: str | None = None,
        agent_name: str = "codex",
    ) -> dict:
        """Claim a pending/due report run (or create & claim one) and return its full production brief."""
        if CONFIGURED_DATA_SCOPE not in record.scopes:
            raise ReadError("access_denied")
        clean_wf = self._clean_workflow_id(workflow_id)
        body: dict[str, object] = {
            "agent_name": str(agent_name or "codex").strip()[:80] or "codex",
            "period_label": str(period_label or "").strip()[:80],
        }
        if run_id:
            body["run_id"] = self._clean_run_id(run_id)
        backend = await self._backend(record.user_id)
        result = await self._request(
            backend,
            "POST",
            f"/api/research/report-workflows/{clean_wf}/claim",
            body=body,
            report_grant=record.grant_id,
        )
        log.info(
            "mcp_report_run_claimed",
            workflow_id=clean_wf,
            run_id=(result.get("run") or {}).get("id"),
        )
        return result

    async def update_report_run_status(
        self,
        record,
        run_id: str,
        *,
        status: str | None = None,
        summary: str | None = None,
        data_status: str | None = None,
        quality_status: str | None = None,
        missing: list[str] | None = None,
        evidence: list[dict] | None = None,
        step_updates: list[dict] | None = None,
        failure_code: str | None = None,
        agent_name: str | None = None,
    ) -> dict:
        """Update execution status, per-step progress, summary, data evidence, and review readiness of a claimed run."""
        if CONFIGURED_DATA_SCOPE not in record.scopes:
            raise ReadError("access_denied")
        clean_run = self._clean_run_id(run_id)
        body: dict[str, object] = {}
        for key, value in (
            ("status", status),
            ("summary", summary),
            ("data_status", data_status),
            ("quality_status", quality_status),
            ("missing", missing),
            ("evidence", evidence),
            ("step_updates", step_updates),
            ("failure_code", failure_code),
            ("agent_name", agent_name),
        ):
            if value is not None:
                body[key] = value
        backend = await self._backend(record.user_id)
        result = await self._request(
            backend,
            "PATCH",
            f"/api/research/report-runs/{clean_run}/status",
            body=body,
            report_grant=record.grant_id,
        )
        log.info("mcp_report_run_status_updated", run_id=clean_run, status=status)
        return result

    async def submit_report_run_artifact(
        self,
        record,
        run_id: str,
        *,
        filename: str,
        content: str,
        encoding: str = "utf-8",
        format_hint: str | None = None,
        append: bool = False,
        mark_ready_for_review: bool = False,
        submission_id: str | None = None,
        recheck: Callable[[], TokenRecord] | None = None,
    ) -> dict:
        """Upload/append a produced report file (utf-8 or base64) to a claimed report run."""
        if CONFIGURED_DATA_SCOPE not in record.scopes:
            raise ReadError("access_denied")
        clean_run = self._clean_run_id(run_id)
        body: dict[str, object] = {
            "filename": str(filename or "").strip(),
            "content": content,
            "encoding": encoding,
            "append": bool(append),
            "mark_ready_for_review": bool(mark_ready_for_review),
            "source_label": "mcp_harness",
        }
        if submission_id is not None:
            body["submission_id"] = submission_id
        if format_hint is not None:
            body["format_hint"] = str(format_hint).strip()[:32]
        backend = await self._backend(record.user_id)
        if recheck is not None and recheck() != record:
            raise ReadError("access_denied")
        result = await self._request(
            backend,
            "POST",
            f"/api/research/report-runs/{clean_run}/artifacts/ingest",
            body=body,
            report_grant=record.grant_id,
        )
        if submission_id is not None:
            receipt = result.get("receipt")
            run = result.get("run")
            artifact = result.get("artifact")
            # The report service stores only the basename, including for Windows paths.
            name = PurePosixPath(str(body["filename"]).replace("\\", "/")).name.strip()
            if (
                not isinstance(receipt, dict)
                or set(receipt) != {"submission_id", "status", "replayed"}
                or receipt["submission_id"] != submission_id
                or receipt["status"] != "received"
                or not isinstance(receipt["replayed"], bool)
                or not isinstance(run, dict)
                or run.get("id") != clean_run
                or not isinstance(artifact, dict)
                or artifact.get("name") != name
            ):
                log.warning("mcp_report_receipt_invalid", run_id=clean_run)
                raise ReadError("report_receipt_invalid")
        log.info(
            "mcp_report_run_artifact_submitted",
            run_id=clean_run,
            artifact_name=body["filename"],
            append=bool(append),
        )
        return result

    async def list_report_runs(
        self,
        record,
        workflow_id: str,
        *,
        limit: int = 10,
    ) -> dict:
        """List recent runs, review decisions, and delivered artifacts for a fixed report workflow."""
        if CONFIGURED_DATA_SCOPE not in record.scopes:
            raise ReadError("access_denied")
        clean_wf = self._clean_workflow_id(workflow_id)
        safe_limit = max(1, min(30, int(limit)))
        backend = await self._backend(record.user_id)
        payload = await self._request(
            backend, "GET", f"/api/research/report-workflows/{clean_wf}/runs"
        )
        raw_items = payload.get("items") if isinstance(payload, dict) else []
        runs = []
        for item in (raw_items if isinstance(raw_items, list) else [])[:safe_limit]:
            if not isinstance(item, dict):
                continue
            runs.append(
                {
                    "run_id": item.get("id"),
                    "version": item.get("version"),
                    "trigger": item.get("trigger"),
                    "period_label": item.get("period_label") or "",
                    "status": item.get("status"),
                    "delivery_status": item.get("delivery_status"),
                    "finalization_status": item.get("finalization_status"),
                    "agent_name": item.get("agent_name") or "",
                    "summary": str(item.get("summary") or "")[:400],
                    "review_notes": str(item.get("review_notes") or "")[:400],
                    "artifacts": [
                        {
                            "name": art.get("name"),
                            "format": art.get("format"),
                            "size": art.get("size"),
                            "url": art.get("url"),
                        }
                        for art in (item.get("artifacts") or [])
                        if isinstance(art, dict)
                    ],
                    "updated_at": item.get("updated_at"),
                }
            )
        log.info("mcp_report_runs_listed", workflow_id=clean_wf, count=len(runs))
        return {"workflow_id": clean_wf, "total": len(runs), "runs": runs}
