"""Run/resume a real offline MainSession with independently addressable workers."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import threading
import time

from runtime_support import encode


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def checked(path):
    path = Path(path).absolute()
    if path.resolve() != path:
        raise ValueError("example output must not traverse symlinks: " + str(path))
    if path.is_file() and path.stat().st_nlink != 1:
        raise ValueError("example output must not be hard linked")
    return path


def write(path, data):
    checked(path)
    pending = checked(path.with_name(path.name + ".pending"))
    pending.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    pending.replace(path)


def environment(root):
    os.environ.pop("PYTHONPATH", None)
    for name in ("home", "config", "cache", "data", "state", "ipc", "tmp", "logs"):
        checked(root / name).mkdir(exist_ok=True)
    for key, name in {"HOME": "home", "XDG_CONFIG_HOME": "config", "XDG_CACHE_HOME": "cache",
                      "XDG_DATA_HOME": "data", "XDG_STATE_HOME": "state", "XDG_RUNTIME_DIR": "ipc",
                      "TMPDIR": "tmp"}.items():
        os.environ[key] = str(root / name)
    os.environ.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1", RPNH_UPDATES="off",
                      PYTHONUNBUFFERED="1", RPNH_PLUGIN_CONFIG=str(root / "plugins.json"))


def prepare(root, source):
    if (root / "execution.json").exists():
        raise ValueError("already prepared; use run or resume")
    from generate_input import generate
    document = json.loads(source.read_text()) if source else generate(8)
    write(root / "input.json", document)
    write(root / "plugins.json", {"schema_version": "rpnh/plugins/v1", "plugins": []})
    write(root / "adapter.json", {"schema_version": "local_process_adapter_config/v1",
          "adapter_kind": "local_process", "model_condition": "large-team-offline-v1",
          "argv": ["{python}", str(Path(__file__).with_name("runtime_support.py").resolve()), "--decide"],
          "probe_argv": ["{python}", "-c", "pass"], "env": {}, "inherit_env": []})
    write(root / "execution.json", {"schema_version": "llm_execution_selection/v1",
          "adapter_kind": "local_process", "model_condition": "large-team-offline-v1",
          "adapter_config_path": str(root / "adapter.json"), "timeout_seconds": 120,
          "max_output_tokens": 4096, "max_response_bytes": 131072})


def process_witness(stop, output):
    seen = set()
    with checked(output).open("x") as stream:
        while not stop.is_set():
            pending = [(os.getpid(), None)]
            while pending:
                pid, parent = pending.pop()
                proc = Path("/proc") / str(pid)
                try:
                    args = (proc / "cmdline").read_bytes().decode(errors="replace").split("\0")
                    ticks = int((proc / "stat").read_text().rsplit(")", 1)[1].split()[19])
                    if (pid, ticks) not in seen:
                        stream.write(encode({"utc": now(), "monotonic": time.monotonic(), "pid": pid,
                                             "parent": parent, "start_ticks": ticks, "args": args}) + "\n")
                        stream.flush()
                        seen.add((pid, ticks))
                    for file in (proc / "task").glob("*/children"):
                        pending.extend((int(x), pid) for x in file.read_text().split())
                except (FileNotFoundError, ProcessLookupError):
                    pass
            stop.wait(0.05)


def run(root, size, replace_incomplete=()):
    from cpn.rpnh.agent_tasks import AgentStage
    from cpn.rpnh.main_session import MainSession
    from cpn.rpnh.session_access import MainSessionOwnerLease
    session_root = root / "s"
    resuming = session_root.exists()
    lease = (MainSessionOwnerLease.acquire(session_root) if resuming else
             MainSessionOwnerLease.reserve_for_creation(session_root))
    state_path = root / "jobs.json"
    unreadable_pointer = None
    try:
        jobs = json.loads(state_path.read_text()) if state_path.exists() else {}
    except (ValueError, UnicodeError):
        unreadable_pointer = checked(root / f"jobs-unreadable-{time.time_ns()}.json")
        checked(state_path).rename(unreadable_pointer)
        jobs = {}
    attempt = len(list((root / "logs").glob("events-*.jsonl"))) + 1
    log = checked(root / "logs" / f"events-{attempt}.jsonl").open("x", buffering=1)
    def record(event, **fields):
        log.write(encode({"utc": now(), "monotonic": time.monotonic(), "event": event, **fields}) + "\n")
    stop = threading.Event()
    observer = threading.Thread(target=process_witness, args=(stop, root / "logs" / f"processes-{attempt}.jsonl"))
    observer.start()
    control = None
    try:
        with lease:
            session = MainSession(session_root, root / "execution.json", owner_lease=lease,
                                  resume=resuming, owner_root_reserved=not resuming)
            control = session.task_control
            record("opened", resume=resuming, size=size, python=sys.executable)
            if unreadable_pointer is not None:
                record("derived_pointer_unreadable", preserved=str(unreadable_pointer))
            candidates = {}
            for item in control.list():
                handle = control.get(item["task_id"])
                prefix = "Synthetic grouped BOM: "
                if not handle.spec.prompt.startswith(prefix):
                    raise ValueError("session contains a task outside this example")
                key, marker, previous = handle.spec.prompt[len(prefix):].partition("; replaces=")
                candidates.setdefault(key, []).append((handle, previous if marker else None))
            recovered = {}
            for key, rows in candidates.items():
                superseded = {previous for handle, previous in rows if previous}
                if not superseded <= {handle.task_id for handle, previous in rows}:
                    raise ValueError("replacement spec refers outside its assignment lineage")
                selected = [handle for handle, previous in rows if handle.task_id not in superseded]
                if len(selected) != 1:
                    raise ValueError("multiple native tasks claim one example assignment")
                handle = selected[0]
                recovered[key] = {"task_id": handle.task_id, "run_dir": str(handle.run_dir)}
            for key, pointer in jobs.items():
                originals = [{"task_id": handle.task_id, "run_dir": str(handle.run_dir)}
                             for handle, previous in candidates.get(key, [])]
                if pointer not in originals:
                    raise ValueError("job pointer differs from original TaskControl spec")
            jobs = recovered
            write(state_path, jobs)
            replacements = {}
            for key in replace_incomplete:
                if key not in jobs:
                    raise ValueError("replacement requires an existing assignment")
                handle = control.get(jobs[key]["task_id"])
                already_replacement = "; replaces=" in handle.spec.prompt
                if handle.process.poll() is None:
                    if already_replacement:
                        continue
                    raise ValueError("cannot replace a live native worker")
                import sqlite3
                database = handle.run_dir / ".registry_v1" / "registry.sqlite3"
                with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as connection:
                    connection.execute("PRAGMA query_only=ON")
                    types = dict(connection.execute("SELECT object_type,count(*) FROM objects GROUP BY object_type"))
                    events = dict(connection.execute("SELECT event_type,count(*) FROM events GROUP BY event_type"))
                forbidden = ("checkpoint", "firing", "execution_authority", "terminal", "provider_attempt")
                if any(any(token in kind.lower() for token in forbidden) for kind in [*types, *events]):
                    if already_replacement:
                        continue  # Reuse its settled result or recover its existing checkpoint.
                    raise ValueError("task has execution evidence; use its original checkpoint, not replacement")
                replacements[key] = handle.task_id
                record("uninitialized_replacement_authorized", key=key, original=jobs[key],
                       object_counts=types, event_counts=events)
            def native_launch(*args, **kwargs):
                # Original MainSession reconciliation uses a zero-timeout SQLite
                # reader. Concurrent child commits can briefly make a previously
                # attached Registry unreadable. Retry only this observed error;
                # every attempt still performs the original identity checks.
                from cpn.rpnh.registry.main_thread import MainThreadAuthorityError
                deadline = time.monotonic() + 30
                while True:
                    existing = [control.get(item["task_id"]) for item in control.list()
                                if control.get(item["task_id"]).spec.prompt == args[0]]
                    if len(existing) > 1:
                        raise ValueError("duplicate original task specs for one assignment")
                    if existing:
                        return existing[0]
                    try:
                        return session.launch(*args, **kwargs)
                    except MainThreadAuthorityError as exc:
                        if (str(exc) != "attached child Registry is no longer readable"
                                or time.monotonic() >= deadline):
                            raise
                        record("native_launch_read_retry", reason=str(exc))
                        time.sleep(0.25)
            def launch(key, job, handoff=False):
                if key in jobs and key not in replacements:
                    return jobs[key]["task_id"]
                job.update(input=str(root / "input.json"))
                prompt = "Synthetic grouped BOM: " + key
                if key in replacements:
                    job["replaces_task_id"] = replacements[key]
                    prompt += "; replaces=" + replacements[key]
                if handoff:
                    from cpn.rpnh.agent_workflows import AgentWorkflowGraph
                    draft = dict(job, stage="draft")
                    job.update(stage="worker", wait_for_handoff=str(root / "handoff.release"))
                    graph = AgentWorkflowGraph.from_mapping({"nodes": [
                        {"node_id": "draft", "instruction": "LARGE_TEAM_JOB=" + encode(draft),
                         "input_ports": [{"port_id": "request", "artifact_id": "task"}],
                         "output_ports": [{"port_id": "result", "artifact_id": "draft"}]},
                        {"node_id": "worker", "instruction": "LARGE_TEAM_JOB=" + encode(job),
                         "input_ports": [{"port_id": "request", "artifact_id": "draft"}],
                         "output_ports": [{"port_id": "result", "artifact_id": "result"}]}],
                        "arcs": [{"arc_id": "draft_to_worker", "source": {"node_id": "draft", "port_id": "result"},
                                  "target": {"node_id": "worker", "port_id": "request"}, "kind": "dependency"}],
                        "ingress": {"node_id": "draft", "port_id": "request"},
                        "egress": {"node_id": "worker", "port_id": "result"}, "max_rework_cycles": 0})
                    handle = native_launch(prompt, workflow_graph=graph)
                else:
                    stages = (AgentStage("worker", "LARGE_TEAM_JOB=" + encode(job)),)
                    handle = native_launch(prompt, stages)
                jobs[key] = {"task_id": handle.task_id, "run_dir": str(handle.run_dir)}
                replacements.pop(key, None)
                write(state_path, jobs)
                record("launched", key=key, **jobs[key])
                return handle.task_id
            def await_terminal(key):
                task = jobs[key]["task_id"]
                deadline = time.monotonic() + 180
                while time.monotonic() < deadline:
                    status = control.status(task)
                    if (status["process_status"] in {"EXITED", "STOPPED"}
                            and "execution_status" not in status.get("registry", {})):
                        # A closing owner socket can race status()'s snapshot.
                        # Read the original durable authority before classifying
                        # an exited process as an unfinished business task.
                        status["registry"] = control._read_terminal_status(control.get(task).run_dir)
                        record("closed_socket_registry_read", task_id=task, registry=status["registry"])
                    if status.get("registry", {}).get("execution_status") == "terminal":
                        result = control.result(task)
                        record("terminal", key=key, status=status, result=result)
                        return dict(jobs[key], terminal_result_ref=result["terminal_result_ref"],
                                    terminal_evidence_ref=result["terminal_evidence_ref"])
                    if status.get("registry", {}).get("execution_status") == "stopped_by_owner":
                        record("recovery_resume", key=key, checkpoints=control.checkpoints(task),
                               receipt=control.resume(task))
                        time.sleep(0.25)
                        continue
                    if status["process_status"] in {"STOPPED", "FAILED", "EXITED"}:
                        raise RuntimeError("worker did not settle: " + encode(status))
                    time.sleep(0.25)
                raise TimeoutError("worker timed out " + task)
            groups = [x["group"] for x in json.loads((root / "input.json").read_text())["groups"]]
            count = 2 if size == 2 else 8
            if len(groups) < count or (size == 20 and len(groups) != 8):
                raise ValueError("small run requires at least two groups; scale requires exactly eight")
            for index, group in enumerate(groups[:count]):
                launch("prepare-" + group, {"role": "prepare", "group": group},
                       handoff=size == 20 and group == groups[7])
                if index % 2 == 1 and not (size == 20 and index == 7):
                    for ready in groups[index - 1:index + 1]:
                        await_terminal("prepare-" + ready)
            if size == 20 and not (root / "handoff.release").exists():
                task = jobs["prepare-" + groups[7]]["task_id"]
                if control.get(task).process.poll() is not None:
                    status = control._read_terminal_status(control.get(task).run_dir)
                    if status["execution_status"] == "stopped_by_owner":
                        record("handoff_setup_recovery_resume", checkpoints=control.checkpoints(task),
                               receipt=control.resume(task))
                deadline = time.monotonic() + 120
                while not (root / "handoff.waiting").exists():
                    if time.monotonic() > deadline:
                        raise TimeoutError("handoff stage did not start")
                    time.sleep(0.2)
                record("handoff_before", task_id=task, checkpoints=control.checkpoints(task))
                record("handoff_stop", receipt=control.stop(task))
                while control.get(task).process.poll() is None:
                    time.sleep(0.2)
                record("handoff_stopped", status=control.status(task), checkpoints=control.checkpoints(task))
                checked(root / "handoff.release").write_text("simulated next shift accepts the original checkpoint\n")
                record("handoff_resume", receipt=control.resume(task))
            prepared = {group: await_terminal("prepare-" + group) for group in groups[:count]}
            if size == 20:
                for index, group in enumerate(groups[:8]):
                    launch("check-" + group, {"role": "check", "group": group, "upstream": [prepared[group]]})
                    if index % 2 == 1:
                        for ready in groups[index - 1:index + 1]:
                            await_terminal("check-" + ready)
                checks = {group: await_terminal("check-" + group) for group in groups[:8]}
                partitions = [groups[:3], groups[3:6], groups[6:8], groups[:8]]
                for index, subset in enumerate(partitions):
                    launch("audit-" + str(index), {"role": "audit", "groups": subset,
                                                   "upstream": [checks[group] for group in subset]})
                    if index % 2 == 1:
                        for ready in range(index - 1, index + 1):
                            await_terminal("audit-" + str(ready))
                for index in range(4):
                    await_terminal("audit-" + str(index))
                result = control.result(jobs["audit-3"]["task_id"])["output"]
                write(root / "merged.json", json.loads(result) if isinstance(result, str) else result)
            receipts = {key: {"status": control.status(pointer["task_id"]),
                              "result": control.result(pointer["task_id"])} for key, pointer in jobs.items()}
            record("native_links_reconciled", links=list(session.reconcile_child_registry_links()))
            write(root / f"receipts-{size}.json", receipts)
            native = []
            for key, receipt in receipts.items():
                result = receipt["result"]
                output = result["output"]
                output = json.loads(output) if isinstance(output, str) else output
                native.append({"task_id": result["task_id"], "role": output["role"],
                               "group": output.get("report", {}).get("group"),
                               "terminal_result_ref": result["terminal_result_ref"],
                               "terminal_evidence_ref": result["terminal_evidence_ref"], "output": output})
            write(root / "native_receipts.json", {"tasks": native})
            record("finished", children=len(jobs))
    except BaseException as exc:
        record("failure", type=type(exc).__name__, message=str(exc))
        # Keep a recoverable native checkpoint before an enclosing terminal
        # session cleans up its children after this controller exits.
        if control is not None:
            stopping = []
            for item in control.list():
                task = item["task_id"]
                try:
                    if control.get(task).process.poll() is None:
                        record("failure_stop", receipt=control.stop(task, startup_safe=True))
                        stopping.append(task)
                except Exception as stop_error:
                    record("failure_stop_unavailable", task_id=task, message=str(stop_error))
            deadline = time.monotonic() + 90
            while stopping and time.monotonic() < deadline:
                for task in list(stopping):
                    if control.get(task).process.poll() is not None:
                        record("failure_worker_quiesced", status=control.status(task))
                        stopping.remove(task)
                time.sleep(0.1)
            if stopping:
                record("failure_workers_still_active", tasks=stopping)
        raise
    finally:
        stop.set()
        observer.join()
        log.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("prepare", "run", "resume"))
    parser.add_argument("--root", type=Path, required=True, help="short absolute directory for native Unix sockets")
    parser.add_argument("--input", type=Path)
    parser.add_argument("--size", type=int, choices=(2, 20), default=2)
    parser.add_argument("--replace-incomplete", action="append", default=[], metavar="JOB",
                        help="explicitly replace a dead startup with no checkpoint/firing; retain its original Registry")
    args = parser.parse_args()
    root = checked(args.root)
    root.mkdir(parents=True, exist_ok=True)
    environment(root)
    if args.command == "prepare":
        prepare(root, args.input)
    else:
        run(root, args.size, args.replace_incomplete)


if __name__ == "__main__":
    main()
