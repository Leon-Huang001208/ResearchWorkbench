"""Built-in capability migrations, tool ID upgrades, receipt audits, and pack relocations."""

import copy
import hashlib
import json
import time
from uuid import uuid4

from ..models import CapabilityError
from ._facade import _facade

LEGACY_SCRIPT_TOOL = "af_run_script"
LEGACY_PUBLIC_DATA_TOOL = "af_public_data"
SCRIPT_TOOL = "research_run_script"


class MigrationsMixin:
    """Startup migrations for built-in capabilities, tool renames, and pack relocations."""

    @staticmethod
    def _replace_script_tool(value):
        cat = _facade()
        if isinstance(value, str):
            return value.replace(cat.LEGACY_SCRIPT_TOOL, cat.SCRIPT_TOOL)
        if isinstance(value, list):
            return [cat.CapabilityCatalog._replace_script_tool(item) for item in value]
        if isinstance(value, dict):
            return {
                key: cat.CapabilityCatalog._replace_script_tool(item) for key, item in value.items()
            }
        return value

    @staticmethod
    def _contains_legacy_tool(value):
        cat = _facade()
        serialized = json.dumps(value, ensure_ascii=False)
        return cat.LEGACY_SCRIPT_TOOL in serialized or cat.LEGACY_PUBLIC_DATA_TOOL in serialized

    def _workflow_bindings_stale(self, row):
        """Return whether an active workflow is pinned to a superseded Skill version."""

        if row["kind"] != "workflow" or not row["version"]:
            return False
        active = row["versions"].get(str(row["version"]))
        if not active:
            return False
        bindings = active.get("bindings")
        if not isinstance(bindings, list):
            return True
        for binding in bindings:
            if not isinstance(binding, dict) or not isinstance(binding.get("id"), str):
                return True
            linked = self.data["items"].get(binding.get("id"))
            if (
                linked is None
                or linked.get("status") != "enabled"
                or linked.get("version") != binding.get("version")
            ):
                return True
        return False

    @staticmethod
    def _contains_legacy_datahub_tool(value):
        if not isinstance(value, dict):
            return False
        tools = list((value.get("metadata") or {}).get("required_tools") or [])
        for step in value.get("steps") or []:
            if isinstance(step, dict):
                tools.extend(step.get("tools") or [])
        return any(isinstance(tool, str) and tool.startswith("datahub_") for tool in tools)

    def _migrate_datahub_canonical_tools(self, builtins):
        """Migrate persisted built-ins from legacy datahub_* IDs to canonical business tool IDs."""
        cat = _facade()
        if self.data.get("pending"):
            return
        rows = sorted(
            self.data["items"].values(), key=lambda row: (row["kind"] == "workflow", row["id"])
        )
        for row in rows:
            active = row["versions"].get(str(row["version"])) if row.get("version") else None
            has_legacy_datahub = self._contains_legacy_datahub_tool(active or row["draft"])
            has_stale_binding = self._workflow_bindings_stale(row)
            if not has_legacy_datahub and not has_stale_binding:
                continue
            if row["source"] != "builtin" or row["id"] not in builtins:
                if has_legacy_datahub:
                    cat.log.warning(
                        "capability_legacy_datahub_tool_requires_review", capability_id=row["id"]
                    )
                continue
            original = copy.deepcopy(row)
            try:
                row["draft"] = self._draft(copy.deepcopy(builtins[row["id"]]))
                row.update(has_draft=True, checks=None, updated_at=time.time())
                if row["version"]:
                    target_status = (
                        "disabled" if row["id"] in cat.RECEIPT_GATED_SKILLS else row["status"]
                    )
                    self.publish(
                        row["id"],
                        _allow_builtin_migration=True,
                        _status=target_status,
                    )
                else:
                    checks = self.validate(row["kind"], row["draft"])
                    row.update(checks=checks, status=checks["status"])
                    self.save()
                cat.log.info(
                    "capability_datahub_canonical_tools_migrated",
                    capability_id=row["id"],
                    version=row["version"],
                    legacy_datahub=has_legacy_datahub,
                    stale_binding=has_stale_binding,
                )
            except (OSError, CapabilityError, ValueError, TypeError) as exc:
                self.data["items"][row["id"]] = original
                self.save()
                cat.log.error(
                    "capability_datahub_canonical_tools_migration_failed",
                    capability_id=row["id"],
                    error_type=type(exc).__name__,
                )

    def _migrate_swarm_skill_overhaul(self, builtins):
        """Upgrade untouched pre-overhaul built-in skills to canonical 63 DataHub tools."""
        cat = _facade()
        if self.data.get("pending"):
            return
        marker = "## 规范数据工具（DataHub）"
        for cid, seed in builtins.items():
            if cid in cat.RECEIPT_GATED_SKILLS:
                continue
            row = self.data["items"].get(cid)
            if (
                not row
                or row.get("source") != "builtin"
                or row.get("kind") != "skill"
                or row.get("has_draft")
                or not row.get("version")
            ):
                continue
            active = row["versions"].get(str(row["version"]))
            if not active:
                continue
            seed_instructions = str(seed.get("instructions") or "")
            active_instructions = str(active.get("instructions") or "")
            needs_overhaul = (
                (marker in seed_instructions and marker not in active_instructions)
                or (cid == "framework-research" and not active["metadata"].get("data_requirements"))
                or (
                    cid.endswith("-perspective")
                    and (
                        active["metadata"].get("name") != seed["metadata"].get("name")
                        or "## 在 RWB 中执行" in active_instructions
                    )
                )
            )
            needs_promotion = cid in cat.PROMOTED_DATAHUB_SKILLS and row.get("status") == "disabled"
            if not needs_overhaul and not needs_promotion:
                continue
            seed_paths = {item.get("path") for item in seed.get("files", [])}
            active_paths = {item.get("path") for item in active.get("files", [])}
            if active_paths - seed_paths:
                continue
            original = copy.deepcopy(row)
            try:
                row["draft"] = self._draft(copy.deepcopy(seed))
                row.update(has_draft=True, checks=None, updated_at=time.time())
                target_status = "enabled" if cid in cat.PROMOTED_DATAHUB_SKILLS else row["status"]
                self.publish(
                    cid,
                    _allow_builtin_migration=True,
                    _status=target_status,
                )
                cat.log.info(
                    "capability_swarm_skill_overhaul_migrated",
                    capability_id=cid,
                    version=row["version"],
                    promoted=cid in cat.PROMOTED_DATAHUB_SKILLS,
                )
            except (OSError, CapabilityError, ValueError, TypeError) as exc:
                self.data["items"][cid] = original
                self.save()
                cat.log.error(
                    "capability_swarm_skill_overhaul_migration_failed",
                    capability_id=cid,
                    error_type=type(exc).__name__,
                )

    def _migrate_legacy_tool_ids(self, builtins):
        """Create immutable successor versions for pre-rename capability records."""
        cat = _facade()
        if self.data.get("pending"):
            return
        rows = sorted(
            self.data["items"].values(), key=lambda row: (row["kind"] == "workflow", row["id"])
        )
        for row in rows:
            active = row["versions"].get(str(row["version"])) if row["version"] else None
            has_legacy_tool = self._contains_legacy_tool(active or row["draft"])
            has_stale_binding = self._workflow_bindings_stale(row)
            # Only reviewed built-ins may follow a changed binding during startup.
            if has_stale_binding and (row["source"] != "builtin" or row["id"] not in builtins):
                cat.log.info("workflow_republish_required", capability_id=row["id"])
                continue
            if not has_legacy_tool and not has_stale_binding:
                continue
            original = copy.deepcopy(row)
            try:
                if row["source"] == "builtin" and row["id"] in builtins:
                    candidate = copy.deepcopy(builtins[row["id"]])
                else:
                    candidate = self._replace_script_tool(copy.deepcopy(active or row["draft"]))
                    if self._contains_legacy_tool(candidate):
                        cat.log.warning(
                            "capability_legacy_tool_requires_review", capability_id=row["id"]
                        )
                        continue
                    candidate["kind"] = row["kind"]
                row["draft"] = self._draft(candidate)
                row.update(has_draft=True, checks=None, updated_at=time.time())
                if row["version"]:
                    self.publish(
                        row["id"],
                        _allow_builtin_migration=True,
                        _status=row["status"],
                    )
                else:
                    checks = self.validate(row["kind"], row["draft"])
                    row.update(checks=checks, status=checks["status"])
                    self.save()
                cat.log.info(
                    "capability_legacy_tool_migrated",
                    capability_id=row["id"],
                    version=row["version"],
                    legacy_tool=has_legacy_tool,
                    stale_binding=has_stale_binding,
                )
            except (OSError, CapabilityError, ValueError, TypeError) as exc:
                self.data["items"][row["id"]] = original
                self.save()
                cat.log.error(
                    "capability_legacy_tool_migration_failed",
                    capability_id=row["id"],
                    error_type=type(exc).__name__,
                )

    def _migrate_data_scope_builtins(self, builtins):
        """Only exact untouched shipped instructions receive a reviewed successor."""
        cat = _facade()
        if self.data.get("pending"):
            return
        for cid, digest in cat.LEGACY_DATA_SCOPE_DRAFTS.items():
            row = self.data["items"].get(cid)
            if not row or row["source"] != "builtin" or row["has_draft"] or not row["version"]:
                continue
            active = row["versions"][str(row["version"])]
            if (
                active["metadata"].get("data_requirements")
                or hashlib.sha256(
                    json.dumps(
                        self._draft(active),
                        sort_keys=True,
                        separators=(",", ":"),
                        ensure_ascii=True,
                    ).encode()
                ).hexdigest()
                != digest
            ):
                continue
            row["draft"] = self._draft(copy.deepcopy(builtins[cid]))
            row.update(has_draft=True, checks=None, updated_at=time.time())
            status = "disabled" if cid in cat.RECEIPT_GATED_SKILLS else row["status"]
            self.publish(cid, _allow_builtin_migration=True, _status=status)
            cat.log.info(
                "capability_data_scope_migrated", capability_id=cid, version=row["version"]
            )

    @staticmethod
    def _record_script_digest(record):
        return next(
            (
                item["sha256"]
                for item in record.get("files", [])
                if item.get("path") == "scripts/calculate.py"
            ),
            None,
        )

    def _migrate_stage2_builtins(self, builtins):
        """Replace only the known initial Stage 2 seeds and keep them disabled."""
        cat = _facade()
        self._migrate_known_builtins(
            builtins,
            cat.LEGACY_STAGE2_SCRIPT_SHA256,
            stage="stage2",
        )

    def _migrate_stage3_builtins(self, builtins):
        """Replace only the known initial Stage 3 seeds and keep them disabled."""
        cat = _facade()
        self._migrate_known_builtins(
            builtins,
            cat.LEGACY_STAGE3_SCRIPT_SHA256,
            stage="stage3",
        )

    def _migrate_known_builtins(self, builtins, legacy_digests, *, stage):
        """Publish safe successors for exact initial built-in script versions."""
        cat = _facade()
        if self.data.get("pending"):
            return
        for cid, legacy_digest in legacy_digests.items():
            expected_digests = (legacy_digest,) if isinstance(legacy_digest, str) else legacy_digest
            row = self.data["items"].get(cid)
            if not row or row.get("source") != "builtin" or not row.get("version"):
                continue
            active = row["versions"].get(str(row["version"]))
            if self._record_script_digest(active or {}) not in expected_digests:
                continue
            original = copy.deepcopy(row)
            self._withdraw_native_projections(row)
            row["status"] = "disabled"
            try:
                self.save()
                row["draft"] = self._draft(copy.deepcopy(builtins[cid]))
                row.update(has_draft=True, checks=None, updated_at=time.time())
                self.publish(cid, _allow_builtin_migration=True, _status="disabled")
                cat.log.info(
                    f"capability_{stage}_builtin_migrated",
                    capability_id=cid,
                    version=row["version"],
                )
            except (OSError, CapabilityError, ValueError, TypeError) as exc:
                quarantined = original
                quarantined["status"] = "disabled"
                self.data["items"][cid] = quarantined
                self.data["pending"] = {
                    "id": cid,
                    "version": row.get("version"),
                    "status": "uncertain",
                }
                self._withdraw_native_projections(quarantined)
                try:
                    self.save()
                except (OSError, CapabilityError):
                    pass
                cat.log.error(
                    f"capability_{stage}_builtin_migration_failed",
                    capability_id=cid,
                    error_type=type(exc).__name__,
                )
                raise CapabilityError(
                    "内置能力迁移失败；旧版本已撤下并保持禁用",
                    f"{stage}_migration_failed",
                    503,
                ) from exc

    def _withdraw_native_projections(self, row):
        """Remove every native projection for one row before fail-closed migration."""
        cat = _facade()
        for record in row.get("versions", {}).values():
            native_name = record.get("native_name")
            if not isinstance(native_name, str):
                continue
            source = self.native_root / native_name
            if source.exists():
                cat.os.replace(source, self.root / "retired" / uuid4().hex)

    def _audit_enabled_receipt_gates(self):
        """Fail closed when an enabled gated package cannot be reverified at startup."""
        cat = _facade()
        changed = False
        for cid in sorted(cat.RECEIPT_GATED_SKILLS):
            row = self.data["items"].get(cid)
            if not row or row.get("status") != "enabled" or not row.get("version"):
                continue
            try:
                self._require_comparison_receipt(cid, row["version"])
            except CapabilityError as exc:
                self._withdraw_native_projections(row)
                row.update(status="disabled", updated_at=time.time())
                changed = True
                cat.log.warning(
                    "capability_receipt_gate_failed_closed",
                    capability_id=cid,
                    version=row["version"],
                    receipt_error=exc.code,
                )
        if changed:
            self.save()

    def _pack_read_equivalence_ready(self, _row, _active, _curated):
        """Only the implemented direct certificate policy may enter publication."""
        from ..pack_dependencies import runtime_identity
        from ..pack_equivalence import POLICY
        from ..pack_relocation import runtime_from, verify_relocation_pair

        allowed, _reason = verify_relocation_pair(_active, _curated)
        return (
            POLICY == "direct_pack_runtime_prefix_read_v1"
            and allowed
            and runtime_from(_curated) == runtime_identity()
        )

    def _migrate_pack_runtime_relocations(self, builtins):
        from ..pack_relocation import (
            PACK_IDS,
            relocation_decision,
            runtime_from,
            verify_version_tree,
        )

        cat = _facade()
        if self.data.get("pending"):
            return
        changed = False
        for cid in sorted(PACK_IDS):
            row = self.data["items"].get(cid)
            if not row or not row.get("version"):
                continue
            active = row["versions"].get(str(row["version"]))
            curated = self._draft(copy.deepcopy(builtins[cid]))
            allowed, reason = relocation_decision(row, active or {}, curated)
            info = {"status": "current" if reason == "current" else "blocked", "code": reason}
            if allowed:
                try:
                    verify_version_tree(self, row, active)
                except (CapabilityError, OSError, ValueError, KeyError, TypeError):
                    allowed, reason = False, "pack_runtime_resource_changed"
                    info = {"status": "blocked", "code": reason}
            if allowed and not self._pack_read_equivalence_ready(row, active, curated):
                allowed, reason = False, "pack_runtime_read_equivalence_pending"
                info = {"status": "blocked", "code": reason}
            if allowed:
                previous, status = row["version"], row["status"]
                row["draft"] = curated
                row.update(has_draft=True, checks=None)
                try:
                    self.publish(
                        cid,
                        _allow_builtin_migration=True,
                        _status=status,
                        _relocation_versions=sorted(map(int, row["versions"])),
                    )
                except (CapabilityError, OSError, ValueError, KeyError, TypeError) as exc:
                    current = self.data["items"][cid]
                    current["runtime_binding"] = {
                        "status": "blocked",
                        "code": "pack_runtime_relocation_failed",
                    }
                    self.save()
                    cat.log.error(
                        "capability_pack_runtime_relocation_failed",
                        capability_id=cid,
                        error_type=type(exc).__name__,
                    )
                    raise CapabilityError(
                        "组合包运行环境迁移未完成；保留版本与原状态",
                        "pack_runtime_relocation_failed",
                        503,
                    ) from exc
                info = {
                    "status": "relocated",
                    "code": "pack_runtime_prefix_relocated",
                    "previous_version": previous,
                    "version": row["version"],
                    "runtime_sha256": hashlib.sha256(
                        json.dumps(
                            runtime_from(curated), sort_keys=True, separators=(",", ":")
                        ).encode()
                    ).hexdigest(),
                }
                cat.log.info(
                    "capability_pack_runtime_relocated",
                    capability_id=cid,
                    version=row["version"],
                    status=status,
                )
            elif reason != "current":
                cat.log.warning(
                    "capability_pack_runtime_relocation_blocked", capability_id=cid, code=reason
                )
            if reason == "current" and row.get("runtime_binding", {}).get("status") == "relocated":
                continue
            if row.get("runtime_binding") != info:
                row["runtime_binding"] = info
                changed = True
        if changed:
            self.save()
