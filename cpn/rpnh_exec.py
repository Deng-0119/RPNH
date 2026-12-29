"""Explicit headless ordinary RPNH execution and original-source receipts.

Local trusted Owner/Reader operation only. A root/ID is not authority: receipt
requires lawful whole-parent processing and selected reply disclosure; observe
requires lawful whole-controller inventory processing and selected child
disclosure. Use a narrower independently authorized origin Reader instead if
the caller has only that authority. No new service, replay, or permission.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

SCHEMA = "rpnh/ordinary_exec_receipt/v1"
KEY_PREFIX = "frontend-request/v3:"


def _parser():
    p = argparse.ArgumentParser(
        prog="rpnh exec", allow_abbrev=False,
        description="Fresh normal one-turn execution; explicit new request after a selected settled parent; "
                    "or read the original selected request or child. "
                    "Use only locally authorized sources. No automatic repeat.")
    sub = p.add_subparsers(dest="mode", required=True)
    for name in ("start", "receipt", "followup"):
        q = sub.add_parser(name, allow_abbrev=False)
        q.add_argument("--session-dir", required=True, type=Path)
        q.add_argument("--request-id", required=True)
        if name == "start":
            q.add_argument("--execution", required=True, type=Path)
            q.add_argument("--prompt", required=True, help="Text, or - for UTF-8 stdin")
        elif name == "followup":
            q.add_argument("--after-request-id", required=True,
                           help="Exact latest settled original request in this parent")
            q.add_argument("--prompt", required=True, help="New text, or - for UTF-8 stdin")
    q = sub.add_parser("observe", allow_abbrev=False)
    q.add_argument("--task-control-root", required=True, type=Path)
    q.add_argument("--task-id", required=True)
    observation = q.add_mutually_exclusive_group()
    observation.add_argument("--result-body", action="store_true",
                             help="Only with separate existing authority for the actual result body")
    observation.add_argument("--recovery-info", action="store_true",
                             help="Explicit selected current recovery metadata, no result body or operation")
    return p


def _canonical_root(path):
    if not path.is_absolute() or path.is_symlink() or path.resolve() != path:
        raise ValueError("an explicit canonical absolute root is required")
    return path


def _report(args):
    return {
        "schema": SCHEMA, "mode": args.mode,
        "operation_request_id": getattr(args, "request_id", None),
        "session_dir": None if args.mode == "observe" else str(args.session_dir),
        "profile": None, "accepted": "not-applicable" if args.mode == "observe" else "not-observed",
        "accepted_ref": None, "accepted_event": None, "parent_cut": None,
        "main_state": None if args.mode == "observe" else "unknown",
        "parent_state": None, "main_turn_ref": None, "main_execution_receipt_ref": None,
        "main_attempt_outcome": None, "main_run_outcome": None, "main_attempt_source": None,
        "answer_ref": None, "decision_ref": None, "decision_valid": None, "reply": None,
        "actual_owner_turn_return": False, "actual_owner_returned_child": None,
        "child_requested": None, "child_registration": "not-applicable" if args.mode == "observe" else "unknown",
        "child": None,
        "observation": None, "result_body_window": None,
        "result_body_verified": None, "business_review": None, "os_exit_code": None,
        "receipt_complete": False, "first_stop": None, "secondary_errors": [],
    }


class _Operation:
    def __init__(self, args):
        self.report = _report(args)
        self.stage = "parsed"
        self.rc = None
        self.interrupted = False

    def problem(self, code, rc, exc=None, *, stage=None):
        fact = {"stage": stage or self.stage, "code": code,
                "exception_type": None if exc is None else type(exc).__name__}
        if self.rc is None:
            self.rc = rc
            self.report["first_stop"] = fact
            if (exc is not None and self.report["mode"] in ("start", "followup")
                    and fact["stage"] != "cleanup"):
                try:
                    from cpn.process_supervision import startup_diagnostic_message
                    message = startup_diagnostic_message(exc)
                    if message is not None:
                        _safe_diagnostic(message)
                except BaseException:
                    pass
        else:
            self.report["secondary_errors"].append(fact)
        if isinstance(exc, KeyboardInterrupt):
            self.interrupted = True

    def cleanup(self, fn, code):
        try:
            fn()
        except BaseException as exc:
            self.problem(code, 130 if isinstance(exc, KeyboardInterrupt) else 2, exc,
                         stage="cleanup")


def _request_key(request_id, prompt, selection):
    from cpn.rpnh.frontend_application import canonical, request_identity
    identity = request_identity(prompt, None, {}, request_id)
    return KEY_PREFIX + canonical({
        "key": identity, "selection": selection.selection_id,
        "reasoning_effort": selection.reasoning_effort})


def _cut_payload(cut):
    from cpn.rpnh.registry.publication import _ref_payload
    return {"task_id": str(cut.task_id), "branch_id": cut.branch_id,
            "through_ordinal": cut.view.through_ordinal,
            "boundary_event_id": str(cut.boundary_event_id),
            "thread_ref": _ref_payload(cut.thread_ref)}


def _matching_lineage(reader, cut, request_id):
    return _matching_lineages(reader, cut, (request_id,))[request_id]


def _matching_lineages(reader, cut, request_ids, *, followup=False):
    """Select explicit request lineages once at the same native parent cut."""
    from cpn.rpnh.frontend_application import canonical, request_identity
    from cpn.rpnh.registry.publication import _ref_payload
    from cpn.rpnh.registry.main_thread import _parse_ref

    by_identity = {request_identity("", None, {}, request_id): request_id
                   for request_id in request_ids}
    matches = {request_id: [] for request_id in request_ids}
    store = reader.core.event_store
    for lineage in reader._turn_lineages(cut.thread_ref.entity_id, view=cut.view):
        first_ref, first = lineage[0]
        event = store.object_publication_event(first_ref.version_id, object_type=first_ref.entity_type)
        command = json.loads(event.command_id)
        if not isinstance(command, dict):
            if followup:
                raise ValueError("unidentifiable original acceptance command")
            continue
        caller = command.get("caller_idempotency_key")
        if not isinstance(caller, str) or not caller:
            if followup:
                raise ValueError("unidentifiable original caller identity")
            continue
        if not caller.startswith(KEY_PREFIX):
            continue
        key = json.loads(caller[len(KEY_PREFIX):])
        if not isinstance(key, dict) or not isinstance(key.get("key"), str) or not key["key"]:
            # The original single-ID Reader continues to skip unselected
            # material. A write admission cannot assume an unidentifiable
            # original v3 caller was absent.
            if followup:
                raise ValueError("unidentifiable original v3 request evidence")
            continue
        selected_id = by_identity.get(key["key"])
        if selected_id is None:
            continue
        material = command.get("material")
        if (set(key) != {"key", "selection", "reasoning_effort"}
                or not isinstance(key["selection"], str) or not key["selection"]
                or (key["reasoning_effort"] is not None and not isinstance(key["reasoning_effort"], str))
                or caller != KEY_PREFIX + canonical(key)
                or event.task_id != cut.task_id or event.branch_id != cut.branch_id
                or event.ordinal > cut.view.through_ordinal
                or command.get("authority") != "main_thread/v1"
                or command.get("command") != "accept_turn"
                or not isinstance(material, dict)
                or material.get("user_input") != first["user_input"]
                or material.get("turn_ref") != _ref_payload(first_ref)):
            raise ValueError("selected original acceptance evidence differs")
        thread = _parse_ref(material["thread_ref"])
        if (thread.entity_type != "main_thread/v1" or thread.entity_id != cut.thread_ref.entity_id):
            raise ValueError("selected acceptance has another thread")
        matches[selected_id].append((lineage, event, key))
    return {request_id: (items[0] if len(items) == 1 else
                         None if not items else _ambiguous())
            for request_id, items in matches.items()}


def _ambiguous():
    raise ValueError("selected request identity is ambiguous")


def _read_original_main(reader, request_id, op, *, expected_key=None):
    r = op.report
    op.stage = "original-parent-cut"
    cut = reader.capture_read_cut()
    r["parent_cut"] = _cut_payload(cut)
    op.stage = "original-request-lineage"
    match = _matching_lineage(reader, cut, request_id)
    if match is None:
        # Neither an absent match nor an unreadable root proves no effect.
        return
    _record_original_main(reader, cut, match, op, expected_key=expected_key)


def _record_original_main(reader, cut, match, op, *, expected_key=None,
                          include_child_link=True):
    """Reuse already selected native-cut facts, with original receipt checking."""
    from cpn.rpnh.main_session import MainSession
    from cpn.rpnh.registry.main_thread import _parse_ref
    from cpn.rpnh.registry.publication import _ref_payload
    from cpn.rpnh.frontend_application import canonical

    r = op.report
    lineage, event, key = match
    if expected_key is not None and expected_key != KEY_PREFIX + canonical(key):
        raise RuntimeError("actual accepted identity differs from this selected Owner request")
    ref, current = lineage[-1]
    if r["mode"] == "followup":
        r["followup"]["original_new_predecessor_turn_ref"] = lineage[0][1].get("predecessor_turn_ref")
    r.update(accepted="confirmed", accepted_ref=_ref_payload(lineage[0][0]),
             accepted_event={"event_id": str(event.event_id), "ordinal": event.ordinal},
             profile={"selection": key["selection"], "reasoning_effort": key["reasoning_effort"],
                      "evidence": "original-accepted-event"},
             main_turn_ref=_ref_payload(ref), parent_state=current["state"],
             main_state=current["state"], main_execution_receipt_ref=current.get("execution_receipt_ref"),
             answer_ref=current.get("answer_ref"), decision_ref=current.get("decision_ref"))
    if current["state"] == "committed":
        op.stage = "original-committed-decision"
        decision = MainSession._decision_from_document(current["answer"])
        r.update(reply=decision.reply, decision_valid=decision.protocol_valid,
                 child_requested=decision.task is not None,
                 child_registration="not-requested" if decision.task is None else "unknown")
    if current.get("execution_receipt_ref") is not None:
        op.stage = "original-main-execution-receipt"
        if len(lineage) < 2 or lineage[1][1]["state"] != "running":
            raise RuntimeError("original main attempt predecessor unavailable")
        receipt_ref = _parse_ref(current["execution_receipt_ref"])
        receipt = reader._read_exact(
            reader.core, receipt_ref, expected_type="main_turn_execution_receipt/v1",
            view=cut.view)
        if (receipt["main_turn_execution_receipt_ref"] != _ref_payload(receipt_ref)
                or receipt["main_turn_ref"] != _ref_payload(lineage[1][0])
                or receipt["attempt_relative_path"] != lineage[1][1]["attempt_relative_path"]):
            raise RuntimeError("original receipt does not belong to the selected attempt")
        r.update(main_attempt_outcome=receipt["outcome"],
                 main_run_outcome=receipt["run_outcome"],
                 main_attempt_source={
                     "attempt_root": str(reader.resolve_child_path(receipt["attempt_relative_path"])),
                     "task_ref": receipt["child_task_ref"], "run_ref": receipt["child_run_ref"],
                     "authority_ref": receipt["run_execution_authority_ref"],
                     "validated_through_ordinal": receipt["validated_through_ordinal"],
                     "terminal_evidence_ref": receipt["terminal_evidence_ref"],
                     "terminal_result_ref": receipt["terminal_result_ref"]})
        if receipt["outcome"] == "terminal" and receipt["run_outcome"] == "failed" and op.rc is None:
            op.problem("selected_main_attempt_technical_failed", 2)
    if include_child_link and current["state"] == "committed" and decision.task is not None:
        op.stage = "original-child-link"
        # capture_read_cut already checked the complete canonical parent
        # projection. Access only the existing selected link lineage at
        # that same cut, without TaskControl recovery, status or get.
        links = [items[-1][1] for items in
                 reader._child_registry_link_lineages(cut.thread_ref.entity_id, view=cut.view)
                 if items[-1][1].get("origin_main_turn_ref") == _ref_payload(ref)]
        if len(links) > 1:
            raise RuntimeError("selected committed child identity is ambiguous")
        if links:
            link = links[0]
            if link["task_kind"] != decision.task.kind:
                raise RuntimeError("selected child kind differs from the original decision")
            r["child_registration"] = "registered"
            # The native link stores the child identity/path, not its
            # TaskControl root. A historical frontend-request/v3 may use
            # another controller. Only this invocation's actual returned
            # matching Owner handle binds the observed controller root.
            returned = r["actual_owner_returned_child"]
            owner_bound = (returned is not None
                           and returned["task_id"] == link["task_control_id"]
                           and returned["kind"] == link["task_kind"])
            r["child"] = {"task_id": link["task_control_id"], "kind": link["task_kind"],
                          "task_control_root": returned["task_control_root"] if owner_bound else None,
                          "task_control_root_evidence": "current-owner-returned-handle" if owner_bound else "not-observed",
                          "normal_stock_layout_candidate": str(reader.child_path_root / "tasks"),
                          "origin_main_turn_ref": link["origin_main_turn_ref"],
                          "link_ref": link["main_child_registry_link_ref"],
                          "link_state": link["state"], "terminal_observed": False}
    r["receipt_complete"] = (
        current["state"] != "committed" or
        (r["main_attempt_outcome"] == "terminal" and r["main_run_outcome"] in {"complete", "failed"}
         and r["child_registration"] != "unknown"))


def _run_owner_turn_and_read(session, args, op, prompt, key):
    from cpn.rpnh.main_session import MainSessionPaused, MainSessionExecutionFailed

    r = op.report
    paused = False
    op.stage = "ordinary-owner-turn"
    try:
        if r["mode"] == "followup":
            r["followup"]["original_new_turn_entered"] = True
        decision, child = session.turn(prompt, idempotency_key=key)
        r["actual_owner_turn_return"] = True
        if child is not None:
            r["actual_owner_returned_child"] = {"task_id":child.task_id, "kind":child.kind,
                "task_control_root":str(session.task_control.root)}
    except MainSessionPaused as exc:
        paused = True
        r["main_state"] = "paused"
        r["main_attempt_outcome"] = "stopped_by_owner"
        op.problem("owner_checkpoint_paused", 5, exc)
    except MainSessionExecutionFailed as exc:
        op.problem("owner_execution_failed", 2, exc)
    except BaseException as exc:
        # This first nonzero is the actual invocation wrapper error.
        # It cannot say the native run failed or never took effect.
        # Preserve any later original accepted/committed/link facts.
        op.problem("ordinary_owner_turn_not_confirmed",
                   130 if isinstance(exc, KeyboardInterrupt) else 2, exc)
    # Do not read another root or reopen an Owner. Same current Owner has
    # existing processing/disclosure authority for this actually selected
    # parent; the original native read-only handle is enough.
    if not op.interrupted:
        try:
            _read_original_main(session.history_registry, args.request_id, op,
                                expected_key=key)
        except BaseException as exc:
            op.problem("original_parent_receipt_unavailable",
                       130 if isinstance(exc, KeyboardInterrupt) else 6, exc)
        finally:
            if paused:
                r["main_state"] = "paused"
                r["main_attempt_outcome"] = "stopped_by_owner"


def _start(args, op):
    from cpn.rpnh.main_session import MainSession
    from cpn.rpnh.session_access import MainSessionOwnerLease
    from cpn.rpnh.frontend_launch import resolve_current_launch_spec
    from cpn.rpnh.session_frontend import remember_session_frontend
    from cpn.rpnh.user_config import resolve_execution_path, missing_credentials, profile_for_path

    root = _canonical_root(args.session_dir)
    r = op.report
    op.stage = "validate-current-explicit-request"
    prompt = (sys.stdin.buffer.read().decode("utf-8") if args.prompt == "-" else args.prompt)
    if not prompt.strip():
        raise ValueError("nonempty execution prompt required")
    # Only the explicit existing normal selection, never interactive default
    # discovery or a new credential prompt.
    execution = resolve_execution_path(args.execution, save_default=False, allow_interactive_setup=False)
    if missing_credentials(execution):
        raise ValueError("selected execution credentials unavailable")
    profile = profile_for_path(execution)
    key = _request_key(args.request_id, prompt, profile)
    r["profile"] = {"selection":profile.selection_id, "reasoning_effort":profile.reasoning_effort,
                    "evidence":"selected-for-this-invocation"}
    resolve_current_launch_spec("basic")
    lease = None
    session = None
    try:
        op.stage = "fresh-owner-reservation"
        lease = MainSessionOwnerLease.reserve_for_creation(root)
        op.stage = "ordinary-owner-creation"
        session = MainSession(root, execution, owner_root_reserved=True, owner_lease=lease)
        remember_session_frontend(root, "basic", lease=lease)
        _run_owner_turn_and_read(session, args, op, prompt, key)
    except BaseException as exc:
        op.problem("fresh_owner_start_stopped", 130 if isinstance(exc, KeyboardInterrupt) else 2, exc)
    finally:
        if lease is not None:
            if op.rc is None:
                code = _technical_code(r)
                if code:
                    op.problem("selected_technical_outcome", code, stage="original-outcome")
            op.cleanup(lease.close, "owner_lease_close_failed")


def _followup_selection_reason(after_request_id, request_id, *, new_identity_state,
                              active_turn_ref, latest_turn_ref, prior_turn_ref,
                              prior_state):
    """Pure selection on supplied facts; never an authority or absence proof."""
    if after_request_id == request_id:
        return "distinct_new_request_id_required"
    if new_identity_state == "conflict":
        return "selected_new_request_id_conflict"
    if new_identity_state == "already-present":
        return "selected_new_request_id_already_present"
    if new_identity_state != "absent-at-selected-cut":
        return "selected_new_request_identity_unavailable"
    if active_turn_ref is not None:
        return "selected_parent_has_active_turn"
    if not isinstance(prior_turn_ref, dict) or not prior_turn_ref:
        return "selected_prior_request_unavailable"
    if not isinstance(latest_turn_ref, dict) or not latest_turn_ref:
        return "selected_latest_closed_turn_unavailable"
    if latest_turn_ref != prior_turn_ref:
        return "selected_prior_not_latest_closed_turn"
    if prior_state != "committed":
        return "selected_prior_not_committed"
    return None


def _followup_completion_reason(receipt_ref, attempt_outcome, run_outcome):
    """Only original terminal complete as the prior technical condition."""
    if not isinstance(receipt_ref, dict) or not receipt_ref:
        return "selected_prior_execution_receipt_unavailable"
    if attempt_outcome != "terminal" or run_outcome != "complete":
        return "selected_prior_not_native_complete"
    return None


def _followup(args, op):
    """An explicitly new ordinary action after an exactly selected closed turn.

    Only the current lawful sole canonical Owner of the whole parent and
    related original activation obligations may act. Selected receipt
    disclosure is separate. The lease is the original local owner lease,
    not a cross-writer CAS or a grant. Never resume an old accepted action.
    """
    from cpn.rpnh.frontend_application import canonical, request_identity
    from cpn.rpnh.frontend_launch import resolve_current_launch_spec
    from cpn.rpnh.main_session import MainSession
    from cpn.rpnh.registry._registry import _RegistryCore
    from cpn.rpnh.registry.main_thread import MainThreadRegistry
    from cpn.rpnh.registry.publication import _ref_payload
    from cpn.rpnh.session_access import MainSessionOwnerLease, inspect_main_session_root
    from cpn.rpnh.user_config import missing_credentials, profile_for_path
    from cpn.rpnh.task_control import TaskControl

    r = op.report
    # New mode only: stock start/receipt/observe never gain this field.
    f = {
        "after_request_id": args.after_request_id,
        "preflight_cut": None, "preflight_state": "not-entered",
        "active_turn_ref": None, "latest_closed_turn_ref": None,
        "prior_accepted_ref": None, "prior_accepted_event": None,
        "prior_turn_ref": None, "prior_state": None,
        "prior_execution_receipt_ref": None, "prior_attempt_outcome": None,
        "prior_run_outcome": None, "prior_attempt_source": None,
        "prior_reported_selection": None, "prior_child_requested": None,
        "selected_new_identity_state": "not-observed",
        "original_existing_new_accepted_ref": None,
        "original_existing_new_accepted_event": None,
        "owner_adoption_entered": False,
        "adopted_thread_ref": None,
        "original_new_turn_entered": False,
        "original_new_predecessor_turn_ref": None,
    }
    r["followup"] = f
    lease = None
    # Inputs are interpreted only here; no implicit last, no other root.
    op.stage = "validate-followup-request"
    try:
        root = _canonical_root(args.session_dir)
        request_identity("", None, {}, args.after_request_id)
        request_identity("", None, {}, args.request_id)
        if args.after_request_id == args.request_id:
            f["preflight_state"] = "rejected"
            op.problem("distinct_new_request_id_required", 2)
            return
        prompt = sys.stdin.buffer.read().decode("utf-8") if args.prompt == "-" else args.prompt
        if not prompt.strip():
            raise ValueError("nonempty new execution prompt required")
        op.stage = "selected-existing-parent"
        descriptor = inspect_main_session_root(root)
        op.stage = "existing-owner-lease"
        lease = MainSessionOwnerLease(descriptor)
        op.stage = "current-persisted-execution-selection"
        execution = descriptor.execution_config_path
        # No profile/default selection or switch: the ordinary persisted
        # path, and the original resume identity guards still run below.
        if missing_credentials(execution):
            raise ValueError("persisted execution credentials unavailable")
        profile = profile_for_path(execution)
        key = _request_key(args.request_id, prompt, profile)
        r["profile"] = {"selection": profile.selection_id,
                        "reasoning_effort": profile.reasoning_effort,
                        "evidence": "selected-current-persisted-path-for-this-invocation"}
        resolve_current_launch_spec("basic")

        # Before opening a writer, while the actual sole Owner lease is held,
        # use one original native read cut. capture_read_cut internally does
        # whole parent projection validation; the returned exact thread ref
        # suffices to retrieve current pointer fields without another full
        # projection. Scan the existing selected-cut acceptances for BOTH
        # explicit caller IDs in one pass, not a new ledger or global search.
        op.stage = "followup-original-preflight-cut"
        reader = MainThreadRegistry(
            _RegistryCore(descriptor.root / MainSession.REGISTRY_DIR,
                          create=False, read_only=True), session_root=descriptor.root)
        cut = reader.capture_read_cut()
        f["preflight_cut"] = _cut_payload(cut)
        thread = reader._read_exact(reader.core, cut.thread_ref,
                                    expected_type="main_thread/v1", view=cut.view)
        f["active_turn_ref"] = thread["active_turn_ref"]
        f["latest_closed_turn_ref"] = thread["latest_turn_ref"]
        op.stage = "followup-original-selected-lineages"
        selected = _matching_lineages(reader, cut, (args.after_request_id, args.request_id),
                                      followup=True)
        prior = selected[args.after_request_id]
        existing_new = selected[args.request_id]
        if prior is not None:
            prior_lineage, prior_event, prior_key = prior
            f["prior_accepted_ref"] = _ref_payload(prior_lineage[0][0])
            f["prior_accepted_event"] = {"event_id": str(prior_event.event_id),
                                          "ordinal": prior_event.ordinal}
            f["prior_turn_ref"] = _ref_payload(prior_lineage[-1][0])
            f["prior_state"] = prior_lineage[-1][1]["state"]
            f["prior_reported_selection"] = {"selection": prior_key["selection"],
                                               "reasoning_effort": prior_key["reasoning_effort"]}
        if existing_new is not None:
            new_lineage, new_event, new_key = existing_new
            f["original_existing_new_accepted_ref"] = _ref_payload(new_lineage[0][0])
            f["original_existing_new_accepted_event"] = {"event_id": str(new_event.event_id),
                                                        "ordinal": new_event.ordinal}
            text, kind = MainSession._turn_input(new_lineage[0][1]["user_input"])
            same = (text == prompt and kind is None and key == KEY_PREFIX + canonical(new_key))
            f["selected_new_identity_state"] = "already-present" if same else "conflict"
        else:
            # Absence at this successfully read same-source cut only; it
            # cannot prove that no earlier external effect occurred.
            f["selected_new_identity_state"] = "absent-at-selected-cut"

        reason = _followup_selection_reason(
            args.after_request_id, args.request_id,
            new_identity_state=f["selected_new_identity_state"],
            active_turn_ref=f["active_turn_ref"], latest_turn_ref=f["latest_closed_turn_ref"],
            prior_turn_ref=f["prior_turn_ref"], prior_state=f["prior_state"])
        if reason is not None:
            f["preflight_state"] = "rejected"
            op.problem(reason, 2 if f["selected_new_identity_state"] in
                       {"already-present", "conflict"} else 6)
            return

        # Reuse the original selected receipt checker on the exact matched
        # prior lineage. Do not report its reply as the new request result.
        # Reading historical receipt facts does not perform TaskControl
        # polling. If the new work actually depends on a prior child, the
        # current caller must already have separate lawful current result
        # evidence; mere parent completion/registration never proves it.
        op.stage = "followup-prior-native-execution-receipt"
        prior_op = _Operation(argparse.Namespace(mode="receipt",
                        session_dir=args.session_dir, request_id=args.after_request_id))
        prior_op.report["parent_cut"] = f["preflight_cut"]
        _record_original_main(reader, cut, prior, prior_op, include_child_link=False)
        p = prior_op.report
        f.update(prior_execution_receipt_ref=p["main_execution_receipt_ref"],
                 prior_attempt_outcome=p["main_attempt_outcome"],
                 prior_run_outcome=p["main_run_outcome"],
                 prior_attempt_source=p["main_attempt_source"],
                 prior_child_requested=p["child_requested"])
        reason = _followup_completion_reason(
            f["prior_execution_receipt_ref"], f["prior_attempt_outcome"], f["prior_run_outcome"])
        if reason is not None:
            f["preflight_state"] = "rejected"
            op.problem(reason, 6)
            return

        op.stage = "followup-existing-owner-adoption"
        f["preflight_state"] = "eligible-at-original-cut"
        f["owner_adoption_entered"] = True
        session = MainSession.resume(root, execution, task_control=object(), owner_lease=lease)
        session.task_control = TaskControl(session.child_path_root / "tasks",
                                           recover_pending_launches=False)
        # MainSession.resume already recovered a current native projection.
        # Reuse that observation, not a new whole-parent sweep or CAS. An
        # evolved exact main-thread pointer requires a new explicit decision;
        # original prepare_turn still refreshes/activates/reconciles normally.
        projection = session._authority_projection
        f["adopted_thread_ref"] = projection["thread_ref"]
        if (projection["thread_ref"] != f["preflight_cut"]["thread_ref"]
                or str(session._registry_core.task_id) != f["preflight_cut"]["task_id"]
                or session._registry_core.branch_id != f["preflight_cut"]["branch_id"]
                or projection["active_turn_ref"] is not None
                or projection["latest_turn_ref"] != f["prior_turn_ref"]):
            f["preflight_state"] = "changed-during-owner-adoption"
            op.problem("selected_parent_changed_before_new_turn", 6)
            return

        # New invocation exactly once. No previous task recovery entry is
        # substituted for it; original prepare_turn has its own mandatory
        # whole authority refresh/activation and original pending recovery.
        f["preflight_state"] = "adopted-selected-parent"
        _run_owner_turn_and_read(session, args, op, prompt, key)
        if r["accepted"] == "confirmed":
            old = f["preflight_cut"]
            new = r["parent_cut"]
            if (new is None or new["task_id"] != old["task_id"]
                    or new["branch_id"] != old["branch_id"]
                    or new["thread_ref"]["logical_id"] != old["thread_ref"]["logical_id"]
                    or f["original_new_predecessor_turn_ref"] != f["prior_turn_ref"]):
                # Do not conceal any actual acceptance/receipt already seen.
                # Changed binding is not successful qualified followup, nor
                # proof it did not execute; never send again.
                op.problem("original_new_predecessor_or_source_differs", 6,
                           stage="followup-original-new-receipt")
    except BaseException as exc:
        if not f["original_new_turn_entered"]:
            f["preflight_state"] = "not-confirmed"
        op.problem("selected_followup_not_confirmed",
                   130 if isinstance(exc, KeyboardInterrupt) else
                   2 if op.stage == "validate-followup-request" else 6, exc)
    finally:
        if lease is not None:
            if op.rc is None:
                code = _technical_code(r)
                if code:
                    op.problem("selected_technical_outcome", code, stage="original-outcome")
            op.cleanup(lease.close, "owner_lease_close_failed")


def _receipt(args, op):
    from cpn.rpnh.frontend_application import request_identity
    from cpn.rpnh.session_access import inspect_main_session_root
    from cpn.rpnh.main_session import MainSession
    from cpn.rpnh.registry._registry import _RegistryCore
    from cpn.rpnh.registry.main_thread import MainThreadRegistry

    op.stage = "validate-reader-request"
    request_identity("", None, {}, args.request_id)
    root = _canonical_root(args.session_dir)
    op.stage = "selected-original-parent"
    descriptor = inspect_main_session_root(root)
    reader = MainThreadRegistry(
        _RegistryCore(descriptor.root / MainSession.REGISTRY_DIR,
                      create=False, read_only=True), session_root=descriptor.root)
    _read_original_main(reader, args.request_id, op)


def _observe(args, op):
    from cpn.rpnh.task_control import TaskControl
    from cpn.rpnh.task_audit import terminal_evidence

    if getattr(args, "recovery_info", False):
        from cpn.rpnh.selected_recovery import unavailable
        op.report["recovery_info"] = unavailable()
    op.stage = "validate-reader-request"
    root = _canonical_root(args.task_control_root)
    if not args.task_id.strip():
        raise ValueError("exact task required")
    op.stage = "selected-current-child-metadata"
    r = op.report
    r["child"] = {"task_id":args.task_id, "task_control_root":str(root),
                  "task_control_root_evidence":"caller-selected-controller"}
    if not root.is_dir():
        raise ValueError("existing selected controller unavailable")
    controller = TaskControl(root, recover_pending_launches=False)
    if getattr(args, "recovery_info", False):
        from cpn.rpnh.task_audit import selected_recovery_info

        def retain_base(metadata, initial_recovery):
            r["observation"] = metadata
            r["result_body_verified"] = False
            r["receipt_complete"] = metadata["status"] in {"evidence_only", "not_terminal"}
            r["recovery_info"] = initial_recovery
            # Same actual original outcome, retained before the extension.
            if metadata["status"] == "evidence_only" and metadata.get("outcome") == "failed":
                op.problem("selected_child_technical_failed", 2)
            else:
                code = _technical_code(r)
                if code:
                    op.problem("selected_technical_outcome", code, stage="original-outcome")

        selected = selected_recovery_info(controller, args.task_id, on_base=retain_base)
        r["recovery_info"] = selected["recovery_info"]
        return
    metadata = terminal_evidence(controller, args.task_id)
    r["observation"] = metadata
    r["result_body_verified"] = False
    r["receipt_complete"] = metadata["status"] in {"evidence_only", "not_terminal"}
    if metadata["status"] == "evidence_only" and metadata.get("outcome") == "failed":
        op.problem("selected_child_technical_failed", 2)
    if args.result_body:
        # Preserve the actual metadata and its original first state. The
        # requested second window is incomplete until its body returns and
        # matches. If result raises, never carry metadata completeness over.
        r["receipt_complete"] = False
        # Only when the caller has independent body disclosure authority.
        # No repeated read on mismatch or error.
        if metadata["status"] != "evidence_only":
            return
        op.stage = "selected-current-child-body"
        body = controller.result(args.task_id)
        same = (body["task_id"] == metadata["task_id"]
                and body["execution_generation"] == metadata["execution_generation"]
                and body["terminal_evidence_ref"] == metadata["terminal_evidence_ref"]
                and body["terminal_result_ref"] == metadata["result_ref"]
                and body["run_outcome"] == metadata["outcome"])
        r["result_body_window"] = body
        r["result_body_verified"] = same
        r["receipt_complete"] = same


def _technical_code(r):
    if r["mode"] == "observe":
        a = r["observation"] or {}
        if a.get("status") == "evidence_only":
            if not r["receipt_complete"]:
                return 6
            return {"complete":0, "failed":2}.get(a.get("outcome"), 6)
        if a.get("status") == "not_terminal":
            return {"running":4, "stopped_by_owner":5}.get(a.get("execution_status"), 6)
        return 6
    if r["main_state"] == "paused" and r["main_attempt_outcome"] == "stopped_by_owner":
        return 5
    if r["parent_state"] == "failed":
        return 2
    if r["parent_state"] != "committed" or r["main_attempt_outcome"] != "terminal":
        return 6
    if r["main_run_outcome"] == "failed":
        return 2
    if r["main_run_outcome"] != "complete" or not r["receipt_complete"]:
        return 6
    return {"not-requested":0, "registered":4}.get(r["child_registration"], 6)


def _execute(args):
    op = _Operation(args)
    scope = None
    entered = False
    try:
        op.stage = "candidate-runtime-guard"
        from cpn.update_context import reject_candidate_runtime
        reject_candidate_runtime()
        op.stage = "ordinary-runtime-lifecycle"
        from cpn.rpnh.update_install import lifecycle_lease
        scope = lifecycle_lease()
        scope.__enter__()
        entered = True
        op.stage = "selected-operation"
        {"start":_start, "receipt":_receipt, "observe":_observe,
         "followup":_followup}[args.mode](args, op)
    except BaseException as exc:
        op.problem("selected_operation_stopped",
                   130 if isinstance(exc, KeyboardInterrupt) else
                   6 if args.mode != "start" and entered and op.stage != "validate-reader-request" else 2, exc)
    finally:
        # Preserve a known first actual result, including nonzero technical
        # outcomes, before runtime cleanup. Later output failure is secondary.
        if op.rc is None:
            code = _technical_code(op.report)
            if code:
                op.problem("selected_technical_outcome", code, stage="original-outcome")
        if entered:
            op.cleanup(lambda:scope.__exit__(None,None,None), "runtime_lifecycle_close_failed")
    op.report["technical_exit_code"] = 0 if op.rc is None else op.rc
    return op.report, op.report["technical_exit_code"]


def _safe_diagnostic(message):
    try:
        sys.stderr.write(message + "\n")
        sys.stderr.flush()
    except BaseException:
        pass


def entry(argv):
    """Only an explicitly selected CLI process. Help/parser errors stay human.

    Duplicate fd1 as a non-inheritable final machine channel; process fd1 is
    redirected to stderr before original guard/heavy imports/Owner. It stays
    redirected through normal CLI process exit, including atexit output. The
    binary machine channel is neither sys.stdout nor inherited child stdout.
    Separate stdout and stderr are required (not 2>&1 or an embedded REPL).
    The contract is a complete emitted UTF-8 object plus LF, not proof that a
    downstream consumer accepted it.
    """
    args = _parser().parse_args(argv)
    fd = None
    try:
        sys.stdout.flush()
        fd = os.dup(1)
        os.set_inheritable(fd, False)
        os.dup2(2, 1)
    except BaseException as exc:
        if fd is not None:
            try:
                os.close(fd)
            except BaseException:
                pass
        _safe_diagnostic("rpnh exec: machine output channel unavailable")
        return 130 if isinstance(exc, KeyboardInterrupt) else 2
    rc = None
    try:
        report, rc = _execute(args)
        # An output failure cannot be fixed by another run or a second JSON.
        wire = (json.dumps(report, ensure_ascii=True, allow_nan=False,
                           separators=(",", ":")) + "\n").encode("utf-8")
        sent = 0
        while sent < len(wire):
            n = os.write(fd, wire[sent:])
            if n <= 0:
                raise OSError("machine output incomplete")
            sent += n
    except BaseException as exc:
        _safe_diagnostic("rpnh exec: original machine receipt not delivered completely (" +
                         type(exc).__name__ + "); use the original lawful receipt, do not replay")
        if rc is None:
            rc = 130 if isinstance(exc, KeyboardInterrupt) else 2
        elif rc == 0:
            rc = 7
    finally:
        try:
            os.close(fd)
        except BaseException as exc:
            _safe_diagnostic("rpnh exec: machine channel close (" + type(exc).__name__ + ")")
    return rc
