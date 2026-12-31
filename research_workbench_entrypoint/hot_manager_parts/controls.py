"""Authenticated controller mutation RPCs: channels, events, follows, periodic plans, sources."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, date, datetime
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..hot import HotError

log = logging.getLogger("research_workbench_entrypoint.hot_manager")


class HotControlsMixin:
    """Controller-authenticated configuration and correction mutations."""

    def _control_projection(
        self, operation: str, params: dict, request_id: str | None, valid_receipt
    ) -> dict:
        if operation not in (
            "channel.configure",
            "event.correct",
            "brief.create",
            "research.prepare",
            "research.advance",
            "follow.configure",
            "periodic.configure",
        ):
            raise HotError("hot_control_operation_invalid")
        if request_id is not None and (
            not isinstance(request_id, str)
            or not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", request_id)
        ):
            raise HotError("hot_control_request_invalid")
        try:
            if len(json.dumps(params, ensure_ascii=False, allow_nan=False).encode()) > 48000:
                raise HotError("hot_control_request_limit")
        except (ValueError, TypeError):
            raise HotError("hot_control_request_invalid") from None
        request_id = str(UUID(request_id)) if request_id else str(uuid4())
        if self._state() is None:
            raise HotError("hot_service_stopped")
        with self._lock():
            state = self._state()
            if state is None:
                raise HotError("hot_service_stopped")
            try:
                value = self._rpc(
                    state["port"],
                    state["owner"],
                    self._secret("rpc-controller"),
                    operation,
                    params,
                    request_id,
                )
                valid = valid_receipt(value, request_id)
            except HotError as error:
                if str(error) not in (
                    "hot_rpc_unavailable",
                    "hot_rpc_timeout",
                    "hot_rpc_incomplete",
                    "hot_rpc_response_untrusted",
                    "hot_owner_stale",
                ):
                    raise
                valid = False
            except (KeyError, TypeError, ValueError):
                valid = False
            if not valid or not isinstance(value, dict):
                log.warning("hot_control_outcome_unknown")
                return {
                    "state": "outcome_unknown",
                    "code": "hot_control_outcome_unknown",
                    "operation": operation,
                    "requestId": request_id,
                }
            log.info("hot_control_saved")
            return {**value, "requestId": request_id}

    def configure_periodic_plan(self, params: dict, request_id: str | None = None) -> dict:
        fields = {
            "name",
            "channelId",
            "enabled",
            "firstRunAt",
            "intervalSeconds",
            "windowSeconds",
            "maxEvents",
            "timezone",
            "sort",
        }
        if not isinstance(params, dict) or set(params) != {
            "planId",
            "expectedVersion",
            "config",
            "reason",
        }:
            raise HotError("hot_periodic_request_invalid")
        params = dict(params)
        params["planId"] = self._brief_id(params["planId"])
        config = params["config"]
        if (
            type(params["expectedVersion"]) is not int
            or not 0 <= params["expectedVersion"] < 1000000
            or not isinstance(params["reason"], str)
            or not params["reason"].strip()
            or len(params["reason"]) > 1000
            or not isinstance(config, dict)
            or set(config) != fields
        ):
            raise HotError("hot_periodic_request_invalid")
        config = dict(config)
        for key, maximum in [
            ("name", 120),
            ("channelId", 48),
            ("firstRunAt", 100),
            ("timezone", 80),
            ("sort", 20),
        ]:
            if (
                not isinstance(config[key], str)
                or not config[key].strip()
                or len(config[key]) > maximum
            ):
                raise HotError("hot_periodic_config_invalid")
        if (
            type(config["enabled"]) is not bool
            or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", config["channelId"])
            or config["sort"] not in {"importance", "heat", "recent"}
            or any(
                type(config[key]) is not int or not low <= config[key] <= high
                for key, low, high in [
                    ("intervalSeconds", 60, 604800),
                    ("windowSeconds", 60, 31622400),
                    ("maxEvents", 1, 20),
                ]
            )
        ):
            raise HotError("hot_periodic_config_invalid")
        try:
            if not re.fullmatch(
                r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,3})?(?:Z|[+-]\d\d:\d\d)",
                config["firstRunAt"],
            ):
                raise ValueError()
            offset = re.search(r"[+-](\d{2}):(\d{2})$", config["firstRunAt"])
            if offset and (int(offset[1]) > 23 or int(offset[2]) > 59):
                raise ValueError()
            config["firstRunAt"] = (
                datetime.fromisoformat(config["firstRunAt"])
                .astimezone(UTC)
                .isoformat(timespec="milliseconds")
                .replace("+00:00", "Z")
            )
            ZoneInfo(config["timezone"])
        except (ValueError, OverflowError, ZoneInfoNotFoundError):
            raise HotError("hot_periodic_config_invalid") from None
        if params["expectedVersion"] == 0 and config["enabled"]:
            raise HotError("hot_periodic_enable_required")
        params["config"] = config

        def receipt(value, request):
            return (
                isinstance(value, dict)
                and value.get("planId") == params["planId"]
                and type(value.get("version")) is int
                and value["version"] == params["expectedVersion"] + 1
                and value.get("requestId") == request
                and value.get("config") == config
                and isinstance(value.get("nextDueAt"), str)
            )

        return self._control_projection("periodic.configure", params, request_id, receipt)

    def configure_follow(self, params: dict, request_id: str | None = None) -> dict:
        if not isinstance(params, dict) or set(params) != {
            "followId",
            "expectedVersion",
            "config",
            "reason",
        }:
            raise HotError("hot_follow_request_invalid")
        params = dict(params)
        params["followId"] = self._brief_id(params["followId"])
        config = params["config"]
        if (
            type(params["expectedVersion"]) is not int
            or not 0 <= params["expectedVersion"] < 1000000
            or not isinstance(config, dict)
            or set(config) != {"kind", "target", "name", "enabled"}
            or not isinstance(config["kind"], str)
            or config["kind"] not in {"channel", "event", "keyword", "institution", "asset"}
            or type(config["enabled"]) is not bool
            or any(
                not isinstance(value, str) or not value.strip() or len(value) > limit
                for value, limit in [
                    (params["reason"], 1000),
                    (config["target"], 200),
                    (config["name"], 120),
                ]
            )
        ):
            raise HotError("hot_follow_request_invalid")
        config = dict(config)
        if config["kind"] == "event":
            config["target"] = self._brief_id(config["target"])
        if config["kind"] == "channel" and not re.fullmatch(
            r"[a-z][a-z0-9_-]{0,47}", config["target"]
        ):
            raise HotError("hot_follow_request_invalid")
        params["config"] = config

        def receipt(value, request):
            return (
                isinstance(value, dict)
                and value.get("followId") == params["followId"]
                and type(value.get("version")) is int
                and value["version"] == params["expectedVersion"] + 1
                and value.get("requestId") == request
                and value.get("config") == config
            )

        return self._control_projection("follow.configure", params, request_id, receipt)

    def configure_channel(
        self, channel_id: str, expected_version: int, config: dict, request_id: str | None = None
    ) -> dict:
        if (
            not isinstance(channel_id, str)
            or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", channel_id)
            or type(expected_version) is not int
            or not 0 <= expected_version <= 1000000
            or not isinstance(config, dict)
        ):
            raise HotError("hot_channel_request_invalid")

        def text(value, maximum):
            return isinstance(value, str) and bool(value.strip()) and len(value) <= maximum

        if set(config) - {"name", "topics", "sourceIds", "importanceRules", "rules"} or not text(
            config.get("name"), 100
        ):
            raise HotError("hot_channel_request_invalid")
        for field in ("topics", "sourceIds", "importanceRules"):
            if (
                not isinstance(config.get(field), list)
                or len(config[field]) > 50
                or any(not text(item, 500) for item in config[field])
            ):
                raise HotError("hot_channel_request_invalid")
        if "rules" in config:
            if not isinstance(config["rules"], list) or len(config["rules"]) > 30:
                raise HotError("hot_channel_request_invalid")
            seen = set()
            for rule in config["rules"]:
                if (
                    not isinstance(rule, dict)
                    or set(rule) - {"id", "keywords", "requireOfficial", "relevance", "importance"}
                    or not isinstance(rule.get("id"), str)
                    or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", rule["id"])
                    or rule["id"] in seen
                ):
                    raise HotError("hot_channel_request_invalid")
                seen.add(rule["id"])
                if (
                    not isinstance(rule.get("keywords"), list)
                    or not 1 <= len(rule["keywords"]) <= 20
                    or any(not text(item, 80) for item in rule["keywords"])
                    or ("requireOfficial" in rule and type(rule["requireOfficial"]) is not bool)
                ):
                    raise HotError("hot_channel_request_invalid")
                if any(
                    type(rule.get(field)) is not int or not 0 <= rule[field] <= 100
                    for field in ("relevance", "importance")
                ):
                    raise HotError("hot_channel_request_invalid")

        def receipt(value, request):
            return (
                isinstance(value, dict)
                and value.get("channelId") == channel_id
                and type(value.get("version")) is int
                and value["version"] == expected_version + 1
                and value.get("requestId") == request
                and value.get("config") == config
            )

        return self._control_projection(
            "channel.configure",
            {"channelId": channel_id, "expectedVersion": expected_version, "config": config},
            request_id,
            receipt,
        )

    def correct_event(self, change: dict, reason: str, request_id: str | None = None) -> dict:
        fields = {
            "title": {"title"},
            "merge": {"target", "targetExpected"},
            "split": {"materialIds", "title"},
            "reassign": {"target", "targetExpected", "materialIds"},
            "channels": {"channelIds"},
            "times": {"occurred", "effective"},
        }

        def uuid_value(value):
            if not isinstance(value, str) or not re.fullmatch(
                r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", value
            ):
                raise HotError("hot_event_correction_invalid")
            return str(UUID(value))

        if (
            not isinstance(change, dict)
            or not isinstance(change.get("type"), str)
            or change["type"] not in fields
            or set(change) != fields[change["type"]] | {"id", "expected", "type"}
            or not isinstance(reason, str)
            or not reason.strip()
            or len(reason) > 2000
        ):
            raise HotError("hot_event_correction_invalid")
        change = dict(change)
        if change["type"] == "times":
            for field in ("occurred", "effective"):
                value = change[field]
                if value is None:
                    continue
                try:
                    if (
                        not isinstance(value, dict)
                        or set(value) != {"value", "precision", "timezone", "evidence"}
                        or not isinstance(value["timezone"], str)
                        or len(value["timezone"]) > 100
                    ):
                        raise ValueError()
                    ZoneInfo(value["timezone"])
                    if value["precision"] == "day":
                        if (
                            not isinstance(value["value"], str)
                            or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value["value"])
                            or date.fromisoformat(value["value"]).isoformat() != value["value"]
                        ):
                            raise ValueError()
                    elif value["precision"] == "instant":
                        if (
                            not isinstance(value["value"], str)
                            or not re.fullmatch(
                                r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", value["value"]
                            )
                            or datetime.fromisoformat(value["value"])
                            .astimezone(UTC)
                            .isoformat(timespec="milliseconds")
                            .replace("+00:00", "Z")
                            != value["value"]
                        ):
                            raise ValueError()
                    else:
                        raise ValueError()
                    ref = value["evidence"]
                    if (
                        not isinstance(ref, dict)
                        or set(ref) != {"id", "revision", "quote"}
                        or type(ref["revision"]) is not int
                        or not 1 <= ref["revision"] <= 1000000
                        or not isinstance(ref["quote"], str)
                        or not ref["quote"].strip()
                        or len(ref["quote"]) > 1000
                    ):
                        raise ValueError()
                    change[field] = {**value, "evidence": {**ref, "id": uuid_value(ref["id"])}}
                except (ValueError, TypeError, KeyError, ZoneInfoNotFoundError):
                    log.warning("hot_event_time_rejected")
                    raise HotError("hot_event_time_invalid") from None
        change["id"] = uuid_value(change["id"])
        if type(change["expected"]) is not int or not 0 <= change["expected"] <= 1000000:
            raise HotError("hot_event_correction_invalid")
        if "target" in change:
            change["target"] = uuid_value(change["target"])
            if (
                type(change["targetExpected"]) is not int
                or not 0 <= change["targetExpected"] <= 1000000
            ):
                raise HotError("hot_event_correction_invalid")
            if change["target"] == change["id"]:
                raise HotError("hot_event_correction_invalid")
        if "title" in change and (
            not isinstance(change["title"], str)
            or not change["title"].strip()
            or len(change["title"]) > 500
        ):
            raise HotError("hot_event_correction_invalid")
        if "materialIds" in change:
            if (
                not isinstance(change["materialIds"], list)
                or not 1 <= len(change["materialIds"]) <= 200
            ):
                raise HotError("hot_event_correction_invalid")
            change["materialIds"] = sorted(uuid_value(item) for item in change["materialIds"])
            if len(set(change["materialIds"])) != len(change["materialIds"]):
                raise HotError("hot_event_correction_invalid")
        if "channelIds" in change:
            if (
                not isinstance(change["channelIds"], list)
                or len(change["channelIds"]) > 50
                or any(
                    not isinstance(item, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", item)
                    for item in change["channelIds"]
                )
                or len(set(change["channelIds"])) != len(change["channelIds"])
            ):
                raise HotError("hot_event_correction_invalid")
            change["channelIds"] = sorted(change["channelIds"])

        def material_refs(value):
            if not isinstance(value, list):
                return None
            refs = set()
            for item in value:
                if (
                    not isinstance(item, dict)
                    or not isinstance(item.get("id"), str)
                    or not re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", item["id"])
                    or type(item.get("revision")) is not int
                    or item["revision"] < 1
                    or item.get("relation") not in ("same_occurrence", "composite")
                ):
                    return None
                refs.add((item["id"], item["revision"], item["relation"]))
            return refs

        def receipt(value, _request):
            if not isinstance(value, dict) or not isinstance(value.get("source"), dict):
                return False
            source = value["source"]
            if (
                source.get("id") != change["id"]
                or type(source.get("revision")) is not int
                or source["revision"] != change["expected"] + 1
                or not isinstance(source.get("snapshot"), dict)
            ):
                return False
            snapshot = source["snapshot"]
            if snapshot.get("state") != ("merged" if change["type"] == "merge" else "active"):
                return False
            manual = snapshot.get("manual")
            if change["type"] == "times":
                return (
                    isinstance(manual, dict)
                    and manual.get("times") is True
                    and snapshot.get("dateEvidence")
                    == {"occurred": change["occurred"], "effective": change["effective"]}
                    and all(
                        snapshot.get(field) == (change[key]["value"] if change[key] else None)
                        for key, field in (("occurred", "occurredAt"), ("effective", "effectiveAt"))
                    )
                )
            if change["type"] == "title":
                return (
                    snapshot.get("title") == change["title"]
                    and isinstance(manual, dict)
                    and manual.get("title") is True
                )
            if change["type"] == "channels":
                return isinstance(manual, dict) and manual.get("channels") == change["channelIds"]
            if change["type"] in ("merge", "reassign", "split"):
                target = value.get("target")
                if (
                    not isinstance(target, dict)
                    or not isinstance(target.get("snapshot"), dict)
                    or target["snapshot"].get("state") != "active"
                ):
                    return False
                target_snapshot = target["snapshot"]
                target_manual = target_snapshot.get("manual")
                source_refs, target_refs = material_refs(snapshot.get("materials")), material_refs(
                    target_snapshot.get("materials")
                )
                protected = (
                    material_refs(target_manual.get("protected"))
                    if isinstance(target_manual, dict)
                    else None
                )
                if source_refs is None or target_refs is None or protected is None:
                    return False
                if change["type"] == "merge":
                    if (
                        snapshot.get("canonicalId") != change["target"]
                        or not source_refs <= target_refs
                        or not source_refs <= protected
                    ):
                        return False
                else:
                    moved = set(change["materialIds"])
                    target_moved = {ref for ref in target_refs if ref[0] in moved}
                    if (
                        any(ref[0] in moved for ref in source_refs)
                        or {ref[0] for ref in target_moved} != moved
                        or not target_moved <= protected
                        or not isinstance(manual, dict)
                        or not isinstance(manual.get("excluded"), list)
                        or not moved <= set(manual["excluded"])
                    ):
                        return False
                if change["type"] == "split":
                    target_id = target.get("id")
                    return (
                        isinstance(target_id, str)
                        and re.fullmatch(
                            r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", target_id
                        )
                        is not None
                        and type(target.get("revision")) is int
                        and target["revision"] == 1
                        and target_snapshot.get("title") == change["title"]
                        and target_manual.get("title") is True
                    )
                return (
                    target.get("id") == change["target"]
                    and type(target.get("revision")) is int
                    and target["revision"] == change["targetExpected"] + 1
                )
            return True

        return self._control_projection(
            "event.correct", {"change": change, "reason": reason}, request_id, receipt
        )

    def configure_source(
        self,
        source: str,
        revision: str,
        enabled: bool | None = None,
        frequency: int | None = None,
        request_id: str | None = None,
        use_catalog: bool = False,
        reason: str | None = None,
    ) -> dict:
        """Conditional source control; the reader key never authorizes this operation."""
        with self._lock():
            state = self._state()
            if state is None:
                raise HotError("hot_service_stopped")
            if not re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", source) or not re.fullmatch(
                r"[0-9]{1,18}", revision
            ):
                raise HotError("hot_source_config_invalid")
            if enabled is not None and type(enabled) is not bool:
                raise HotError("hot_source_config_invalid")
            if (
                type(use_catalog) is not bool
                or (
                    use_catalog
                    and (not isinstance(reason, str) or not reason.strip() or len(reason) > 1000)
                )
                or (not use_catalog and reason is not None)
            ):
                raise HotError("hot_source_config_invalid")
            if frequency is not None and (
                type(frequency) is not int or frequency != 0 and not 60 <= frequency <= 86400
            ):
                raise HotError("hot_source_config_invalid")
            if request_id is not None and not re.fullmatch(
                r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", request_id
            ):
                raise HotError("hot_source_request_invalid")
            params: dict[str, str | int | bool | None] = {
                "sourceId": source,
                "expectedRevision": revision,
            }
            if enabled is not None:
                params["enabled"] = enabled
            if frequency is not None:
                params["frequencySeconds"] = None if frequency == 0 else frequency
            if use_catalog:
                params.update(useCatalog=True, reason=reason)
            if len(params) == 2:
                raise HotError("hot_source_config_invalid")
            request_id = request_id or str(uuid4())
            request_id = str(UUID(request_id))
            try:
                value = self._rpc(
                    state["port"],
                    state["owner"],
                    self._secret("rpc-controller"),
                    "source.configure",
                    params,
                    request_id,
                )
            except HotError as error:
                if str(error) not in (
                    "hot_rpc_unavailable",
                    "hot_rpc_timeout",
                    "hot_rpc_incomplete",
                    "hot_rpc_response_untrusted",
                    "hot_owner_stale",
                ):
                    raise
                log.warning("hot_source_control_outcome_unknown")
                return {
                    "state": "outcome_unknown",
                    "code": "hot_source_control_outcome_unknown",
                    "sourceId": source,
                    "requestId": request_id,
                }
            if (
                not isinstance(value, dict)
                or value.get("sourceId") != source
                or value.get("requestId") != request_id
                or type(value.get("enabled")) is not bool
                or value.get("revision") != str(int(revision) + 1)
                or "frequencySeconds" not in value
                or (
                    value["frequencySeconds"] is not None
                    and (
                        type(value["frequencySeconds"]) is not int
                        or not 60 <= value["frequencySeconds"] <= 86400
                    )
                )
            ):
                log.warning("hot_source_control_outcome_unknown")
                return {
                    "state": "outcome_unknown",
                    "code": "hot_source_control_outcome_unknown",
                    "sourceId": source,
                    "requestId": request_id,
                }
            if use_catalog:
                activation = value.get("catalogActivation")
                if (
                    not isinstance(activation, dict)
                    or activation.get("adapter") != "public_feed"
                    or activation.get("catalogId") != source
                    or activation.get("reason") != reason
                    or any(
                        not isinstance(activation.get(key), str)
                        or not re.fullmatch(r"[a-f0-9]{64}", activation[key])
                        for key in ("previousConfigSha256", "configSha256")
                    )
                ):
                    log.warning("hot_source_control_outcome_unknown")
                    return {
                        "state": "outcome_unknown",
                        "code": "hot_source_control_outcome_unknown",
                        "sourceId": source,
                        "requestId": request_id,
                    }
            log.info("hot_source_configuration_saved")
            return value
