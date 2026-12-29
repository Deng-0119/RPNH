"""Explicit self-session workboard. Optional registered child locators, not child results."""
from __future__ import annotations
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace

from cpn.rpnh.session_access import inspect_main_session_root
from cpn.rpnh.main_session import MainSession
from cpn.rpnh.registry._registry import _RegistryCore
from cpn.rpnh.registry.main_thread import MainThreadRegistry, _parse_ref
from cpn.rpnh.registry.identities import TypedId
from cpn.rpnh.registry.publication import _ref_payload
from cpn.rpnh.registry.resource_service import _ResourceServiceKernel
from cpn.rpnh.registry.run_authority import read_run_execution
from cpn.rpnh.agent_tasks import agent_task_catalog
from cpn.rpnh.task_control import TaskControl

SCHEMA = "rpnh/self_session_workboard/v1"
_EXPECTED = (OSError, RuntimeError, TypeError, ValueError, sqlite3.Error)

def _utc():
    return datetime.now(timezone.utc).isoformat()

def _owned_dir(value):
    p = Path(value)
    if (not p.is_absolute() or not p.is_dir() or p.is_symlink()
            or p.resolve(strict=True) != p or p.stat().st_uid != os.geteuid()):
        raise ValueError("explicit local self-owned directory unavailable")
    return p

def _registry_core(root, *, native):
    # An explicit locator is not a read grant. The original OS reader must
    # have the existing self-owned direct Registry, not an indirect other one.
    root = _owned_dir(root)
    internal = _owned_dir(root / ".registry_v1")
    objects = _owned_dir(internal / "objects")
    db = internal / "registry.sqlite3"
    if (not db.is_file() or db.is_symlink() or db.resolve(strict=True) != db
            or db.stat().st_uid != os.geteuid()):
        raise ValueError("selected direct Registry database unavailable")
    kwargs = {"catalog":agent_task_catalog()} if native else {}
    core = _RegistryCore(root, create=False, read_only=True, **kwargs)
    if (not core.read_only or not core.event_store.read_only or not core.object_store.read_only
            or core.run_dir != root or core.event_store.path != db
            or core.object_store.root != objects):
        raise ValueError("selected direct Registry reader differs")
    return core

_LINK_SCOPE = "registered_main_thread_child_links_only"

def _link_observation(header, *, freshness, rows=None, reason=None):
    # Presence of a parent locator or earlier header is not a child read grant.
    result = {"scope":_LINK_SCOPE, "freshness":freshness,
              "observed_at":_utc(),
              "task_id":None, "branch_id":None, "thread_ref":None,
              "canonical_through_ordinal":None, "writer_epoch":None,
              "count":None, "rows":None,
              "child_registry_db_checked":False, "result_body_verified":False,
              "live_process_checked":False, "history_integrity":"not_checked"}
    if header is not None:
        for field in ("task_id","branch_id","thread_ref",
                      "canonical_through_ordinal","writer_epoch"):
            result[field] = header.get(field)
    if freshness == "observed_current_cut":
        result["rows"] = rows
        result["count"] = len(rows)
    else:
        result["reason"] = reason
    return result

def _link_rows(lineages):
    # Only the five existing registered locator fields, after the original
    # canonical link validator. Never project a child location or native refs.
    return [{"link_ref":_ref_payload(ref),
             "origin_main_turn_ref":document["origin_main_turn_ref"],
             "task_control_id":document["task_control_id"],
             "task_kind":document["task_kind"],
             "recorded_state":document["state"]}
            for ref,document in (lineage[-1] for lineage in lineages)]

def _registered_child_links(reader, header):
    if header["freshness"] != "observed_current_cut":
        return _link_observation(header, freshness=header["freshness"],
                                 reason="selected_parent_header_not_current")
    core = reader.core
    store = core.event_store
    # This header was returned by this reader just above; it is never loaded
    # from the caller. Bind its view to the actual source and boundary event.
    through = header["canonical_through_ordinal"]
    epoch = header["writer_epoch"]
    def current():
        return (store.max_ordinal() == through and store.writer_epoch == epoch
                and store.get_meta("task_id") == str(core.task_id)
                and store.get_meta("branch_id") == core.branch_id)
    if (not core.read_only or header["task_id"] != str(core.task_id)
            or header["branch_id"] != core.branch_id):
        raise ValueError("selected parent header source differs")
    if not current():
        return _link_observation(header, freshness="earlier_cut_current_unknown",
                                 reason="selected_parent_advanced")
    boundary = store.event_by_id(TypedId.parse(header["boundary_event_id"], expected="event"))
    thread = _parse_ref(header["thread_ref"])
    if (boundary is None or boundary.ordinal != through
            or boundary.task_id != core.task_id or boundary.branch_id != core.branch_id
            or thread.entity_type != "main_thread/v1"
            or thread.entity_id.kind != "resource" or thread.version_id.kind != "resource_version"):
        raise ValueError("selected parent boundary or thread identity differs")
    view = store.canonical_view(through_ordinal=through)
    # The existing validator reads canonical links and validates their source
    # path geometry and exact origin when present; it never opens a child DB.
    rows = _link_rows(reader._child_registry_link_lineages(thread.entity_id, view=view))
    if not current():
        return _link_observation(header, freshness="earlier_cut_current_unknown",
                                 reason="selected_parent_advanced")
    return _link_observation(header, freshness="observed_current_cut", rows=rows)

def _header(root, *, navigation_eligible, registered_child_links=False):
    root = _owned_dir(root)
    if not navigation_eligible:
        # Navigation already supplies the original exact nonlegacy profile
        # inspection for an eligible entry; do not read that profile twice.
        inspect_main_session_root(root, allow_legacy_fallback=False)
    core = _registry_core(root / MainSession.REGISTRY_DIR, native=False)
    reader = MainThreadRegistry(core, session_root=root)
    result = {**reader.observe_registered_header(),"observed_at":_utc()}
    if not registered_child_links:
        return result
    try:
        links = _registered_child_links(reader, result)
    except _EXPECTED:
        links = _link_observation(result, freshness="unavailable",
                                  reason="selected_registered_child_links_unavailable")
    # The independent header's recorded values survive. If a later part of
    # this same observation actually saw advancement, do not claim current.
    if links["freshness"] == "earlier_cut_current_unknown":
        result["freshness"] = "earlier_cut_current_unknown"
    return result, links

def _native_metadata(root):
    core = _registry_core(root, native=True)
    kernel = _ResourceServiceKernel(core)
    read = read_run_execution(core, kernel)
    cut = read.cut
    terminal = read.terminal
    out = {"scope":"independent_native_run_metadata_only",
           "observed_at":_utc(),"freshness":"observed_current_cut",
           "physical_head":cut.physical_head,"writer_epoch":cut.writer_epoch,
           "task_ref":_ref_payload(read.task_ref),"run_ref":_ref_payload(read.run_ref),
           "authority_ref":_ref_payload(read.authority_ref),
           "checkpoint_ref":_ref_payload(read.checkpoint_ref),
           "execution_generation":read.execution_generation,
           "recorded_execution_status":read.status,
           "terminal_metadata":None,"result_body_verified":False,
           "live_process_checked":False,"business_review":False,
           "parent_attachment_checked":False}
    if terminal is not None:
        out["terminal_metadata"]={"run_outcome":terminal.run_outcome,
            "evidence_ref":_ref_payload(terminal.evidence_ref),
            "checkpoint_ref":_ref_payload(terminal.checkpoint_ref),
            "index_ref":_ref_payload(terminal.index_ref),
            "occurrence_ref":_ref_payload(terminal.occurrence_ref),
            "result_ref":_ref_payload(terminal.result_ref)}
    # Existing native Reader fence, after selected metadata projection. No
    # additional body reads, no original pending-state/Owner reconciliation.
    cut.assert_unchanged(core)
    return out

def _unknown(scope, reason):
    # Do not echo arbitrary OS errors or a hidden local record/spec path.
    return {"scope":scope,"freshness":"unavailable","reason":reason,
            "observed_at":_utc(),"live_process_checked":False}

def workboard(nav,args):
    registered_child_links = getattr(args, "registered_child_links", False)
    if registered_child_links and (len(args.session)+len(args.root)!=1
                                   or args.native_run or args.whole_controller_task):
        from cpn.rpnh_sessions import NavigationError
        raise NavigationError("registered child links require exactly one explicit parent and no independent child selectors")
    if not args.session and not args.root:
        from cpn.rpnh_sessions import NavigationError
        raise NavigationError("select at least one explicit session or root")
    report={"schema":SCHEMA,"status":"observed","parents":[],"independent_children":[],
            "child_selection":"not_selected" if not (args.native_run or args.whole_controller_task) else "explicit",
            "cross_source_transaction":False,"owner_or_scheduler_operation":False}
    projects={};header_cache={};native_cache={};controllers={}
    # Independent rows should remain usable when another explicitly selected row
    # cannot be read. No implicit retry, alternative root or full history.
    def header_row(selector,root,eligible):
        row={"selector":selector,"observation":None}
        if registered_child_links:
            if root is None:
                row["observation"]=_unknown("registered_main_thread_header_only","selected_locator_unavailable")
                row["registered_child_links"]=_link_observation(None,freshness="unavailable",
                                                               reason="selected_locator_unavailable")
            else:
                try:
                    row["observation"],row["registered_child_links"]=_header(
                        Path(root),navigation_eligible=eligible,registered_child_links=True)
                except _EXPECTED:
                    row["observation"]=_unknown("registered_main_thread_header_only","selected_header_unavailable")
                    row["registered_child_links"]=_link_observation(None,freshness="unavailable",
                                                                   reason="selected_header_unavailable")
            if row["registered_child_links"]["freshness"]!="observed_current_cut":
                report["status"]="partial"
        elif root is None:
            row["observation"]=_unknown("registered_main_thread_header_only","selected_locator_unavailable")
        else:
            key=str(root)
            if key not in header_cache:
                try:header_cache[key]=_header(Path(root),navigation_eligible=eligible)
                except _EXPECTED:
                    header_cache[key]=_unknown("registered_main_thread_header_only","selected_header_unavailable")
            row["observation"]=header_cache[key]
        report["parents"].append(row)
        if row["observation"]["freshness"]!="observed_current_cut":
            report["status"]="partial"
    for project,entry in args.session:
        selector={"kind":"navigation_entry","project":project,"entry":entry}
        root=None
        try:
            if project not in projects:
                try:projects[project]=nav.list_project(nav.project(project))
                except _EXPECTED:projects[project]=None
            pr=projects[project]
            if pr is not None:
                resolution=nav.resolve_report({"projects":[pr]},SimpleNamespace(entry=entry,title=None))
                selector["locator_status"]=resolution["status"]
                if resolution["status"]=="selected":
                    root=resolution["selected"]["root"]
                    selector["root"]=root
                    selector["project_directory"]=resolution["selected"]["project_directory"]
            else:selector["locator_status"]="unknown"
        except _EXPECTED:
            selector["locator_status"]="unknown"
        header_row(selector,root,True)
    for root in args.root:
        header_row({"kind":"explicit_main_root","root":str(root)},root,False)

    def native_row(selector, root):
        row={"selector":selector,"observation":None}
        if root is None:
            row["observation"]=_unknown("independent_native_run_metadata_only","selected_child_unavailable")
        else:
            key=str(root)
            if key not in native_cache:
                try:native_cache[key]=_native_metadata(Path(root))
                except _EXPECTED:
                    native_cache[key]=_unknown("independent_native_run_metadata_only","selected_native_reader_unavailable")
            row["observation"]=native_cache[key]
        report["independent_children"].append(row)
        if row["observation"]["freshness"]!="observed_current_cut":
            report["status"]="partial"
    for root in args.native_run:
        native_row({"kind":"explicit_native_run","root":str(root)},root)
    for controller,task_id in args.whole_controller_task:
        selector={"kind":"explicit_whole_controller_task","controller":controller,"task_id":task_id,
                  "whole_controller_read_explicit":True,"parent_attachment_checked":False}
        root=None
        try:
            if controller not in controllers:
                try:controllers[controller]=TaskControl(_owned_dir(controller),recover_pending_launches=False)
                except _EXPECTED:controllers[controller]=None
            current=controllers[controller]
            if current is not None:
                task=current.get(task_id)
                root=task.run_dir
                # Original selected controller record determines the native
                # path; do not associate it with any parent selected above.
        except _EXPECTED:pass
        native_row(selector,root)
    return report

def print_workboard(report,as_json):
    if as_json:
        print(json.dumps(report,ensure_ascii=True,indent=2))
        return
    from cpn.rpnh.basic_terminal import terminal_text
    print("Self-session workboard: "+terminal_text(report["status"]))
    print("Each row is a separate read window; registered state is not live-process or business completion.")
    for row in report["parents"]:
        sel=row["selector"];obs=row["observation"]
        label=(sel["project"]+"/"+sel["entry"] if sel["kind"]=="navigation_entry" else sel["root"])
        print("  Parent "+terminal_text(label)+": "+terminal_text(obs.get("recorded_state","unknown"))+
              " | "+terminal_text(obs["freshness"])+
              (" | cut="+str(obs["canonical_through_ordinal"])+" writer="+str(obs["writer_epoch"])
               if "canonical_through_ordinal" in obs else "")+" | header only; turns/links not checked")
        if "registered_child_links" in row:
            links=row["registered_child_links"]
            print("    Registered child locators: "+terminal_text(links["freshness"]) +
                  (" | count="+str(links["count"]) if links["count"] is not None else " | count unknown")+
                  " | parent registration only; no child DB, terminal or live check.")
            for item in links["rows"] or ():
                origin=item["origin_main_turn_ref"]
                print("      "+terminal_text(item["task_control_id"])+" | "+
                      terminal_text(item["task_kind"])+" | "+terminal_text(item["recorded_state"]) +
                      " | link="+terminal_text(item["link_ref"]["version_id"]) +
                      " | origin="+(terminal_text(origin["version_id"]) if origin is not None else "null"))
    if report["child_selection"]=="not_selected":
        if any("registered_child_links" in row for row in report["parents"]):
            print("  Independent native children not selected; recorded locators grant no result or body access.")
        else:
            print("  Children not selected (not a claim of no children).")
    for row in report["independent_children"]:
        sel=row["selector"];obs=row["observation"]
        name=(sel["task_id"]+" @ "+sel["controller"] if sel["kind"]=="explicit_whole_controller_task" else sel["root"])
        terminal=obs.get("terminal_metadata")
        status=obs.get("recorded_execution_status","unknown")
        print("  Independent child "+terminal_text(name)+": "+terminal_text(status)+
              (" / terminal metadata "+terminal_text(terminal["run_outcome"]) if terminal is not None else "")+
              " | "+terminal_text(obs["freshness"])+
              (" | cut="+str(obs["physical_head"])+" generation="+str(obs["execution_generation"])
               if "physical_head" in obs else "")+" | no result body or parent attachment checked")
