"""Recompute fictional BOM data and check exact version adoption in run receipts.

This reads exported observations. Original Registry authenticity is a separate
read-only native check; this script never grants access or starts a task.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path


def recompute(data):
    """Independent oracle: does not import worker code or read expected.json."""
    if data.get("case") not in {"grouped-bom-mini-v1", "grouped-bom-v1"}:
        raise ValueError("unsupported input case")
    source = data.get("groups")
    if not isinstance(source, list) or not 2 <= len(source) <= 26:
        raise ValueError("expected two through 26 groups")
    names = [item.get("group") for item in source]
    if names != [chr(65 + i) for i in range(len(source))]:
        raise ValueError("wrong or duplicate groups")
    if data["case"] == "grouped-bom-mini-v1" and names != ["A", "B"]:
        raise ValueError("mini input must contain exactly A and B")
    groups = []
    total = 0
    for item in source:
        rows = item.get("rows")
        if not isinstance(rows, list) or not rows:
            raise ValueError("missing input rows")
        parts = set()
        shortages = []
        for row in sorted(rows, key=lambda row: row["part"]):
            part = row["part"]
            if not isinstance(part, str) or not part.startswith(item["group"] + "-") or part in parts:
                raise ValueError("duplicate or wrong-group part")
            parts.add(part)
            planned, counted = row["planned"], row["counted"]
            if type(planned) is not int or type(counted) is not int or min(planned, counted) < 0:
                raise ValueError("invalid input quantity")
            if planned > counted:
                missing = planned - counted
                shortages.append({"part": part, "missing": missing})
                total += missing
        groups.append({"group": item["group"], "shortages": shortages})
    return {"groups": groups, "total_missing": total}


def same(left, right):
    # JSON quantity types matter: true must not be accepted as missing=1.
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def payload(value):
    return json.loads(value) if isinstance(value, str) else value


def verify(data, result, receipts=None):
    expected = recompute(data)
    result = payload(result)
    if not isinstance(result, dict) or result.get("case") != data["case"] or result.get("role") != "audit":
        raise ValueError("not an available audit output for this exact input case")
    if not same({key: result.get(key) for key in ("groups", "total_missing")}, expected):
        raise ValueError("merged report differs from original input")
    if receipts is None:
        raise ValueError("runtime verification requires actual version receipts")
    records = receipts.get("tasks")
    if not isinstance(records, list) or not records:
        raise ValueError("no available task receipts (Unknown/refusal is not completion)")
    by_id = {}
    for record in records:
        task_id = record.get("task_id")
        if not isinstance(task_id, str) or task_id in by_id:
            raise ValueError("missing or duplicate task identity")
        by_id[task_id] = record
    oracle = {item["group"]: item for item in expected["groups"]}
    checked = set()
    def adopt(document, role):
        refs = document.get("adopted_versions")
        if not isinstance(refs, list) or not refs:
            raise ValueError("missing exact adopted versions")
        adopted = []
        seen = set()
        for ref in refs:
            task_id = ref.get("task_id")
            if task_id in seen:
                raise ValueError("duplicate adopted task")
            seen.add(task_id)
            record = by_id.get(task_id)
            if record is None:
                raise ValueError("adopted task unavailable (Unknown/refusal)")
            for key in ("terminal_result_ref", "terminal_evidence_ref"):
                if not ref.get(key) or ref[key] != record.get(key):
                    raise ValueError("stale or wrong adopted version: " + key)
            output = payload(record.get("output"))
            if not isinstance(output, dict) or output.get("case") != data["case"] or output.get("role") != role:
                raise ValueError("wrong or unavailable adopted role/input")
            report = output.get("report")
            if not isinstance(report, dict) or report.get("group") not in oracle or not same(report, oracle[report["group"]]):
                raise ValueError("per-group output differs from original input")
            if role == "check":
                upstream = adopt(output, "prepare")
                if len(upstream) != 1 or not same(upstream[0], report):
                    raise ValueError("check adopted another group")
                checked.add(task_id)
            adopted.append(report)
        return adopted
    adopted = adopt(result, "check")
    if not same(sorted(adopted, key=lambda item: item["group"]), expected["groups"]):
        raise ValueError("merged output does not adopt exactly one checked version per group")
    return {"status": "PASS", "scope": "business-and-exported-version-receipts", "groups": len(adopted),
            "total_missing": expected["total_missing"], "checked_tasks": len(checked),
            "native_authenticity": "requires separate original Registry readback"}


def verify_two_task(data, receipts):
    oracle = {item["group"]: item for item in recompute(data)["groups"] if item["group"] in {"A", "B"}}
    if set(oracle) != {"A", "B"}:
        raise ValueError("two-task example requires input groups A and B")
    records = receipts.get("tasks")
    if not isinstance(records, list) or len(records) != 2:
        raise ValueError("two-task observation must contain exactly two task receipts")
    reports = {}
    task_ids = set()
    exact_versions = []
    for record in records:
        task_id = record.get("task_id")
        if not isinstance(task_id, str) or not task_id or task_id in task_ids:
            raise ValueError("missing or duplicate task identity")
        task_ids.add(task_id)
        if not record.get("terminal_result_ref") or not record.get("terminal_evidence_ref"):
            raise ValueError("no available terminal version (Unknown/refusal is not completion)")
        output = payload(record.get("output"))
        if not isinstance(output, dict) or output.get("case") != data["case"] or output.get("role") != "prepare":
            raise ValueError("wrong or unavailable preparation output")
        report = output.get("report")
        if not isinstance(report, dict) or report.get("group") not in oracle:
            raise ValueError("wrong group")
        group = report["group"]
        if group in reports or not same(report, oracle[group]):
            raise ValueError("duplicate group or output differs from original input")
        reports[group] = report
        exact_versions.append({key: record[key] for key in ("task_id", "terminal_result_ref", "terminal_evidence_ref")})
    if set(reports) != {"A", "B"}:
        raise ValueError("missing group")
    return {"status": "PASS", "scope": "two-task-output-observation-not-parent-PN-merge",
            "groups": [reports[group] for group in ("A", "B")],
            "total_missing": sum(row["missing"] for report in reports.values() for row in report["shortages"]),
            "exact_versions": exact_versions,
            "native_authenticity": "requires separate original Registry readback"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--result", type=Path)
    parser.add_argument("--receipts", type=Path)
    parser.add_argument("--two-task", action="store_true", help="verify two actual preparation observations for A/B")
    parser.add_argument("--compute", action="store_true", help="only compute reference data; no execution claim")
    args = parser.parse_args()
    try:
        data = json.loads(args.input.read_text(encoding="utf-8"))
        if args.compute:
            if args.result or args.receipts or args.two_task:
                raise ValueError("--compute cannot claim result verification")
            answer = {"scope": "offline-reference-only", **recompute(data)}
        elif args.two_task:
            if args.result is not None or args.receipts is None:
                raise ValueError("--two-task requires --receipts and no --result")
            answer = verify_two_task(data, json.loads(args.receipts.read_text(encoding="utf-8")))
        else:
            if args.result is None or args.receipts is None:
                raise ValueError("--result and --receipts are required for runtime verification")
            answer = verify(data, json.loads(args.result.read_text(encoding="utf-8")),
                            json.loads(args.receipts.read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError, OSError) as error:
        print(json.dumps({"status": "REFUSED", "reason": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(answer, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
