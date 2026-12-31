"""Host-registrar-authenticated macOS Wind/Excel comparison evidence and receipt gates."""

import copy
import hashlib
import hmac
import json
import math
import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path

from ..models import CapabilityError
from ._facade import _facade

COMPARISON_EVIDENCE_FIELDS = frozenset(
    {
        "schema_version",
        "skill_slug",
        "version",
        "script_sha256",
        "compared_at",
        "platform",
        "comparison",
        "result",
        "input_source_hashes",
        "synthetic_input",
        "actual_input",
        "executor",
        "golden_result",
        "actual_result",
        "registrar_signature",
    }
)
COMPARISON_RESULT_FIELDS = frozenset({"path", "sha256"})
COMPARISON_EXECUTOR_FIELDS = frozenset({"identity", "executable_sha256"})
COMPARISON_EXECUTOR_IDENTITY = "research-workbench-host-wind-excel-v1"
COMPARISON_REGISTRAR_KEY_ENV = "RESEARCH_COMPARISON_REGISTRAR_KEY"
COMPARISON_RECEIPT_FIELDS = frozenset(
    {
        "schema_version",
        "skill_slug",
        "version",
        "script_sha256",
        "compared_at",
        "artifact_path",
        "artifact_sha256",
        "input_source_hashes_sha256",
        "synthetic_input_sha256",
        "actual_input_sha256",
        "executor_identity",
        "executor_sha256",
        "golden_result_sha256",
        "actual_result_sha256",
    }
)


class ComparisonMixin:
    """Comparison evidence verification, HMAC registrar checks, and receipt persistence."""

    @staticmethod
    def _receipt_key(cid, version):
        return f"{cid}:{version}"

    @staticmethod
    def _sha256_file(path):
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(64 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    def _comparison_path(self, value, *, base=None):
        if not isinstance(value, (str, os.PathLike)):
            raise CapabilityError("对照证据必须为文件路径", "invalid_comparison_evidence", 422)
        candidate = Path(value)
        if any(part in {"", ".", ".."} for part in candidate.parts):
            raise CapabilityError("对照证据路径无效", "invalid_comparison_evidence", 422)
        if base is not None:
            if candidate.is_absolute():
                raise CapabilityError("对照证据路径无效", "invalid_comparison_evidence", 422)
            candidate = base / candidate
        try:
            root = self.data_root.resolve(strict=True)
            lexical = candidate if candidate.is_absolute() else root / candidate
            relative = lexical.relative_to(root)
            current = root
            for component in relative.parts:
                current /= component
                if current.is_symlink():
                    raise CapabilityError("对照证据路径无效", "invalid_comparison_evidence", 422)
            resolved = lexical.resolve(strict=True)
            if not resolved.is_relative_to(root):
                raise CapabilityError("对照证据路径无效", "invalid_comparison_evidence", 422)
            if not resolved.is_file():
                raise CapabilityError("对照证据文件无效", "invalid_comparison_evidence", 422)
            return resolved
        except OSError as exc:
            raise CapabilityError("对照证据不可读取", "invalid_comparison_evidence", 422) from exc

    @staticmethod
    def _strict_sha256(value):
        return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None

    def _verified_result_digest(self, artifact_dir, value, expected_digest=None):
        cat = _facade()
        if not isinstance(value, dict) or set(value) != cat.COMPARISON_RESULT_FIELDS:
            raise CapabilityError("对照结果字段无效", "invalid_comparison_evidence", 422)
        if not self._strict_sha256(value.get("sha256")):
            raise CapabilityError("对照结果摘要无效", "invalid_comparison_evidence", 422)
        path = self._comparison_path(value.get("path"), base=artifact_dir)
        actual_digest = self._sha256_file(path)
        if actual_digest != value["sha256"] or (
            expected_digest is not None and actual_digest != expected_digest
        ):
            raise CapabilityError("对照结果不匹配", "invalid_comparison_evidence", 422)
        try:
            result = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise CapabilityError("对照结果无效", "invalid_comparison_evidence", 422) from exc
        return actual_digest, result

    @staticmethod
    def _comparison_registrar_key():
        cat = _facade()
        value = cat.os.environ.get(cat.COMPARISON_REGISTRAR_KEY_ENV, "")
        try:
            key = bytes.fromhex(value)
        except ValueError as exc:
            raise CapabilityError(
                "未配置可信对照登记器", "comparison_registrar_required", 503
            ) from exc
        if len(key) != 32:
            raise CapabilityError("未配置可信对照登记器", "comparison_registrar_required", 503)
        return key

    @classmethod
    def _verify_registrar_signature(cls, value):
        supplied = value.get("registrar_signature")
        if not cls._strict_sha256(supplied):
            raise CapabilityError("对照登记签名无效", "invalid_comparison_evidence", 422)
        unsigned = {key: value[key] for key in sorted(set(value) - {"registrar_signature"})}
        canonical = json.dumps(
            unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        expected = hmac.new(cls._comparison_registrar_key(), canonical, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(supplied, expected):
            raise CapabilityError("对照登记签名无效", "invalid_comparison_evidence", 422)

    @classmethod
    def _comparison_results_equal(cls, expected, actual):
        """Compare decoded result envelopes while keeping categorical values exact."""

        if isinstance(expected, bool) or isinstance(actual, bool):
            return type(expected) is type(actual) and expected == actual
        if type(expected) in {int, float} and type(actual) in {int, float}:
            try:
                expected_number = float(expected)
                actual_number = float(actual)
            except (OverflowError, TypeError, ValueError):
                return False
            return (
                math.isfinite(expected_number)
                and math.isfinite(actual_number)
                and math.isclose(
                    expected_number,
                    actual_number,
                    rel_tol=1e-6,
                    abs_tol=1e-8,
                )
            )
        if isinstance(expected, dict) and isinstance(actual, dict):
            return set(expected) == set(actual) and all(
                cls._comparison_results_equal(expected[key], actual[key]) for key in expected
            )
        if isinstance(expected, list) and isinstance(actual, list):
            return len(expected) == len(actual) and all(
                cls._comparison_results_equal(left, right)
                for left, right in zip(expected, actual, strict=True)
            )
        return type(expected) is type(actual) and expected == actual

    def _verify_comparison_evidence(self, artifact_value, *, changed=False):
        cat = _facade()
        failure_code = "comparison_evidence_changed" if changed else "invalid_comparison_evidence"
        try:
            self._comparison_registrar_key()
            artifact = self._comparison_path(artifact_value)
            raw = artifact.read_bytes()
            if len(raw) > 64 * 1024:
                raise CapabilityError("对照证据过大", failure_code, 422)
            value = json.loads(raw.decode("utf-8"))
            if not isinstance(value, dict) or set(value) != cat.COMPARISON_EVIDENCE_FIELDS:
                raise CapabilityError("对照证据字段无效", failure_code, 422)
            self._verify_registrar_signature(value)
            cid = value.get("skill_slug")
            version = value.get("version")
            if (
                value.get("schema_version") != 2
                or cid not in cat.RECEIPT_GATED_SKILLS
                or type(version) is not int
                or value.get("platform") != "macos"
                or value.get("comparison") != "wind_excel"
                or value.get("result") != "passed"
            ):
                raise CapabilityError("对照证据内容无效", failure_code, 422)
            compared_at = value.get("compared_at")
            timestamp = datetime.strptime(compared_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
            if timestamp.timestamp() > time.time() + 300:
                raise CapabilityError("对照证据时间无效", failure_code, 422)
            record = self.row(cid)["versions"][str(version)]
            script_digest = self._record_script_digest(record)
            if script_digest != value.get("script_sha256"):
                raise CapabilityError("对照证据脚本不匹配", failure_code, 422)
            source_hashes = value.get("input_source_hashes")
            if (
                not isinstance(source_hashes, dict)
                or not source_hashes
                or any(
                    not isinstance(key, str)
                    or key != key.strip()
                    or not key
                    or not self._strict_sha256(digest)
                    for key, digest in source_hashes.items()
                )
            ):
                raise CapabilityError("对照输入摘要无效", failure_code, 422)
            executor = value.get("executor")
            if (
                not isinstance(executor, dict)
                or set(executor) != cat.COMPARISON_EXECUTOR_FIELDS
                or executor.get("identity") != cat.COMPARISON_EXECUTOR_IDENTITY
                or not self._strict_sha256(executor.get("executable_sha256"))
            ):
                raise CapabilityError("对照执行器无效", failure_code, 422)
            packaged_golden = next(
                (
                    item["sha256"]
                    for item in record.get("files", [])
                    if item.get("path") == "fixtures/golden-result.json"
                ),
                None,
            )
            if not self._strict_sha256(packaged_golden):
                raise CapabilityError("仓库对照摘要无效", failure_code, 422)
            packaged_synthetic = next(
                (
                    item["sha256"]
                    for item in record.get("files", [])
                    if item.get("path") == "fixtures/source-artifact.json"
                ),
                next(
                    (
                        item["sha256"]
                        for item in record.get("files", [])
                        if item.get("path") == "fixtures/input.json"
                    ),
                    None,
                ),
            )
            if not self._strict_sha256(packaged_synthetic):
                raise CapabilityError("仓库合成输入摘要无效", failure_code, 422)
            synthetic_input_digest, _synthetic_input = self._verified_result_digest(
                artifact.parent, value.get("synthetic_input"), packaged_synthetic
            )
            actual_input_digest, _actual_input = self._verified_result_digest(
                artifact.parent, value.get("actual_input")
            )
            if value["synthetic_input"]["path"] == value["actual_input"]["path"]:
                raise CapabilityError("对照输入未分离", failure_code, 422)
            if synthetic_input_digest == actual_input_digest:
                raise CapabilityError("对照输入内容未独立", failure_code, 422)
            golden_digest, golden_result = self._verified_result_digest(
                artifact.parent, value.get("golden_result"), packaged_golden
            )
            actual_digest, actual_result = self._verified_result_digest(
                artifact.parent, value.get("actual_result")
            )
            if not self._comparison_results_equal(golden_result, actual_result):
                raise CapabilityError("对照结果不一致", failure_code, 422)
            for result in (golden_result, actual_result):
                if (
                    not isinstance(result, dict)
                    or result.get("skill_slug") != cid
                    or result.get("provenance", {}).get("source_hashes") != source_hashes
                ):
                    raise CapabilityError("对照结果绑定无效", failure_code, 422)
            source_digest = hashlib.sha256(
                json.dumps(source_hashes, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            unsigned = {
                "schema_version": 2,
                "skill_slug": cid,
                "version": version,
                "script_sha256": script_digest,
                "compared_at": compared_at,
                "artifact_path": str(artifact.relative_to(self.data_root.resolve(strict=True))),
                "artifact_sha256": hashlib.sha256(raw).hexdigest(),
                "input_source_hashes_sha256": source_digest,
                "synthetic_input_sha256": synthetic_input_digest,
                "actual_input_sha256": actual_input_digest,
                "executor_identity": executor["identity"],
                "executor_sha256": executor["executable_sha256"],
                "golden_result_sha256": golden_digest,
                "actual_result_sha256": actual_digest,
            }
            receipt_digest = hashlib.sha256(
                json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            return {**unsigned, "receipt_sha256": receipt_digest}
        except CapabilityError as exc:
            if exc.code in {failure_code, "comparison_registrar_required"}:
                raise
            raise CapabilityError("对照证据校验失败", failure_code, 422) from exc
        except (OSError, KeyError, TypeError, ValueError) as exc:
            raise CapabilityError("对照证据校验失败", failure_code, 422) from exc

    def _validate_comparison_receipt(self, value):
        cat = _facade()
        fields = cat.COMPARISON_RECEIPT_FIELDS | {"receipt_sha256"}
        if not isinstance(value, dict) or set(value) != fields:
            raise CapabilityError("对照回执字段无效", "invalid_comparison_receipt", 422)
        cid = value.get("skill_slug")
        version = value.get("version")
        if (
            value.get("schema_version") != 2
            or cid not in cat.RECEIPT_GATED_SKILLS
            or type(version) is not int
        ):
            raise CapabilityError("对照回执内容无效", "invalid_comparison_receipt", 422)
        for field in cat.COMPARISON_RECEIPT_FIELDS - {
            "schema_version",
            "skill_slug",
            "version",
            "compared_at",
            "artifact_path",
            "executor_identity",
        }:
            if not self._strict_sha256(value.get(field)):
                raise CapabilityError("对照回执摘要无效", "invalid_comparison_receipt", 422)
        compared_at = value.get("compared_at")
        if value.get("executor_identity") != cat.COMPARISON_EXECUTOR_IDENTITY:
            raise CapabilityError("对照回执执行器无效", "invalid_comparison_receipt", 422)
        try:
            timestamp = datetime.strptime(compared_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        except (TypeError, ValueError) as exc:
            raise CapabilityError("对照回执时间无效", "invalid_comparison_receipt", 422) from exc
        if timestamp.timestamp() > time.time() + 300:
            raise CapabilityError("对照回执时间无效", "invalid_comparison_receipt", 422)
        unsigned = {key: value[key] for key in sorted(cat.COMPARISON_RECEIPT_FIELDS)}
        receipt_sha256 = hashlib.sha256(
            json.dumps(unsigned, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        if value["receipt_sha256"] != receipt_sha256:
            raise CapabilityError("对照回执校验失败", "invalid_comparison_receipt", 422)
        return {**unsigned, "receipt_sha256": receipt_sha256}

    def record_comparison_receipt(self, value):
        """Persist a host-registrar-authenticated macOS Wind/Excel comparison."""
        cat = _facade()
        receipt = self._verify_comparison_evidence(value)
        key = self._receipt_key(receipt["skill_slug"], receipt["version"])
        existing = self.data["comparison_receipts"].get(key)
        if existing is not None and existing != receipt:
            raise CapabilityError("对照回执不可覆盖", "comparison_receipt_conflict", 409)
        self.data["comparison_receipts"][key] = receipt
        self.save()
        cat.log.info(
            "capability_comparison_receipt_recorded",
            capability_id=receipt["skill_slug"],
            version=receipt["version"],
        )
        return copy.deepcopy(receipt)

    def comparison_receipt(self, cid, version=None):
        row = self.row(cid)
        target = row["version"] if version is None else version
        value = self.data["comparison_receipts"].get(self._receipt_key(cid, target))
        return None if value is None else copy.deepcopy(value)

    def _require_comparison_receipt(self, cid, version):
        cat = _facade()
        if cid not in cat.RECEIPT_GATED_SKILLS:
            return
        value = self.comparison_receipt(cid, version)
        if value is None:
            raise CapabilityError(
                "缺少已验证的 macOS Wind/Excel 对照回执",
                "comparison_receipt_required",
                409,
            )
        self._validate_comparison_receipt(value)
        current = self._verify_comparison_evidence(
            self.data_root / value["artifact_path"], changed=True
        )
        if current != value:
            raise CapabilityError("对照证据已改变", "comparison_evidence_changed", 409)
