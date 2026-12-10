"""Bounded session evidence/report projections; DSH and file bytes remain authoritative."""

import hashlib
import json
import logging
import re
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from .research_business_evidence import business_lineage_issues
from .research_calculations import CalculationError, observe_calculations
from .research_quality import assess_quality
from .resources.research_report import (
    audit_descriptors,
    canonical_source,
    required_report_formats,
    source_id,
    validate_payload,
    verify_rendered_artifact,
)
from .resources.research_report_calculations import derive_business_observations
from .resources.research_report_plan import (
    audit_content,
    required_body_target,
    verify_system_report,
)
from .store import StoreError

log = logging.getLogger(__name__)


def evidence_index(files, datasets, activities):
    sources = {}
    for item in files:
        if item.get("kind") == "inputs":
            key = "file:" + item["id"]
            sources[key] = {
                "id": key,
                "title": item["name"],
                "state": "available",
                "file_id": item["id"],
            }
    for item in datasets:
        key = "dataset:" + str(item.get("id", ""))
        sources[key] = {
            "id": key,
            "title": item.get("name", key),
            "state": item.get("status", "unknown"),
            "as_of": item.get("as_of"),
            "dataset_id": item.get("id"),
        }
        if item.get("snapshot_kind") == "mcp_evidence":
            sources[key]["admission"] = item.get(
                "admission", {"status": "clue", "report_admitted": False}
            )
    for activity in activities:
        if (
            activity.get("title")
            not in {
                "web_search",
                "search_research_reports",
                "search_announcements",
                "get_financial_news",
                "search_wechat_articles",
                "get_intel_feed",
                "datahub_search_web",
                "datahub_search_research",
            }
            or activity.get("status") != "completed"
        ):
            continue
        detail = activity.get("detail", "")
        if not isinstance(detail, str) or len(detail) > 200000:
            continue
        try:
            result = json.loads(detail)
        except (ValueError, TypeError, RecursionError):
            # Native DSH web_search renders its real identities as Markdown,
            # rather than JSON. Only its explicit Sources list is an identity
            # channel; ordinary result prose never becomes observed page text.
            if "Sources:\n" not in detail:
                log.info("research_search_shape_unavailable")
                continue
            result = []
            for line in detail.split("Sources:\n", 1)[1].splitlines()[:201]:
                match = re.fullmatch(
                    r"[-*] \[([^\n]{1,1000}?)\]\((https?://[^\s]{1,4000}?)\)", line
                )
                if not match:
                    break
                result.append({"title": match[1], "url": match[2]})
        pending, inspected = [result], 0
        while pending and inspected < 1000 and len(sources) < 300:
            row = pending.pop()
            inspected += 1
            if isinstance(row, list):
                pending.extend(row[:200])
            elif isinstance(row, dict):
                url = row.get("url")
                if isinstance(url, str) and len(url) <= 4000 and not any(ord(c) < 33 for c in url):
                    try:
                        parts = urlsplit(url)
                        safe = (
                            parts.scheme in {"http", "https"}
                            and parts.hostname
                            and not parts.username
                            and not parts.password
                        )
                    except ValueError:
                        safe = False
                    if safe:
                        key = source_id(url)
                        sources[key] = {
                            "id": key,
                            "title": str(row.get("title", url))[:1000],
                            "url": url,
                            "state": "search_summary",
                            "call_id": activity.get("id"),
                            "as_of": row.get("publishedAt"),
                            "excerpt": str(row.get("snippet", ""))[:10000],
                        }
                pending.extend(v for v in row.values() if isinstance(v, (dict, list)))
    return list(sources.values())[:300]


def report_projection(
    store, sid, files, sources, task_id, delivery=None, contract=None, observations=None
):
    named_candidates = [
        f for f in files if f.get("kind") == "outputs" and f.get("name") == "research-report.json"
    ]
    paths = store.session(sid).get("files", {})
    current_path = str(Path("outputs") / "research-report.json")
    candidates = [f for f in named_candidates if paths.get(f.get("id")) == current_path]
    identity_issue = (
        "report_identity_noncanonical" if not candidates else "report_identity_ambiguous"
    )
    if not named_candidates:
        if contract is not None:
            assessment = assess_quality(contract, None, sources, observations)
            return {
                "quality": assessment["status"],
                "issues": assessment["issues"],
                "assessment": assessment,
                "file_state": "missing",
            }
        return None
    if len(candidates) != 1:
        log.warning("research_report_identity_unconfirmed issue=%s", identity_issue)
        if contract is not None:
            assessment = {
                "status": "invalid",
                "issues": [identity_issue],
                "coverage": [],
            }
            return {
                "quality": "invalid",
                "issues": assessment["issues"],
                "assessment": assessment,
                "file_state": "invalid",
            }
        return {"quality": "invalid", "issues": [identity_issue]}
    try:
        stream, _ = store.open_file(sid, candidates[0]["id"])
        with stream:
            raw = stream.read(2_000_001)
        if len(raw) > 2_000_000:
            raise ValueError("report_size")
        payload = validate_payload(json.loads(raw))
        payload.pop("calculation_observations", None)
        payload.pop("business_observations", None)
        payload.pop("evidence_context", None)
        if not task_id or payload["task_id"] != task_id:
            if contract is not None:
                assessment = assess_quality(contract, None, sources, observations)
                assessment["issues"].append("previous_task_report")
                return {
                    "quality": assessment["status"],
                    "issues": assessment["issues"],
                    "assessment": assessment,
                    "file_state": "missing",
                    "prior_task_id": payload["task_id"],
                }
            return {"quality": "stale", "issues": ["report_task_mismatch"]}
        calculation_observations = []
        business_calculation_observations = []
        current_key = store.session(sid).get("delivery_key", "")
        frozen_receipt = store.data.get("receipts", {}).get(f"{sid}:{current_key}", {})
        from .scenario_method_sources import company_calculation_policy

        calculation_policy = company_calculation_policy(store, sid, contract)
        binding_required = frozen_receipt.get("report_binding_policy") == "bound-analysis-v1"
        if "system_plan" in payload:
            if contract is None:
                raise ValueError("research_report_system_contract_missing")
            context = {
                "task_id": contract["task_id"],
                "contract_sha256": contract["sha256"],
                "as_of": contract["as_of"],
                "requirement_ids": [r["id"] for r in contract["requirements"]],
            }
            if calculation_policy is not None:
                context["calculation_policy"] = calculation_policy
            target = required_body_target(contract)
            if target is not None:
                context["body_target"] = target
            bundle = {
                "task_id": contract["task_id"],
                "contract_sha256": contract["sha256"],
                "sources": [canonical_source(sources, s["id"]) for s in payload["sources"]],
                "observations": [
                    r
                    for r in observations or []
                    if r.get("kind") in {"business_numeric", "business_quote"}
                ],
            }
            verify_system_report(payload, bundle, context)
            for attachment in audit_descriptors(payload):
                owned = [
                    f
                    for f in files
                    if f.get("kind") == "outputs" and f["name"] == attachment["name"]
                ]
                if len(owned) != 1:
                    raise ValueError("research_report_audit_missing")
                stream, _ = store.open_file(sid, owned[0]["id"])
                with stream:
                    body = stream.read(2_000_001)
                if (
                    body != audit_content(payload)
                    or hashlib.sha256(body).hexdigest() != attachment["sha256"]
                ):
                    raise ValueError("research_report_audit_changed")
        elif (
            "presentation" in payload
            or "audit_attachment" in payload
            or binding_required
            or calculation_policy is not None
        ):
            # A new explicit Chinese-body request cannot downgrade to a hand-built
            # payload to bypass quantity bindings or the frozen length requirement.
            raise ValueError("research_report_system_plan_required")
        if contract is not None and payload.get("business_calculations"):
            # Rebuild from independently observed owned bytes, never SDK cache or model results.
            business_calculation_observations = derive_business_observations(
                [row for row in observations or [] if row.get("kind") == "business_numeric"],
                payload["business_calculations"],
                task_id=contract["task_id"],
                calculation_policy=calculation_policy,
            )
            observations = [*(observations or []), *business_calculation_observations]
        if payload.get("business_calculation_trace", []) != [
            row["calculation_trace"] for row in business_calculation_observations
        ]:
            raise ValueError("report_calculation_trace_changed")
        if contract is not None and payload.get("calculations"):
            calculation_observations = observe_calculations(
                store, sid, files, sources, payload["calculations"], task_id=contract["task_id"]
            )
            observations = [*(observations or []), *calculation_observations]
        known = {s["id"]: s for s in sources}
        issues = list(payload.get("missing", []))
        verified = {
            row.get("name"): row.get("sha256")
            for row in (delivery or {}).get("files", [])
            if row.get("valid")
        }
        artifacts = payload.get("artifacts", [])
        current_key = store.session(sid).get("delivery_key", "")
        frozen_delivery = (
            store.data.get("receipts", {}).get(f"{sid}:{current_key}", {}).get("delivery")
        )
        formats = (
            set(required_report_formats(contract, frozen_delivery))
            if contract
            else {"html", "docx", "pdf"}
        )
        if payload.get("report_formats") is not None and set(payload["report_formats"]) != formats:
            issues.append("report_artifact_formats_invalid:contract")
        if not isinstance(artifacts, list) or len(artifacts) != len(formats):
            issues.append("report_artifacts_missing")
        else:
            names = [
                a["name"]
                for a in artifacts
                if isinstance(a, dict) and isinstance(a.get("name"), str)
            ]
            if (
                len(set(names)) != len(formats)
                or {name.rsplit(".", 1)[-1] for name in names} != formats
            ):
                issues.append("report_artifact_formats_invalid")
            for artifact in artifacts:
                if (
                    not isinstance(artifact, dict)
                    or not isinstance(artifact.get("name"), str)
                    or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,149}", artifact["name"])
                ):
                    issues.append("report_artifact_invalid")
                    continue
                owned = [
                    f for f in files if f.get("kind") == "outputs" and f["name"] == artifact["name"]
                ]
                if len(owned) != 1:
                    issues.append("report_artifact_missing:" + artifact["name"])
                    continue
                stream, _ = store.open_file(sid, owned[0]["id"])
                with stream:
                    body = stream.read(16 * 1024 * 1024 + 1)
                if len(body) > 16 * 1024 * 1024 or hashlib.sha256(body).hexdigest() != artifact.get(
                    "sha256"
                ):
                    issues.append("report_artifact_changed:" + artifact["name"])
                if verified.get(artifact["name"]) != artifact.get("sha256"):
                    issues.append("report_artifact_delivery_unverified:" + artifact["name"])
                if "system_plan" in payload:
                    # A private runtime receipt binds the reviewed weekly template
                    # renderer. Before that projection, native SDK files retain
                    # their original exact-render gate and cannot become final.
                    from .report_workflows.weekly_quality import (
                        has_weekly_policy,
                        verify_weekly_rendered_artifact,
                    )

                    if has_weekly_policy(store, sid) and frozen_receipt.get("weekly_projection"):
                        verify_weekly_rendered_artifact(
                            store, sid, payload, artifact["name"].rsplit(".", 1)[-1], body
                        )
                    else:
                        verify_rendered_artifact(payload, artifact["name"].rsplit(".", 1)[-1], body)
        if not payload.get("sources"):
            issues.append("sources_missing")
        issues.extend(
            "section_uncited:" + s["heading"] for s in payload["sections"] if not s.get("citations")
        )
        for section in payload["sections"]:
            linked = [
                note
                for note in payload.get("notes", [])
                if section.get("id")
                and note.get("stage_id") == section["id"]
                and note.get("text", "").strip()
            ]
            note_refs = {ref for note in linked for ref in note.get("citations", [])}
            if (
                not linked
                or not section.get("citations")
                or not set(section["citations"]).issubset(note_refs)
            ):
                issues.append("section_note_lineage_missing:" + section["heading"])
        for source in payload.get("sources", []):
            record = known.get(source["id"])
            if (
                record is not None
                and source.get("as_of") is not None
                and source["as_of"] != record.get("as_of", "unknown")
            ):
                raise ValueError("report_source_date_changed")
            if record is None or (source.get("url") and source["url"] != record.get("url")):
                issues.append("source_unverified:" + source["id"])
            elif source.get("title") != record.get("title"):
                issues.append("source_title_unverified:" + source["id"])
        if any(re.search(r"\d", section["text"]) for section in payload["sections"]):
            issues.append("numeric_claims_need_independent_review")
        headings = {s["heading"] for s in payload["sections"]}
        required = payload.get("required_sections", [])
        if not required:
            issues.append("coverage_not_declared")
        issues.extend("section_missing:" + h for h in required if h not in headings)
        try:
            cutoff = date.fromisoformat(payload.get("as_of", ""))
        except (ValueError, TypeError, RecursionError):
            cutoff = None
            issues.append("research_cutoff_unknown")
        for source in payload.get("sources", []):
            record = known.get(source["id"], {})
            observed = record.get("as_of")
            if cutoff and isinstance(observed, str):
                try:
                    if date.fromisoformat(observed[:10]) > cutoff:
                        issues.append("source_after_cutoff:" + source["id"])
                except ValueError:
                    issues.append("source_date_unknown:" + source["id"])
        log.info("research_report_projected issues=%d", len(issues))
        if contract is not None:
            assessment = assess_quality(contract, payload, sources, observations)
            parent_issues = business_lineage_issues(payload, observations)
            if parent_issues:
                assessment["status"] = "invalid"
                assessment["issues"] = list(dict.fromkeys([*assessment["issues"], *parent_issues]))
            # Byte corruption and identity conflicts cannot become an ordinary
            # missing-evidence partial delivery. Missing files remain gaps.
            integrity = [
                issue
                for issue in issues
                if issue.startswith(
                    (
                        "report_artifact_changed:",
                        "report_artifact_formats_invalid",
                        "report_artifact_invalid",
                    )
                )
            ]
            delivery_issues = [issue for issue in issues if issue.startswith("report_artifact")]
            assessment["issues"] = list(dict.fromkeys(assessment["issues"] + delivery_issues))
            if integrity:
                assessment["status"] = "invalid"
            elif delivery_issues and assessment["status"] == "passed":
                assessment["status"] = "incomplete"
            stream, _ = store.open_file(sid, candidates[0]["id"])
            with stream:
                current = stream.read(2_000_001)
            if hashlib.sha256(current).digest() != hashlib.sha256(raw).digest():
                raise ValueError("report_changed_during_verification")
            return {
                **payload,
                "content_sha256": hashlib.sha256(raw).hexdigest(),
                "calculation_observations": calculation_observations,
                "business_calculation_observations": business_calculation_observations,
                "quality": assessment["status"],
                "issues": assessment["issues"],
                "assessment": assessment,
                "coverage_scope": assessment.get("coverage_scope"),
                "file_state": (
                    "invalid" if integrity else "incomplete" if delivery_issues else "available"
                ),
                "file_id": candidates[0]["id"],
            }
        return {
            **payload,
            "quality": "incomplete" if issues else "checked",
            "issues": issues,
            "coverage_scope": "declared_sections",
            "file_id": candidates[0]["id"],
        }
    except CalculationError as exc:
        code = (
            str(exc)
            if re.fullmatch(r"calculation_[a-z_]{1,80}", str(exc))
            else "calculation_invalid"
        )
        log.warning("research_report_calculation_rejected code=%s", code)
        assessment = {"status": "invalid", "issues": [code], "coverage": []}
        return {
            "quality": "invalid",
            "issues": [code],
            "assessment": assessment,
            "file_state": "invalid",
        }
    except (OSError, ValueError, TypeError, KeyError, StoreError, RecursionError) as exc:
        log.warning("research_report_projection_invalid type=%s", type(exc).__name__)
        if contract is not None:
            assessment = {"status": "invalid", "issues": ["report_invalid"], "coverage": []}
            return {
                "quality": "invalid",
                "issues": assessment["issues"],
                "assessment": assessment,
                "file_state": "invalid",
            }
        return {"quality": "invalid", "issues": ["report_invalid"]}
