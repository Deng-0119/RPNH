"""Read original MainSession/child Registries; never start, reconcile or mutate them."""
import argparse
import importlib.metadata
import json
import sqlite3
from pathlib import Path


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify(root, count, uninitialized_count=0):
    from cpn.rpnh.agent_tasks import agent_task_catalog
    from cpn.rpnh.registry._registry import _RegistryCore
    from cpn.rpnh.registry.main_thread import MainThreadRegistry
    from cpn.rpnh.registry.publication import _ref_payload
    from cpn.rpnh.registry.resource_service import _ResourceServiceKernel
    from cpn.rpnh.registry.run_authority import read_run_execution, read_run_terminal_bytes
    from verify_result import recompute
    session = root.resolve(strict=True) / "s"
    parent = _RegistryCore(session / "main", create=False, read_only=True)
    thread = MainThreadRegistry(parent, session_root=session)
    cut = thread.capture_read_cut()
    epoch = parent.event_store.writer_epoch
    links = thread.project_thread_at(cut).child_links
    require(len(links) == count + uninitialized_count, "original parent launch count differs")
    require(len({x.task_control_id for x in links}) == count + uninitialized_count, "duplicate child control identity")
    source = json.loads((root / "input.json").read_text())
    oracle = {x["group"]: x for x in recompute(source)["groups"]}
    tasks, fences, uninitialized = [], [], []
    for link in links:
        _, raw_document = thread._read_registered_bytes(parent, link.link_ref,
            expected_type="main_child_registry_link/v1", view=cut.view)
        document = json.loads(raw_document)
        require(document["main_thread_id"] == _ref_payload(cut.thread_ref)["logical_id"], "wrong parent")
        require(document["task_control_id"] == link.task_control_id, "wrong control identity")
        path = thread.resolve_child_path(document["registry_relative_path"])
        # An interrupted first initialization can leave a registered launch with
        # no execution authority. It is not a completed task. Only admit this
        # separately requested case after original physical evidence proves no
        # checkpoint, provider attempt, settlement or terminal was produced.
        database = path / ".registry_v1" / "registry.sqlite3"
        with sqlite3.connect(database.resolve(strict=True).as_uri() + "?mode=ro", uri=True) as db:
            db.execute("BEGIN")
            kinds = ("run_execution_authority/v1", "marking_checkpoint/v1",
                     "run_terminal_evidence/v1", "final_result_index/v1", "provider_attempt_spec/v1")
            counts = {kind: db.execute("SELECT count(*) FROM objects WHERE object_type=?", (kind,)).fetchone()[0]
                      for kind in kinds}
            settled = db.execute("SELECT count(*) FROM events WHERE event_type=?",
                                 ("transition_firing_settled/v1",)).fetchone()[0]
            physical_head = db.execute("SELECT coalesce(max(ordinal),0) FROM events").fetchone()[0]
            physical_attempts = [json.loads(row[0]) for row in db.execute(
                "SELECT metadata_json FROM objects WHERE object_type=?", ("provider_attempt_spec/v1",))]
            require(all(row["backend"] == "local_process" for row in physical_attempts),
                    "external provider attempt found, including unpublished history")
        if counts["run_execution_authority/v1"] == 0:
            require(uninitialized_count > 0 and not any(counts.values()) and settled == 0,
                    "uninitialized child has unaccounted work or was not explicitly expected")
            uninitialized.append({"task_control_id": link.task_control_id,
                "link_ref": _ref_payload(link.link_ref), "link_state": link.state,
                "physical_head": physical_head, "object_counts": counts, "settlements": 0,
                "status": "UNINITIALIZED_NOT_COMPLETE"})
            continue
        require(link.state == "registry_attached", "child Registry binding unavailable")
        child = _RegistryCore(path, create=False, read_only=True, catalog=agent_task_catalog())
        read = read_run_execution(child, _ResourceServiceKernel(child),
            expected_task_ref=document["child_task_ref"], expected_run_ref=document["child_run_ref"])
        terminal = read.terminal
        require(read.status == "terminal" and terminal is not None, "child has no current terminal")
        require(terminal.run_outcome == "complete", "child did not complete")
        head = read.cut.view.through_ordinal
        rows = lambda kind: child.event_store.canonical_object_rows(object_type=kind, through_ordinal=head)
        require(len(rows("run_terminal_evidence/v1")) == 1, "terminal is not unique")
        require(len(rows("final_result_index/v1")) == 1, "final result index is not unique")
        result = json.loads(read_run_terminal_bytes(child, read, max_bytes=terminal.result.size))
        if isinstance(result, str):
            result = json.loads(result)
        require(result["case"] == source["case"], "output input case differs")
        reports = [result["report"]] if "report" in result else result["groups"]
        require(all(item == oracle.get(item["group"]) for item in reports), "business result differs from input")
        settlements = []
        final_settlements = []
        for event in child.event_store.list_events_by_type(("transition_firing_settled/v1",)):
            if event.ordinal > head:
                continue
            ref = event.payload["operation_result_ref"]
            from cpn.rpnh.registry.identities import TypedId
            operation = child.get_version(TypedId.parse(ref["version_id"])).metadata
            record = {"ordinal": event.ordinal, "event_id": str(event.event_id),
                "firing_ref": event.payload["transition_firing_ref"], "operation_result_ref": ref,
                "outcome": operation["selected_outcome_id"]}
            settlements.append(record)
            if _ref_payload(terminal.result_ref) in operation.get("output_resource_refs", []):
                final_settlements.append(record)
        require(len(final_settlements) == 1 and final_settlements[0]["outcome"] == "complete",
            "terminal output lacks exactly one successful original settlement")
        require(read.checkpoint_ref == terminal.checkpoint_ref, "terminal checkpoint differs")
        checkpoint = child.get_version(read.checkpoint_ref.version_id).metadata
        calls = [json.loads(row["metadata_json"]) for row in rows("provider_attempt_spec/v1")]
        require(all(row["backend"] == "local_process" for row in calls), "external provider attempt found")
        manifest = json.loads((session / "main/tasks/manifests" / (link.task_control_id + ".json")).read_text())
        require(manifest["task_id"] == link.task_control_id, "runtime observation task differs")
        runtime = manifest.get("worker_runtime", {})
        tasks.append({"task_control_id": link.task_control_id, "link_ref": _ref_payload(link.link_ref),
            "task_ref": _ref_payload(read.task_ref), "run_ref": _ref_payload(read.run_ref),
            "net_ref": checkpoint["net_instance_ref"], "head": head,
            "writer_epoch": child.event_store.writer_epoch, "execution_generation": read.execution_generation,
            "checkpoint_ref": _ref_payload(read.checkpoint_ref),
            "terminal_evidence_ref": _ref_payload(terminal.evidence_ref),
            "terminal_result_ref": _ref_payload(terminal.result_ref), "final_index_ref": _ref_payload(terminal.index_ref),
            "settlements": settlements, "final_settlement": final_settlements[0],
            "model_accounting": list(child.event_store.actual_model_call_counts()),
            "model_accounting_fields": ["returned_calls", "post_limit_excess"],
            "physical_provider_attempts": len(physical_attempts), "external_provider_attempts": 0,
            "observed_worker_version": runtime.get("rpnh_version"),
            "observed_python_version": runtime.get("python_version"), "output": result})
        fences.append((child, read.cut))
    require(len(uninitialized) == uninitialized_count, "uninitialized count differs")
    require(len({x["task_ref"]["logical_id"] for x in tasks}) == count, "Registry tasks not distinct")
    require(len({x["run_ref"]["logical_id"] for x in tasks}) == count, "runs not distinct")
    roles = {role: [x for x in tasks if x["output"]["role"] == role]
             for role in ("prepare", "check", "audit")}
    require(sum(map(len, roles.values())) == count, "unexpected worker role")
    if count == 2:
        require(len(roles["prepare"]) == 2 and
            sorted(x["output"]["report"]["group"] for x in tasks) == ["A", "B"],
            "small gate requires independently prepared A and B")
    else:
        require([len(roles[x]) for x in ("prepare", "check", "audit")] == [8, 8, 4],
            "scale requires eight prepare, eight check, four audit tasks")
        for role in ("prepare", "check"):
            require(sorted(x["output"]["report"]["group"] for x in roles[role]) == sorted(oracle),
                "scale group coverage differs")
    by_task = {x["task_control_id"]: x for x in tasks}
    for task in tasks:
        for adopted in task["output"].get("adopted_versions", []):
            upstream = by_task.get(adopted["task_id"])
            require(upstream is not None, "adopted task is outside this parent")
            for field in ("terminal_result_ref", "terminal_evidence_ref"):
                require(adopted[field] == upstream[field], "adopted exact version differs")
    for child, fence in fences:
        fence.assert_unchanged(child)
    require(thread.capture_read_cut() == cut and parent.event_store.writer_epoch == epoch,
        "parent changed while reading")
    return {"status": "PASS", "scope": "original-main-session-links-and-child-settlements",
        "native_pn_parent_child": False, "version": importlib.metadata.version("rpnh-harness"),
        "parent": {"thread_ref": _ref_payload(cut.thread_ref), "task_id": str(cut.task_id),
            "boundary_event_id": str(cut.boundary_event_id), "head": cut.view.through_ordinal,
            "writer_epoch": epoch}, "children": tasks, "independent_children": len(tasks),
        "registered_launches": len(links), "uninitialized_not_complete": uninitialized}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--expect-count", type=int, choices=(2, 20), required=True)
    parser.add_argument("--uninitialized-count", type=int, default=0,
        help="separately expect retained failed launches with zero original business progress")
    args = parser.parse_args()
    try:
        require(args.uninitialized_count >= 0, "invalid uninitialized count")
        result = verify(args.root, args.expect_count, args.uninitialized_count)
    except (FileNotFoundError, PermissionError) as exc:
        print(json.dumps({"status": "UNKNOWN", "reason": str(exc)}))
        return 2
    except (ValueError, KeyError) as exc:
        print(json.dumps({"status": "REFUSED", "reason": str(exc)}))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
