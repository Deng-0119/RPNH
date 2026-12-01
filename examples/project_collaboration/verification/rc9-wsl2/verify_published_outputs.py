"""Re-score the two previously published RC9 data-merger outputs, without a model.

This reads only the recorded receipt, the original verifier and exported artifacts.
It does not start an RPNH worker, access a Registry, use a profile, or publish results.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys


HERE = Path(__file__).resolve().parent
EXAMPLE = HERE.parents[1]
PROJECTS = ("source", "receiver")
RELEASE = "v0.1.0rc9"
RELEASE_COMMIT = "5e3fce8eeca6241a3113d7bb76511bdf08dca713"
ARTIFACT_COMMIT = "ad43c9439b9a1f6467edf81bf73ec05d103e70ac"
RECEIPT_SHA256 = "8ecbdc22bd57b71c7992861ca038e1464093fde68a86d88f73db3818e00fdf4e"
OUTPUT_SHA256 = {
    "merged_users.parquet": "0f034674b027fcdfe13af009f47e1880531113cb0dfb69e80c795a00373c5f25",
    "conflicts.json": "b36e9898ecb5f1056780359f3cc5ab50f043f1e4e732972781d92aac78ada3ed",
}


def checked_bytes(path: Path, expected: str, label: str) -> bytes:
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"{label}: differs from the published RC9 artifact")
    return raw


def verify_published(evidence: Path) -> dict:
    # The original adapter checks the upstream verifier bytes and rewrites only
    # the output-path literals; leave every business assertion unchanged.
    sys.path.insert(0, str(EXAMPLE / "scenario"))
    try:
        from verifier_adapter import verify
    finally:
        sys.path.pop(0)

    receipt = json.loads(checked_bytes(evidence / "result.json", RECEIPT_SHA256, "result.json"))
    if (receipt["release"], receipt["release_commit"]) != (RELEASE, RELEASE_COMMIT):
        raise ValueError("result.json: unexpected release attribution")
    grader = EXAMPLE / "materials/upstream/multi-source-data-merger/tests/test_outputs.py"
    for project in PROJECTS:
        for name, expected in OUTPUT_SHA256.items():
            checked_bytes(evidence / project / name, expected, f"{project}/{name}")

    reports = {}
    for project in PROJECTS:
        result = verify(grader, evidence / project)
        statuses = [{"test": row["test"], "status": row["status"]} for row in result["tests"]]
        recorded = receipt["projects"][project]["assertions"]
        reports[project] = {
            "passed": result["passed"],
            "total": result["denominator"],
            "matches_recorded_assertions": statuses == recorded,
            "assertions": statuses,
            "outputs_sha256": OUTPUT_SHA256,
        }
    ok = all(item["passed"] == item["total"] and item["matches_recorded_assertions"]
             for item in reports.values())
    return {"status": "passed" if ok else "failed",
            "scope": "read_only_rescore_of_previously_published_outputs",
            "release": RELEASE,
            "release_commit": RELEASE_COMMIT,
            "public_artifact_commit": ARTIFACT_COMMIT,
            "receipt_sha256": RECEIPT_SHA256,
            "original_test_sh_executed": False,
            "grader_visibility": "visible",
            "model_calls": 0,
            "projects": reports}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, default=HERE,
                        help="Optional copy of this exact published evidence directory")
    args = parser.parse_args()
    try:
        result = verify_published(args.evidence_dir)
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(2, f"Cannot verify RC9 evidence: {exc}\n")
    print(json.dumps(result, indent=2))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
