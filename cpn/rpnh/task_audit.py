"""Metadata-only current terminal evidence under Basic's selected TaskControl."""
import sqlite3

from .agent_tasks import agent_task_catalog
from .registry._registry import _RegistryCore
from .registry.publication import _ref_payload
from .registry.resource_service import _ResourceServiceKernel
from .registry.run_authority import read_run_execution


def terminal_evidence(controller, task_id):
    """Observe the same selected child as /task ID result, without its body."""
    report = {"task_id": task_id, "scope": "current_terminal_metadata_only",
              "result_body_verified": False, "business_review": False}
    try:
        task = controller.get(task_id)
        core = _RegistryCore(task.run_dir, create=False, read_only=True,
                             catalog=agent_task_catalog())
        read = read_run_execution(core, _ResourceServiceKernel(core))
        terminal = read.terminal
        if terminal is None:
            read.cut.assert_unchanged(core)
            return {**report, "status": "not_terminal", "execution_status": read.status}
        result = {**report, "status": "evidence_only",
                  "execution_status": read.status,
                  "execution_generation": read.execution_generation,
                  "task_ref": _ref_payload(read.task_ref),
                  "run_ref": _ref_payload(read.run_ref),
                  "checkpoint_ref": _ref_payload(terminal.checkpoint_ref),
                  "terminal_evidence_ref": _ref_payload(terminal.evidence_ref),
                  "result_ref": _ref_payload(terminal.result_ref),
                  "outcome": terminal.run_outcome}
        read.cut.assert_unchanged(core)
        return result
    except (OSError, RuntimeError, TypeError, ValueError, sqlite3.Error):
        return {**report, "status": "unavailable"}
