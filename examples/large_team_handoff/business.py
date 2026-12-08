"""Deterministic fictional BOM operations used by the example worker."""
from __future__ import annotations


def validate_input(data):
    if not isinstance(data, dict) or data.get("case") not in {"grouped-bom-mini-v1", "grouped-bom-v1"}:
        raise ValueError("unsupported BOM input case")
    groups = data.get("groups")
    if not isinstance(groups, list) or not 2 <= len(groups) <= 26:
        raise ValueError("expected 2 through 26 groups")
    names = [item.get("group") for item in groups]
    if names != [chr(65 + n) for n in range(len(groups))]:
        raise ValueError("groups must be unique and ordered A through the selected last group")
    if data["case"] == "grouped-bom-mini-v1" and names != ["A", "B"]:
        raise ValueError("mini input requires exactly A and B")
    for item in groups:
        rows = item.get("rows")
        if not isinstance(rows, list) or not rows:
            raise ValueError("group requires rows")
        parts = []
        for row in rows:
            part = row.get("part")
            if not isinstance(part, str) or not part.startswith(item["group"] + "-"):
                raise ValueError("part outside group")
            if any(type(row.get(key)) is not int or row[key] < 0 for key in ("planned", "counted")):
                raise ValueError("quantity must be a nonnegative integer")
            parts.append(part)
        if len(parts) != len(set(parts)):
            raise ValueError("duplicate part")
    return groups


def compute_group(data, group):
    groups = validate_input(data)
    selected = next((item for item in groups if item["group"] == group), None)
    if selected is None:
        raise ValueError("unknown group")
    return {"group": group, "shortages": [
        {"part": row["part"], "missing": row["planned"] - row["counted"]}
        for row in sorted(selected["rows"], key=lambda row: row["part"])
        if row["planned"] > row["counted"]]}


def expected(data):
    reports = [compute_group(data, item["group"]) for item in validate_input(data)]
    return {"groups": reports, "total_missing": sum(
        row["missing"] for report in reports for row in report["shortages"])}
