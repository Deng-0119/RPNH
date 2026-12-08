"""Offline QA return/correction demonstration; version labels are fixture data."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from verify_result import recompute


def assess(data, cases):
    oracle = {item["group"]: item for item in recompute(data)["groups"]}
    if set(oracle) != {"A", "B"}:
        raise ValueError("fixed offline QA scenario requires exactly groups A and B")
    approved = {}
    reports = {}
    events = []
    for item in cases["submissions"]:
        group, revision, report = item["group"], item["revision"], item["report"]
        if group not in oracle or revision in reports:
            raise ValueError("wrong group or duplicate revision")
        reports[revision] = report
        accepted = report == oracle[group]
        if accepted:
            approved[group] = revision
        events.append({"revision": revision, "group": group, "outcome": "accepted" if accepted else "returned"})
    def merge(refs):
        if refs != approved:
            return {"status": "REFUSED", "reason": "not the exact approved versions"}
        result = [reports[refs[group]] for group in sorted(refs)]
        return {"status": "PASS", "groups": result,
                "total_missing": sum(row["missing"] for group in result for row in group["shortages"])}
    stale = merge({"A": "A-v1", "B": "B-v1"})
    corrected = merge({"A": "A-v1", "B": "B-v2"})
    if [event["outcome"] for event in events] != ["accepted", "returned", "accepted"] or stale["status"] != "REFUSED" or corrected["status"] != "PASS":
        raise ValueError("QA scenario did not produce the required return/correction/refusal")
    return {"scope": "offline-fixture-only-not-native-versions", "events": events,
            "stale_merge": stale, "corrected_merge": corrected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=Path(__file__).with_name("input.json"))
    parser.add_argument("--cases", type=Path, default=Path(__file__).with_name("qa_cases.json"))
    args = parser.parse_args()
    print(json.dumps(assess(json.loads(args.input.read_text()), json.loads(args.cases.read_text())), indent=2))
