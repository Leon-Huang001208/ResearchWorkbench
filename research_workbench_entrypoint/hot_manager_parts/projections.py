"""Read-only status, sources, projections, brief exports, and periodic report readers."""

from __future__ import annotations

import base64
import hashlib
import logging
import re
import time
from uuid import UUID

from ..hot import HotError

log = logging.getLogger("research_workbench_entrypoint.hot_manager")


class HotProjectionsMixin:
    """Read-only projection queries and bounded artifact/brief readers."""

    def status(self) -> dict:
        state = self._state()
        if state is None:
            return {"state": "stopped"}
        value = self._rpc(state["port"], state["owner"], self._secret("rpc-reader"), "status")
        if not isinstance(value, dict):
            raise HotError("hot_rpc_invalid")
        return {"state": "initialized", "pid": state["pid"], **value}

    def sources(self) -> list:
        """Read source coverage without scheduling or launching collection."""
        state = self._state()
        if state is None:
            raise HotError("hot_service_stopped")
        value = self._rpc(state["port"], state["owner"], self._secret("rpc-reader"), "sources")
        if not isinstance(value, list):
            raise HotError("hot_rpc_invalid")
        return value

    def _read_projection(self, operation: str, params: dict) -> dict:
        if operation not in (
            "channels",
            "events.list",
            "event.detail",
            "brief.list",
            "follow.list",
            "periodic.list",
            "periodic.runs",
        ):
            raise HotError("hot_projection_operation_invalid")
        state = self._state()
        if state is None:
            raise HotError("hot_service_stopped")
        value = self._rpc(
            state["port"], state["owner"], self._secret("rpc-reader"), operation, params
        )
        list_key = "reports" if operation == "event.detail" else "items"
        if (
            not isinstance(value, dict)
            or not isinstance(value.get("cutoff"), str)
            or not isinstance(value.get(list_key), list)
        ):
            raise HotError("hot_rpc_invalid")
        log.info("hot_projection_read")
        return value

    def channels(self, cutoff: str | None = None) -> dict:
        return self._read_projection("channels", {"cutoff": cutoff} if cutoff else {})

    def events(self, filters: dict | None = None) -> dict:
        return self._read_projection("events.list", filters or {})

    def event_detail(
        self,
        event_id: str,
        cutoff: str | None = None,
        report_offset: int = 0,
        report_limit: int = 20,
    ) -> dict:
        params = {"eventId": event_id, "reportOffset": report_offset, "reportLimit": report_limit}
        if cutoff:
            params["cutoff"] = cutoff
        return self._read_projection("event.detail", params)

    @staticmethod
    def _brief_id(value):
        if not isinstance(value, str) or not re.fullmatch(
            r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value
        ):
            raise HotError("hot_brief_identity_invalid")
        return str(UUID(value))

    def briefs(self, filters: dict | None = None) -> dict:
        return self._read_projection("brief.list", filters or {})

    def follows(self) -> dict:
        return self._read_projection("follow.list", {})

    def periodic_plans(self) -> dict:
        return self._read_projection("periodic.list", {})

    def periodic_runs(self, plan_id: str) -> dict:
        return self._read_projection("periodic.runs", {"planId": self._brief_id(plan_id)})

    def periodic_report(self, run_id: str) -> dict:
        """Read immutable one-shot bytes through bounded authenticated chunks."""
        run_id = self._brief_id(run_id)
        state = self._state()
        if state is None:
            raise HotError("hot_service_stopped")
        reader = self._secret("rpc-reader")
        first, data, offset = None, bytearray(), 0
        deadline = time.monotonic() + 20
        for _ in range(160):
            if time.monotonic() >= deadline:
                raise HotError("hot_periodic_report_deadline")
            value = self._rpc(
                state["port"],
                state["owner"],
                reader,
                "periodic.report",
                {"runId": run_id, "offset": offset},
            )
            if (
                not isinstance(value, dict)
                or value.get("runId") != run_id
                or value.get("format") != "docx"
                or value.get("offset") != offset
                or type(value.get("totalBytes")) is not int
                or not 1 <= value["totalBytes"] <= 5242880
                or not isinstance(value.get("data"), str)
                or len(value["data"]) > 43692
                or any(
                    not isinstance(value.get(key), str)
                    or not re.fullmatch(r"[a-f0-9]{64}", value[key])
                    for key in ("executionId", "inputHash", "artifactHash")
                )
            ):
                raise HotError("hot_rpc_invalid")
            if first is None:
                first = value
            if any(
                value.get(key) != first.get(key)
                for key in (
                    "executionId",
                    "briefId",
                    "briefVersion",
                    "inputHash",
                    "artifactHash",
                    "totalBytes",
                )
            ):
                raise HotError("hot_rpc_invalid")
            try:
                chunk = base64.b64decode(value["data"], validate=True)
            except ValueError:
                raise HotError("hot_rpc_invalid") from None
            if not 1 <= len(chunk) <= 32768:
                raise HotError("hot_rpc_invalid")
            data.extend(chunk)
            offset += len(chunk)
            if offset > first["totalBytes"] or value.get("nextOffset") != (
                None if offset == first["totalBytes"] else offset
            ):
                raise HotError("hot_rpc_invalid")
            if offset == first["totalBytes"]:
                if hashlib.sha256(data).hexdigest() != first["artifactHash"]:
                    raise HotError("hot_rpc_invalid")
                return {
                    **{
                        key: first[key]
                        for key in (
                            "runId",
                            "executionId",
                            "briefId",
                            "briefVersion",
                            "inputHash",
                            "artifactHash",
                        )
                    },
                    "data": bytes(data),
                }
        raise HotError("hot_periodic_report_limit")

    def _brief_read(self, brief_id: str, version: int | None, export: bool = False) -> dict:
        brief_id = self._brief_id(brief_id)
        if version is not None and (type(version) is not int or not 1 <= version <= 1000000):
            raise HotError("hot_brief_params_invalid")
        state = self._state()
        if state is None:
            raise HotError("hot_service_stopped")
        params = {"briefId": brief_id, **({"version": version} if version is not None else {})}
        reader = self._secret("rpc-reader")
        value = self._rpc(
            state["port"], state["owner"], reader, "brief.export" if export else "brief.get", params
        )
        if (
            not isinstance(value, dict)
            or value.get("briefId") != brief_id
            or type(value.get("version")) is not int
            or not 1 <= value["version"] <= 1000000
            or (version is not None and value["version"] != version)
            or not isinstance(value.get("contentHash"), str)
            or not re.fullmatch(r"[a-f0-9]{64}", value["contentHash"])
        ):
            raise HotError("hot_rpc_invalid")
        if export:
            first = value
            if (
                type(first.get("totalBytes")) is not int
                or not 0 <= first["totalBytes"] <= 4000000
                or not isinstance(first.get("textHash"), str)
                or not re.fullmatch(r"[a-f0-9]{64}", first["textHash"])
            ):
                raise HotError("hot_rpc_invalid")
            params["version"] = first["version"]
            data, offset = bytearray(), 0
            for _ in range(128):
                if (
                    not isinstance(value, dict)
                    or value.get("briefId") != brief_id
                    or value.get("version") != first["version"]
                    or value.get("contentHash") != first["contentHash"]
                    or value.get("textHash") != first["textHash"]
                    or value.get("totalBytes") != first["totalBytes"]
                    or value.get("offset") != offset
                    or value.get("format") != "markdown"
                    or not isinstance(value.get("text"), str)
                ):
                    raise HotError("hot_rpc_invalid")
                chunk = value["text"].encode()
                if len(chunk) > 32768 or (not chunk and offset < first["totalBytes"]):
                    raise HotError("hot_rpc_invalid")
                data.extend(chunk)
                offset += len(chunk)
                if offset > first["totalBytes"]:
                    raise HotError("hot_rpc_invalid")
                if offset == first["totalBytes"]:
                    if (
                        value.get("nextOffset") is not None
                        or hashlib.sha256(data).hexdigest() != first["textHash"]
                    ):
                        raise HotError("hot_rpc_invalid")
                    value = {**first, "text": data.decode(), "nextOffset": None}
                    break
                if type(value.get("nextOffset")) is not int or value["nextOffset"] != offset:
                    raise HotError("hot_rpc_invalid")
                value = self._rpc(
                    state["port"],
                    state["owner"],
                    reader,
                    "brief.export",
                    {**params, "offset": offset},
                )
            else:
                raise HotError("hot_rpc_invalid")
        elif (
            not isinstance(value.get("payload"), dict) or value["payload"].get("schemaVersion") != 1
        ):
            raise HotError("hot_rpc_invalid")
        log.info("hot_brief_read")
        return value

    def brief_detail(self, brief_id: str, version: int | None = None) -> dict:
        return self._brief_read(brief_id, version)

    def brief_export(self, brief_id: str, version: int | None = None) -> dict:
        return self._brief_read(brief_id, version, True)
