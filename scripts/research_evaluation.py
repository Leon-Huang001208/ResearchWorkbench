"""Offline assessment of versioned research observations. Never dispatches work."""

from __future__ import annotations

import argparse
import json
import logging
import math
import re
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

LOG = logging.getLogger("research_workbench.research_evaluation")
ERRORS = (
    "unauthorized",
    "future_data",
    "fabricated_citation",
    "duplicate_delivery",
    "factual_error",
)
METRICS = ("readability", "counterevidence", "elapsed_ms", "cost")


def require(condition, reason="invalid_metadata"):
    if not condition:
        raise ValueError(reason)


def fields(record, names):
    require(isinstance(record, dict) and record.keys() == set(names.split()))


def token(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-z0-9][a-z0-9_.-]{0,63}", value))
    return value


def identity(row):
    digest = token(row["digest"])
    require(re.fullmatch("[0-9a-f]{64}", digest))
    return token(row["family"]), token(row["version"]), digest


def catalog(samples, grants, scope):
    require(isinstance(samples, list) and samples and isinstance(grants, list))
    allowed = {}
    real_families, real_digests = set(), set()
    for grant in grants:
        fields(grant, "family version digest scope split purpose active grant_id")
        token(grant["grant_id"])
        sample = identity(grant)
        # Revocation changes permission, never the provenance of the material.
        real_families.add(sample[0])
        real_digests.add(sample[2])
        key = sample, token(grant["scope"]), token(grant["split"])
        require(key not in allowed, "ambiguous_permission")
        allowed[key] = grant["active"] is True and grant["purpose"] == "long_term_evaluation"

    groups = defaultdict(list)
    families, digests = set(), set()
    for row in samples:
        fields(row, "family version digest scenario split source")
        sample = identity(row)
        family, _, digest = sample
        require(family not in families and digest not in digests, "duplicate_or_holdout_leak")
        families.add(family)
        digests.add(digest)
        split = row["split"]
        require(split in ("fixed", "recent", "blind"))
        if row["source"] == "real":
            require(split != "fixed" and allowed.get((sample, scope, split)), "permission_missing")
        else:
            require(row["source"] == "synthetic" and split != "recent")
            require(family not in real_families and digest not in real_digests, "source_conflict")
        groups[token(row["scenario"]), split].append(sample)
    require(any(split == "fixed" for _, split in groups), "fixed_set_missing")
    return groups, real_families, real_digests


def observations(run, expected):
    fields(run, "revision state receipt observations")
    token(run["revision"])
    complete = run["state"] == "completed" and bool(run["receipt"])
    if complete:
        token(run["receipt"])
    require(isinstance(run["observations"], list))
    result = {}
    for row in run["observations"]:
        fields(row, "family version digest metrics checks")
        sample = identity(row)
        require(sample not in result, "duplicate_observation")
        checks, metrics = row["checks"], row["metrics"]
        require(isinstance(checks, dict) and checks.keys() <= set(ERRORS))
        require(isinstance(metrics, dict) and metrics.keys() <= set(METRICS))
        for name, value in metrics.items():
            require(type(value) in (int, float) and math.isfinite(value) and value >= 0)
            require(name not in METRICS[:2] or value <= 1)
        result[sample] = row
    return result, complete and result.keys() <= expected


def confirmed(checks):
    return {name: sum(check.get(name) == "confirmed" for check in checks) for name in ERRORS}


def assess(payload, grants, scope):
    fields(payload, "samples baseline candidate")
    groups, real_families, real_digests = catalog(payload["samples"], grants, token(scope))
    expected = {key for keys in groups.values() for key in keys}
    old, new = payload["baseline"], payload["candidate"]
    before, old_ok = observations(old, expected)
    after, new_ok = observations(new, expected)
    # Outside the catalog no split can be verified for known real material.
    for family, _, digest in (before.keys() | after.keys()) - expected:
        require(family not in real_families and digest not in real_digests, "unverified_split")
    unassigned = confirmed([after[key]["checks"] for key in after.keys() - expected])
    paired = (
        old_ok
        and new_ok
        and old["revision"] != new["revision"]
        and old["receipt"] != new["receipt"]
    )
    reports = []
    for (scenario, split), keys in sorted(groups.items()):
        checks = [after.get(key, {}).get("checks", {}) for key in keys]
        errors = confirmed(checks)
        pending = any(
            run.get(key, {}).get("checks", {}).get(name) not in ("clear", "confirmed")
            for run in (before, after)
            for key in keys
            for name in ERRORS
        )
        comparable = paired and all(
            key in run and run[key]["metrics"].keys() == set(METRICS)
            for run in (before, after)
            for key in keys
        )
        delta = {}
        if comparable:
            for name in METRICS:
                delta[name] = mean(
                    after[key]["metrics"][name] - before[key]["metrics"][name] for key in keys
                )
        status = "PENDING" if pending or not comparable else "COMPARED"
        if any(errors.values()):
            status = "BLOCKED"
        reports.append(
            {
                "scenario": scenario,
                "split": split,
                "count": len(keys),
                "status": status,
                "confirmed": errors,
                "mean_delta": delta,
            }
        )
    statuses = {report["status"] for report in reports}
    scenarios = {scenario for scenario, _ in groups}
    blind_scenarios = {scenario for scenario, split in groups if split == "blind"}
    missing_blind = sorted(scenarios - blind_scenarios)
    outcome = "COMPARED"
    if "PENDING" in statuses or missing_blind:
        outcome = "PENDING"
    if "BLOCKED" in statuses or any(unassigned.values()):
        outcome = "BLOCKED"
    return {
        "status": outcome,
        "baseline": old["revision"],
        "candidate": new["revision"],
        "blind_present": bool(blind_scenarios),
        "missing_blind_scenarios": missing_blind,
        "unassigned_confirmed": unassigned,
        "groups": reports,
    }


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), "duplicate_field")
    return obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", required=True)
    parser.add_argument("--grants", type=Path)
    args = parser.parse_args()
    try:
        payload = json.load(sys.stdin, object_pairs_hook=unique)
        snapshot = args.grants.read_bytes() if args.grants else b"[]"
        report = assess(payload, json.loads(snapshot, object_pairs_hook=unique), args.scope)
        output = json.dumps(report, allow_nan=False, sort_keys=True)
        if args.grants:
            require(args.grants.read_bytes() == snapshot, "permissions_changed")
        print(output)
        return {"COMPARED": 0, "BLOCKED": 1, "PENDING": 2}[report["status"]]
    except (ValueError, OSError, OverflowError, RecursionError):
        LOG.warning("Evaluation rejected invalid input or unavailable evidence")
        print(json.dumps({"status": "REJECTED"}))
        return 3


if __name__ == "__main__":
    sys.exit(main())
