"""Owner-scoped exact selected-text request receipt; no execution or mutation."""
from __future__ import annotations

from pathlib import Path
import re


def unknown_selected_text_request(request_id: str) -> dict:
    # The same result covers missing, malformed linkage, no current authority,
    # revoked owner binding and concurrent advancement. No existence oracle.
    return {"requestId": request_id, "observation": "unavailable_or_unknown"}


def observe_selected_text_request(session, request_id: str, address_id: str, *, held) -> dict:
    """Only the original current authenticated owner may call this observation.

    The caller derives address_id using the original frontend launch identity.
    It is never client-supplied. Reuse the parent canonical link validator and
    admitted manifest parser; do not reconcile, poll, spawn, read child DBs or
    evaluate a model profile.
    """
    from .registry.identities import TypedId
    from .registry.main_thread import _parse_ref
    from .task_control import _read_task_record, _task_file_observation

    unknown = unknown_selected_text_request(request_id)
    if (type(request_id) is not str or not re.fullmatch(r"[A-Za-z0-9._:-]{1,160}", request_id)
            or type(address_id) is not str or not re.fullmatch(r"[0-9a-f]{32}", address_id)):
        return unknown

    held()
    # Existing MainSession read-only Registry accessor: no second authority.
    reader = session.history_registry
    core = reader.core
    store = core.event_store
    owner_core = session._registry_core
    if (not core.read_only or not store.read_only or not core.object_store.read_only
            or core.run_dir != owner_core.run_dir or core.task_id != owner_core.task_id
            or core.branch_id != owner_core.branch_id
            or reader.child_path_root != session.child_path_root):
        return unknown

    header = reader.observe_registered_header()
    if header["freshness"] != "observed_current_cut":
        return unknown
    through = header["canonical_through_ordinal"]
    epoch = header["writer_epoch"]

    def current():
        return (store.max_ordinal() == through and store.writer_epoch == epoch
                and store.get_meta("task_id") == str(core.task_id)
                and store.get_meta("branch_id") == core.branch_id)

    if (header["task_id"] != str(core.task_id) or header["branch_id"] != core.branch_id
            or not current()):
        return unknown

    boundary = store.event_by_id(TypedId.parse(header["boundary_event_id"], expected="event"))
    thread = _parse_ref(header["thread_ref"])
    if (boundary is None or boundary.ordinal != through
            or boundary.task_id != core.task_id or boundary.branch_id != core.branch_id
            or thread.entity_type != "main_thread/v1"
            or thread.entity_id.kind != "resource" or thread.version_id.kind != "resource_version"):
        return unknown

    # Exact current-parent relative path; no direct concatenation of request_id,
    # no incoming path, and no traversal of any child Registry.
    tasks_root = session.child_path_root / "tasks"
    expected = tasks_root / "runs" / ("frontend-agent-" + address_id)
    relative = reader.relative_child_path(expected)
    if reader.resolve_child_path(relative) != expected:
        return unknown

    view = store.canonical_view(through_ordinal=through)
    # Verifies all canonical parent child-link lineages, including duplicate
    # paths/identities and their origin refs. Does not open child databases.
    lineages = reader._child_registry_link_lineages(thread.entity_id, view=view)
    matches = [lineage[-1][1] for lineage in lineages
               if lineage[-1][1]["registry_relative_path"] == relative]
    if len(matches) != 1:
        return unknown
    link = matches[0]
    if (link["task_kind"] != "single_agent"
            or link["origin_main_turn_ref"] is not None
            or link["state"] not in {"launch_registered", "registry_attached"}):
        return unknown
    task_id = link["task_control_id"]
    if type(task_id) is not str or not re.fullmatch(r"task-[0-9a-f]{12}", task_id):
        return unknown

    # Only the admitted handle named by the one original canonical link.
    # Never use list/get/status/_matching_handle or inspect_task_inventory.
    control = session.task_control
    if control.root != tasks_root or tasks_root.is_symlink():
        return unknown
    admitted = control._tasks.get(task_id)
    if (admitted is None or not admitted.manifest_required or admitted.kind != "single_agent"
            or admitted.task_id != task_id or admitted.run_dir != expected
            or admitted.spec.run_dir.resolve() != expected
            or not admitted.spec.selected_text_inputs
            or admitted.spec.stable_message_session is not None
            or admitted.spec_observation is None):
        return unknown
    manifest_root = control.root / "manifests"
    specs_root = control.root / "specs"
    if (manifest_root.is_symlink() or specs_root.is_symlink()
            or not manifest_root.is_dir() or not specs_root.is_dir()):
        return unknown
    manifest_path = manifest_root / (task_id + ".json")
    spec_path = specs_root / (task_id + ".json")
    before_spec = _task_file_observation(spec_path)
    if before_spec != admitted.spec_observation:
        return unknown

    held()
    if not current():
        return unknown
    originally_admitted_spec = admitted.spec
    # Existing one-record parser uses its cached spec on the unchanged file.
    # If the exact spec races with this call, the original authenticated owner
    # may read that one spec in the parser; we reject the changed observation.
    # No invocation of its process poll or owner channel.
    observed, files, _ = _read_task_record(control.root, manifest_path, cached=admitted)
    if (observed.task_id != task_id or not observed.manifest_required
            or observed.kind != "single_agent" or observed.run_dir != expected
            or observed.spec_observation != before_spec
            or observed.spec is not originally_admitted_spec
            or not observed.spec.selected_text_inputs
            or observed.spec.stable_message_session is not None
            or len(files) != 2 or {path for path, _ in files} != {manifest_path, spec_path}
            or any(_task_file_observation(path) != fact for path, fact in files)
            or control._tasks.get(task_id) is not admitted
            or admitted.spec is not originally_admitted_spec
            or admitted.spec_observation != before_spec):
        return unknown
    held()
    if not current():
        return unknown
    # This is the original registered launch identity, not process liveness,
    # worker generation, receipt delivery, business outcome or terminal state.
    return {
        "requestId": request_id,
        "observation": "launch_registered_not_terminal",
        "native_reply": {"task_id": task_id, "kind": "single_agent",
                         "status": "launch_registered_not_terminal"},
    }
