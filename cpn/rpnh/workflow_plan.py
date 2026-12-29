"""Pure review of one explicitly selected original AgentWorkflowGraph JSON."""
from __future__ import annotations

import json
from pathlib import Path
import shlex

from .agent_workflows import AgentWorkflowGraph


def read_plan(path: Path) -> AgentWorkflowGraph:
    """Only the existing typed graph parser; no compilation, launch or authority."""
    return AgentWorkflowGraph.from_mapping(json.loads(path.read_text(encoding="utf-8")))


def plan_document(graph: AgentWorkflowGraph, *, reuse_selection=None) -> dict[str, object]:
    document = {
        "graph": graph.to_dict(),
        "validation": "original_graph_structure_only",
        "not_launched": True,
        "execution_selection": (
            "Tools null means the applicable fresh ordinary stock default plus selected managed tools; "
            "the fixed stock ordinary workflow has no variable resource-access arc. "
            "An explicit request_resource selection requires a formal native PN, not a stock fresh launch. "
            "Profile null means the original current default. "
            "Graph selectors are not permissions or confirmed availability."),
    }
    if reuse_selection is not None:
        reuse_selection.validate_graph(graph)
        document["selected_reuse_ingress"] = reuse_selection.public_selection()
        document["reuse_material_read"] = False
        document["reuse_permission_observed"] = False
    return document


def displayed_graph(graph: AgentWorkflowGraph, *, reuse_selection=None) -> str:
    from .basic_terminal import terminal_text
    # Full normalized original data, not a truncated digest or preflight.
    return terminal_text(json.dumps(plan_document(graph, reuse_selection=reuse_selection),
                                    ensure_ascii=False, indent=2), multiline=True)


def review_arguments(line: str) -> tuple[Path, str]:
    # The ordinary CLI already uses FILE -- PROMPT; parse only the file
    # selector with shlex. The actual prompt has no second shell expansion.
    raw_path, boundary, prompt = line.partition(" -- ")
    files = shlex.split(raw_path)
    if not boundary or len(files) != 1 or not prompt.strip():
        raise ValueError("usage: /workflow-file FILE -- PROMPT")
    return Path(files[0]), prompt


def review_for_owner(session, graph: AgentWorkflowGraph, prompt: str, *, reuse_selection=None) -> bool:
    """Show this exact graph and prompt, then allow just explicit human confirmation."""
    from .basic_terminal import terminal_text
    # Already selected current owner/session details; no extra profile read,
    # tool discovery, preflight, or approval. The original launch resolves
    # its selected profile and capability at effect time.
    print("[Original workflow plan review: main-session independent child; not launched]\n"
          + "Session: " + terminal_text(session.root) + "\n"
          + "Current execution selection: " + terminal_text(session.execution_config_path) + "\n"
          + displayed_graph(graph, reuse_selection=reuse_selection) + "\n"
          + "Prompt (terminal controls escaped for display):\n"
          + terminal_text(prompt, multiline=True) + "\n"
          + "[Graph structure is valid only. Actual tool, profile, provider and "
            "resource authorization remains the original launch's responsibility. "
            "The original owner may also activate existing committed work.]"
          + ("\n[Selected reuse only: source locator, not an access grant. Confirm this exact original "
             "output, ingress, purpose and destination only when its current authorized durable use "
             "and actual processing are independently permitted. No material has been delivered.]"
             if reuse_selection is not None else ""),
          flush=True)
    try:
        confirmation = input(
            "Type yes to launch this reviewed graph, prompt and selected reuse ingress, anything else to cancel: "
            if reuse_selection is not None else
            "Type yes to launch this reviewed graph and prompt, anything else to cancel: ")
    except (EOFError, KeyboardInterrupt):
        print("\n[Workflow plan cancelled; no graph launch requested]", flush=True)
        return False
    if confirmation.strip().lower() != "yes":
        print("[Workflow plan cancelled; no graph launch requested]", flush=True)
        return False
    return True
