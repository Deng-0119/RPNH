"""Generate a reproducible fictional BOM; never starts RPNH or a provider."""
from __future__ import annotations
import argparse
import json
from pathlib import Path


def generate(groups=2):
    if not 2 <= groups <= 26:
        raise ValueError("groups must be between 2 and 26")
    result = {"case": "grouped-bom-mini-v1" if groups == 2 else "grouped-bom-v1", "groups": [
        {"group": "A", "rows": [{"part": "A-100", "planned": 5, "counted": 3},
                                  {"part": "A-200", "planned": 4, "counted": 4}]},
        {"group": "B", "rows": [{"part": "B-100", "planned": 3, "counted": 5},
                                  {"part": "B-200", "planned": 1, "counted": 0}]}]}
    for index in range(2, groups):
        group = chr(65 + index)
        result["groups"].append({"group": group, "rows": [
            {"part": group + "-100", "planned": index + 3, "counted": index + 1},
            {"part": group + "-200", "planned": index + 2, "counted": index + 3}]})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--groups", type=int, default=2)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = generate(args.groups)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
