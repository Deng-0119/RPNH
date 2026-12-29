"""Metadata-only current terminal evidence under Basic's selected TaskControl."""
import sqlite3

from .agent_tasks import agent_task_catalog
from .registry._registry import _RegistryCore
from .registry.publication import _ref_payload
from .registry.resource_service import _ResourceServiceKernel
from .registry.run_authority import read_run_execution


def _report(task_id):
    return {"task_id": task_id, "scope": "current_terminal_metadata_only",
            "result_body_verified": False, "business_review": False}


def _read_selected(controller, task_id, report):
    task = controller.get(task_id)
    core = _RegistryCore(task.run_dir, create=False, read_only=True,
                         catalog=agent_task_catalog())
    kernel = _ResourceServiceKernel(core)
    read = read_run_execution(core, kernel)
    terminal = read.terminal
    if terminal is None:
        read.cut.assert_unchanged(core)
        result = {**report, "status": "not_terminal", "execution_status": read.status}
    else:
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
    return task, core, kernel, read, result


def terminal_evidence(controller, task_id):
    """Observe the same selected child as /task ID result, without its body."""
    report = _report(task_id)
    try:
        return _read_selected(controller, task_id, report)[-1]
    except (OSError, RuntimeError, TypeError, ValueError, sqlite3.Error):
        return {**report, "status": "unavailable"}


def selected_recovery_info(controller, task_id, *, on_base=None):
    """One existing selected read, then opt-in diagnostics at its cut.

    A caller's original base result may be retained before the extension
    starts, so a later interruption never claims the original result failed.
    """
    from .selected_recovery import _base_cut, project, unavailable
    report = _report(task_id)
    try:
        task, core, kernel, read, base = _read_selected(controller, task_id, report)
    except (OSError, RuntimeError, TypeError, ValueError, sqlite3.Error):
        base = {**report, "status": "unavailable"}
        if on_base is not None:
            on_base(base, unavailable())
        return {"observation": base, "recovery_info": unavailable()}
    if on_base is not None:
        on_base(base, {**unavailable(), "base_cut": _base_cut(core, read)})
    return {"observation": base, "recovery_info": project(task, core, kernel, read)}
