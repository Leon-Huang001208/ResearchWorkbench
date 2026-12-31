"""Deterministic PIT manifest evaluation, replay verification, and side-by-side comparison."""

from __future__ import annotations

import hmac
import math
import time
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

from core.observability import get_logger

from .common import (
    SCHEMA_VERSION,
    IntervalStatus,
    ReproducibilityStatus,
    StrategyExperimentError,
    _parse_numeric_observation,
    _parse_utc_instant,
    _sha256_canonical,
    _utc_now_iso,
)
from .models import FormalExperimentCreateRequest

log = get_logger(__name__)


def _facade() -> Any:
    from .. import strategy_experiments

    return strategy_experiments


def _build_canonical_manifest(req: FormalExperimentCreateRequest) -> dict[str, Any]:
    """Build deterministic canonical representation of the 6 locked inputs + frozen intervals."""
    claims = sorted(
        (c.model_dump() for c in req.claims),
        key=lambda item: item["claim_id"],
    )
    rule_mappings = sorted(
        (r.model_dump() for r in req.rule_mappings),
        key=lambda item: item["rule_id"],
    )
    sample = req.sample.model_dump()
    metrics = sorted(
        (m.model_dump() for m in req.metrics),
        key=lambda item: item["metric_id"],
    )
    intervals: list[dict[str, Any]] = []
    for interval in sorted(req.intervals, key=lambda it: it.interval_id):
        obs_list: list[dict[str, Any]] = []
        for obs in sorted(interval.observations, key=lambda o: o.observation_id):
            num, raw_text = _parse_numeric_observation(obs.value)
            obs_list.append(
                {
                    "observation_id": obs.observation_id,
                    "revision": obs.revision,
                    "metric_id": obs.metric_id,
                    "metric_version": obs.metric_version,
                    "unit": obs.unit,
                    "value": num,
                    "raw_value": raw_text,
                    "observed_at": obs.observed_at,
                    "published_at": obs.published_at,
                    "known_at": obs.known_at,
                }
            )
        intervals.append(
            {
                "interval_id": interval.interval_id,
                "symbol": interval.symbol,
                "start_date": interval.start_date,
                "end_date": interval.end_date,
                "observations": obs_list,
            }
        )
    return {
        "schema_version": SCHEMA_VERSION,
        "claims": claims,
        "rule_mappings": rule_mappings,
        "sample": sample,
        "metrics": metrics,
        "parameters": req.parameters,
        "known_as_of": req.known_as_of,
        "intervals": intervals,
    }


def _dedupe_latest_observations(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Select the latest <= cutoff revision per observation instant using UTC datetimes."""
    latest_by_instant: dict[datetime, dict[str, Any]] = {}
    for row in rows:
        instant_dt = _parse_utc_instant(
            row["observed_at"] or row["published_at"], field_name="observed_at"
        )
        known_dt = _parse_utc_instant(row["known_at"], field_name="known_at")
        pub_dt = _parse_utc_instant(row["published_at"], field_name="published_at")
        rank = (known_dt, pub_dt, row["revision"], row["observation_id"])
        prev = latest_by_instant.get(instant_dt)
        if prev is None:
            latest_by_instant[instant_dt] = row
        else:
            prev_rank = (
                _parse_utc_instant(prev["known_at"], field_name="known_at"),
                _parse_utc_instant(prev["published_at"], field_name="published_at"),
                prev["revision"],
                prev["observation_id"],
            )
            if rank > prev_rank:
                latest_by_instant[instant_dt] = row
    return [latest_by_instant[dt] for dt in sorted(latest_by_instant)]


def _evaluate_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """Deterministically evaluate frozen inputs under strict `known_as_of` PIT rules."""
    max_dd = _facade().MAX_DRAWDOWN
    cutoff = _parse_utc_instant(manifest["known_as_of"], field_name="known_as_of")
    metrics_by_id = {m["metric_id"]: m for m in manifest["metrics"]}

    global_irreproducible_reasons: list[str] = []
    claims_after_cutoff: list[str] = []
    for claim in manifest["claims"]:
        claim_known = _parse_utc_instant(claim["known_at"], field_name="claim_known_at")
        if claim_known > cutoff:
            claims_after_cutoff.append(claim["claim_id"])
    if claims_after_cutoff:
        global_irreproducible_reasons.append("claim_known_after_cutoff")

    sample_frozen = _parse_utc_instant(
        manifest["sample"]["frozen_at"], field_name="sample_frozen_at"
    )
    if sample_frozen > cutoff:
        global_irreproducible_reasons.append("sample_frozen_after_cutoff")

    interval_results: list[dict[str, Any]] = []
    reproducible_ids: list[str] = []
    irreproducible_ids: list[str] = []
    summary_by_metric: dict[str, list[float]] = {}

    for interval in manifest["intervals"]:
        reasons: list[str] = list(global_irreproducible_reasons)
        admitted: list[dict[str, Any]] = []
        excluded_future: list[str] = []
        excluded_unknown: list[str] = []
        excluded_version_mismatch: list[str] = []

        for obs in interval["observations"]:
            spec = metrics_by_id.get(obs["metric_id"])
            if (
                spec is None
                or obs["metric_version"] != spec["metric_version"]
                or obs["unit"] != spec["unit"]
            ):
                excluded_version_mismatch.append(obs["observation_id"])
                continue
            if obs["published_at"] is None or obs["known_at"] is None:
                excluded_unknown.append(obs["observation_id"])
                continue
            pub_dt = _parse_utc_instant(obs["published_at"], field_name="published_at")
            known_dt = _parse_utc_instant(obs["known_at"], field_name="known_at")
            clocks = [pub_dt, known_dt]
            if obs["observed_at"] is not None:
                clocks.append(_parse_utc_instant(obs["observed_at"], field_name="observed_at"))
            if max(clocks) > cutoff:
                excluded_future.append(obs["observation_id"])
                continue
            admitted.append(obs)

        if excluded_version_mismatch and "metric_version_mismatch" not in reasons:
            reasons.append("metric_version_mismatch")
        if excluded_unknown and "unknown_availability_time" not in reasons:
            reasons.append("unknown_availability_time")
        if excluded_future and "future_evidence_excluded" not in reasons:
            reasons.append("future_evidence_excluded")

        computed_metrics: dict[str, Any] = {}
        if global_irreproducible_reasons or not admitted:
            if not admitted and "missing_historical_evidence" not in reasons:
                reasons.append("missing_historical_evidence")
            status: IntervalStatus = "irreproducible"
            irreproducible_ids.append(interval["interval_id"])
        else:
            grouped: dict[str, list[dict[str, Any]]] = {}
            for obs in admitted:
                grouped.setdefault(obs["metric_id"], []).append(obs)

            interval_failed = False
            interval_summary: dict[str, float] = {}
            for metric_id in sorted(grouped):
                spec = metrics_by_id[metric_id]
                ordered = _dedupe_latest_observations(grouped[metric_id])
                if metric_id == max_dd.metric_id:
                    try:
                        dd = max_dd.calculate(
                            [row["raw_value"] for row in ordered],
                            initial_nav=None,
                            version=spec["metric_version"],
                        )
                    except ValueError:
                        interval_failed = True
                        if "invalid_metric_input" not in reasons:
                            reasons.append("invalid_metric_input")
                        break
                    computed_metrics[metric_id] = {
                        "metric_id": dd.metric_id,
                        "metric_version": dd.version,
                        "unit": spec["unit"],
                        "implementation_sha256": spec["implementation_sha256"],
                        "signed_ratio": dd.signed_ratio,
                        "loss_ratio": dd.loss_ratio,
                        "initial_nav": dd.initial_nav,
                        "peak_index": dd.peak_index,
                        "trough_index": dd.trough_index,
                        "observation_count": len(ordered),
                        "revisions_used": [row["revision"] for row in ordered],
                    }
                    interval_summary[metric_id] = dd.signed_ratio
                else:
                    values = [float(r["value"]) for r in ordered]
                    mean_val = math.fsum(values) / len(values)
                    latest_val = values[-1]
                    computed_metrics[metric_id] = {
                        "metric_id": metric_id,
                        "metric_version": spec["metric_version"],
                        "unit": spec["unit"],
                        "implementation_sha256": spec["implementation_sha256"],
                        "count": len(values),
                        "latest_value": latest_val,
                        "mean_value": mean_val,
                        "min_value": min(values),
                        "max_value": max(values),
                        "revisions_used": [row["revision"] for row in ordered],
                    }
                    interval_summary[metric_id] = latest_val

            if interval_failed:
                computed_metrics = {}
                status = "irreproducible"
                irreproducible_ids.append(interval["interval_id"])
            else:
                for mid, summary_val in interval_summary.items():
                    summary_by_metric.setdefault(mid, []).append(summary_val)
                status = "reproducible"
                reproducible_ids.append(interval["interval_id"])

        interval_results.append(
            {
                "interval_id": interval["interval_id"],
                "symbol": interval["symbol"],
                "start_date": interval["start_date"],
                "end_date": interval["end_date"],
                "status": status,
                "backfilled_with_current_data": False,
                "admitted_observation_ids": [o["observation_id"] for o in admitted],
                "excluded_future_observation_ids": excluded_future,
                "excluded_unknown_time_observation_ids": excluded_unknown,
                "excluded_version_mismatch_observation_ids": excluded_version_mismatch,
                "irreproducible_reasons": reasons if status == "irreproducible" else [],
                "audit_warnings": reasons if status == "reproducible" else [],
                "computed_metrics": computed_metrics,
            }
        )

    if global_irreproducible_reasons or not reproducible_ids:
        reproducibility_status: ReproducibilityStatus = "irreproducible"
    elif irreproducible_ids:
        reproducibility_status = "partially_reproducible"
    else:
        reproducibility_status = "reproducible"

    all_reasons: list[str] = []
    for reason in global_irreproducible_reasons:
        if reason not in all_reasons:
            all_reasons.append(reason)
    for item in interval_results:
        for reason in item["irreproducible_reasons"]:
            if reason not in all_reasons:
                all_reasons.append(reason)

    summary_metrics = {
        metric_id: {
            "metric_id": metric_id,
            "metric_version": metrics_by_id[metric_id]["metric_version"],
            "unit": metrics_by_id[metric_id]["unit"],
            "reproducible_intervals": len(vals),
            "mean": math.fsum(vals) / len(vals),
            "min": min(vals),
            "max": max(vals),
        }
        for metric_id, vals in sorted(summary_by_metric.items())
    }

    return {
        "reproducibility_status": reproducibility_status,
        "reproducible_interval_ids": reproducible_ids,
        "irreproducible_interval_ids": irreproducible_ids,
        "irreproducible_reasons": all_reasons,
        "claims_after_cutoff": claims_after_cutoff,
        "interval_results": interval_results,
        "summary_metrics": summary_metrics,
        "backfilled_with_current_data": False,
        "research_only": True,
        "trading_authorized": False,
        "formal_backtest_certified": False,
    }


def _verify_builtin_implementations(manifest: Mapping[str, Any]) -> None:
    se = _facade()
    max_dd = se.MAX_DRAWDOWN
    for metric in manifest.get("metrics", []):
        if metric.get("metric_id") == max_dd.metric_id and (
            metric.get("metric_version") != max_dd.version
            or metric.get("unit") != max_dd.unit
            or not hmac.compare_digest(
                str(metric.get("implementation_sha256") or ""),
                se._max_drawdown_implementation_sha256(),
            )
        ):
            raise StrategyExperimentError(
                "experiment_replay_mismatch",
                409,
                "Built-in metric implementation or version drifted",
            )


def replay_experiment(
    run_record: Mapping[str, Any],
    *,
    clock: Callable[[], float] = time.time,
) -> dict[str, Any]:
    """Deterministically replay a frozen formal experiment and detect any tamper or drift."""
    se = _facade()
    try:
        manifest = run_record["locked_inputs"]
        expected_manifest_sha = str(run_record["input_manifest_sha256"])
        expected_result_sha = str(run_record["result_sha256"])
        expected_version = str(run_record["frozen_version"])
        sequence = int(run_record["run_sequence"])
    except (KeyError, TypeError, ValueError) as exc:
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Stored experiment record is incomplete"
        ) from exc

    recomputed_manifest_sha = _sha256_canonical(manifest)
    if not hmac.compare_digest(recomputed_manifest_sha, expected_manifest_sha):
        log.warning("strategy_experiment_replay_manifest_mismatch", run_id=run_record.get("run_id"))
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Locked input manifest digest mismatch"
        )

    expected_version_canonical = f"v{sequence}:{recomputed_manifest_sha}"
    if not hmac.compare_digest(expected_version, expected_version_canonical):
        log.warning("strategy_experiment_replay_version_mismatch", run_id=run_record.get("run_id"))
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Frozen version identity mismatch"
        )

    se._verify_builtin_implementations(manifest)
    try:
        recomputed_result = se._evaluate_manifest(manifest)
    except (KeyError, TypeError, ValueError) as exc:
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Frozen experiment evaluation failed during replay"
        ) from exc

    recomputed_result_sha = _sha256_canonical(recomputed_result)
    if not hmac.compare_digest(recomputed_result_sha, expected_result_sha):
        log.warning("strategy_experiment_replay_result_mismatch", run_id=run_record.get("run_id"))
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Replayed output digest mismatch"
        )

    if (
        run_record.get("result") != recomputed_result
        or run_record.get("reproducibility_status") != recomputed_result["reproducibility_status"]
    ):
        log.warning("strategy_experiment_replay_payload_mismatch", run_id=run_record.get("run_id"))
        raise StrategyExperimentError(
            "experiment_replay_mismatch", 409, "Stored result payload differs from replay"
        )

    return {
        "verified": True,
        "run_id": run_record["run_id"],
        "frozen_version": expected_version,
        "input_manifest_sha256": recomputed_manifest_sha,
        "result_sha256": recomputed_result_sha,
        "reproducibility_status": recomputed_result["reproducibility_status"],
        "replayed_at": _utc_now_iso(clock),
        "research_only": True,
        "trading_authorized": False,
    }


def _primary_metric_value(metric_entry: Mapping[str, Any]) -> float | None:
    if "signed_ratio" in metric_entry:
        return float(metric_entry["signed_ratio"])
    if "latest_value" in metric_entry:
        return float(metric_entry["latest_value"])
    return None


def compare_runs(base_run: Mapping[str, Any], target_run: Mapping[str, Any]) -> dict[str, Any]:
    """Compare two immutable formal experiments across all 6 locked inputs and results."""
    base_in = base_run["locked_inputs"]
    target_in = target_run["locked_inputs"]

    # 1. Claims diff
    base_claims = {c["claim_id"]: c for c in base_in["claims"]}
    target_claims = {c["claim_id"]: c for c in target_in["claims"]}
    claims_changed = []
    for cid in sorted(base_claims.keys() & target_claims.keys()):
        if base_claims[cid] != target_claims[cid]:
            claims_changed.append(
                {
                    "claim_id": cid,
                    "base_version": base_claims[cid]["claim_version"],
                    "target_version": target_claims[cid]["claim_version"],
                    "base_review_state": base_claims[cid]["review_state"],
                    "target_review_state": target_claims[cid]["review_state"],
                    "base_stance": base_claims[cid]["stance"],
                    "target_stance": target_claims[cid]["stance"],
                }
            )
    claims_diff = {
        "added": sorted(target_claims.keys() - base_claims.keys()),
        "removed": sorted(base_claims.keys() - target_claims.keys()),
        "changed": claims_changed,
    }

    # 2. Rule mappings diff
    base_rules = {r["rule_id"]: r for r in base_in["rule_mappings"]}
    target_rules = {r["rule_id"]: r for r in target_in["rule_mappings"]}
    rules_changed = [
        {
            "rule_id": rid,
            "base_version": base_rules[rid]["rule_version"],
            "target_version": target_rules[rid]["rule_version"],
            "base_expression": base_rules[rid]["expression"],
            "target_expression": target_rules[rid]["expression"],
        }
        for rid in sorted(base_rules.keys() & target_rules.keys())
        if base_rules[rid] != target_rules[rid]
    ]
    rule_mappings_diff = {
        "added": sorted(target_rules.keys() - base_rules.keys()),
        "removed": sorted(base_rules.keys() - target_rules.keys()),
        "changed": rules_changed,
    }

    # 3. Sample diff
    base_sample = base_in["sample"]
    target_sample = target_in["sample"]
    base_syms = {m["symbol"] for m in base_sample["members"]}
    target_syms = {m["symbol"] for m in target_sample["members"]}
    sample_diff = {
        "source_pool_changed": base_sample["source_pool_id"] != target_sample["source_pool_id"],
        "pool_version_changed": base_sample["pool_version"] != target_sample["pool_version"],
        "membership_changed": base_sample["membership_sha256"]
        != target_sample["membership_sha256"],
        "added_symbols": sorted(target_syms - base_syms),
        "removed_symbols": sorted(base_syms - target_syms),
        "base_pool_version": base_sample["pool_version"],
        "target_pool_version": target_sample["pool_version"],
    }

    # 4. Metrics diff
    base_metrics = {m["metric_id"]: m for m in base_in["metrics"]}
    target_metrics = {m["metric_id"]: m for m in target_in["metrics"]}
    metrics_changed = [
        {
            "metric_id": mid,
            "base_version": base_metrics[mid]["metric_version"],
            "target_version": target_metrics[mid]["metric_version"],
            "implementation_changed": (
                base_metrics[mid]["implementation_sha256"]
                != target_metrics[mid]["implementation_sha256"]
            ),
        }
        for mid in sorted(base_metrics.keys() & target_metrics.keys())
        if base_metrics[mid] != target_metrics[mid]
    ]
    metrics_diff = {
        "added": sorted(target_metrics.keys() - base_metrics.keys()),
        "removed": sorted(base_metrics.keys() - target_metrics.keys()),
        "changed": metrics_changed,
    }

    # 5. Parameters diff
    base_params = base_in["parameters"]
    target_params = target_in["parameters"]
    all_param_keys = sorted(set(base_params) | set(target_params))
    params_changed = {}
    for k in all_param_keys:
        if k in base_params and k in target_params and base_params[k] != target_params[k]:
            params_changed[k] = {"base": base_params[k], "target": target_params[k]}
    parameters_diff = {
        "added": {k: target_params[k] for k in sorted(set(target_params) - set(base_params))},
        "removed": {k: base_params[k] for k in sorted(set(base_params) - set(target_params))},
        "changed": params_changed,
    }

    # 6. Cutoff diff
    known_as_of_diff = {
        "base": base_in["known_as_of"],
        "target": target_in["known_as_of"],
        "changed": base_in["known_as_of"] != target_in["known_as_of"],
    }

    # Reproducibility & interval metric comparison (never fabricate deltas for irreproducible intervals)
    base_intervals = {it["interval_id"]: it for it in base_run["result"]["interval_results"]}
    target_intervals = {it["interval_id"]: it for it in target_run["result"]["interval_results"]}
    interval_comparisons: list[dict[str, Any]] = []
    for iid in sorted(set(base_intervals) | set(target_intervals)):
        b_it = base_intervals.get(iid)
        t_it = target_intervals.get(iid)
        if b_it is None or t_it is None:
            interval_comparisons.append(
                {
                    "interval_id": iid,
                    "comparable": False,
                    "reason": "interval_present_in_only_one_run",
                    "base_status": b_it["status"] if b_it else None,
                    "target_status": t_it["status"] if t_it else None,
                    "metric_deltas": {},
                }
            )
            continue
        if (
            b_it["symbol"] != t_it["symbol"]
            or b_it["start_date"] != t_it["start_date"]
            or b_it["end_date"] != t_it["end_date"]
        ):
            interval_comparisons.append(
                {
                    "interval_id": iid,
                    "comparable": False,
                    "reason": "interval_definition_changed",
                    "base_status": b_it["status"],
                    "target_status": t_it["status"],
                    "base_window": {
                        "symbol": b_it["symbol"],
                        "start_date": b_it["start_date"],
                        "end_date": b_it["end_date"],
                    },
                    "target_window": {
                        "symbol": t_it["symbol"],
                        "start_date": t_it["start_date"],
                        "end_date": t_it["end_date"],
                    },
                    "metric_deltas": {},
                }
            )
            continue
        if b_it["status"] != "reproducible" or t_it["status"] != "reproducible":
            interval_comparisons.append(
                {
                    "interval_id": iid,
                    "comparable": False,
                    "reason": "irreproducible_in_base_or_target",
                    "base_status": b_it["status"],
                    "target_status": t_it["status"],
                    "base_reasons": b_it["irreproducible_reasons"],
                    "target_reasons": t_it["irreproducible_reasons"],
                    "metric_deltas": {},
                }
            )
            continue
        deltas: dict[str, Any] = {}
        shared_metrics = sorted(set(b_it["computed_metrics"]) & set(t_it["computed_metrics"]))
        for mid in shared_metrics:
            b_metric = b_it["computed_metrics"][mid]
            t_metric = t_it["computed_metrics"][mid]
            if b_metric.get("unit") != t_metric.get("unit"):
                deltas[mid] = {
                    "comparable": False,
                    "reason": "metric_unit_changed",
                    "base_unit": b_metric.get("unit"),
                    "target_unit": t_metric.get("unit"),
                }
                continue
            b_val = _primary_metric_value(b_metric)
            t_val = _primary_metric_value(t_metric)
            if b_val is not None and t_val is not None:
                deltas[mid] = {
                    "comparable": True,
                    "unit": b_metric.get("unit"),
                    "base": b_val,
                    "target": t_val,
                    "delta": t_val - b_val,
                }
        interval_comparisons.append(
            {
                "interval_id": iid,
                "comparable": True,
                "reason": "ok",
                "base_status": b_it["status"],
                "target_status": t_it["status"],
                "metric_deltas": deltas,
            }
        )

    return {
        "base_run_id": base_run["run_id"],
        "target_run_id": target_run["run_id"],
        "base_frozen_version": base_run["frozen_version"],
        "target_frozen_version": target_run["frozen_version"],
        "same_lineage": base_run["root_run_id"] == target_run["root_run_id"],
        "input_diffs": {
            "claims": claims_diff,
            "rule_mappings": rule_mappings_diff,
            "sample": sample_diff,
            "metrics": metrics_diff,
            "parameters": parameters_diff,
            "known_as_of": known_as_of_diff,
        },
        "reproducibility_diff": {
            "base_status": base_run["result"]["reproducibility_status"],
            "target_status": target_run["result"]["reproducibility_status"],
            "changed": (
                base_run["result"]["reproducibility_status"]
                != target_run["result"]["reproducibility_status"]
            ),
        },
        "interval_comparisons": interval_comparisons,
        "research_only": True,
        "trading_authorized": False,
    }
