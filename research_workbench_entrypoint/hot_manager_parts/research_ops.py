"""Research evidence reconstruction, run lifecycle, model bridge, and brief creation."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import time
from typing import TypeGuard

from ..hot import HotError

log = logging.getLogger("research_workbench_entrypoint.hot_manager")


class HotResearchOpsMixin:
    """Research evidence transfer, run orchestration, model bridge, and brief creation."""

    def research_evidence(self, brief_id: str, version: int, material_ids: list[str]) -> dict:
        """Reconstruct exact immutable originals privately; never create a session or dispatch."""
        try:
            brief_id = self._brief_id(brief_id)
            if (
                type(version) is not int
                or not 1 <= version <= 1000000
                or not isinstance(material_ids, list)
                or not 1 <= len(material_ids) <= 20
            ):
                raise HotError("hot_research_selection_invalid")
            material_ids = sorted(self._brief_id(value) for value in material_ids)
            if len(set(material_ids)) != len(material_ids):
                raise HotError("hot_research_selection_invalid")
            state = self._state()
            if state is None:
                raise HotError("hot_service_stopped")
            reader = self._secret("rpc-reader")
            params = {"briefId": brief_id, "version": version, "materialIds": material_ids}
            deadline = time.monotonic() + 15
            saved = self._rpc(state["port"], state["owner"], reader, "research.evidence", params)
            if (
                not isinstance(saved, dict)
                or not isinstance(saved.get("manifestHash"), str)
                or not re.fullmatch(r"[a-f0-9]{64}", saved["manifestHash"])
                or type(saved.get("totalBytes")) is not int
                or not 0 < saved["totalBytes"] <= 700000
            ):
                raise HotError("hot_research_response_invalid")
            digest, manifest_size = saved["manifestHash"], saved["totalBytes"]
            manifest_data, offset = bytearray(), 0
            for _ in range(23):
                if time.monotonic() >= deadline:
                    raise HotError("hot_research_read_timeout")
                if (
                    not isinstance(saved, dict)
                    or saved.get("manifestHash") != digest
                    or saved.get("contentHash") != digest
                    or type(saved.get("offset")) is not int
                    or saved["offset"] != offset
                    or type(saved.get("totalBytes")) is not int
                    or saved["totalBytes"] != manifest_size
                    or not isinstance(saved.get("dataBase64"), str)
                    or len(saved["dataBase64"]) > 43692
                ):
                    raise HotError("hot_research_response_invalid")
                part = base64.b64decode(saved["dataBase64"], validate=True)
                if not 0 < len(part) <= 32768:
                    raise HotError("hot_research_response_invalid")
                manifest_data.extend(part)
                offset += len(part)
                if offset > manifest_size:
                    raise HotError("hot_research_response_invalid")
                if offset == manifest_size:
                    if (
                        saved.get("nextOffset") is not None
                        or hashlib.sha256(manifest_data).hexdigest() != digest
                    ):
                        raise HotError("hot_research_response_invalid")
                    break
                if type(saved.get("nextOffset")) is not int or saved["nextOffset"] != offset:
                    raise HotError("hot_research_response_invalid")
                saved = self._rpc(
                    state["port"],
                    state["owner"],
                    reader,
                    "research.evidence",
                    {**params, "offset": offset, "manifestHash": digest},
                )
            else:
                raise HotError("hot_research_response_invalid")
            manifest = json.loads(manifest_data)
            anchor = self.brief_detail(brief_id, version)
            if (
                not isinstance(manifest, dict)
                or type(manifest.get("schemaVersion")) is not int
                or manifest["schemaVersion"] != 1
                or manifest.get("instanceId") != state["owner"]["instanceId"]
                or manifest.get("briefId") != brief_id
                or type(manifest.get("version")) is not int
                or manifest["version"] != version
                or manifest.get("materialIds") != material_ids
                or not isinstance(manifest.get("briefContext"), dict)
                or manifest.get("briefContentHash") != anchor["contentHash"]
                or manifest["briefContext"] != anchor["payload"]
                or manifest.get("cutoff") != manifest["briefContext"].get("cutoff")
                or manifest.get("timezone") != manifest["briefContext"].get("timezone")
                or type(manifest.get("totalBytes")) is not int
                or not 0 <= manifest["totalBytes"] <= 32 * 1024 * 1024
                or not isinstance(manifest.get("objects"), list)
                or not 2 <= len(manifest["objects"]) <= 40
                or not isinstance(manifest.get("materials"), list)
            ):
                raise HotError("hot_research_response_invalid")
            descriptors = {}
            total = 0
            uuid = r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}"
            for item in manifest["objects"]:
                if (
                    not isinstance(item, dict)
                    or type(item.get("bytes")) is not int
                    or not 0 <= item["bytes"] <= 8 * 1024 * 1024
                    or not isinstance(item.get("key"), str)
                    or item["key"] in descriptors
                    or not isinstance(item.get("contentHash"), str)
                    or not re.fullmatch(r"[a-f0-9]{64}", item["contentHash"])
                ):
                    raise HotError("hot_research_response_invalid")
                key = item["key"]
                if re.fullmatch("raw:" + uuid, key):
                    filename, format_ = "raw-" + key[4:] + ".bin", "application/octet-stream"
                elif re.fullmatch("material:" + uuid + r":[1-9][0-9]{0,9}", key):
                    _, identity, revision = key.split(":")
                    filename, format_ = f"material-{identity}-r{revision}.json", "application/json"
                else:
                    raise HotError("hot_research_response_invalid")
                if item.get("filename") != filename or item.get("format") != format_:
                    raise HotError("hot_research_response_invalid")
                descriptors[key] = item
                total += item["bytes"]
            if total != manifest["totalBytes"] or len(manifest["materials"]) != len(material_ids):
                raise HotError("hot_research_response_invalid")
            selected = set()
            referenced = set()
            for item in manifest["materials"]:
                if (
                    not isinstance(item, dict)
                    or item.get("materialId") not in material_ids
                    or item["materialId"] in selected
                    or type(item.get("revision")) is not int
                    or item["revision"] < 1
                    or item.get("normalizedObject")
                    != f"material:{item['materialId']}:{item['revision']}"
                    or item.get("normalizedObject") not in descriptors
                    or item.get("rawObject") not in descriptors
                    or not item["rawObject"].startswith("raw:")
                ):
                    raise HotError("hot_research_response_invalid")
                selected.add(item["materialId"])
                referenced.update([item["normalizedObject"], item["rawObject"]])
            if selected != set(material_ids) or referenced != set(descriptors):
                raise HotError("hot_research_response_invalid")
            originals = {}
            for key, item in descriptors.items():
                data, offset = bytearray(), 0
                for _ in range(257):
                    if time.monotonic() >= deadline:
                        raise HotError("hot_research_read_timeout")
                    value = self._rpc(
                        state["port"],
                        state["owner"],
                        reader,
                        "research.original",
                        {**params, "objectKey": key, "manifestHash": digest, "offset": offset},
                    )
                    if (
                        not isinstance(value, dict)
                        or value.get("manifestHash") != digest
                        or value.get("objectKey") != key
                        or type(value.get("offset")) is not int
                        or value["offset"] != offset
                        or type(value.get("totalBytes")) is not int
                        or value["totalBytes"] != item["bytes"]
                        or value.get("contentHash") != item["contentHash"]
                        or not isinstance(value.get("dataBase64"), str)
                        or len(value["dataBase64"]) > 43692
                    ):
                        raise HotError("hot_research_response_invalid")
                    part = base64.b64decode(value["dataBase64"], validate=True)
                    if len(part) > 32768 or (not part and offset < item["bytes"]):
                        raise HotError("hot_research_response_invalid")
                    data.extend(part)
                    offset += len(part)
                    if offset > item["bytes"]:
                        raise HotError("hot_research_response_invalid")
                    if offset == item["bytes"]:
                        if (
                            value.get("nextOffset") is not None
                            or hashlib.sha256(data).hexdigest() != item["contentHash"]
                        ):
                            raise HotError("hot_research_response_invalid")
                        originals[key] = bytes(data)
                        break
                    if type(value.get("nextOffset")) is not int or value["nextOffset"] != offset:
                        raise HotError("hot_research_response_invalid")
                else:
                    raise HotError("hot_research_response_invalid")
            log.info("hot_research_evidence_received")
            return {
                "manifest": manifest,
                "manifestBytes": bytes(manifest_data),
                "manifestHash": digest,
                "objects": originals,
            }
        except HotError:
            log.warning("hot_research_evidence_rejected")
            raise
        except (OSError, ValueError, TypeError, KeyError):
            log.warning("hot_research_evidence_invalid")
            raise HotError("hot_research_response_invalid") from None

    def _valid_research_run(self, value: object, run_id: str) -> TypeGuard[dict]:
        if (
            not isinstance(value, dict)
            or value.get("runId") != run_id
            or type(value.get("revision")) is not int
            or value["revision"] < 1
            or value.get("state")
            not in {
                "prepared",
                "session_creating",
                "session_outcome_unknown",
                "session_ready",
                "snapshot_ready",
                "execution_starting",
                "execution_outcome_unknown",
                "running",
                "completed",
                "failed",
                "abandoned",
            }
            or value.get("targetMode") not in {"fingpt", "claw"}
            or not isinstance(value.get("evidenceManifestHash"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", value["evidenceManifestHash"])
            or not isinstance(value.get("materialIds"), list)
            or not 1 <= len(value["materialIds"]) <= 20
            or type(value.get("version")) is not int
            or value["version"] < 1
        ):
            return False
        try:
            for key in ["runId", "sessionId", "instanceId", "briefId", "requestId"]:
                self._brief_id(value[key])
            for identity in value["materialIds"]:
                self._brief_id(identity)
        except (HotError, KeyError):
            return False
        return True

    def research_run(self, run_id: str) -> dict:
        run_id = self._brief_id(run_id)
        state = self._state()
        if state is None:
            raise HotError("hot_service_stopped")
        value = self._rpc(
            state["port"],
            state["owner"],
            self._secret("rpc-reader"),
            "research.run",
            {"runId": run_id},
        )
        if (
            not self._valid_research_run(value, run_id)
            or value["instanceId"] != state["owner"]["instanceId"]
        ):
            raise HotError("hot_research_response_invalid")
        return value

    def research_model(self, operation: str, params: dict) -> dict:
        """Private Host bridge only; no credentials or caller-supplied costs are returned."""
        if operation not in {
            "reserve",
            "dispatch",
            "unknown",
            "cancel",
            "receipt",
        } or not isinstance(params, dict):
            raise HotError("hot_research_model_invalid")
        state = self._state()
        if state is None:
            raise HotError("hot_not_running")
        try:
            result = self._rpc(
                state["port"],
                state["owner"],
                self._secret("rpc-controller"),
                "research.model." + operation,
                params,
            )
            if not isinstance(result, dict) or result.get("state") not in {
                "reserved",
                "busy",
                "reused",
                "dispatching",
                "outcome_unknown",
                "cancelled",
                "received",
            }:
                raise HotError("hot_research_model_response_invalid")
            log.info(
                "hot_research_model_bridge",
                extra={"operation": operation, "state": result["state"]},
            )
            return result
        except HotError:
            log.warning("hot_research_model_bridge_failed")
            raise

    def prepare_research_run(self, params: dict, request_id: str) -> dict:
        required = {"runId", "briefId", "version", "materialIds", "targetMode"}
        if (
            not isinstance(params, dict)
            or set(params) != required
            or params.get("targetMode") not in {"fingpt", "claw"}
            or type(params.get("version")) is not int
            or not 1 <= params["version"] <= 1000000
            or not isinstance(params.get("materialIds"), list)
            or not 1 <= len(params["materialIds"]) <= 20
        ):
            raise HotError("hot_research_run_invalid")
        params = {
            **params,
            "runId": self._brief_id(params["runId"]),
            "briefId": self._brief_id(params["briefId"]),
            "materialIds": sorted(self._brief_id(value) for value in params["materialIds"]),
        }
        if len(set(params["materialIds"])) != len(params["materialIds"]):
            raise HotError("hot_research_run_invalid")
        return self._control_projection(
            "research.prepare",
            params,
            request_id,
            lambda value, request: self._valid_research_run(value, params["runId"])
            and value["requestId"] == request,
        )

    def advance_research_run(self, params: dict, request_id: str) -> dict:
        if (
            not isinstance(params, dict)
            or not {"runId", "expectedRevision", "state"} <= params.keys()
            or set(params)
            - {
                "runId",
                "expectedRevision",
                "state",
                "datasetId",
                "datasetManifestHash",
                "deliveryKey",
                "reportRunId",
                "errorCode",
            }
            or type(params["expectedRevision"]) is not int
            or params["expectedRevision"] < 1
        ):
            raise HotError("hot_research_run_invalid")
        params = {**params, "runId": self._brief_id(params["runId"])}
        return self._control_projection(
            "research.advance",
            params,
            request_id,
            lambda value, request: self._valid_research_run(value, params["runId"])
            and value["revision"] == params["expectedRevision"] + 1
            and value["state"] == params["state"],
        )

    def create_brief(self, params: dict, request_id: str | None = None) -> dict:
        required = {"briefId", "expectedVersion", "eventIds", "channelId", "cutoff"}
        if (
            not isinstance(params, dict)
            or not required <= params.keys()
            or set(params) - required - {"from", "to", "timezone"}
        ):
            raise HotError("hot_brief_params_invalid")
        params = dict(params)
        params["briefId"] = self._brief_id(params["briefId"])
        if (
            type(params["expectedVersion"]) is not int
            or not 0 <= params["expectedVersion"] < 1000000
            or not isinstance(params["eventIds"], list)
            or not 1 <= len(params["eventIds"]) <= 20
            or not isinstance(params["channelId"], str)
            or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", params["channelId"])
            or any(
                not isinstance(params[key], str) or not params[key] or len(params[key]) > 100
                for key in {"cutoff", "from", "to", "timezone"} & params.keys()
            )
        ):
            raise HotError("hot_brief_params_invalid")
        params["eventIds"] = [self._brief_id(value) for value in params["eventIds"]]
        if len(set(params["eventIds"])) != len(params["eventIds"]):
            raise HotError("hot_brief_params_invalid")

        def receipt(value, request):
            return (
                isinstance(value, dict)
                and value.get("briefId") == params["briefId"]
                and type(value.get("version")) is int
                and value["version"] == params["expectedVersion"] + 1
                and value.get("requestId") == request
                and isinstance(value.get("contentHash"), str)
                and re.fullmatch(r"[a-f0-9]{64}", value["contentHash"])
                and isinstance(value.get("createdAt"), str)
            )

        return self._control_projection("brief.create", params, request_id, receipt)
