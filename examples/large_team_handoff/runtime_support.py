"""Deterministic decisions and original Registry reads for the native example.

This is a local_process adapter, not a model or a replacement task scheduler.
Every product is committed by the installed RPNH worker's write_file tool.
"""
import json
import os
from pathlib import Path
import re
import sys
import time

from cpn.rpnh.response_protocol import canonicalize_llm_response_payload


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def read_original(pointer):
    """Read exact terminal bytes through the original read-only Registry API."""
    from cpn.rpnh.agent_tasks import agent_task_catalog
    from cpn.rpnh.registry._registry import _RegistryCore
    from cpn.rpnh.registry.publication import _ref_payload
    from cpn.rpnh.registry.resource_service import _ResourceServiceKernel
    from cpn.rpnh.registry.run_authority import read_run_execution, read_run_terminal_bytes
    core = _RegistryCore(Path(pointer["run_dir"]), create=False, read_only=True,
                         catalog=agent_task_catalog())
    read = read_run_execution(core, _ResourceServiceKernel(core))
    terminal = read.terminal
    if terminal is None or _ref_payload(terminal.result_ref) != pointer["terminal_result_ref"]:
        raise ValueError("upstream has no exact adopted terminal version")
    if _ref_payload(terminal.evidence_ref) != pointer["terminal_evidence_ref"]:
        raise ValueError("upstream settlement evidence changed")
    raw = read_run_terminal_bytes(core, read, max_bytes=terminal.result.size)
    read.cut.assert_unchanged(core)
    output = json.loads(raw)
    return json.loads(output) if isinstance(output, str) else output


def compute(job):
    from business import compute_group
    source = json.loads(Path(job["input"]).read_text())
    role = job["role"]
    if role == "prepare":
        return {"case": source["case"], "role": role,
                "report": compute_group(source, job["group"])}
    adopted, reports = [], []
    for pointer in job["upstream"]:
        upstream = read_original(pointer)
        items = [upstream["report"]] if "report" in upstream else upstream["groups"]
        for report in items:
            if report != compute_group(source, report["group"]):
                raise ValueError("QA rejected an upstream group product")
            if report["group"] not in {x["group"] for x in reports}:
                reports.append(report)
        adopted.append({key: pointer[key] for key in
                        ("task_id", "terminal_result_ref", "terminal_evidence_ref")})
    if role == "check":
        if len(reports) != 1 or reports[0]["group"] != job["group"]:
            raise ValueError("check requires the exact assigned group")
        return {"case": source["case"], "role": role, "report": reports[0],
                "adopted_versions": adopted}
    if sorted(x["group"] for x in reports) != sorted(job["groups"]):
        raise ValueError("audit group coverage differs from its assignment")
    return {"case": source["case"], "role": role, "groups": reports,
            "total_missing": sum(x["missing"] for report in reports for x in report["shortages"]),
            "adopted_versions": adopted}


def decide(request):
    text = "\n".join(str(x.get("content", "")) for x in request["messages"])
    declarations = [message["content"][len("LARGE_TEAM_JOB="):]
                    for message in request["messages"] if message.get("role") == "system"
                    and str(message.get("content", "")).startswith("LARGE_TEAM_JOB=")]
    if len(declarations) != 1:
        raise ValueError("require exactly one current-node deterministic job declaration")
    job = json.loads(declarations[0])
    ports = re.findall(r"identifiers: complete=([^;,\s]+)\. On every write_file", text)
    if len(ports) != 1:
        raise ValueError("require the original request's single exact complete output port")
    if job.get("wait_for_handoff"):
        marker = Path(job["wait_for_handoff"])
        marker.with_suffix(".waiting").write_text(str(os.getpid()))
        while not marker.exists():
            time.sleep(0.1)
    output = compute(job)
    calls = [{"id": "business-output", "name": "write_file", "arguments": encode({
        "path": "outputs/result.txt", "description": "Computed synthetic grouped BOM product",
        "content": encode(encode(output)), "output_port_id": ports[0], "outcome_id": "complete"})},
        {"id": "business-complete", "name": "complete_interaction", "arguments": "{}"}]
    return {"protocol": "llm_response_envelope/v1", "finish_reason": "tool_calls", "tool_calls": calls}


if __name__ == "__main__":
    if sys.argv[1:] != ["--decide"]:
        raise SystemExit("runtime_support.py --decide")
    sys.stdout.buffer.write(canonicalize_llm_response_payload(decide(json.load(sys.stdin))))
