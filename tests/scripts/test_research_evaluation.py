"""Small synthetic offline regressions through the public command."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "research_evaluation.py"
CHECKS = (
    "unauthorized",
    "future_data",
    "fabricated_citation",
    "duplicate_delivery",
    "factual_error",
)


GRANT = {
    "family": "scope",
    "version": "v2",
    "digest": "b" * 64,
    "scope": "team",
    "split": "blind",
    "purpose": "long_term_evaluation",
    "active": True,
    "grant_id": "grant1",
}


def example():
    keys = [
        {"family": "unit", "version": "v1", "digest": "a" * 64},
        {"family": "scope", "version": "v2", "digest": "b" * 64},
    ]
    samples = [
        dict(key, source="synthetic", scenario="weekly", split=split)
        for key, split in zip(keys, ("fixed", "blind"))
    ]

    def run(revision, quality):
        return {
            "revision": revision,
            "state": "completed",
            "receipt": "run-" + revision,
            "observations": [
                dict(
                    key,
                    checks=dict.fromkeys(CHECKS, "clear"),
                    metrics={
                        "readability": quality,
                        "counterevidence": 1,
                        "elapsed_ms": 20,
                        "cost": 0,
                    },
                )
                for key in keys
            ],
        }

    return {"samples": samples, "baseline": run("old", 0.75), "candidate": run("new", 0.5)}


class EvaluationTests(unittest.TestCase):
    def invoke(self, payload, expected, grants=None):
        with tempfile.TemporaryDirectory() as folder:
            args = [sys.executable, str(SCRIPT), "--scope", "team"]
            if grants is not None:
                path = Path(folder) / "grants.json"
                path.write_text(json.dumps(grants), encoding="utf-8")
                args.extend(["--grants", str(path)])
            result = subprocess.run(
                args,
                input=payload if isinstance(payload, str) else json.dumps(payload),
                check=False,
                capture_output=True,
                text=True,
                cwd=folder,
                timeout=10,
            )
        self.assertEqual(result.returncode, expected, result.stderr)
        self.assertNotIn("private-text", result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["status"], ("COMPARED", "BLOCKED", "PENDING", "REJECTED")[expected])
        return report

    def test_quality_decline_is_visible_without_auto_release(self):
        data = example()
        data["baseline"]["observations"].reverse()
        data["candidate"]["observations"][0]["metrics"]["readability"] = 1
        report = self.invoke(data, 0)
        self.assertEqual(
            {g["split"]: g["mean_delta"]["readability"] for g in report["groups"]},
            {"blind": -0.25, "fixed": 0.25},
        )
        self.assertNotIn("digest", json.dumps(report))

    def test_each_confirmed_error_blocks_affected_group_even_without_baseline(self):
        for error in CHECKS:
            with self.subTest(error=error):
                data = example()
                data["candidate"]["observations"][0]["checks"][error] = "confirmed"
                data["baseline"]["observations"].pop(0)
                groups = {g["split"]: g for g in self.invoke(data, 1)["groups"]}
                self.assertEqual(groups["fixed"]["confirmed"][error], 1)
                self.assertEqual(groups["fixed"]["status"], "BLOCKED")
                self.assertEqual(groups["blind"]["status"], "COMPARED")

    def test_missing_or_interrupted_evidence_never_completes(self):
        for side in ("baseline", "candidate"):
            for change in (
                {"state": "interrupted"},
                {"state": "unknown"},
                {"state": "not_run"},
                {"receipt": None},
                {"observations": []},
            ):
                data = example()
                data[side].update(change)
                self.assertTrue(all(not g["mean_delta"] for g in self.invoke(data, 2)["groups"]))
        data = example()
        data["candidate"]["observations"][1]["checks"]["future_data"] = "unknown"
        self.invoke(data, 2)
        data = example()
        data["baseline"]["observations"][1]["checks"].pop("future_data")
        self.invoke(data, 2)
        data = example()
        data["candidate"]["receipt"] = data["baseline"]["receipt"]
        self.invoke(data, 2)

    def test_blind_coverage_is_per_scenario(self):
        data = example()
        data["samples"][0]["scenario"] = "daily"
        report = self.invoke(data, 2)
        self.assertTrue(report["blind_present"])
        self.assertEqual(report["missing_blind_scenarios"], ["daily"])
        self.assertTrue(all(group["count"] == 1 for group in report["groups"]))
        data["candidate"]["observations"][0]["checks"]["future_data"] = "confirmed"
        self.assertEqual(self.invoke(data, 1)["missing_blind_scenarios"], ["daily"])

    def test_blind_coverage_complete_across_scenarios(self):
        data = example()
        key = {"family": "daily", "digest": "c" * 64}
        data["samples"].append(dict(data["samples"][1], scenario="daily", **key))
        for side in ("baseline", "candidate"):
            rows = data[side]["observations"]
            rows.append(dict(rows[1], **key))
        self.assertEqual(self.invoke(data, 0)["missing_blind_scenarios"], [])

    def test_mismatched_version_and_missing_blind(self):
        data = example()
        data["baseline"]["observations"][0]["version"] = "other"
        self.invoke(data, 2)
        data = example()
        for rows in (
            data["samples"],
            data["candidate"]["observations"],
            data["baseline"]["observations"],
        ):
            rows.pop()
        self.assertFalse(self.invoke(data, 2)["blind_present"])

    def test_real_requires_explicit_matching_permission(self):
        data = example()
        data["samples"][1]["source"] = "real"
        grant = GRANT
        self.invoke(data, 3)
        for change in (
            {"purpose": "correction"},
            {"active": False},
            {"active": 1},
            {"scope": "public"},
            {"version": "v1"},
            {"digest": "a" * 64},
            {"split": "recent"},
        ):
            self.invoke(data, 3, [dict(grant, **change)])
        self.invoke(data, 0, [grant])
        data["samples"][1]["split"] = "recent"
        self.invoke(data, 2, [dict(grant, split="recent")])

    def test_revocation_while_waiting_for_stdin(self):
        data = example()
        data["samples"][1]["source"] = "real"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "grants.json"
            path.write_text(json.dumps([GRANT]), encoding="utf-8")
            args = [sys.executable, str(SCRIPT), "--scope", "team", "--grants", str(path)]
            with subprocess.Popen(
                args,
                cwd=folder,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as child:
                # A prefix larger than the OS pipe buffer forces consumption before EOF.
                child.stdin.write(" " * (2 * 1024 * 1024))
                child.stdin.flush()
                path.write_text(json.dumps([dict(GRANT, active=False)]), encoding="utf-8")
                stdout, stderr = child.communicate(json.dumps(data), timeout=10)
                self.assertEqual(child.returncode, 3, stderr)
                self.assertEqual(json.loads(stdout), {"status": "REJECTED"})

    def test_known_real_identity_cannot_be_relabeled_synthetic(self):
        for change in ({}, {"family": "alias"}, {"digest": "c" * 64, "version": "new"}):
            self.invoke(example(), 3, [dict(GRANT, active=False, **change)])
        self.invoke(example(), 3, [GRANT])

    def test_revoked_outside_catalog_never_discloses_counts(self):
        revoked = dict(GRANT, family="withdrawn", digest="c" * 64, active=False)
        for side in ("candidate", "baseline"):
            for family, digest in (("withdrawn", "c"), ("alias", "c"), ("withdrawn", "d")):
                with self.subTest(side=side, family=family, digest=digest):
                    data = example()
                    rows = data[side]["observations"]
                    rows.append(
                        dict(
                            rows[1],
                            family=family,
                            digest=digest * 64,
                            checks={"future_data": "confirmed"},
                        )
                    )
                    self.assertEqual(self.invoke(data, 3, [revoked]), {"status": "REJECTED"})

    def test_unmatched_confirmed_errors_still_block(self):
        for extra in (False, True):
            data = example()
            rows = data["candidate"]["observations"]
            if extra:
                rows.append(
                    dict(rows[1], family="extra", digest="c" * 64, checks=rows[1]["checks"].copy())
                )
            else:
                rows[1]["version"] = "other"
            rows[-1]["checks"]["unauthorized"] = "confirmed"
            rows[-1]["checks"]["future_data"] = "confirmed"
            report = self.invoke(data, 1)
            self.assertEqual(report["unassigned_confirmed"]["unauthorized"], 1)
            self.assertEqual(report["unassigned_confirmed"]["future_data"], 1)
            self.assertTrue(all(not g["mean_delta"] for g in report["groups"]))

    def test_duplicate_holdout_and_unexpected_content_rejected(self):
        for change in (
            {"digest": "a" * 64},
            {"family": "unit"},
            {"text": "private-text"},
            {"source": "correction"},
        ):
            data = example()
            data["samples"][1].update(change)
            self.invoke(data, 3)
        self.invoke('{"samples":[],"samples":[]}', 3)
        data = example()
        data["candidate"]["observations"][0]["metrics"]["cost"] = float("nan")
        self.invoke(data, 3)


if __name__ == "__main__":
    unittest.main()
