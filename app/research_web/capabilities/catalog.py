"""Single-process package catalog, immutable versions and native discovery projection."""

import ast
import copy
import hashlib
import importlib.machinery
import importlib.metadata
import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import yaml
from pydantic import ValidationError

from core.observability import get_logger

from .catalog_parts import (
    _ALWAYS_ITERABLE,
    _ALWAYS_ITERABLE_FINGERPRINT,
    _CSV_READER,
    _DEFAULT_DISTRIBUTION_RESOLVER,
    _DEFAULT_DISTRIBUTION_RESOLVER_DESCRIPTOR,
    _DEFAULT_DISTRIBUTION_RESOLVER_FINGERPRINT,
    _DEFAULTDICT,
    _DISTRIBUTION_CLASS,
    _DISTRIBUTION_CONTEXT_CLASS,
    _DISTRIBUTION_DISCOVER,
    _DISTRIBUTION_DISCOVER_FINGERPRINT,
    _DISTRIBUTION_DISCOVER_RESOLVERS,
    _DISTRIBUTION_DISCOVER_RESOLVERS_FINGERPRINT,
    _DISTRIBUTION_FILES,
    _DISTRIBUTION_FILES_FINGERPRINT,
    _DISTRIBUTION_FINDER_CLASS,
    _DISTRIBUTIONS_API,
    _DISTRIBUTIONS_FINGERPRINT,
    _FILE_HASH,
    _GETMODULENAME,
    _GETMODULENAME_FINGERPRINT,
    _ITERTOOLS_CHAIN,
    _METADATA_PATH_FINDER_CLASS,
    _METADATA_PATH_FINDER_FIND_DISTRIBUTIONS,
    _METADATA_PATH_FINDER_FIND_DISTRIBUTIONS_FINGERPRINT,
    _MISSING,
    _PACKAGE_PATH,
    _PACKAGE_PATH_LOCATE,
    _PACKAGE_PATH_LOCATE_DESCRIPTOR,
    _PACKAGE_PATH_LOCATE_FINGERPRINT,
    _PACKAGES_DISTRIBUTIONS_API,
    _PACKAGES_DISTRIBUTIONS_FINGERPRINT,
    _PASS_NONE,
    _PASS_NONE_FINGERPRINT,
    _PATH_DISTRIBUTION_CLASS,
    _PATH_DISTRIBUTION_LOCATE_FILE,
    _PATH_DISTRIBUTION_LOCATE_FILE_DESCRIPTOR,
    _PATH_DISTRIBUTION_LOCATE_FILE_FINGERPRINT,
    _PATH_DISTRIBUTION_READ_TEXT,
    _PATH_DISTRIBUTION_READ_TEXT_DESCRIPTOR,
    _PATH_DISTRIBUTION_READ_TEXT_FINGERPRINT,
    _READ_FILES_DISTINFO,
    _READ_FILES_DISTINFO_DESCRIPTOR,
    _READ_FILES_DISTINFO_FINGERPRINT,
    _READ_FILES_EGGINFO_INSTALLED,
    _READ_FILES_EGGINFO_INSTALLED_DESCRIPTOR,
    _READ_FILES_EGGINFO_INSTALLED_FINGERPRINT,
    _READ_FILES_EGGINFO_SOURCES,
    _READ_FILES_EGGINFO_SOURCES_DESCRIPTOR,
    _READ_FILES_EGGINFO_SOURCES_FINGERPRINT,
    _STARMAP,
    _TOP_LEVEL_DECLARED,
    _TOP_LEVEL_DECLARED_FINGERPRINT,
    _TOP_LEVEL_INFERRED,
    _TOP_LEVEL_INFERRED_FINGERPRINT,
    COMPARISON_EVIDENCE_FIELDS,
    COMPARISON_EXECUTOR_FIELDS,
    COMPARISON_EXECUTOR_IDENTITY,
    COMPARISON_RECEIPT_FIELDS,
    COMPARISON_REGISTRAR_KEY_ENV,
    COMPARISON_RESULT_FIELDS,
    HOST_PROCESS_MODULES,
    LEGACY_PUBLIC_DATA_TOOL,
    LEGACY_SCRIPT_TOOL,
    SCRIPT_TOOL,
    ComparisonMixin,
    InventoryMixin,
    MigrationsMixin,
    PublicationMixin,
    ValidationMixin,
    _descriptor_function,
    _function_fingerprint,
    _function_matches,
    _is_host_process_entry,
    _optional_function_fingerprint,
)
from .discovery import package_failures
from .institute import INSTITUTE_GROUPS, resolve_institute_metadata
from .methods import ReasoningMethodSpec
from .models import CapabilityError, Step, data_preflight
from .packages import decode_file, frontmatter, import_package, normalize_files
from .seeds import (
    LEGACY_DATA_SCOPE_DRAFTS,
    LEGACY_STAGE2_SCRIPT_SHA256,
    LEGACY_STAGE3_SCRIPT_SHA256,
    PROMOTED_DATAHUB_SKILLS,
    RECEIPT_GATED_SKILLS,
    builtin_initial_status,
    seed_packages,
)
from .tools import tool_catalog

log = get_logger(__name__)


class CapabilityCatalog(
    InventoryMixin,
    MigrationsMixin,
    ComparisonMixin,
    ValidationMixin,
    PublicationMixin,
):
    def __init__(self, root: Path):
        self.data_root = root
        self.root = root / "capabilities"
        self.native_root = self.root / "native-skills"
        for path in (
            self.root,
            self.native_root,
            self.root / "versions",
            self.root / "retired",
            self.root / "originals",
        ):
            if path.is_symlink():
                raise CapabilityError("能力目录不能为链接", "unsafe_directory", 503)
            path.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.index = self.root / "catalog.json"
        # Share metadata only within this startup transaction; later checks stay fresh.
        self._initializing = True
        self._initial_module_distributions = None
        self._defer_save = False
        self._save_dirty = False
        try:
            if self.index.exists():
                self.data = json.loads(self.index.read_text(encoding="utf-8"))
            else:
                self.data = {
                    "schema_version": 1,
                    "items": {},
                    "pending": None,
                    "comparison_receipts": {},
                }
            self.data.setdefault("comparison_receipts", {})
            self.data.setdefault("pack_read_equivalences", {})
            # Built-ins are additive so existing local catalogs receive newly
            # shipped reviewed capabilities without rewriting user packages.
            # Defer per-item catalog.json fsyncs across the initial seed batch
            # and flush once atomically so cold startup stays O(N) instead of O(N^2).
            builtins = dict(seed_packages())
            self._defer_save = True
            for cid, draft in builtins.items():
                if cid not in self.data["items"]:
                    try:
                        self._create(draft, "builtin", cid=cid)
                    except CapabilityError as exc:
                        if exc.code != "name_conflict":
                            raise
                        log.warning(
                            "capability_builtin_seed_conflict",
                            capability_id=cid,
                            conflict_code=exc.code,
                            action="skipped",
                        )
                        continue
                    self.publish(cid, _status=builtin_initial_status(cid))
            self._defer_save = False
            if self._save_dirty or not self.index.exists():
                self._save_dirty = False
                self.save()
            self._migrate_legacy_tool_ids(builtins)
            self._migrate_stage2_builtins(builtins)
            self._migrate_stage3_builtins(builtins)
            self._migrate_data_scope_builtins(builtins)
            self._migrate_pack_runtime_relocations(builtins)
            self._migrate_datahub_canonical_tools(builtins)
            self._migrate_swarm_skill_overhaul(builtins)
            self._audit_enabled_receipt_gates()
        except (OSError, ValueError, KeyError, TypeError) as exc:
            log.error("capability_catalog_unreadable", error_type=type(exc).__name__)
            raise CapabilityError(
                "能力目录无法读取；未覆盖原索引", "catalog_unavailable", 503
            ) from exc
        finally:
            self._initializing = False
            self._initial_module_distributions = None
            self._defer_save = False
            self._save_dirty = False

    @classmethod
    def _from_template_clone(cls, root: Path, template_root: Path, template_data: dict):
        target_root = root / "capabilities"
        source_root = template_root / "capabilities"
        if (
            root.is_symlink()
            or template_root.is_symlink()
            or source_root.is_symlink()
            or target_root.is_symlink()
            or target_root.exists()
        ):
            log.error(
                "capability_template_clone_unsafe_target",
                root=str(root),
                target_exists=target_root.exists(),
            )
            raise CapabilityError("能力目录克隆目标不安全", "unsafe_directory", 503)
        if not (source_root / "catalog.json").is_file():
            log.error("capability_template_clone_missing_source", source=str(source_root))
            raise CapabilityError("能力模板目录不可用", "catalog_unavailable", 503)
        try:
            root.mkdir(parents=True, exist_ok=True, mode=0o700)
            shutil.copytree(source_root, target_root, symlinks=False)
            instance = cls.__new__(cls)
            instance.data_root = root
            instance.root = target_root
            instance.native_root = target_root / "native-skills"
            instance.index = target_root / "catalog.json"
            instance._initializing = False
            instance._initial_module_distributions = None
            instance._defer_save = False
            instance._save_dirty = False
            instance.data = copy.deepcopy(template_data)
            return instance
        except (OSError, ValueError, TypeError) as exc:
            log.error("capability_template_clone_failed", error_type=type(exc).__name__)
            raise CapabilityError(
                "能力模板克隆失败；未建立目录", "catalog_unavailable", 503
            ) from exc

    def save(self):
        if getattr(self, "_defer_save", False):
            self._save_dirty = True
            return
        fd, name = tempfile.mkstemp(prefix="catalog-", dir=self.root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                stream.write(json.dumps(self.data, ensure_ascii=False))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(name, self.index)
        except OSError as exc:
            log.error("capability_catalog_write_failed", error_type=type(exc).__name__)
            raise CapabilityError(
                "能力索引保存失败；禁止提交研究", "catalog_write_failed", 503
            ) from exc
        finally:
            if os.path.exists(name):
                os.unlink(name)

    def row(self, cid):
        if (
            not isinstance(cid, str)
            or not re.fullmatch(r"[a-z0-9-]{1,100}", cid)
            or cid not in self.data["items"]
        ):
            raise CapabilityError("能力不存在", "capability_not_found", 404)
        return self.data["items"][cid]

    def assert_consistent(self):
        if self.data.get("pending"):
            raise CapabilityError(
                "上次能力发布未确认完成；请在专属实例停止后恢复目录", "publication_uncertain", 409
            )

    def version_path(self, cid, version):
        row = self.row(cid)
        if str(version) not in row["versions"]:
            raise CapabilityError("能力版本不存在", "version_not_found", 404)
        path = self.root / "versions" / cid / str(version)
        if any(p.is_symlink() for p in (path, path.parent)):
            raise CapabilityError("版本目录不能为链接", "unsafe_directory", 503)
        return path

    def summary(self, row):
        active = row["versions"].get(str(row["version"]))
        draft = row["draft"]
        metadata = active["metadata"] if active else draft["metadata"]
        result = {
            "id": row["id"],
            "kind": row["kind"],
            "source": row["source"],
            "origin": row.get("origin"),
            "name": metadata.get("name", "待补充名称"),
            "description": metadata.get("description", ""),
            "category": metadata.get("category", "未分类"),
            "metadata": metadata,
            "version": row["version"],
            "status": row["status"],
            "enabled": row["status"] == "enabled",
            "native_name": active["native_name"] if active else None,
            "has_draft": row["has_draft"],
            "updated_at": row["updated_at"],
            "builtin": row["source"] == "builtin",
            **resolve_institute_metadata(
                row["id"],
                kind=row["kind"],
                category=str(metadata.get("category", "")),
            ),
        }
        if row["kind"] == "method":
            result["method_spec"] = copy.deepcopy((active or draft).get("method_spec"))
        if row.get("runtime_binding"):
            result["runtime_binding"] = copy.deepcopy(row["runtime_binding"])
        return result

    def list(self, kind=None):
        return {
            "items": [
                self.summary(row)
                for row in self.data["items"].values()
                if kind is None or row["kind"] == kind
            ],
            "institute_groups": [dict(group) for group in INSTITUTE_GROUPS],
            "publication_uncertain": bool(self.data.get("pending")),
        }

    @staticmethod
    def _bindings_match(record, expected):
        # Python compares True and 1.0 equal to 1, but neither is a release number.
        return (
            record.get("bindings") == expected
            and all(type(item["version"]) is int and item["version"] > 0 for item in expected)
            and all(type(item["version"]) is int for item in record["bindings"])
        )

    def _linked_skill_release(self, child):
        version = child["version"]
        linked = child["versions"].get(str(version))
        if (
            not isinstance(linked, dict)
            or type(linked.get("version")) is not int
            or linked["version"] != version
            or not isinstance(linked.get("native_name"), str)
            or not linked["native_name"]
            or not self._bindings_match(linked, [])
        ):
            log.warning("workflow_skill_release_invalid", capability_id=child["id"])
            raise CapabilityError("关联 Skill 发布记录无效", "linked_version_conflict", 409)
        return linked

    def _published_children(self, row, record):
        if row["kind"] != "workflow":
            return [] if self._bindings_match(record, []) else None
        steps = record.get("steps")
        if not isinstance(steps, list) or not steps:
            return None
        expected = []
        children = []
        for step in steps:
            try:
                cid = Step.model_validate(step).skill_id
                if not cid:
                    continue
                child = self.row(cid)
                if child["kind"] != "skill" or child["status"] != "enabled":
                    return None
                linked = self._linked_skill_release(child)
            except (ValidationError, CapabilityError):
                return None
            version = child["version"]
            expected.append({"id": cid, "version": version, "native_name": linked["native_name"]})
            children.append(linked)
        return children if self._bindings_match(record, expected) else None

    def data_readiness(self, cid: str, data_catalog: dict) -> dict:
        """Same current data gate for explicit selection and native discovery."""
        row = self.row(cid)
        if row["status"] != "enabled":
            return {
                "status": "unavailable",
                "admitted": False,
                "missing": [{"code": "capability_disabled"}],
                "omitted_sections": [],
            }
        record = row["versions"][str(row["version"])]
        children = self._published_children(row, record)
        if children is None:
            log.warning("published_binding_conflict", capability_id=cid)
            return {
                "status": "unavailable",
                "admitted": False,
                "missing": [{"code": "linked_version_conflict"}],
                "omitted_sections": [],
            }
        members = {cid: record}
        for binding, linked in zip(record["bindings"], children):
            members[binding["id"]] = linked
        scopes = []
        for member in members.values():
            metadata = member["metadata"]
            scope = data_preflight(metadata, data_catalog)
            failures = package_failures(metadata)
            if failures:
                log.debug("capability_package_unavailable", capability_id=cid, count=len(failures))
                scope.update(status="unavailable", admitted=False)
                scope["missing"].extend(failures)
            scopes.append(scope)
        blocked = [scope for scope in scopes if not scope["admitted"]]
        status = (
            "unavailable"
            if any(scope["status"] == "unavailable" for scope in blocked)
            else (
                "unverified"
                if blocked
                else (
                    "limited"
                    if any(scope["status"] == "limited" for scope in scopes)
                    else "available"
                )
            )
        )
        missing = [item for scope in scopes for item in scope["missing"]]
        native_ready = self._native_projection_ready(record)
        if not native_ready:
            missing.append({"code": "native_package_unavailable"})
        return {
            "status": status if native_ready else "unavailable",
            "admitted": not blocked and native_ready,
            "missing": missing,
            "omitted_sections": list(
                dict.fromkeys(section for scope in scopes for section in scope["omitted_sections"])
            ),
        }

    def detail(self, cid):
        row = self.row(cid)
        draft = copy.deepcopy(row["draft"])
        for file in draft["files"]:
            try:
                file["content"] = decode_file(file).decode("utf-8")
                file.pop("base64")
            except UnicodeDecodeError:
                pass
        return {
            **self.summary(row),
            "draft": draft,
            "checks": row["checks"],
            "steps": (row["versions"].get(str(row["version"])) or row["draft"]).get("steps", []),
        }

    def _unique(self, metadata, cid=None):
        for other in self.data["items"].values():
            if other["id"] == cid:
                continue
            candidates = [other["draft"]["metadata"]]
            if other["version"]:
                candidates.append(other["versions"][str(other["version"])]["metadata"])
            for candidate in candidates:
                for field in ("name", "slug"):
                    value = metadata.get(field)
                    if (
                        isinstance(value, str)
                        and value.strip()
                        and value.casefold() == str(candidate.get(field, "")).casefold()
                    ):
                        raise CapabilityError(
                            "能力名称或技术标识冲突，请明确改名", "name_conflict", 409
                        )

    def _draft(self, value, import_issues=()):
        files, issues = normalize_files(value.get("files", []))
        return {
            "metadata": value.get("metadata", {}),
            "instructions": value.get("instructions", ""),
            "files": files,
            "steps": value.get("steps", []),
            "reviewed_scripts": value.get("reviewed_scripts", []),
            "method_spec": copy.deepcopy(value.get("method_spec")),
            "import_issues": list(import_issues),
            "file_issues": issues,
        }

    def matches_package(self, cid, value, *, version=None):
        """Compare the normalized package payload, excluding publication bookkeeping."""
        row = self.row(cid)
        if row["kind"] != value["kind"]:
            return False
        record = row["draft"] if version is None else row["versions"].get(str(version), {})
        expected = self._draft(value)
        actual = {k: record[k] for k in expected if k in record}
        return json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True)

    def _create(self, value, source="manual", cid=None, origin=None, import_issues=()):
        self._unique(value.get("metadata", {}))
        cid = cid or uuid4().hex
        row = {
            "id": cid,
            "kind": value.get("kind", "skill"),
            "source": source,
            "origin": origin,
            "draft": self._draft(value, import_issues),
            "status": "draft",
            "version": None,
            "versions": {},
            "checks": None,
            "has_draft": True,
            "updated_at": time.time(),
        }
        self.data["items"][cid] = row
        self.save()
        log.info("capability_draft_created", capability_id=cid, source=source)
        return self.detail(cid)

    def create(self, value):
        return self._create(value)

    def edit(self, cid, value):
        row = self.row(cid)
        if row["source"] == "builtin":
            raise CapabilityError("内置能力只能复制，不能修改", "builtin_read_only", 409)
        if value.get("kind", "skill") != row["kind"]:
            raise CapabilityError("草稿不能改变能力类型", "kind_conflict", 409)
        self._unique(value.get("metadata", {}), cid)
        # Original import issues remain until an explicit complete edit replaces the candidate.
        row["draft"] = self._draft(value)
        row.update(has_draft=True, checks=None, updated_at=time.time())
        if not row["version"]:
            row["status"] = "draft"
        self.save()
        return self.detail(cid)

    def copy(self, cid, name, slug):
        row = self.row(cid)
        value = copy.deepcopy(row["versions"].get(str(row["version"])) or row["draft"])
        value.update(kind=row["kind"], reviewed_scripts=[])
        if row["kind"] == "method":
            if (
                value.get("files")
                or value["metadata"].get("required_tools")
                or value["metadata"].get("dependencies")
                or not self.validate("method", value)["valid"]
            ):
                log.warning("method_copy_rejected capability=%s", cid)
                raise CapabilityError("方法源规范检查未通过", "method_invalid", 422)
            spec = ReasoningMethodSpec.model_validate(value.pop("method_spec"))
            sections = [f"# {spec.title}", "这是普通技能副本，不授予工具权限。"]
            for title, items in (
                ("适用", spec.triggers),
                ("不适用", spec.anti_triggers),
                ("输入", spec.input_contract),
                ("程序", spec.procedure),
                ("可观察输出", spec.output_contract),
                ("检查标准", spec.evaluation_rubric),
            ):
                sections.append(f"## {title}\n" + "\n".join(f"- {item}" for item in items))
            value.update(
                kind="skill",
                instructions="---\n"
                + yaml.safe_dump(
                    {"name": slug, "description": spec.description}, allow_unicode=True
                )
                + "---\n"
                + "\n\n".join(sections),
            )
        value["metadata"].update(name=name, slug=slug)
        if value["kind"] == "skill":
            header, body = frontmatter(value["instructions"])
            header["name"] = slug
            value["instructions"] = (
                "---\n" + yaml.safe_dump(header, allow_unicode=True) + "---\n" + body
            )
        return self._create(value, "copy", origin={"capability_id": cid, "version": row["version"]})

    def import_bytes(self, filename, raw, *, source="import", origin=None):
        value, issues = import_package(filename, raw)
        result = self._create(value, source, origin=origin, import_issues=issues)
        cid = result["id"]
        # Preserve exact original bytes outside discovery, never extract or execute them.
        target = self.root / "originals" / cid
        target.write_bytes(raw)
        target.chmod(0o400)
        self.row(cid)["origin"] = {
            **(origin or {}),
            "filename": filename,
            "sha256": hashlib.sha256(raw).hexdigest(),
        }
        self.check(cid)
        return self.detail(cid)


__all__ = [
    "COMPARISON_EVIDENCE_FIELDS",
    "COMPARISON_EXECUTOR_FIELDS",
    "COMPARISON_EXECUTOR_IDENTITY",
    "COMPARISON_RECEIPT_FIELDS",
    "COMPARISON_REGISTRAR_KEY_ENV",
    "COMPARISON_RESULT_FIELDS",
    "HOST_PROCESS_MODULES",
    "LEGACY_DATA_SCOPE_DRAFTS",
    "LEGACY_PUBLIC_DATA_TOOL",
    "LEGACY_SCRIPT_TOOL",
    "LEGACY_STAGE2_SCRIPT_SHA256",
    "LEGACY_STAGE3_SCRIPT_SHA256",
    "PROMOTED_DATAHUB_SKILLS",
    "RECEIPT_GATED_SKILLS",
    "SCRIPT_TOOL",
    "_ALWAYS_ITERABLE",
    "_ALWAYS_ITERABLE_FINGERPRINT",
    "_CSV_READER",
    "_DEFAULTDICT",
    "_DEFAULT_DISTRIBUTION_RESOLVER",
    "_DEFAULT_DISTRIBUTION_RESOLVER_DESCRIPTOR",
    "_DEFAULT_DISTRIBUTION_RESOLVER_FINGERPRINT",
    "_DISTRIBUTIONS_API",
    "_DISTRIBUTIONS_FINGERPRINT",
    "_DISTRIBUTION_CLASS",
    "_DISTRIBUTION_CONTEXT_CLASS",
    "_DISTRIBUTION_DISCOVER",
    "_DISTRIBUTION_DISCOVER_FINGERPRINT",
    "_DISTRIBUTION_DISCOVER_RESOLVERS",
    "_DISTRIBUTION_DISCOVER_RESOLVERS_FINGERPRINT",
    "_DISTRIBUTION_FILES",
    "_DISTRIBUTION_FILES_FINGERPRINT",
    "_DISTRIBUTION_FINDER_CLASS",
    "_FILE_HASH",
    "_GETMODULENAME",
    "_GETMODULENAME_FINGERPRINT",
    "_ITERTOOLS_CHAIN",
    "_METADATA_PATH_FINDER_CLASS",
    "_METADATA_PATH_FINDER_FIND_DISTRIBUTIONS",
    "_METADATA_PATH_FINDER_FIND_DISTRIBUTIONS_FINGERPRINT",
    "_MISSING",
    "_PACKAGES_DISTRIBUTIONS_API",
    "_PACKAGES_DISTRIBUTIONS_FINGERPRINT",
    "_PACKAGE_PATH",
    "_PACKAGE_PATH_LOCATE",
    "_PACKAGE_PATH_LOCATE_DESCRIPTOR",
    "_PACKAGE_PATH_LOCATE_FINGERPRINT",
    "_PASS_NONE",
    "_PASS_NONE_FINGERPRINT",
    "_PATH_DISTRIBUTION_CLASS",
    "_PATH_DISTRIBUTION_LOCATE_FILE",
    "_PATH_DISTRIBUTION_LOCATE_FILE_DESCRIPTOR",
    "_PATH_DISTRIBUTION_LOCATE_FILE_FINGERPRINT",
    "_PATH_DISTRIBUTION_READ_TEXT",
    "_PATH_DISTRIBUTION_READ_TEXT_DESCRIPTOR",
    "_PATH_DISTRIBUTION_READ_TEXT_FINGERPRINT",
    "_READ_FILES_DISTINFO",
    "_READ_FILES_DISTINFO_DESCRIPTOR",
    "_READ_FILES_DISTINFO_FINGERPRINT",
    "_READ_FILES_EGGINFO_INSTALLED",
    "_READ_FILES_EGGINFO_INSTALLED_DESCRIPTOR",
    "_READ_FILES_EGGINFO_INSTALLED_FINGERPRINT",
    "_READ_FILES_EGGINFO_SOURCES",
    "_READ_FILES_EGGINFO_SOURCES_DESCRIPTOR",
    "_READ_FILES_EGGINFO_SOURCES_FINGERPRINT",
    "_STARMAP",
    "_TOP_LEVEL_DECLARED",
    "_TOP_LEVEL_DECLARED_FINGERPRINT",
    "_TOP_LEVEL_INFERRED",
    "_TOP_LEVEL_INFERRED_FINGERPRINT",
    "CapabilityCatalog",
    "_descriptor_function",
    "_function_fingerprint",
    "_function_matches",
    "_is_host_process_entry",
    "_optional_function_fingerprint",
    "ast",
    "builtin_initial_status",
    "importlib",
    "log",
    "os",
    "seed_packages",
    "tool_catalog",
]
